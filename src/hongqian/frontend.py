"""Conservative APK-only frontend using JADX and a bounded Java AST translator.

No package-name templates, original source lookup, or AI-generated fallback.
Unsupported behavior fails closed. Decompiled code is evidence, not original code.
"""
from copy import copy
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
import zipfile
import javalang
from javalang import tree as J
from .helper_classes import PureStaticHelper, parse_scalar_literal, validate_build_config
from .semantics import IDENTIFIER, Unsupported, expression_type, validate_ir, validate_store_name, widgets

ANDROID = "{http://schemas.android.com/apk/res/android}"
ROOT = Path(__file__).resolve().parents[2]
RESERVED_LIFECYCLE_METHODS = {
    "onCreate", "onStart", "onResume", "onPause", "onStop", "onDestroy", "onRestart",
    "onSaveInstanceState", "onRestoreInstanceState", "onBackPressed", "onActivityResult",
    "onCreateOptionsMenu", "onOptionsItemSelected", "onNewIntent", "finish",
}


def error(code, message, location=None):
    d = {"severity": "error", "code": code, "message": message}
    if location:
        d["location"] = str(location)
    return d


def unescape_android_xml_text(raw):
    """Unescape Android resources.xml string escapes emitted by JADX/AAPT."""
    escapes = {'"': '"', "'": "'", "\\": "\\", "n": "\n", "t": "\t", "r": "\r", "?": "?", "@": "@"}
    out = []
    i = 0
    while i < len(raw):
        if raw[i] == "\\" and i + 1 < len(raw) and raw[i + 1] in escapes:
            out.append(escapes[raw[i + 1]])
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return "".join(out)


def empty_ir(sha):
    return {"schema_version": "0.1", "source": {"sha256": sha}, "status": "blocked",
            "ui": {"type": "column", "id": "root", "children": []},
            "state": [], "on_start": [], "handlers": [], "diagnostics": []}


class Translator:
    def __init__(self, ir, resources, helpers=None, page_ir=None, page_targets=None):
        self.ir = ir
        self.page = page_ir if page_ir is not None else ir
        self.page_targets = dict(page_targets or {})
        self.resources = resources
        self.helpers = helpers or {}
        self.bindings = {}
        self.states = {}
        self.constants = {}
        self.field_types = {}
        self.pref_fields = set()
        self.pref_bindings = {}
        self.local_bindings = {}
        self.local_prefs = {}
        self.local_editors = {}
        self.local_intents = {}
        self.local_resources = set()
        self.local_arrays = {}
        self.local_scalars = {}
        self.allow_startup_locals = False
        self.in_listener = False
        self.dynamic_handlers = {}
        self.methods = {}
        self.used_methods = set()
        self.listener_called_helpers = set()
        self.helper_stack = []
        self.synthetic_accessors = {}
        self.implements_click_listener = False
        self.layout_seen = False
        self.storage_stores = [s["store"] for s in self.ir.get("storage", [])]
        self.used_instance_state = False
        self.used_string_extra = False
        self.ids = {}
        public = resources / "res/values/public.xml"
        if public.exists():
            self.ids = {int(e.attrib["id"], 16): (e.attrib["type"], e.attrib["name"]) for e in ET.parse(public).getroot() if "id" in e.attrib}
        self.strings = {}
        self.arrays = {}
        values_dir = resources / "res/values"
        if values_dir.is_dir():
            for f in sorted(values_dir.glob("*.xml")):
                for e in ET.parse(f).getroot():
                    if e.tag == "string" and "name" in e.attrib:
                        self.strings[e.attrib["name"]] = unescape_android_xml_text("".join(e.itertext()))
                    elif e.tag in {"array", "string-array"} and "name" in e.attrib:
                        self.arrays[e.attrib["name"]] = [unescape_android_xml_text("".join(item.itertext())) for item in e.findall("item")]

    def register_store(self, name):
        validate_store_name(name)
        if name not in self.storage_stores:
            self.storage_stores.append(name)
            self.ir.setdefault("storage", []).append({"store": name, "kind": "preferences"})
        return name

    def resource(self, node, expected):
        if (getattr(node, "prefix_operators", None) or getattr(node, "postfix_operators", None)
                or getattr(node, "selectors", None)):
            raise Unsupported("Resource references must not have operators or selectors")
        if isinstance(node, J.MemberReference) and node.qualifier in {"R." + expected, self.ir["source"]["package_name"] + ".R." + expected}:
            return node.member
        if isinstance(node, J.Literal):
            value = int(node.value, 0)
            t, name = self.ids.get(value, (None, None))
            if t == expected:
                return name
        raise Unsupported("Cannot resolve " + expected + " resource")

    @staticmethod
    def type_name(reference):
        """Read qualified javalang ReferenceType chains without dropping arrays."""
        parts = []
        while reference is not None:
            if (not isinstance(reference, J.ReferenceType) or reference.dimensions
                    or reference.arguments):
                raise Unsupported("A scalar, nongeneric reference type is required")
            parts.append(reference.name)
            reference = reference.sub_type
        return ".".join(parts)

    def resolves_type(self, reference, qualified):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions:
            return False
        name = self.type_name(reference)
        if "." in name:
            return name == qualified
        simple = qualified.rsplit(".", 1)[1]
        if name != simple:
            return False
        explicit = {i.path for i in self.imports
                    if not i.static and not i.wildcard and i.path.rsplit(".", 1)[1] == simple}
        if explicit:
            return explicit == {qualified}
        return any(not i.static and i.wildcard and i.path == qualified.rsplit(".", 1)[0]
                   for i in self.imports)

    def is_nested_type(self, reference, outer_qualified, inner_name):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions:
            return False
        name = self.type_name(reference)
        outer_simple = outer_qualified.rsplit(".", 1)[1]
        if name == f"{outer_simple}.{inner_name}":
            return self.resolves_type(J.ReferenceType(name=outer_simple), outer_qualified)
        return self.resolves_type(reference, f"{outer_qualified}.{inner_name}")

    def widget_type(self, reference):
        for name in ("TextView", "EditText", "Button", "NumberPicker"):
            if self.resolves_type(reference, "android.widget." + name):
                return name
        raise Unsupported("Widget type must resolve to android.widget.TextView/EditText/Button/NumberPicker")

    def is_shared_prefs_type(self, reference):
        return self.resolves_type(reference, "android.content.SharedPreferences")

    def is_prefs_editor_type(self, reference):
        return self.is_nested_type(reference, "android.content.SharedPreferences", "Editor")

    def is_resources_type(self, reference):
        return self.resolves_type(reference, "android.content.res.Resources")

    def is_intent_type(self, reference):
        return self.resolves_type(reference, "android.content.Intent")

    def is_string_array_type(self, reference):
        if not isinstance(reference, J.ReferenceType) or len(reference.dimensions or []) != 1 or reference.arguments:
            return False
        plain = copy(reference)
        plain.dimensions = []
        name = self.type_name(plain)
        return name in {"String", "java.lang.String"} and self.java_lang_name("String")

    @staticmethod
    def plain_call(node, member, argument_count):
        return (isinstance(node, J.MethodInvocation) and node.member == member
                and len(node.arguments) == argument_count and not node.selectors
                and not node.type_arguments and not node.prefix_operators
                and not node.postfix_operators)

    def lookup_widget(self, lookup, cast_type):
        """Resolve only a direct, typed findViewById against the active layout."""
        if not self.layout_seen:
            raise Unsupported("findViewById before setContentView is unsupported")
        if isinstance(lookup, J.This):
            if (not self.activity_this(lookup.qualifier) or lookup.prefix_operators or lookup.postfix_operators
                    or len(lookup.selectors or []) != 1):
                raise Unsupported("Unsupported findViewById receiver")
            lookup = lookup.selectors[0]
        if (not self.plain_call(lookup, "findViewById", 1)
                or lookup.qualifier not in (None, "", "this")):
            raise Unsupported("Only direct findViewById widget lookup is supported")
        if self.in_listener and lookup.qualifier == "this":
            raise Unsupported("Anonymous listener this is not the Activity")
        ident = self.resource(lookup.arguments[0], "id")
        controls = widgets(self.page)
        allowed = {"TextView": {"text", "button", "input"}, "EditText": {"input"}, "Button": {"button"}, "NumberPicker": {"picker"}}
        if ident not in controls or controls[ident]["type"] not in allowed.get(cast_type, set()):
            raise Unsupported("findViewById binding/cast does not match layout widget")
        return ident

    def widget_receiver(self, node):
        if isinstance(node, J.Cast):
            if getattr(node, "prefix_operators", None) or getattr(node, "postfix_operators", None):
                raise Unsupported("Widget receiver operators are unsupported")
            ident = self.lookup_widget(node.expression, self.widget_type(node.type))
            return ident, list(getattr(node, "selectors", None) or [])
        name, calls = self.chain(node)
        bindings = {**self.bindings, **self.local_bindings} if self.allow_startup_locals else self.bindings
        if name not in bindings:
            raise Unsupported("Unknown widget receiver: " + name)
        return bindings[name], calls

    def input_expression(self, node):
        ident, calls = self.widget_receiver(node)
        if (widgets(self.page)[ident]["type"] != "input" or len(calls) != 2
                or not self.plain_call(calls[0], "getText", 0)
                or not self.plain_call(calls[1], "toString", 0)
                or any(call.qualifier not in (None, "") for call in calls)):
            raise Unsupported("Only input getText().toString() expressions are supported")
        return {"kind": "input", "id": ident}

    def layout(self, name):
        path = self.resources / "res/layout" / (name + ".xml")
        if not path.exists():
            raise Unsupported("Missing default XML layout")
        all_ids = set()

        def visit(e, position="root"):
            types = {
                "LinearLayout": "column", "TableLayout": "column", "TableRow": "row",
                "RelativeLayout": "column",
                "TextView": "text", "EditText": "input", "Button": "button", "NumberPicker": "picker",
            }
            if e.tag not in types:
                raise Unsupported("Unsupported layout widget: " + e.tag)
            t = types[e.tag]
            if e.tag == "LinearLayout" and e.get(ANDROID + "orientation", "horizontal") == "horizontal":
                t = "row"
            ident = e.get(ANDROID + "id", "").rsplit("/", 1)[-1] or position
            if not IDENTIFIER.fullmatch(ident) or ident in all_ids:
                raise Unsupported("Invalid/duplicate resource ID")
            all_ids.add(ident)
            text = e.get(ANDROID + "text", "")
            if text.startswith("@string/"):
                key = text.split("/", 1)[1]
                if key not in self.strings:
                    raise Unsupported("Missing string resource")
                text = self.strings[key]
            elif text.startswith("@"):
                raise Unsupported("Unsupported text resource")
            if t == "picker":
                result = {"type": "picker", "id": ident, "min": 0, "max": 0, "initial": 0}
            else:
                result = {"type": t, "id": ident, "text": text}
            allowed = {"id", "orientation", "layout_width", "layout_height", "text", "onClick"}
            cosmetic = {
                "padding", "paddingTop", "paddingBottom", "paddingLeft", "paddingRight",
                "layout_weight", "textColor", "textSize", "baselineAligned",
                "layout_margin", "layout_marginLeft", "layout_marginRight", "layout_marginTop", "layout_marginBottom",
                "layout_alignParentLeft", "layout_alignParentRight", "layout_alignParentTop", "layout_alignParentBottom",
                "layout_alignParentStart", "layout_alignParentEnd",
                "layout_above", "layout_below", "layout_toLeftOf", "layout_toRightOf",
                "layout_alignLeft", "layout_alignRight", "layout_alignTop", "layout_alignBottom",
                "layout_alignBaseline", "layout_centerHorizontal", "layout_centerVertical", "layout_centerInParent",
                "gravity", "layout_gravity",
            }
            for key in e.attrib:
                short = key.removeprefix(ANDROID)
                if short == "inputType":
                    if t != "input" or e.attrib[key] not in {"number", "0x00000002", "2"}:
                        raise Unsupported("Only plain unsigned decimal-digit inputType=number is supported")
                    if not re.fullmatch(r"[0-9]*", text):
                        raise Unsupported("Numeric input initial text must contain ASCII digits only")
                    result["input_filter"] = "digits"
                elif short == "stretchColumns":
                    if e.tag != "TableLayout" or not re.fullmatch(r"\*|[0-9]+(?:,[0-9]+)*", e.attrib[key]):
                        raise Unsupported("Unsupported TableLayout stretchColumns")
                elif short == "layout_span":
                    if e.attrib[key] != "1":
                        raise Unsupported("Table cell spans require grid layout support")
                elif short not in allowed | cosmetic:
                    raise Unsupported("Unsupported layout attribute: " + short)
            if e.tag == "TableLayout" and any(child.tag != "TableRow" for child in e):
                raise Unsupported("Only TableLayout rows without spanning are supported")
            if ANDROID + "onClick" in e.attrib:
                if t != "button":
                    raise Unsupported("Only Button XML click events are supported")
                result["on_click"] = e.attrib[ANDROID + "onClick"]
            if t in {"column", "row"}:
                result["children"] = [visit(child, f"{ident}_{i}") for i, child in enumerate(e)]
            elif len(e):
                raise Unsupported("Leaf widget has children")
            return result

        self.page["ui"] = visit(ET.parse(path).getroot())

    def java_lang_name(self, simple):
        """Reject explicit type shadowing instead of assuming familiar simple names."""
        explicit = {i.path for i in self.imports if not i.static and not i.wildcard
                    and i.path.rsplit(".", 1)[-1] == simple}
        return not explicit or explicit == {"java.lang." + simple}

    def activity_this(self, qualifier):
        if qualifier:
            return qualifier in {self.activity_name, self.activity_qualified}
        return not self.in_listener

    def chain(self, n):
        if (isinstance(n, J.This) and self.activity_this(n.qualifier)
                and n.selectors and isinstance(n.selectors[0], J.MemberReference)):
            first = n.selectors[0]
            if first.qualifier or first.selectors or first.prefix_operators or first.postfix_operators:
                raise Unsupported("Activity field selector must be plain")
            if first.member not in self.states and first.member not in self.field_types and first.member not in self.pref_fields:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            return n.selectors[0].member, list(n.selectors[1:])
        if isinstance(n, J.MemberReference) and n.qualifier in {None, "", "this"}:
            if self.in_listener and n.qualifier == "this":
                raise Unsupported("Anonymous listener this is not the Activity")
            if n.qualifier == "this" and n.member not in self.states and n.member not in self.field_types and n.member not in self.pref_fields:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            return n.member, list(n.selectors or [])
        if isinstance(n, J.MethodInvocation) and n.qualifier:
            if self.in_listener and (n.qualifier == "this" or n.qualifier.startswith("this.")):
                raise Unsupported("Anonymous listener this is not the Activity")
            if n.qualifier.startswith("this.") and n.qualifier[5:] not in self.field_types and n.qualifier[5:] not in self.pref_fields:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            call = copy(n)
            call.qualifier = ""
            call.selectors = []
            return n.qualifier.removeprefix("this."), [call, *(n.selectors or [])]
        raise Unsupported("Unsupported field/call receiver")

    def field(self, node):
        name, calls = self.chain(node)
        if calls:
            raise Unsupported("Not a plain field")
        return name

    def const_int(self, node):
        if isinstance(node, J.Literal):
            t, v = parse_scalar_literal(node)
            if t == "int":
                return v
            raise Unsupported("Expected constant int")
        if isinstance(node, J.MemberReference):
            if not node.selectors and not node.prefix_operators and not node.postfix_operators:
                if node.qualifier in {None, "", self.activity_name} and node.member in self.constants:
                    t, v = self.constants[node.member]
                    if t == "int":
                        return v
                if node.qualifier in self.local_arrays and node.member == "length":
                    return len(self.local_arrays[node.qualifier])
                if node.member == "MODE_PRIVATE" and node.qualifier in {None, "", "Context", "Activity", "android.content.Context", "android.app.Activity"}:
                    return 0
        if isinstance(node, J.BinaryOperation) and node.operator in {"+", "-"}:
            left, right = self.const_int(node.operandl), self.const_int(node.operandr)
            return left + right if node.operator == "+" else left - right
        raise Unsupported("Expected compile-time int constant")

    def const_string(self, node):
        if isinstance(node, J.Literal):
            t, v = parse_scalar_literal(node)
            if t == "string":
                return v
        if isinstance(node, J.MemberReference) and not node.selectors and not node.prefix_operators and not node.postfix_operators:
            if node.qualifier in {None, "", self.activity_name} and node.member in self.constants:
                t, v = self.constants[node.member]
                if t == "string":
                    return v
        raise Unsupported("Expected compile-time String constant")

    def resolve_prefs_call(self, call):
        """Resolve getSharedPreferences(constName, 0) or getPreferences(0) into a registered store name."""
        if isinstance(call, J.This):
            if (not self.activity_this(call.qualifier) or call.prefix_operators or call.postfix_operators
                    or not call.selectors or not isinstance(call.selectors[0], J.MethodInvocation)):
                return None, []
            first = call.selectors[0]
            rest = list(call.selectors[1:])
        elif isinstance(call, J.MethodInvocation):
            if call.qualifier not in {None, "", "this"} or call.prefix_operators or call.postfix_operators or call.type_arguments:
                return None, []
            if self.in_listener and call.qualifier == "this":
                return None, []
            first = call
            rest = list(call.selectors or [])
        else:
            return None, []

        if first.member == "getSharedPreferences" and len(first.arguments) == 2:
            store = self.const_string(first.arguments[0])
            mode = self.const_int(first.arguments[1])
            if mode != 0:
                raise Unsupported("Only MODE_PRIVATE (0) SharedPreferences is supported")
            return self.register_store(store), rest
        if first.member == "getPreferences" and len(first.arguments) == 1:
            mode = self.const_int(first.arguments[0])
            if mode != 0:
                raise Unsupported("Only MODE_PRIVATE (0) getPreferences is supported")
            return self.register_store("activity:" + self.activity_name), rest
        return None, []

    def resolve_prefs_source(self, node):
        """Return (store_name, trailing_selectors) if node resolves to a SharedPreferences."""
        store, rest = self.resolve_prefs_call(node)
        if store is not None:
            return store, rest
        if isinstance(node, J.MemberReference) and node.qualifier in {None, "", "this"}:
            if self.in_listener and node.qualifier == "this":
                return None, []
            if node.qualifier in {None, ""} and node.member in self.local_prefs:
                return self.local_prefs[node.member], list(node.selectors or [])
            if node.member in self.pref_bindings:
                return self.pref_bindings[node.member], list(node.selectors or [])
        if isinstance(node, J.This) and self.activity_this(node.qualifier) and node.selectors and isinstance(node.selectors[0], J.MemberReference):
            m = node.selectors[0]
            if not m.qualifier and not m.selectors and m.member in self.pref_bindings:
                return self.pref_bindings[m.member], list(node.selectors[1:])
        if isinstance(node, J.MethodInvocation) and node.qualifier:
            q = node.qualifier
            if self.in_listener and (q == "this" or q.startswith("this.")):
                return None, []
            store = None
            if q in self.local_prefs:
                store = self.local_prefs[q]
            elif q.removeprefix("this.") in self.pref_bindings:
                store = self.pref_bindings[q.removeprefix("this.")]
            if store is not None:
                c = copy(node)
                c.qualifier = ""
                c.selectors = []
                return store, [c, *(node.selectors or [])]
        return None, []

    def _pref_get_from_call(self, store, call):
        if not isinstance(call, J.MethodInvocation) or call.selectors or call.type_arguments or len(call.arguments) != 2:
            raise Unsupported("Unsupported SharedPreferences read call")
        mapping = {"getInt": "int", "getString": "string", "getBoolean": "bool"}
        if call.member not in mapping:
            raise Unsupported("Unsupported SharedPreferences getter: " + call.member)
        vt = mapping[call.member]
        key_expr = self.expr(call.arguments[0])
        def_expr = self.expr(call.arguments[1])
        return {"kind": "pref_get", "store": store, "key": key_expr, "value_type": vt, "default": def_expr}

    def _is_context_arg(self, node):
        if isinstance(node, J.This) and self.activity_this(node.qualifier) and not node.selectors and not node.prefix_operators and not node.postfix_operators:
            return True
        call = self.direct_activity_call(node)
        return call is not None and self.plain_call(call, "getApplicationContext", 0)

    def _is_startup_bundle_ref(self, node):
        return (getattr(self, "in_startup", False)
                and isinstance(node, J.MemberReference)
                and node.member == self.startup_parameter
                and node.qualifier in {None, ""}
                and not node.selectors and not node.prefix_operators and not node.postfix_operators)

    def _infer_expr_type(self, ir_expr):
        env = {
            "locals": dict(self.local_scalars),
            "stores": set(self.storage_stores),
            "arrays": self.ir.get("arrays", {}),
            "functions": {fn["name"]: fn for fn in self.ir.get("functions", [])},
            "allow_activity": True,
        }
        return expression_type(ir_expr, self.states, widgets(self.page), env=env)

    def _resolve_incoming_intent_call(self, node):
        """Return trailing call if node is getIntent().get*Extra(...) or localIntent.get*Extra(...)."""
        if isinstance(node, J.MethodInvocation):
            if (node.qualifier in {None, "", "this"} and node.member == "getIntent"
                    and not node.arguments and len(node.selectors or []) == 1
                    and isinstance(node.selectors[0], J.MethodInvocation)):
                if self.in_listener and node.qualifier == "this":
                    return None
                return node.selectors[0]
            if (node.qualifier in self.local_intents and self.local_intents[node.qualifier]["kind"] == "incoming"
                    and not node.selectors and not node.type_arguments):
                return node
        if (isinstance(node, J.This) and self.activity_this(node.qualifier)
                and len(node.selectors or []) == 2
                and isinstance(node.selectors[0], J.MethodInvocation)
                and node.selectors[0].member == "getIntent" and not node.selectors[0].arguments
                and isinstance(node.selectors[1], J.MethodInvocation)):
            return node.selectors[1]
        return None

    def _intent_extra_from_call(self, call):
        if call.member == "getStringExtra" and len(call.arguments) == 1:
            self.used_string_extra = True
            return {"kind": "intent_extra", "key": self.expr(call.arguments[0]), "value_type": "string", "default": {"kind": "literal", "value": ""}}
        if call.member == "getIntExtra" and len(call.arguments) == 2:
            return {"kind": "intent_extra", "key": self.expr(call.arguments[0]), "value_type": "int", "default": self.expr(call.arguments[1])}
        if call.member == "getBooleanExtra" and len(call.arguments) == 2:
            return {"kind": "intent_extra", "key": self.expr(call.arguments[0]), "value_type": "bool", "default": self.expr(call.arguments[1])}
        raise Unsupported("Unsupported Intent extra getter: " + call.member)

    def _parse_class_target(self, node):
        if isinstance(node, J.Cast):
            # JADX commonly emits (Class<?>) TargetActivity.class
            if (isinstance(node.type, J.ReferenceType) and node.type.name == "Class"
                    and not node.type.dimensions and not getattr(node, "selectors", None)):
                node = node.expression
            else:
                raise Unsupported("Unsupported target Activity class cast")
        if not isinstance(node, J.ClassReference) or node.selectors or node.prefix_operators or node.postfix_operators:
            raise Unsupported("Explicit Intent target must be a static Activity.class literal")
        name = self.type_name(node.type)
        if name not in self.page_targets:
            raise Unsupported("Explicit Intent targets an undeclared or unsupported Activity: " + name)
        return self.page_targets[name]

    def _apply_intent_puts(self, params, calls):
        for c in calls:
            if not isinstance(c, J.MethodInvocation) or c.type_arguments or c.member != "putExtra" or len(c.arguments) != 2:
                raise Unsupported("Only Intent.putExtra(String, int|String|boolean) is supported")
            key_e = self.expr(c.arguments[0])
            val_e = self.expr(c.arguments[1])
            vt = self._infer_expr_type(val_e)
            if vt not in {"int", "string", "bool"}:
                raise Unsupported("Unsupported Intent.putExtra value type: " + vt)
            params.append({"key": key_e, "value_type": vt, "expr": val_e})

    def _parse_outgoing_intent(self, node):
        """Parse new Intent(this, TargetActivity.class)[.putExtra(...)...] into {target, params}."""
        if (not isinstance(node, J.ClassCreator) or node.qualifier or node.body
                or node.constructor_type_arguments or node.prefix_operators or node.postfix_operators
                or not self.is_intent_type(node.type) or len(node.arguments) != 2):
            raise Unsupported("Only explicit new Intent(this, TargetActivity.class) is supported")
        ctx_arg, cls_arg = node.arguments
        if not self._is_context_arg(ctx_arg):
            raise Unsupported("Explicit Intent context must be Activity this or getApplicationContext()")
        target = self._parse_class_target(cls_arg)
        params = []
        self._apply_intent_puts(params, list(node.selectors or []))
        return {"kind": "outgoing", "target": target, "params": params, "launched": False}

    def expr(self, n):
        if getattr(n, "postfix_operators", None):
            raise Unsupported("Side effects in expressions are unsupported")
        if isinstance(n, J.Cast):
            result = self.input_expression(n)
        elif isinstance(n, J.Literal):
            value = n.value
            if value == "null":
                raise Unsupported("Null literals are unsupported")
            if value.startswith('"'):
                value = json.loads(value)
            elif value in {"true", "false"}:
                value = value == "true"
            else:
                if value.lower().endswith(("l", "f")):
                    raise Unsupported("long/float literals are unsupported")
                if "." in value or ("e" in value.lower() and not value.lower().startswith("0x")) or value.lower().endswith("d"):
                    value = float(value.rstrip("dD").replace("_", ""))
                    if not math.isfinite(value):
                        raise Unsupported("Nonfinite floating literals are unsupported")
                else:
                    value = int(value.replace("_", ""), 0) if value.startswith(("0x", "0X", "0b", "0B")) else int(value)
                # Java permits -2147483648 only with its unary minus.
                if type(value) is int and value == 2**31 and getattr(n, "prefix_operators", []) == ["-"]:
                    return {"kind": "literal", "value": -(2**31)}
            result = {"kind": "literal", "value": value}
        elif isinstance(n, J.BinaryOperation):
            if (n.operator in {"==", "!="} and getattr(self, "in_startup", False)
                    and ((self._is_startup_bundle_ref(n.operandl) and isinstance(n.operandr, J.Literal) and n.operandr.value == "null")
                         or (self._is_startup_bundle_ref(n.operandr) and isinstance(n.operandl, J.Literal) and n.operandl.value == "null"))):
                self.used_instance_state = True
                base = {"kind": "has_saved_state"}
                result = base if n.operator == "!=" else {"kind": "unary", "operator": "!", "operand": base}
            else:
                result = {"kind": "binary", "operator": n.operator, "left": self.expr(n.operandl), "right": self.expr(n.operandr)}
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"String", "java.lang.String"}
              and n.member == "valueOf" and len(n.arguments) == 1 and not n.selectors and self.java_lang_name("String")):
            result = {"kind": "to_string", "expr": self.expr(n.arguments[0])}
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"Integer", "java.lang.Integer"}
              and n.member == "toString" and len(n.arguments) == 1 and not n.selectors and self.java_lang_name("Integer")):
            result = {"kind": "to_string", "expr": self.expr(n.arguments[0])}
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"Integer", "java.lang.Integer"}
              and n.member == "parseInt" and len(n.arguments) == 1 and not n.selectors and self.java_lang_name("Integer")):
            result = {"kind": "parse_int", "expr": self.expr(n.arguments[0])}
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"Double", "java.lang.Double"}
              and self.plain_call(n, "parseDouble", 1) and self.java_lang_name("Double")):
            source = self.expr(n.arguments[0])
            if (source.get("kind") != "input"
                    or widgets(self.page)[source["id"]].get("input_filter") != "digits"):
                raise Unsupported("Double.parseDouble requires a direct inputType=number digit input")
            result = {"kind": "parse_double", "expr": source}
        elif (getattr(self, "in_startup", False) and isinstance(n, J.MethodInvocation)
              and n.qualifier == self.startup_parameter and not n.selectors and not n.type_arguments):
            self.used_instance_state = True
            if n.member == "getInt" and len(n.arguments) in (1, 2):
                key_e = self.expr(n.arguments[0])
                def_e = self.expr(n.arguments[1]) if len(n.arguments) == 2 else {"kind": "literal", "value": 0}
                result = {"kind": "saved_state_get", "key": key_e, "value_type": "int", "default": def_e}
            elif n.member == "getString" and len(n.arguments) == 2:
                result = {"kind": "saved_state_get", "key": self.expr(n.arguments[0]), "value_type": "string", "default": self.expr(n.arguments[1])}
            elif n.member == "getBoolean" and len(n.arguments) in (1, 2):
                key_e = self.expr(n.arguments[0])
                def_e = self.expr(n.arguments[1]) if len(n.arguments) == 2 else {"kind": "literal", "value": False}
                result = {"kind": "saved_state_get", "key": key_e, "value_type": "bool", "default": def_e}
            else:
                raise Unsupported("Unsupported Bundle read method: " + n.member)
        elif (isinstance(n, J.MethodInvocation) and not n.selectors and not n.type_arguments
              and n.qualifier in self.helpers):
            helper = self.helpers[n.qualifier]
            meta = helper.translate_method(n.member, self.ir)
            if len(n.arguments) != meta["total_params"]:
                raise Unsupported("Helper call argument count mismatch")
            args = []
            for idx, arg in enumerate(n.arguments):
                if idx in meta["context_positions"]:
                    if not self._is_context_arg(arg):
                        raise Unsupported("Helper Context argument must be getApplicationContext() or Activity this")
                else:
                    args.append(self.expr(arg))
            result = {"kind": "call", "function": meta["ir_name"], "args": args}
        else:
            intent_call = self._resolve_incoming_intent_call(n)
            if intent_call is not None:
                result = self._intent_extra_from_call(intent_call)
            else:
                store, pcalls = self.resolve_prefs_source(n)
                if store is not None:
                    if len(pcalls) != 1:
                        raise Unsupported("SharedPreferences read must be a single getter call")
                    result = self._pref_get_from_call(store, pcalls[0])
                elif (isinstance(n, J.MemberReference) and not n.selectors
                      and n.qualifier in {None, "", self.activity_name} and n.member in self.constants):
                    ct, cv = self.constants[n.member]
                    result = {"kind": "long_literal", "value": cv} if ct == "long" else {"kind": "literal", "value": cv}
                elif (isinstance(n, J.MemberReference) and not n.selectors
                      and n.qualifier in {None, ""} and n.member in self.local_scalars):
                    result = {"kind": "local", "name": n.member}
                elif (isinstance(n, J.MemberReference) and not n.selectors
                      and n.qualifier in self.local_arrays and n.member == "length"):
                    result = {"kind": "literal", "value": len(self.local_arrays[n.qualifier])}
                else:
                    name, calls = self.chain(n)
                    if not calls and name in self.states:
                        result = {"kind": "state", "name": name}
                    elif name in self.bindings or (self.allow_startup_locals and name in self.local_bindings):
                        ident, wcalls = self.widget_receiver(n)
                        if (widgets(self.page)[ident]["type"] == "picker" and len(wcalls) == 1
                                and self.plain_call(wcalls[0], "getValue", 0) and wcalls[0].qualifier in {None, ""}):
                            result = {"kind": "picker_value", "id": ident}
                        else:
                            result = self.input_expression(n)
                    else:
                        raise Unsupported("Unknown expression or call: " + name)
        for op in reversed(getattr(n, "prefix_operators", []) or []):
            result = {"kind": "unary", "operator": op, "operand": result}
        return result

    def bind_widget(self, value, declared):
        cast = declared
        if isinstance(value, J.Cast):
            if (getattr(value, "selectors", None) or getattr(value, "prefix_operators", None)
                    or getattr(value, "postfix_operators", None)):
                raise Unsupported("Widget binding must be a plain findViewById cast")
            cast = self.widget_type(value.type)
            value = value.expression
        ident = self.lookup_widget(value, cast)
        allowed = {"TextView": {"text", "button", "input"}, "EditText": {"input"}, "Button": {"button"}, "NumberPicker": {"picker"}}
        if widgets(self.page)[ident]["type"] not in allowed[declared]:
            raise Unsupported("findViewById declaration does not match layout widget")
        return ident

    def is_listener_type(self, reference):
        return self.is_nested_type(reference, "android.view.View", "OnClickListener")

    def is_value_change_listener_type(self, reference):
        return self.is_nested_type(reference, "android.widget.NumberPicker", "OnValueChangeListener")

    def register_listener(self, ident, creator):
        control = widgets(self.page)[ident]
        if control["type"] != "button" or "on_click" in control:
            raise Unsupported("Listener requires an unbound Button; replacement/XML conflicts are unsupported")
        if (isinstance(creator, J.This) and self.activity_this(creator.qualifier)
                and not creator.selectors and not creator.prefix_operators and not creator.postfix_operators):
            if not self.implements_click_listener:
                raise Unsupported("Activity listener registration requires the supported OnClickListener interface")
            control["on_click"] = "onClick"
            return
        if (not isinstance(creator, J.ClassCreator) or creator.qualifier or creator.arguments
                or creator.constructor_type_arguments or creator.prefix_operators or creator.postfix_operators
                or creator.selectors or not self.is_listener_type(creator.type)
                or not creator.body or len(creator.body) != 1
                or not isinstance(creator.body[0], J.MethodDeclaration)):
            raise Unsupported("Only a plain anonymous View.OnClickListener with one callback is supported")
        method = creator.body[0]
        if (method.name != "onClick" or method.return_type is not None or method.modifiers != {"public"}
                or method.type_parameters or method.throws or method.body is None
                or len(method.parameters) != 1 or method.parameters[0].varargs
                or not self.resolves_type(method.parameters[0].type, "android.view.View")):
            raise Unsupported("Anonymous callback must be public void onClick(View)")
        parameter = method.parameters[0].name
        if parameter in self.states or parameter in self.field_types or parameter in self.local_bindings or parameter == self.startup_parameter:
            raise Unsupported("Callback parameter shadowing requires symbol resolution")
        self.reject_variable_use(method.body, parameter)
        index = len(self.dynamic_handlers)
        name = "hq_listener_" + str(index)
        while name in self.application_methods or name in self.dynamic_handlers:
            index += 1
            name = "hq_listener_" + str(index)
        self.dynamic_handlers[name] = ("click", method, None)
        control["on_click"] = name

    def register_value_change_listener(self, ident, creator):
        control = widgets(self.page)[ident]
        if control["type"] != "picker" or "on_change" in control:
            raise Unsupported("ValueChangeListener requires an unbound NumberPicker")
        if (not isinstance(creator, J.ClassCreator) or creator.qualifier or creator.arguments
                or creator.constructor_type_arguments or creator.prefix_operators or creator.postfix_operators
                or creator.selectors or not self.is_value_change_listener_type(creator.type)
                or not creator.body or len(creator.body) != 1
                or not isinstance(creator.body[0], J.MethodDeclaration)):
            raise Unsupported("Only a plain anonymous NumberPicker.OnValueChangeListener is supported")
        method = creator.body[0]
        if (method.name != "onValueChange" or method.return_type is not None or method.modifiers != {"public"}
                or method.type_parameters or method.throws or method.body is None
                or len(method.parameters) != 3
                or any(p.varargs for p in method.parameters)
                or not self.resolves_type(method.parameters[0].type, "android.widget.NumberPicker")
                or not self.scalar_int(method.parameters[1].type)
                or not self.scalar_int(method.parameters[2].type)):
            raise Unsupported("Callback must be public void onValueChange(NumberPicker, int, int)")
        picker_param, old_param, new_param = [p.name for p in method.parameters]
        for p in (picker_param, old_param, new_param):
            if p in self.states or p in self.field_types or p in self.local_bindings or p == self.startup_parameter:
                raise Unsupported("Picker callback parameter shadowing requires symbol resolution")
        if len({picker_param, old_param, new_param}) != 3:
            raise Unsupported("Duplicate picker callback parameter names")
        self.reject_variable_use(method.body, picker_param)
        self.reject_variable_use(method.body, old_param)
        index = len(self.dynamic_handlers)
        name = "hq_listener_" + str(index)
        while name in self.application_methods or name in self.dynamic_handlers:
            index += 1
            name = "hq_listener_" + str(index)
        self.dynamic_handlers[name] = ("picker", method, new_param)
        control["on_change"] = name

    @staticmethod
    def plain_member(node, name, qualifier=""):
        return (isinstance(node, J.MemberReference) and node.member == name
                and node.qualifier in ({None, ""} if not qualifier else {qualifier})
                and not node.selectors and not node.prefix_operators and not node.postfix_operators)

    @staticmethod
    def scalar_int(reference):
        return isinstance(reference, J.BasicType) and reference.name == "int" and not reference.dimensions

    def recognize_update_bridge(self, method):
        """Prove a complete scalar update bridge body, never trust a synthetic name."""
        if (method.modifiers != {"static"} or method.type_parameters or method.throws
                or method.annotations or not self.scalar_int(method.return_type)
                or len(method.parameters) != 2 or not method.body or len(method.body) != 3):
            return None
        owner, amount = method.parameters
        if (owner.varargs or amount.varargs or owner.annotations or amount.annotations
                or owner.modifiers or amount.modifiers or not self.scalar_int(amount.type)
                or self.type_name(owner.type) not in {self.activity_name, self.activity_qualified}
                or owner.name == amount.name):
            return None
        local, assignment, returned = method.body
        if (not isinstance(local, J.LocalVariableDeclaration) or not self.scalar_int(local.type)
                or local.modifiers or local.annotations or len(local.declarators) != 1
                or not isinstance(assignment, J.StatementExpression)
                or not isinstance(assignment.expression, J.Assignment)
                or not isinstance(returned, J.ReturnStatement)):
            return None
        temporary = local.declarators[0]
        value, write = temporary.initializer, assignment.expression
        if (temporary.dimensions or temporary.name in {owner.name, amount.name}
                or not isinstance(value, J.BinaryOperation) or value.operator not in {"+", "-", "*", "/", "%"}
                or not isinstance(value.operandl, J.MemberReference)):
            return None
        field = value.operandl.member
        if (self.states.get(field) != "int" or not self.plain_member(value.operandl, field, owner.name)
                or not self.plain_member(value.operandr, amount.name) or write.type != "="
                or not self.plain_member(write.expressionl, field, owner.name)
                or not self.plain_member(write.value, temporary.name)
                or not self.plain_member(returned.expression, temporary.name)):
            return None
        return field, value.operator

    def direct_activity_call(self, node):
        if isinstance(node, J.MethodInvocation) and node.qualifier in {None, "", "this"}:
            if self.in_listener and node.qualifier == "this":
                return None
            return node
        if (isinstance(node, J.This) and self.activity_this(node.qualifier)
                and not node.prefix_operators and not node.postfix_operators
                and len(node.selectors or []) == 1 and isinstance(node.selectors[0], J.MethodInvocation)):
            call = node.selectors[0]
            if call.qualifier in {None, ""}:
                return call
        return None

    def expand_helper(self, call):
        method = self.methods[call.member]
        allowed_modifiers = (
            method.modifiers == {"private"}
            or (method.modifiers == {"public"} and call.member in self.listener_called_helpers and call.member not in RESERVED_LIFECYCLE_METHODS)
        )
        if (not self.plain_call(call, call.member, 0) or not allowed_modifiers
                or method.return_type is not None or method.parameters or method.type_parameters
                or method.throws or method.body is None):
            raise Unsupported("Only private zero-argument void helpers (or listener-invoked JADX-promoted helpers) can be expanded")
        if call.member in self.helper_stack or len(self.helper_stack) >= 10:
            raise Unsupported("Recursive or deep helper calls are unsupported")
        self.used_methods.add(call.member)
        self.helper_stack.append(call.member)
        listener, locals_allowed, in_startup = self.in_listener, self.allow_startup_locals, getattr(self, "in_startup", False)
        saved_scalars, saved_prefs, saved_editors, saved_intents = self.local_scalars, self.local_prefs, self.local_editors, self.local_intents
        self.in_listener, self.allow_startup_locals, self.in_startup = False, False, False
        self.local_scalars, self.local_prefs, self.local_editors, self.local_intents = {}, {}, {}, {}
        try:
            return self.statements(method.body)
        finally:
            self.in_listener, self.allow_startup_locals, self.in_startup = listener, locals_allowed, in_startup
            self.local_scalars, self.local_prefs, self.local_editors, self.local_intents = saved_scalars, saved_prefs, saved_editors, saved_intents
            self.helper_stack.pop()

    def reject_variable_use(self, statements, name):
        for statement in statements or []:
            for _, node in statement:
                qualifier = getattr(node, "qualifier", None)
                if ((isinstance(node, J.MemberReference) and node.member == name and not qualifier)
                        or qualifier == name or (isinstance(qualifier, str) and qualifier.startswith(name + "."))):
                    raise Unsupported("Unsupported callback/catch variable use: " + name)

    def _apply_editor_calls(self, store, edits, calls):
        """Process a chain of SharedPreferences.Editor calls; return True if committed/applied."""
        committed = False
        for c in calls:
            if not isinstance(c, J.MethodInvocation) or c.type_arguments:
                raise Unsupported("Unsupported SharedPreferences.Editor selector")
            if committed:
                raise Unsupported("SharedPreferences.Editor calls after commit/apply are unsupported")
            if c.member == "putInt" and len(c.arguments) == 2:
                edits.append({"action": "put", "key": self.expr(c.arguments[0]), "value_type": "int", "value": self.expr(c.arguments[1])})
            elif c.member == "putString" and len(c.arguments) == 2:
                edits.append({"action": "put", "key": self.expr(c.arguments[0]), "value_type": "string", "value": self.expr(c.arguments[1])})
            elif c.member == "putBoolean" and len(c.arguments) == 2:
                edits.append({"action": "put", "key": self.expr(c.arguments[0]), "value_type": "bool", "value": self.expr(c.arguments[1])})
            elif c.member == "remove" and len(c.arguments) == 1:
                edits.append({"action": "remove", "key": self.expr(c.arguments[0])})
            elif c.member == "clear" and len(c.arguments) == 0:
                edits.append({"action": "clear"})
            elif c.member in {"commit", "apply"} and len(c.arguments) == 0:
                committed = True
            else:
                raise Unsupported("Unsupported SharedPreferences.Editor method: " + c.member)
        return committed

    def _editor_init(self, init_node):
        """Resolve prefs.edit() / getSharedPreferences(...).edit() (+ optional chained puts)."""
        store, calls = self.resolve_prefs_source(init_node)
        if store is None or not calls or not isinstance(calls[0], J.MethodInvocation) or calls[0].member != "edit" or calls[0].arguments:
            return None
        edits = []
        if self._apply_editor_calls(store, edits, calls[1:]):
            raise Unsupported("SharedPreferences.Editor local initializer must not already commit/apply")
        return {"store": store, "edits": edits}

    def _scalar_local_type(self, ref):
        if isinstance(ref, J.BasicType) and not ref.dimensions:
            if ref.name == "int":
                return "int"
            if ref.name == "boolean":
                return "bool"
        if isinstance(ref, J.ReferenceType) and not ref.dimensions:
            name = self.type_name(ref)
            if name in {"String", "java.lang.String"} and self.java_lang_name("String"):
                return "string"
        return None

    def _check_name_free(self, name):
        if (name in self.states or name in self.field_types or name in self.pref_fields
                or name in self.local_bindings or name in self.local_prefs or name in self.local_editors
                or name in self.local_intents
                or name in self.local_resources or name in self.local_arrays or name in self.local_scalars
                or name == getattr(self, "startup_parameter", None)):
            raise Unsupported("Invalid or shadowing local variable: " + name)

    def statements(self, statements, startup=False, top_level=True):
        operations = []
        saved_prefs = dict(self.local_prefs)
        saved_editors = dict(self.local_editors)
        saved_intents = dict(self.local_intents)
        saved_resources = set(self.local_resources)
        saved_arrays = dict(self.local_arrays)
        saved_scalars = dict(self.local_scalars)
        owned_editors = []
        owned_intents = []
        try:
            for statement in statements or []:
                if isinstance(statement, J.BlockStatement):
                    operations.extend(self.statements(statement.statements, startup, top_level=False))
                    continue
                if isinstance(statement, J.LocalVariableDeclaration):
                    if statement.modifiers - {"final"} or statement.annotations:
                        raise Unsupported("Unsupported local variable modifiers/annotations")
                    if self.is_shared_prefs_type(statement.type):
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            if d.dimensions or d.initializer is None:
                                raise Unsupported("SharedPreferences local requires initializer")
                            store, rest = self.resolve_prefs_source(d.initializer)
                            if store is None or rest:
                                raise Unsupported("Unsupported SharedPreferences initializer")
                            self.local_prefs[d.name] = store
                        continue
                    if self.is_prefs_editor_type(statement.type):
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            if d.dimensions or d.initializer is None:
                                raise Unsupported("SharedPreferences.Editor local requires initializer")
                            ed = self._editor_init(d.initializer)
                            if ed is None:
                                raise Unsupported("Unsupported SharedPreferences.Editor initializer")
                            self.local_editors[d.name] = ed
                            owned_editors.append(d.name)
                        continue
                    if self.is_intent_type(statement.type):
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            if d.dimensions or d.initializer is None:
                                raise Unsupported("Intent local requires initializer")
                            gcall = self.direct_activity_call(d.initializer)
                            if gcall is not None and self.plain_call(gcall, "getIntent", 0):
                                self.local_intents[d.name] = {"kind": "incoming"}
                            else:
                                self.local_intents[d.name] = self._parse_outgoing_intent(d.initializer)
                                owned_intents.append(d.name)
                        continue
                    if startup and self.is_resources_type(statement.type):
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            call = self.direct_activity_call(d.initializer)
                            if d.dimensions or call is None or not self.plain_call(call, "getResources", 0):
                                raise Unsupported("Only getResources() Resources local is supported")
                            self.local_resources.add(d.name)
                        continue
                    if startup and self.is_string_array_type(statement.type):
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            if d.dimensions or not isinstance(d.initializer, J.MethodInvocation):
                                raise Unsupported("String[] local must come from getStringArray(R.array.*)")
                            inv = d.initializer
                            if (inv.member == "getStringArray" and len(inv.arguments) == 1 and not inv.selectors
                                    and inv.qualifier in self.local_resources):
                                arr_name = self.resource(inv.arguments[0], "array")
                            elif (self.plain_call(inv, "getResources", 0) is False
                                  and inv.member == "getResources" and not inv.arguments
                                  and inv.qualifier in {None, "", "this"}
                                  and len(inv.selectors or []) == 1
                                  and isinstance(inv.selectors[0], J.MethodInvocation)
                                  and inv.selectors[0].member == "getStringArray"
                                  and len(inv.selectors[0].arguments) == 1):
                                arr_name = self.resource(inv.selectors[0].arguments[0], "array")
                            else:
                                raise Unsupported("String[] local must come from Resources.getStringArray(R.array.*)")
                            if arr_name not in self.arrays:
                                raise Unsupported("Missing array resource: " + arr_name)
                            self.local_arrays[d.name] = list(self.arrays[arr_name])
                        continue
                    scalar_t = self._scalar_local_type(statement.type)
                    if scalar_t is not None:
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            if d.dimensions or d.initializer is None:
                                raise Unsupported("Scalar local requires initializer")
                            operations.append({"op": "local_decl", "name": d.name, "type": scalar_t, "expr": self.expr(d.initializer)})
                            self.local_scalars[d.name] = scalar_t
                        continue
                    if not startup or not top_level:
                        raise Unsupported("Only top-level onCreate widget locals are supported")
                    declared = self.widget_type(statement.type)
                    for declaration in statement.declarators:
                        name = declaration.name
                        self._check_name_free(name)
                        if declaration.dimensions or declaration.initializer is None:
                            raise Unsupported("Invalid or shadowing widget local")
                        self.local_bindings[name] = self.bind_widget(declaration.initializer, declared)
                    continue
                if isinstance(statement, J.TryStatement):
                    if (startup or statement.resources or statement.finally_block is not None
                            or len(statement.catches or []) != 1):
                        raise Unsupported("Only one Exception catch without finally/resources is supported")
                    caught = statement.catches[0]
                    parameter = caught.parameter
                    if (parameter.types not in (["Exception"], ["java.lang.Exception"])
                            or not self.java_lang_name("Exception") or parameter.modifiers or parameter.annotations
                            or parameter.name in self.states or parameter.name in self.field_types
                            or parameter.name in self.local_bindings or parameter.name in self.local_scalars):
                        raise Unsupported("Only an unused, unshadowed java.lang.Exception catch is supported")
                    self.reject_variable_use(caught.block, parameter.name)
                    operations.append({"op": "try", "body": self.statements(statement.block, startup=False, top_level=False),
                                       "catch": self.statements(caught.block, startup=False, top_level=False)})
                    continue
                if isinstance(statement, J.IfStatement):
                    if any(ed["edits"] for ed in self.local_editors.values()):
                        raise Unsupported("Uncommitted SharedPreferences.Editor edits across branches are unsupported")
                    if any(it.get("kind") == "outgoing" and not it.get("launched") for it in self.local_intents.values()):
                        raise Unsupported("Unlaunched outgoing Intent across branches is unsupported")
                    def body(s):
                        return s.statements if isinstance(s, J.BlockStatement) else [s]
                    operations.append({
                        "op": "if",
                        "condition": self.expr(statement.condition),
                        "then": self.statements(body(statement.then_statement), startup=startup, top_level=False),
                        "else": self.statements(body(statement.else_statement), startup=startup, top_level=False) if statement.else_statement else [],
                    })
                    continue
                if isinstance(statement, J.ReturnStatement) and statement.expression is None:
                    raise Unsupported("Early returns are unsupported")
                if not isinstance(statement, J.StatementExpression):
                    raise Unsupported("Unsupported Java statement: " + type(statement).__name__)
                n = statement.expression
                if (not startup and isinstance(n, J.MethodInvocation) and n.member in self.synthetic_accessors
                        and n.qualifier in {self.activity_name, self.activity_qualified}
                        and self.plain_call(n, n.member, 2)):
                    owner = n.arguments[0]
                    if (not isinstance(owner, J.This) or not self.activity_this(owner.qualifier)
                            or owner.selectors or owner.prefix_operators or owner.postfix_operators):
                        raise Unsupported("Update bridge must receive the unchanged current Activity")
                    field, operator = self.synthetic_accessors[n.member]
                    operations.append({"op": "assign", "target": field, "expr": {
                        "kind": "binary", "operator": operator, "left": {"kind": "state", "name": field},
                        "right": self.expr(n.arguments[1])}})
                    self.used_methods.add(n.member)
                    continue
                call = self.direct_activity_call(n)
                if call is not None and self.plain_call(call, "finish", 0):
                    if startup:
                        raise Unsupported("finish() during onCreate is unsupported")
                    operations.append({"op": "finish"})
                    continue
                if call is not None and self.plain_call(call, "startActivity", 1):
                    if startup:
                        raise Unsupported("startActivity() during onCreate is unsupported")
                    arg = call.arguments[0]
                    if (isinstance(arg, J.MemberReference) and arg.qualifier in {None, ""}
                            and not arg.selectors and arg.member in self.local_intents):
                        it = self.local_intents[arg.member]
                        if it.get("kind") != "outgoing" or arg.member not in owned_intents:
                            raise Unsupported("startActivity requires a local explicit outgoing Intent")
                        it["launched"] = True
                        operations.append({"op": "navigate", "target": it["target"], "params": list(it["params"])})
                    else:
                        it = self._parse_outgoing_intent(arg)
                        operations.append({"op": "navigate", "target": it["target"], "params": list(it["params"])})
                    continue
                if call is not None and call.member in self.methods and (not startup or self.layout_seen):
                    operations.extend(self.expand_helper(call))
                    continue
                if isinstance(n, J.MethodInvocation) and n.qualifier in self.local_intents:
                    iname = n.qualifier
                    it = self.local_intents[iname]
                    if it.get("kind") != "outgoing" or iname not in owned_intents or it.get("launched"):
                        raise Unsupported("Unsupported mutation on Intent: " + iname)
                    first = copy(n)
                    first.qualifier = ""
                    first.selectors = []
                    self._apply_intent_puts(it["params"], [first, *(n.selectors or [])])
                    continue
                if startup and isinstance(n, J.SuperMethodInvocation) and n.member == "onCreate" and len(n.arguments) == 1 and isinstance(n.arguments[0], J.MemberReference) and n.arguments[0].member == self.startup_parameter and not n.arguments[0].qualifier and not n.arguments[0].selectors:
                    continue
                if startup and isinstance(n, J.MethodInvocation) and n.member == "setContentView" and n.qualifier in {None, "", "this"} and len(n.arguments) == 1:
                    if self.layout_seen:
                        raise Unsupported("Multiple setContentView calls require lifecycle analysis")
                    self.layout(self.resource(n.arguments[0], "layout"))
                    self.layout_seen = True
                    continue
                # Inline chained SharedPreferences.edit()...commit()/apply()
                store, pcalls = self.resolve_prefs_source(n)
                if store is not None and pcalls and isinstance(pcalls[0], J.MethodInvocation) and pcalls[0].member == "edit" and not pcalls[0].arguments:
                    edits = []
                    if not self._apply_editor_calls(store, edits, pcalls[1:]):
                        raise Unsupported("Inline SharedPreferences.edit() chain must end with commit() or apply()")
                    operations.append({"op": "pref_commit", "store": store, "edits": edits})
                    continue
                # Method call(s) on a local SharedPreferences.Editor
                if isinstance(n, J.MethodInvocation) and n.qualifier in self.local_editors:
                    ed_name = n.qualifier
                    if ed_name not in owned_editors:
                        raise Unsupported("Mutating an outer-scope SharedPreferences.Editor inside a branch is unsupported")
                    ed = self.local_editors[ed_name]
                    first = copy(n)
                    first.qualifier = ""
                    first.selectors = []
                    calls = [first, *(n.selectors or [])]
                    if self._apply_editor_calls(ed["store"], ed["edits"], calls):
                        operations.append({"op": "pref_commit", "store": ed["store"], "edits": list(ed["edits"])})
                        ed["edits"].clear()
                    continue
                if isinstance(n, J.Assignment):
                    if isinstance(n.expressionl, J.MemberReference) and n.expressionl.qualifier in {None, ""} and not n.expressionl.selectors and n.expressionl.member in self.local_scalars:
                        lname = n.expressionl.member
                        expression = self.expr(n.value)
                        if n.type != "=":
                            if n.type not in {"+=", "-=", "*=", "/=", "%="}:
                                raise Unsupported("Unsupported assignment operator")
                            expression = {"kind": "binary", "operator": n.type[0], "left": {"kind": "local", "name": lname}, "right": expression}
                        operations.append({"op": "local_assign", "name": lname, "expr": expression})
                        continue
                    target = self.field(n.expressionl)
                    if startup and top_level and target in self.pref_fields and n.type == "=":
                        if target in self.pref_bindings:
                            raise Unsupported("SharedPreferences field rebinding is unsupported")
                        pstore, prest = self.resolve_prefs_source(n.value)
                        if pstore is None or prest:
                            raise Unsupported("Unsupported SharedPreferences field assignment")
                        self.pref_bindings[target] = pstore
                        continue
                    if startup and target in self.field_types and n.type == "=":
                        if target in self.bindings:
                            raise Unsupported("Widget field rebinding requires alias/lifecycle analysis")
                        self.bindings[target] = self.bind_widget(n.value, self.field_types[target])
                        continue
                    if target not in self.states:
                        raise Unsupported("Unknown state assignment: " + target)
                    expression = self.expr(n.value)
                    if n.type != "=":
                        if n.type not in {"+=", "-=", "*=", "/=", "%="}:
                            raise Unsupported("Unsupported assignment operator")
                        expression = {"kind": "binary", "operator": n.type[0], "left": {"kind": "state", "name": target}, "right": expression}
                    operations.append({"op": "assign", "target": target, "expr": expression})
                    continue
                if (getattr(n, "postfix_operators", []) or getattr(n, "prefix_operators", [])) in (["++"], ["--"]):
                    op = "+" if (getattr(n, "postfix_operators", []) or n.prefix_operators) == ["++"] else "-"
                    if isinstance(n, J.MemberReference) and n.qualifier in {None, ""} and not n.selectors and n.member in self.local_scalars:
                        lname = n.member
                        operations.append({"op": "local_assign", "name": lname, "expr": {"kind": "binary", "operator": op, "left": {"kind": "local", "name": lname}, "right": {"kind": "literal", "value": 1}}})
                        continue
                    name = self.field(n)
                    operations.append({"op": "assign", "target": name, "expr": {"kind": "binary", "operator": op, "left": {"kind": "state", "name": name}, "right": {"kind": "literal", "value": 1}}})
                    continue
                ident, calls = self.widget_receiver(n)
                if (len(calls) == 1 and self.plain_call(calls[0], "setOnClickListener", 1)
                        and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("Listener registration must be top-level in onCreate")
                    self.register_listener(ident, calls[0].arguments[0])
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setOnValueChangedListener", 1)
                        and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("Picker listener registration must be top-level in onCreate")
                    self.register_value_change_listener(ident, calls[0].arguments[0])
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setMinValue", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "picker"):
                    if not startup or not top_level:
                        raise Unsupported("NumberPicker.setMinValue must be top-level in onCreate")
                    v = self.const_int(calls[0].arguments[0])
                    ctrl = widgets(self.page)[ident]
                    ctrl["min"] = v
                    if ctrl["initial"] < v:
                        ctrl["initial"] = v
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setMaxValue", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "picker"):
                    if not startup or not top_level:
                        raise Unsupported("NumberPicker.setMaxValue must be top-level in onCreate")
                    v = self.const_int(calls[0].arguments[0])
                    ctrl = widgets(self.page)[ident]
                    ctrl["max"] = v
                    if ctrl["initial"] > v:
                        ctrl["initial"] = v
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setDisplayedValues", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "picker"):
                    if not startup or not top_level:
                        raise Unsupported("NumberPicker.setDisplayedValues must be top-level in onCreate")
                    arg = calls[0].arguments[0]
                    if not isinstance(arg, J.MemberReference) or arg.qualifier or arg.selectors or arg.member not in self.local_arrays:
                        raise Unsupported("setDisplayedValues requires a Resources.getStringArray local")
                    widgets(self.page)[ident]["labels"] = list(self.local_arrays[arg.member])
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setValue", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "picker"):
                    operations.append({"op": "set_picker", "target": ident, "expr": self.expr(calls[0].arguments[0])})
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setText", 1)
                        and calls[0].qualifier in (None, "")):
                    operations.append({"op": "set_text", "target": ident, "expr": self.expr(calls[0].arguments[0])})
                else:
                    raise Unsupported("Unsupported call or statement")
            for ed_name in owned_editors:
                if self.local_editors[ed_name]["edits"]:
                    raise Unsupported("Uncommitted SharedPreferences.Editor edits: " + ed_name)
            for iname in owned_intents:
                if not self.local_intents[iname].get("launched"):
                    raise Unsupported("Outgoing Intent was never launched with startActivity: " + iname)
            return operations
        finally:
            self.local_prefs = saved_prefs
            self.local_editors = saved_editors
            self.local_intents = saved_intents
            self.local_resources = saved_resources
            self.local_arrays = saved_arrays
            self.local_scalars = saved_scalars

    def _collect_listener_helper_calls(self, startup_body):
        """Record Activity zero-arg calls made from anonymous listeners inside onCreate."""
        for stmt in startup_body or []:
            for _, node in stmt:
                if isinstance(node, J.ClassCreator) and node.body:
                    for item in node.body:
                        if isinstance(item, J.MethodDeclaration) and item.body:
                            for mstmt in item.body:
                                for _, inner in mstmt:
                                    if (isinstance(inner, J.This)
                                            and inner.qualifier in {self.activity_name, self.activity_qualified}
                                            and len(inner.selectors or []) == 1
                                            and isinstance(inner.selectors[0], J.MethodInvocation)
                                            and not inner.selectors[0].arguments):
                                        self.listener_called_helpers.add(inner.selectors[0].member)

    def _check_first_unconditional_super(self, statements, method_name, expected_param=None):
        flattened = []

        def flatten(items):
            for statement in items or []:
                if isinstance(statement, J.BlockStatement):
                    flatten(statement.statements)
                else:
                    flattened.append(statement)

        flatten(statements)
        first = flattened[0].expression if flattened and isinstance(flattened[0], J.StatementExpression) else None
        calls = [node for statement in flattened for _, node in statement
                 if isinstance(node, J.SuperMethodInvocation) and node.member == method_name]
        expected_argc = 0 if expected_param is None else 1
        if (len(calls) != 1 or not isinstance(first, J.SuperMethodInvocation)
                or first is not calls[0] or first.qualifier or first.selectors
                or first.prefix_operators or first.postfix_operators or len(first.arguments) != expected_argc):
            raise Unsupported(f"{method_name} requires exactly one first, unconditional super.{method_name} call")
        if expected_param is not None:
            argument = first.arguments[0]
            if (not isinstance(argument, J.MemberReference) or argument.member != expected_param
                    or argument.qualifier or argument.selectors or argument.prefix_operators
                    or argument.postfix_operators):
                raise Unsupported(f"super.{method_name} must receive the unchanged parameter")
        return flattened[1:]

    def _translate_on_save_instance_state(self, method):
        if (method.return_type is not None or len(method.parameters) != 1
                or method.parameters[0].varargs
                or not self.resolves_type(method.parameters[0].type, "android.os.Bundle")
                or method.modifiers not in ({"public"}, {"protected"})
                or method.type_parameters or method.throws or method.body is None):
            raise Unsupported("Unsupported onSaveInstanceState signature")
        bname = method.parameters[0].name
        if bname in self.states or bname in self.field_types:
            raise Unsupported("onSaveInstanceState parameter shadowing requires symbol resolution")
        rest = self._check_first_unconditional_super(method.body, "onSaveInstanceState", bname)
        entries = []
        mapping = {"putInt": "int", "putString": "string", "putBoolean": "bool"}
        for stmt in rest:
            if not isinstance(stmt, J.StatementExpression) or not isinstance(stmt.expression, J.MethodInvocation):
                raise Unsupported("onSaveInstanceState only supports scalar Bundle.put* statements")
            call = stmt.expression
            if (call.qualifier != bname or call.selectors or call.type_arguments
                    or call.member not in mapping or len(call.arguments) != 2):
                raise Unsupported("Unsupported statement in onSaveInstanceState")
            key = self.const_string(call.arguments[0])
            entries.append({"key": key, "value_type": mapping[call.member], "expr": self.expr(call.arguments[1])})
        self.used_instance_state = True
        self.page["on_save_instance_state"] = entries

    def _warn_once(self, code, message):
        if not any(d.get("code") == code for d in self.ir["diagnostics"]):
            self.ir["diagnostics"].append({"severity": "warning", "code": code, "message": message})

    def translate(self, java):
        tree = javalang.parse.parse(java)
        self.imports = tree.imports
        if len(tree.types) != 1 or not isinstance(tree.types[0], J.ClassDeclaration):
            raise Unsupported("Single Java class required")
        cls = tree.types[0]
        self.activity_name = cls.name
        pkg_name = tree.package.name if tree.package else self.ir["source"]["package_name"]
        self.activity_qualified = pkg_name + "." + cls.name
        if not cls.extends or not self.resolves_type(cls.extends, "android.app.Activity"):
            raise Unsupported("Only direct android.app.Activity is supported")
        if cls.implements:
            if len(cls.implements) != 1 or not self.is_listener_type(cls.implements[0]):
                raise Unsupported("Only the bounded View.OnClickListener interface is supported")
            self.implements_click_listener = True
        if any(not isinstance(item, (J.FieldDeclaration, J.MethodDeclaration)) for item in cls.body):
            raise Unsupported("Initializers, constructors and nested classes require analysis")
        for field in cls.fields:
            if "static" in field.modifiers:
                if "final" not in field.modifiers or field.type.dimensions or any(d.dimensions for d in field.declarators):
                    raise Unsupported("Only static final scalar constants are supported")
                for d in field.declarators:
                    if d.initializer is None:
                        raise Unsupported("Static final constant requires initializer")
                    self.constants[d.name] = parse_scalar_literal(d.initializer)
                continue
            if field.type.dimensions or any(d.dimensions for d in field.declarators):
                raise Unsupported("Array fields unsupported")
            if self.is_shared_prefs_type(field.type):
                if any(d.initializer is not None for d in field.declarators):
                    raise Unsupported("SharedPreferences field initializers require lifecycle analysis")
                for d in field.declarators:
                    self.pref_fields.add(d.name)
                continue
            typ = field.type.name if isinstance(field.type, (J.BasicType, J.ReferenceType)) else ""
            if typ in {"int", "String", "boolean"}:
                if typ == "String" and not self.java_lang_name("String"):
                    raise Unsupported("Shadowed String type unsupported")
                ir_t = "int" if typ == "int" else "bool" if typ == "boolean" else "string"
                for d in field.declarators:
                    self.states[d.name] = ir_t
                    if d.initializer is None:
                        if typ == "String":
                            raise Unsupported("Null String state unsupported")
                        initial = 0 if typ == "int" else False
                    else:
                        exp = self.expr(d.initializer)
                        if exp["kind"] == "unary" and exp["operator"] == "-" and exp["operand"]["kind"] == "literal":
                            exp = {"kind": "literal", "value": -exp["operand"]["value"]}
                        if exp["kind"] != "literal":
                            raise Unsupported("Nonliteral field initializer")
                        initial = exp["value"]
                    self.page["state"].append({"name": d.name, "type": ir_t, "initial": initial})
            elif any(d.initializer is not None for d in field.declarators):
                raise Unsupported("Widget field initializers require lifecycle analysis")
            else:
                wtyp = self.widget_type(field.type)
                for d in field.declarators:
                    self.field_types[d.name] = wtyp
        if cls.constructors:
            raise Unsupported("Explicit constructors unsupported")
        methods = {m.name: m for m in cls.methods}
        self.application_methods = set(methods)
        if len(methods) != len(cls.methods):
            raise Unsupported("Overloaded callbacks unsupported")
        self.methods = methods
        for method in cls.methods:
            bridge = self.recognize_update_bridge(method)
            if bridge is not None:
                self.synthetic_accessors[method.name] = bridge
        if "onCreate" not in methods:
            raise Unsupported("No onCreate")
        startup = methods.pop("onCreate")
        if (startup.return_type is not None or len(startup.parameters) != 1
                or startup.parameters[0].varargs
                or not self.resolves_type(startup.parameters[0].type, "android.os.Bundle")
                or startup.modifiers not in ({"public"}, {"protected"})):
            raise Unsupported("Unsupported onCreate signature")
        self.startup_parameter = startup.parameters[0].name
        if self.startup_parameter in self.states or self.startup_parameter in self.field_types or self.startup_parameter in self.pref_fields:
            raise Unsupported("Startup parameter shadowing requires symbol resolution")
        self._check_first_unconditional_super(startup.body, "onCreate", self.startup_parameter)
        self._collect_listener_helper_calls(startup.body)
        self.allow_startup_locals = True
        self.in_startup = True
        self.page["on_start"] = self.statements(startup.body, startup=True)
        self.in_startup = False
        self.allow_startup_locals = False

        if "onResume" in methods:
            resume = methods.pop("onResume")
            if (resume.return_type is not None or resume.parameters
                    or resume.modifiers not in ({"public"}, {"protected"})
                    or resume.type_parameters or resume.throws or resume.body is None):
                raise Unsupported("Unsupported onResume signature")
            resume_rest = self._check_first_unconditional_super(resume.body, "onResume", None)
            self.page["on_resume"] = self.statements(resume_rest, startup=False)

        if "onPause" in methods:
            pause = methods.pop("onPause")
            if (pause.return_type is not None or pause.parameters
                    or pause.modifiers not in ({"public"}, {"protected"})
                    or pause.type_parameters or pause.throws or pause.body is None):
                raise Unsupported("Unsupported onPause signature")
            pause_rest = self._check_first_unconditional_super(pause.body, "onPause", None)
            self.page["on_pause"] = self.statements(pause_rest, startup=False)

        if "onSaveInstanceState" in methods:
            save_m = methods.pop("onSaveInstanceState")
            self._translate_on_save_instance_state(save_m)

        def callbacks(node):
            out = set()
            if "on_click" in node:
                out.add(node["on_click"])
            if "on_change" in node:
                out.add(node["on_change"])
            for child in node.get("children", []):
                out |= callbacks(child)
            return out

        required = callbacks(self.page["ui"]) - self.dynamic_handlers.keys()
        if not required <= methods.keys():
            raise Unsupported("Missing click handler method")
        for name in sorted(required):
            method = methods[name]
            if (method.return_type is not None or len(method.parameters) != 1
                    or method.parameters[0].varargs
                    or not self.resolves_type(method.parameters[0].type, "android.view.View")
                    or method.modifiers != {"public"} or method.type_parameters or method.throws
                    or method.body is None):
                raise Unsupported("XML click handler must be public void method(View)")
            if method.parameters[0].name in self.states or method.parameters[0].name in self.bindings:
                raise Unsupported("Parameter shadowing requires symbol resolution")
            if self.implements_click_listener and name == "onClick":
                self.reject_variable_use(method.body, method.parameters[0].name)
            self.page["handlers"].append({"name": name, "operations": self.statements(method.body)})
        self.in_listener = True
        self.allow_startup_locals = True
        for name, (hkind, method, param_name) in self.dynamic_handlers.items():
            if hkind == "picker":
                self.local_scalars = {param_name: "int"}
                ops = self.statements(method.body)
                self.local_scalars = {}
                self.page["handlers"].append({"name": name, "param": param_name, "param_type": "int", "operations": ops})
            else:
                self.page["handlers"].append({"name": name, "operations": self.statements(method.body)})
        self.in_listener = False
        self.allow_startup_locals = False
        if set(methods) != required | self.used_methods:
            raise Unsupported("Unknown/unreferenced application methods or missing handlers")

        if self.used_instance_state:
            self._warn_once(
                "INSTANCE_STATE_COLD_START_ONLY",
                "Recognized bounded Bundle onSaveInstanceState/savedInstanceState handling; HarmonyOS runtime executes cold-start SharedPreferences persistence in aboutToAppear and does not verify Android configuration-change Bundle restoration.",
            )
        if self.used_string_extra:
            self._warn_once(
                "INTENT_STRING_EXTRA_EMPTY_DEFAULT",
                "Intent.getStringExtra() defaults to empty string \"\" when a key is absent rather than Java null.",
            )
        if any(h.used_locale_format for h in self.helpers.values()):
            self._warn_once(
                "LOCALE_US_DECIMAL_FORMAT",
                "Bounded String.format(\"%.Nf\", double) uses dot-decimal US formatting; locale-specific decimal separators are not migrated.",
            )


def validate_manifest_contract(app, activity, *, is_entry=True):
    """Do not turn disabled/private/custom-lifecycle components into a public app."""
    for component in (app, activity):
        if component.get(ANDROID + "enabled", "true") != "true":
            raise Unsupported("Disabled or resource-dependent component enabled state is unsupported")
        for attribute in ("permission", "process"):
            if component.get(ANDROID + attribute):
                raise Unsupported("Component " + attribute + " requires runtime migration")
        for attribute in ("directBootAware", "allowTaskReparenting"):
            if component.get(ANDROID + attribute, "false") != "false":
                raise Unsupported("Component " + attribute + " lifecycle is unsupported")
        if ANDROID + "taskAffinity" in component.attrib:
            raise Unsupported("Custom task affinity requires lifecycle migration")
    for attribute in ("backupAgent", "appComponentFactory", "zygotePreloadName", "manageSpaceActivity",
                      "requiredAccountType", "restrictedAccountType"):
        if app.get(ANDROID + attribute):
            raise Unsupported("Application " + attribute + " requires lifecycle/security migration")
    if app.get(ANDROID + "persistent", "false") != "false" or app.get(ANDROID + "hasCode", "true") != "true":
        raise Unsupported("Nondefault Application code/process lifecycle is unsupported")
    exported = activity.get(ANDROID + "exported", "true")
    if is_entry:
        if exported != "true":
            raise Unsupported("Nonexported or resource-dependent Activity cannot become a public entry")
    elif exported not in {"true", "false"}:
        raise Unsupported("Resource-dependent Activity exported attribute is unsupported")
    for attribute in ("noHistory", "stateNotNeeded", "finishOnTaskLaunch", "clearTaskOnLaunch",
                      "alwaysRetainTaskState", "autoRemoveFromRecents", "excludeFromRecents",
                      "showForAllUsers", "showWhenLocked", "inheritShowWhenLocked", "turnScreenOn"):
        if activity.get(ANDROID + attribute, "false") != "false":
            raise Unsupported("Activity " + attribute + " lifecycle is unsupported")
    for attribute, defaults in (("launchMode", {"standard", "0"}),
                                ("documentLaunchMode", {"none", "0"}),
                                ("configChanges", {"", "0"}),
                                ("screenOrientation", {"unspecified", "-1"})):
        if ANDROID + attribute in activity.attrib and activity.get(ANDROID + attribute) not in defaults:
            raise Unsupported("Activity " + attribute + " requires lifecycle migration")
    if activity.get(ANDROID + "parentActivityName"):
        raise Unsupported("Parent Activity navigation is unsupported")


def _is_launcher_activity(activity_elem):
    for flt in activity_elem.findall("intent-filter"):
        actions = {a.get(ANDROID + "name") for a in flt.findall("action")}
        cats = {c.get(ANDROID + "name") for c in flt.findall("category")}
        if "android.intent.action.MAIN" in actions and "android.intent.category.LAUNCHER" in cats:
            return True
    return False


def _resolve_activity_name(raw_name, package):
    if raw_name.startswith("."):
        return package + raw_name
    if "." not in raw_name:
        return package + "." + raw_name
    return raw_name


def analyze_decoded(decoded, sha="test-only"):
    decoded = Path(decoded)
    ir = empty_ir(sha)
    try:
        resources = decoded / "resources"
        manifest = ET.parse(resources / "AndroidManifest.xml").getroot()
        package = manifest.attrib["package"]
        ir["source"]["package_name"] = package
        for tag in ["uses-permission", "uses-permission-sdk-23"]:
            if manifest.findall(tag):
                raise Unsupported("Permissions outside initial subset")
        app = manifest.find("application")
        if app is None:
            raise Unsupported("No application")
        components = [f"{tag.capitalize()} {node.get(ANDROID + 'name', '')}".strip()
                      for tag in ("service", "receiver", "provider", "activity-alias")
                      for node in app.findall(tag)]
        if components:
            raise Unsupported("Unsupported manifest components: " + ", ".join(components))
        if app.get(ANDROID + "name"):
            raise Unsupported("Custom Application lifecycle unsupported")
        activities = app.findall("activity")
        if not activities or len(activities) > 16:
            raise Unsupported("Between 1 and 16 Activity declarations are supported")

        if len(activities) == 1:
            entry_elem = activities[0]
        else:
            launchers = [a for a in activities if _is_launcher_activity(a)]
            if len(launchers) != 1:
                raise Unsupported("Multi-Activity APK requires exactly one MAIN/LAUNCHER entry Activity")
            entry_elem = launchers[0]

        declared = []
        seen_ids = set()
        page_targets = {}
        for elem in activities:
            is_entry = elem is entry_elem
            validate_manifest_contract(app, elem, is_entry=is_entry)
            qual = _resolve_activity_name(elem.attrib[ANDROID + "name"], package)
            simple = qual.rsplit(".", 1)[-1]
            if not IDENTIFIER.fullmatch(simple) or simple in seen_ids:
                raise Unsupported("Duplicate or invalid Activity simple name: " + simple)
            seen_ids.add(simple)
            src_path = decoded / "sources" / (qual.replace(".", "/") + ".java")
            declared.append({"id": simple, "activity": qual, "source": src_path, "is_entry": is_entry})
            page_targets[simple] = simple
            page_targets[qual] = simple

        entry_info = next(d for d in declared if d["is_entry"])
        ir["source"]["activity"] = entry_info["activity"]
        if len(declared) > 1:
            ir["source"]["activities"] = [d["activity"] for d in declared]

        # Pre-load ids and default strings for helper classes
        public = resources / "res/values/public.xml"
        ids = {int(e.attrib["id"], 16): (e.attrib["type"], e.attrib["name"]) for e in ET.parse(public).getroot() if "id" in e.attrib} if public.exists() else {}
        strings = {}
        values_dir = resources / "res/values"
        if values_dir.is_dir():
            for f in sorted(values_dir.glob("*.xml")):
                for e in ET.parse(f).getroot():
                    if e.tag == "string" and "name" in e.attrib:
                        strings[e.attrib["name"]] = unescape_android_xml_text("".join(e.itertext()))

        allowed_sources = {d["source"].resolve() for d in declared}
        activity_dirs = {d["source"].parent.resolve() for d in declared}
        entry_pkg = entry_info["activity"].rsplit(".", 1)[0] if "." in entry_info["activity"] else package
        helpers = {}
        for f in sorted((decoded / "sources").rglob("*.java")):
            if f.resolve() in allowed_sources or f.name == "R.java":
                continue
            java_text = f.read_text(encoding="utf-8")
            if f.name == "BuildConfig.java":
                validate_build_config(java_text, package)
                continue
            if f.parent.resolve() in activity_dirs:
                helper = PureStaticHelper(java_text, entry_pkg, package, ids, strings)
                if helper.name in helpers:
                    raise Unsupported("Duplicate helper class: " + helper.name)
                helpers[helper.name] = helper
                continue
            raise Unsupported("Additional application/library classes require analysis: " + f.name)

        if len(declared) == 1:
            Translator(ir, resources, helpers=helpers, page_ir=ir, page_targets=page_targets).translate(
                entry_info["source"].read_text(encoding="utf-8")
            )
        else:
            pages = []
            for d in declared:
                p_ir = {
                    "id": d["id"],
                    "activity": d["activity"],
                    "ui": {"type": "column", "id": "root", "children": []},
                    "state": [],
                    "on_start": [],
                    "handlers": [],
                }
                Translator(ir, resources, helpers=helpers, page_ir=p_ir, page_targets=page_targets).translate(
                    d["source"].read_text(encoding="utf-8")
                )
                pages.append(p_ir)
            ir["entry_page"] = entry_info["id"]
            ir["pages"] = pages
            entry_page_ir = next(p for p in pages if p["id"] == entry_info["id"])
            for k in ("ui", "state", "on_start", "handlers"):
                ir[k] = entry_page_ir[k]

        for helper in helpers.values():
            if not helper.used_methods or set(helper.methods) != helper.used_methods:
                raise Unsupported("Unreferenced helper class or methods require analysis: " + helper.name)

        ir["status"] = "supported"
        validate_ir(ir)
        res_root = resources / "res"
        if res_root.is_dir():
            alt_configs = sorted(p.name for p in res_root.iterdir()
                                 if p.is_dir() and (p.name.startswith("layout-") or (p.name.startswith("values-") and (p / "strings.xml").is_file())))
            if alt_configs:
                ir["diagnostics"].append({
                    "severity": "warning",
                    "code": "DEFAULT_RESOURCE_CONFIG_ONLY",
                    "message": "Only default portrait layout and default res/values resources are migrated; alternate resource configurations ignored: " + ", ".join(alt_configs),
                })
        ir["diagnostics"].append({"severity": "warning", "code": "COSMETIC_LAYOUT_ONLY", "message": "Basic component structure is generated; pixel layout, theme, keyboard and accessibility fidelity are not verified."})
    except (Unsupported, OSError, ET.ParseError, KeyError, ValueError, javalang.parser.JavaSyntaxError, javalang.tokenizer.LexerError) as exc:
        ir["status"] = "blocked"
        ir["diagnostics"].append(error("UNSUPPORTED_OR_INVALID", str(exc) or type(exc).__name__))
    return ir


def analyze_apk(apk_path, jadx_path=None, work_dir=None):
    apk = Path(apk_path).resolve()
    if not apk.is_file() or apk.stat().st_size > 100 * 1024 * 1024:
        raise ValueError("Input must be an existing APK <= 100 MiB")
    sha = hashlib.sha256(apk.read_bytes()).hexdigest()
    ir = empty_ir(sha)
    try:
        with zipfile.ZipFile(apk) as z:
            members = z.infolist()
            if sum(m.file_size for m in members) > 200 * 1024 * 1024 or len(members) > 20000:
                raise Unsupported("APK expansion limits exceeded")
            names = [m.filename.replace("\\", "/") for m in members]
            if any(n.startswith("/") or ":" in n or ".." in n.split("/") for n in names):
                raise Unsupported("Unsafe APK paths")
            if "classes.dex" not in names or "AndroidManifest.xml" not in names:
                raise Unsupported("APK missing manifest or DEX")
            if any(n.startswith("lib/") and n.endswith(".so") for n in names):
                raise Unsupported("JNI/native libraries unsupported")
            if any(re.fullmatch(r"classes(?:[2-9]|[1-9][0-9]+)\.dex", n) for n in names):
                raise Unsupported("Multidex unsupported")
            if not z.read("classes.dex").startswith(b"dex\n"):
                raise Unsupported("Invalid DEX header")
        java = shutil.which("java")
        if not java:
            raise Unsupported("Java runtime not found")
        jar = Path(jadx_path) if jadx_path else next((ROOT / "tools/jadx/lib").glob("jadx-*-all.jar"), None)
        if not jar or not jar.is_file():
            raise Unsupported("JADX jar missing; run scripts/bootstrap_tools.py")
        temp_parent = Path(work_dir) if work_dir else ROOT / "tools/work"
        temp_parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="hq-decode-", dir=temp_parent) as temp:
            command = [java, "-Xmx1024m", "-cp", str(jar.resolve()), "jadx.cli.JadxCLI", "--no-debug-info", "--threads-count", "2", "-d", temp, str(apk)]
            process = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            if process.returncode:
                raise Unsupported("JADX failed: " + (process.stderr + process.stdout)[-1500:])
            ir = analyze_decoded(temp, sha)
            ir["source"]["frontend"] = jar.name + " + javalang-0.13.0; APK-only"
    except (Unsupported, zipfile.BadZipFile, subprocess.TimeoutExpired, OSError) as exc:
        ir["diagnostics"].append(error("APK_FRONTEND_BLOCKED", str(exc)))
    return ir
