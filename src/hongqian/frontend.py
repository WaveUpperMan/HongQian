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
from .decimal_math import parse_decimal_format_pattern
from .helper_classes import PureStaticHelper, StatefulModelHelper, load_helper_class, parse_scalar_literal, validate_build_config
from .semantics import IDENTIFIER, Unsupported, expression_type, validate_asset_relpath, validate_ir, validate_store_name, widgets

ANDROID = "{http://schemas.android.com/apk/res/android}"
ROOT = Path(__file__).resolve().parents[2]
RESERVED_LIFECYCLE_METHODS = {
    "onCreate", "onStart", "onResume", "onPause", "onStop", "onDestroy", "onRestart",
    "onSaveInstanceState", "onRestoreInstanceState", "onBackPressed", "onActivityResult",
    "onCreateOptionsMenu", "onOptionsItemSelected", "onNewIntent", "onKeyDown", "finish",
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
    def __init__(self, ir, resources, helpers=None, page_ir=None, page_targets=None, shared_models=None, page_meta=None):
        self.ir = ir
        self.page = page_ir if page_ir is not None else ir
        self.page_targets = dict(page_targets or {})
        self.shared_models = dict(shared_models or {})
        self.page_meta = dict(page_meta or {})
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
        self.local_decimal_formats = {}
        self.caller_local_types = {}
        self.decimal_formats = {}
        self.inner_focus_classes = {}
        self.local_focus_listeners = {}
        self.local_web_settings = {}
        self.widget_params = {}
        self.editable_params = {}
        self.expr_params = {}
        self.current_inner_class = None
        self.allow_startup_locals = False
        self.in_listener = False
        self.in_seekbar_listener = False
        self.is_list_activity = False
        self.implements_seekbar_listener = False
        self.ignored_image_ids = set()
        self.menu_items = []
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
        self.used_locale_decimal_format = False
        self.used_empty_options_menu = False
        self.used_cosmetic_image = False
        self.used_toast = False
        self.used_external_view_intent = False
        self.used_list_text_filter = False
        self.used_webview = False
        self.used_webview_settings_approx = False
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
        if not isinstance(reference, J.ReferenceType) or reference.dimensions or reference.arguments:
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
        if not isinstance(reference, J.ReferenceType) or reference.dimensions or reference.arguments:
            return False
        name = self.type_name(reference)
        outer_simple = outer_qualified.rsplit(".", 1)[1]
        if name == f"{outer_simple}.{inner_name}":
            return self.resolves_type(J.ReferenceType(name=outer_simple), outer_qualified)
        return self.resolves_type(reference, f"{outer_qualified}.{inner_name}")

    def widget_type(self, reference):
        for name in ("TextView", "EditText", "Button", "NumberPicker", "SeekBar", "ListView"):
            if self.resolves_type(reference, "android.widget." + name):
                return name
        if self.resolves_type(reference, "android.webkit.WebView"):
            return "WebView"
        raise Unsupported("Widget type must resolve to android.widget.TextView/EditText/Button/NumberPicker/SeekBar/ListView or android.webkit.WebView")

    def is_web_settings_type(self, reference):
        return self.resolves_type(reference, "android.webkit.WebSettings")

    def is_webview_client_type(self, reference):
        return self.resolves_type(reference, "android.webkit.WebViewClient")

    def is_shared_prefs_type(self, reference):
        return self.resolves_type(reference, "android.content.SharedPreferences")

    def is_prefs_editor_type(self, reference):
        return self.is_nested_type(reference, "android.content.SharedPreferences", "Editor")

    def is_resources_type(self, reference):
        return self.resolves_type(reference, "android.content.res.Resources")

    def is_intent_type(self, reference):
        return self.resolves_type(reference, "android.content.Intent")

    def is_decimal_format_type(self, reference):
        return self.resolves_type(reference, "java.text.DecimalFormat")

    def is_big_decimal_type(self, reference):
        return self.resolves_type(reference, "java.math.BigDecimal")

    def is_math_context_type(self, reference):
        return self.resolves_type(reference, "java.math.MathContext")

    def is_text_watcher_type(self, reference):
        return self.resolves_type(reference, "android.text.TextWatcher")

    def is_editable_type(self, reference):
        return self.resolves_type(reference, "android.text.Editable")

    def is_focus_listener_type(self, reference):
        return self.is_nested_type(reference, "android.view.View", "OnFocusChangeListener")

    def is_number_type(self, reference):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions or reference.arguments:
            return False
        name = self.type_name(reference)
        return name in {"Number", "java.lang.Number"} and self.java_lang_name("Number")

    def is_view_or_widget_type(self, reference):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions or reference.arguments:
            return False
        for qualified in (
            "android.view.View", "android.widget.TextView",
            "android.widget.EditText", "android.widget.Button",
            "android.widget.NumberPicker", "android.widget.SeekBar", "android.widget.ListView",
            "android.webkit.WebView",
        ):
            if self.resolves_type(reference, qualified):
                return True
        return False

    def is_seekbar_listener_type(self, reference):
        return self.is_nested_type(reference, "android.widget.SeekBar", "OnSeekBarChangeListener")

    def is_item_click_listener_type(self, reference):
        return self.is_nested_type(reference, "android.widget.AdapterView", "OnItemClickListener")

    def is_adapter_view_type(self, reference):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions:
            return False
        plain = copy(reference)
        plain.arguments = None
        return self.resolves_type(plain, "android.widget.AdapterView")

    def is_array_adapter_type(self, reference):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions:
            return False
        plain = copy(reference)
        plain.arguments = None
        return self.resolves_type(plain, "android.widget.ArrayAdapter")

    def is_widget_or_string_set_type(self, reference):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions:
            return False
        plain = copy(reference)
        plain.arguments = None
        if not self.resolves_type(plain, "java.util.Set"):
            return False
        if not reference.arguments:
            return True
        if len(reference.arguments) != 1 or not isinstance(reference.arguments[0], J.TypeArgument):
            return False
        arg_t = reference.arguments[0].type
        if arg_t is None:
            return False
        if self.is_view_or_widget_type(arg_t):
            return True
        if isinstance(arg_t, J.ReferenceType) and not arg_t.dimensions and not arg_t.arguments:
            n = self.type_name(arg_t)
            return n in {"String", "java.lang.String"} and self.java_lang_name("String")
        return False

    def is_hashset_creator(self, node):
        if (not isinstance(node, J.ClassCreator) or node.qualifier or node.body
                or node.arguments or node.selectors or node.prefix_operators or node.postfix_operators
                or node.constructor_type_arguments):
            return False
        if not isinstance(node.type, J.ReferenceType) or node.type.dimensions:
            return False
        plain = copy(node.type)
        plain.arguments = None
        return self.resolves_type(plain, "java.util.HashSet")

    def is_decimal_format_get_instance(self, node):
        if isinstance(node, J.Cast):
            if (getattr(node, "prefix_operators", None) or getattr(node, "postfix_operators", None)
                    or getattr(node, "selectors", None) or not self.is_decimal_format_type(node.type)):
                return False
            node = node.expression
        if (not isinstance(node, J.MethodInvocation) or node.member != "getInstance"
                or node.arguments or node.selectors or node.type_arguments
                or node.prefix_operators or node.postfix_operators):
            return False
        q = node.qualifier or ""
        return q in {"DecimalFormat", "java.text.DecimalFormat"} and (
            q == "java.text.DecimalFormat" or self.resolves_type(J.ReferenceType(name="DecimalFormat"), "java.text.DecimalFormat")
        )

    def resolve_widget_id_arg(self, node):
        """Resolve a plain widget field, startup local, or widget param to its layout widget ID."""
        if (isinstance(node, J.MemberReference) and node.qualifier in {None, ""}
                and not node.selectors and not node.prefix_operators and not node.postfix_operators
                and node.member in self.widget_params):
            return self.widget_params[node.member]
        try:
            name, calls = self.chain(node)
        except Unsupported:
            return None
        if calls:
            return None
        if name in self.widget_params:
            return self.widget_params[name]
        bindings = {**self.bindings, **self.local_bindings} if self.allow_startup_locals else self.bindings
        return bindings.get(name)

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

    def _eval_widget_factory(self, call, cast_type):
        """Evaluate a private widget-lookup factory method such as getTextViewById(R.id.x) or getTextViewAndAddWatcher(R.id.x)."""
        mname = call.member
        if mname not in self.methods or len(call.arguments) != 1:
            return None
        method = self.methods[mname]
        if (method.modifiers != {"private"} or method.throws or method.body is None
                or len(method.parameters) != 1 or method.parameters[0].varargs
                or not self.scalar_int(method.parameters[0].type)):
            return None
        if mname in self.helper_stack or len(self.helper_stack) >= 8:
            raise Unsupported("Recursive widget factory helper unsupported: " + mname)
        ident = self.resource(call.arguments[0], "id")
        param_name = method.parameters[0].name
        self.used_methods.add(mname)
        self.helper_stack.append(mname)
        try:
            return self._run_widget_factory_body(method, param_name, ident, cast_type)
        finally:
            self.helper_stack.pop()

    def _run_widget_factory_body(self, method, param_name, ident, cast_type):
        # Supports either direct `return (T) findViewById(param);` OR
        # `final T local = (T) helperOrFind(param); local.addTextChangedListener(...); return local;`
        controls = widgets(self.page)
        allowed = {"TextView": {"text", "button", "input"}, "EditText": {"input"}, "Button": {"button"}, "NumberPicker": {"picker"}}
        if ident not in controls or controls[ident]["type"] not in allowed.get(cast_type, set()):
            raise Unsupported("Widget factory binding/cast does not match layout widget")
        bound_locals = {}
        returned_id = None
        for stmt in method.body:
            if isinstance(stmt, J.LocalVariableDeclaration):
                if stmt.modifiers - {"final"} or stmt.annotations or len(stmt.declarators) != 1:
                    raise Unsupported("Unsupported local declaration in widget factory")
                d = stmt.declarators[0]
                if d.dimensions or d.initializer is None:
                    raise Unsupported("Invalid local in widget factory")
                val = d.initializer
                if isinstance(val, J.Cast):
                    val = val.expression
                sub = self._resolve_factory_lookup(val, param_name, ident, cast_type)
                if sub != ident:
                    raise Unsupported("Widget factory local did not resolve to passed resource ID")
                bound_locals[d.name] = ident
            elif isinstance(stmt, J.StatementExpression) and isinstance(stmt.expression, J.MethodInvocation):
                inv = stmt.expression
                if (inv.qualifier in bound_locals and inv.member == "addTextChangedListener"
                        and len(inv.arguments) == 1 and not inv.selectors and not inv.type_arguments):
                    self.register_text_watcher(bound_locals[inv.qualifier], inv.arguments[0], dict(bound_locals))
                else:
                    raise Unsupported("Unsupported statement in widget factory: " + inv.member)
            elif isinstance(stmt, J.ReturnStatement) and stmt.expression is not None:
                ret_expr = stmt.expression
                if isinstance(ret_expr, J.Cast):
                    ret_expr = ret_expr.expression
                if isinstance(ret_expr, J.MemberReference) and not ret_expr.qualifier and not ret_expr.selectors and ret_expr.member in bound_locals:
                    returned_id = bound_locals[ret_expr.member]
                else:
                    returned_id = self._resolve_factory_lookup(ret_expr, param_name, ident, cast_type)
            else:
                raise Unsupported("Unsupported statement in widget factory: " + type(stmt).__name__)
        if returned_id != ident:
            raise Unsupported("Widget factory did not return resolved widget")
        return returned_id

    def _resolve_factory_lookup(self, node, param_name, ident, cast_type):
        if isinstance(node, J.This) and self.activity_this(node.qualifier) and len(node.selectors or []) == 1:
            node = node.selectors[0]
        if not isinstance(node, J.MethodInvocation) or node.qualifier not in {None, "", "this"} or len(node.arguments) != 1 or node.selectors:
            raise Unsupported("Unsupported lookup call in widget factory")
        arg = node.arguments[0]
        if not (isinstance(arg, J.MemberReference) and arg.qualifier in {None, ""} and not arg.selectors and arg.member == param_name):
            raise Unsupported("Widget factory lookup must pass its resource ID parameter unchanged")
        if node.member == "findViewById":
            return ident
        if node.member in self.methods:
            sub_method = self.methods[node.member]
            if (sub_method.modifiers == {"private"} and not sub_method.throws and sub_method.body is not None
                    and len(sub_method.parameters) == 1 and self.scalar_int(sub_method.parameters[0].type)):
                if node.member in self.helper_stack or len(self.helper_stack) >= 8:
                    raise Unsupported("Recursive widget factory helper")
                self.used_methods.add(node.member)
                self.helper_stack.append(node.member)
                try:
                    return self._run_widget_factory_body(sub_method, sub_method.parameters[0].name, ident, cast_type)
                finally:
                    self.helper_stack.pop()
        raise Unsupported("Unsupported widget factory target: " + node.member)

    def lookup_widget(self, lookup, cast_type):
        """Resolve a direct findViewById or validated private widget factory against the active layout."""
        if not self.layout_seen:
            raise Unsupported("findViewById before setContentView is unsupported")
        if isinstance(lookup, J.This):
            if (not self.activity_this(lookup.qualifier) or lookup.prefix_operators or lookup.postfix_operators
                    or len(lookup.selectors or []) != 1):
                raise Unsupported("Unsupported findViewById receiver")
            lookup = lookup.selectors[0]
        if (isinstance(lookup, J.MethodInvocation) and lookup.qualifier in (None, "", "this")
                and not (self.in_listener and lookup.qualifier == "this")
                and not lookup.selectors and not lookup.type_arguments
                and not lookup.prefix_operators and not lookup.postfix_operators
                and lookup.member != "findViewById" and lookup.member in self.methods):
            resolved = self._eval_widget_factory(lookup, cast_type)
            if resolved is not None:
                return resolved
        if (not self.plain_call(lookup, "findViewById", 1)
                or lookup.qualifier not in (None, "", "this")):
            raise Unsupported("Only direct findViewById widget lookup is supported")
        if self.in_listener and lookup.qualifier == "this":
            raise Unsupported("Anonymous listener this is not the Activity")
        ident = self.resource(lookup.arguments[0], "id")
        controls = widgets(self.page)
        allowed = {
            "TextView": {"text", "button", "input"}, "EditText": {"input"}, "Button": {"button"},
            "NumberPicker": {"picker"}, "SeekBar": {"slider"}, "ListView": {"list"},
            "WebView": {"webview"},
        }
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
        if name in self.widget_params:
            return self.widget_params[name], calls
        bindings = {**self.bindings, **self.local_bindings} if self.allow_startup_locals else self.bindings
        if name not in bindings:
            raise Unsupported("Unknown widget receiver: " + name)
        return bindings[name], calls

    def input_expression(self, node):
        ident, calls = self.widget_receiver(node)
        wtype = widgets(self.page)[ident]["type"]
        if wtype not in {"text", "button", "input"}:
            raise Unsupported("Only text/input/button getText() expressions are supported")
        if (len(calls) == 2 and self.plain_call(calls[0], "getText", 0)
                and self.plain_call(calls[1], "toString", 0)
                and all(call.qualifier in (None, "") for call in calls)):
            return {"kind": "input", "id": ident} if wtype == "input" else {"kind": "widget_text", "id": ident}
        if (len(calls) == 1 and self.plain_call(calls[0], "getText", 0)
                and calls[0].qualifier in (None, "")):
            return {"kind": "widget_text", "id": ident}
        raise Unsupported("Only widget getText()[.toString()] expressions are supported")

    def layout(self, name):
        path = self.resources / "res/layout" / (name + ".xml")
        if not path.exists():
            raise Unsupported("Missing default XML layout")
        all_ids = set()

        def resolve_xml_string(raw):
            if raw.startswith("@string/"):
                key = raw.split("/", 1)[1]
                if key not in self.strings:
                    raise Unsupported("Missing string resource")
                return self.strings[key]
            if raw.startswith("@"):
                raise Unsupported("Unsupported text resource")
            return raw

        space_allowed = {
            "id", "layout_width", "layout_height", "layout_gravity", "gravity",
            "layout_row", "layout_column", "layout_weight", "layout_margin",
            "layout_marginLeft", "layout_marginRight", "layout_marginTop", "layout_marginBottom",
        }
        image_allowed = space_allowed | {
            "src", "adjustViewBounds", "scaleType", "contentDescription", "background",
            "padding", "paddingTop", "paddingBottom", "paddingLeft", "paddingRight",
            "layout_alignParentLeft", "layout_alignParentRight", "layout_alignParentTop", "layout_alignParentBottom",
            "layout_above", "layout_below", "layout_toLeftOf", "layout_toRightOf",
            "layout_alignLeft", "layout_alignRight", "layout_alignTop", "layout_alignBottom",
            "layout_centerHorizontal", "layout_centerVertical", "layout_centerInParent",
        }

        def visit_children(parent_elem, parent_id):
            if parent_elem.tag == "GridLayout":
                rows_map = {}
                for idx, child in enumerate(parent_elem):
                    if child.tag == "Space":
                        if len(child):
                            raise Unsupported("Space element must not have children")
                        for k in child.attrib:
                            if k.removeprefix(ANDROID) not in space_allowed:
                                raise Unsupported("Unsupported Space attribute: " + k.removeprefix(ANDROID))
                        continue
                    row_idx = int(child.get(ANDROID + "layout_row", "0"))
                    col_idx = int(child.get(ANDROID + "layout_column", str(idx)))
                    rows_map.setdefault(row_idx, []).append((col_idx, idx, child))
                out = []
                for r_i, row_idx in enumerate(sorted(rows_map)):
                    items = sorted(rows_map[row_idx], key=lambda t: (t[0], t[1]))
                    row_id = f"{parent_id}_r{r_i}"
                    if row_id in all_ids:
                        raise Unsupported("Duplicate generated GridLayout row ID")
                    all_ids.add(row_id)
                    out.append({
                        "type": "row",
                        "id": row_id,
                        "text": "",
                        "children": [visit(ch, f"{row_id}_{c_i}") for c_i, (_, _, ch) in enumerate(items)],
                    })
                return out
            out = []
            for i, child in enumerate(parent_elem):
                if child.tag == "Space":
                    if len(child):
                        raise Unsupported("Space element must not have children")
                    for k in child.attrib:
                        if k.removeprefix(ANDROID) not in space_allowed:
                            raise Unsupported("Unsupported Space attribute: " + k.removeprefix(ANDROID))
                    continue
                if child.tag == "ImageView":
                    if len(child):
                        raise Unsupported("ImageView must not have children")
                    for k in child.attrib:
                        if k.removeprefix(ANDROID) not in image_allowed:
                            raise Unsupported("Unsupported ImageView attribute: " + k.removeprefix(ANDROID))
                    raw_img_id = child.get(ANDROID + "id", "").rsplit("/", 1)[-1]
                    if raw_img_id:
                        self.ignored_image_ids.add(raw_img_id)
                    self.used_cosmetic_image = True
                    continue
                out.append(visit(child, f"{parent_id}_{i}"))
            return out

        def visit(e, position="root"):
            types = {
                "LinearLayout": "column", "TableLayout": "column", "TableRow": "row",
                "RelativeLayout": "column", "GridLayout": "column", "ScrollView": "column",
                "TextView": "text", "EditText": "input", "Button": "button",
                "NumberPicker": "picker", "SeekBar": "slider", "ListView": "list",
                "WebView": "webview",
            }
            if e.tag not in types:
                raise Unsupported("Unsupported layout widget: " + e.tag)
            t = types[e.tag]
            if e.tag == "LinearLayout" and e.get(ANDROID + "orientation", "horizontal") == "horizontal":
                t = "row"
            raw_id = e.get(ANDROID + "id", "")
            if raw_id == "@android:id/list":
                ident = "list"
            else:
                ident = raw_id.rsplit("/", 1)[-1] or position
            if not IDENTIFIER.fullmatch(ident) or ident in all_ids:
                raise Unsupported("Invalid/duplicate resource ID")
            all_ids.add(ident)
            text = resolve_xml_string(e.get(ANDROID + "text", ""))
            if t == "picker":
                result = {"type": "picker", "id": ident, "min": 0, "max": 0, "initial": 0}
            elif t == "slider":
                result = {"type": "slider", "id": ident, "min": 0, "max": 100, "initial": 0}
            elif t == "list":
                result = {"type": "list", "id": ident}
            elif t == "webview":
                result = {"type": "webview", "id": ident, "js_enabled": False, "dom_storage": False, "file_access": True, "media_gesture": True}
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
                "layout_row", "layout_column", "rowCount", "columnCount",
                "minEms", "singleLine", "focusable", "focusableInTouchMode",
                "longClickable", "textIsSelectable", "width", "textAppearance",
                "background", "fillViewport", "progressDrawable", "thumb",
                "textFilterEnabled", "choiceMode",
            }
            for key in e.attrib:
                short = key.removeprefix(ANDROID)
                if short == "inputType":
                    raw_it = e.attrib[key]
                    if t != "input":
                        raise Unsupported("inputType is only supported on EditText")
                    if raw_it in {"number", "0x00000002", "2"}:
                        if not re.fullmatch(r"[0-9]*", text):
                            raise Unsupported("Numeric input initial text must contain ASCII digits only")
                        result["input_filter"] = "digits"
                    elif raw_it in {"text", "numberDecimal", "none"}:
                        pass
                    else:
                        raise Unsupported("Only supported inputType values (number, text, numberDecimal, none) are allowed")
                elif short == "enabled":
                    if t not in {"text", "input", "button", "picker", "slider"}:
                        raise Unsupported("enabled attribute is only supported on leaf widgets")
                    val_en = e.attrib[key].lower()
                    if val_en == "false":
                        result["enabled"] = False
                    elif val_en != "true":
                        raise Unsupported("Unsupported enabled attribute value: " + e.attrib[key])
                elif short == "hint":
                    if t != "input":
                        raise Unsupported("hint attribute is only supported on EditText")
                    result["hint"] = resolve_xml_string(e.attrib[key])
                elif short == "stretchColumns":
                    if e.tag != "TableLayout" or not re.fullmatch(r"\*|[0-9]+(?:,[0-9]+)*", e.attrib[key]):
                        raise Unsupported("Unsupported TableLayout stretchColumns")
                elif short == "layout_span":
                    if e.attrib[key] != "1":
                        raise Unsupported("Table cell spans require grid layout support")
                elif short not in allowed | cosmetic:
                    raise Unsupported("Unsupported layout attribute: " + short)
            if e.tag == "TableLayout" and any(child.tag not in {"TableRow", "SeekBar"} for child in e):
                raise Unsupported("Only TableLayout rows or full-row SeekBars without spanning are supported")
            if ANDROID + "onClick" in e.attrib:
                if t != "button":
                    raise Unsupported("Only Button XML click events are supported")
                result["on_click"] = e.attrib[ANDROID + "onClick"]
            if t in {"column", "row"}:
                result["children"] = visit_children(e, ident)
            elif len(e):
                if (len(e) == 1 and e[0].tag == "requestFocus" and not len(e[0])
                        and all(k.removeprefix(ANDROID) in {"layout_width", "layout_height"} for k in e[0].attrib)):
                    result["initial_focus"] = True
                else:
                    raise Unsupported("Leaf widget has children")
            return result

        root_ui = visit(ET.parse(path).getroot())
        if self.page_meta.get("title"):
            title_node = {"type": "text", "id": "activity_title", "text": self.page_meta["title"]}
            if root_ui["type"] == "column":
                root_ui["children"].insert(0, title_node)
            else:
                root_ui = {"type": "column", "id": "hq_page_root", "text": "", "children": [title_node, root_ui]}
        self.page["ui"] = root_ui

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
        known_fields = self.states.keys() | self.field_types.keys() | self.pref_fields | self.decimal_formats.keys()
        if (isinstance(n, J.This) and self.activity_this(n.qualifier)
                and n.selectors and isinstance(n.selectors[0], J.MemberReference)):
            first = n.selectors[0]
            if first.qualifier or first.selectors or first.prefix_operators or first.postfix_operators:
                raise Unsupported("Activity field selector must be plain")
            if first.member not in known_fields:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            return n.selectors[0].member, list(n.selectors[1:])
        if isinstance(n, J.MemberReference) and n.qualifier in {None, "", "this"}:
            if self.in_listener and n.qualifier == "this":
                raise Unsupported("Anonymous listener this is not the Activity")
            if n.qualifier == "this" and n.member not in known_fields:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            return n.member, list(n.selectors or [])
        if isinstance(n, J.MethodInvocation) and n.qualifier:
            if self.in_listener and (n.qualifier == "this" or n.qualifier.startswith("this.")):
                raise Unsupported("Anonymous listener this is not the Activity")
            if n.qualifier.startswith("this.") and n.qualifier[5:] not in known_fields:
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
            "locals": {**self.caller_local_types, **self.local_scalars},
            "stores": set(self.storage_stores),
            "arrays": self.ir.get("arrays", {}),
            "arrays2d": self.ir.get("arrays2d", {}),
            "shared_states": {s["name"]: s["type"] for s in self.ir.get("shared_state", [])},
            "functions": {fn["name"]: fn for fn in self.ir.get("functions", [])},
            "allow_activity": True,
            "allow_shared": True,
        }
        return expression_type(ir_expr, self.states, widgets(self.page), env=env)

    def _resolve_shared_model_receiver(self, qualifier):
        """Resolve 'myData' (on owning Activity) or 'anDOF.myData' to (prefix, StatefulModelHelper)."""
        if not qualifier:
            return None
        q = qualifier.removeprefix("this.")
        if "." in q:
            owner, fname = q.rsplit(".", 1)
            return self.shared_models.get((owner, fname))
        return self.shared_models.get((self.activity_name, q))

    def _resolve_shared_model_call(self, node):
        """Return (helper, method_name, arguments) if node calls a shared model singleton method."""
        if (isinstance(node, J.MethodInvocation) and not node.selectors and not node.type_arguments
                and not node.prefix_operators and not node.postfix_operators and node.qualifier):
            found = self._resolve_shared_model_receiver(node.qualifier)
            if found is not None:
                _, helper = found
                return helper, node.member, node.arguments
        return None

    def _resolve_get_resources_string(self, node):
        """Match getResources().getString(R.string.*) or localRes.getString(R.string.*)."""
        if isinstance(node, J.MethodInvocation):
            if (node.qualifier in {None, "", "this"} and node.member == "getResources"
                    and not node.arguments and len(node.selectors or []) == 1
                    and isinstance(node.selectors[0], J.MethodInvocation)
                    and node.selectors[0].member == "getString" and len(node.selectors[0].arguments) == 1
                    and not node.selectors[0].selectors):
                if self.in_listener and node.qualifier == "this":
                    return None
                name = self.resource(node.selectors[0].arguments[0], "string")
                if name not in self.strings:
                    raise Unsupported("Missing string resource: " + name)
                return self.strings[name]
            if (node.qualifier in self.local_resources and node.member == "getString"
                    and len(node.arguments) == 1 and not node.selectors):
                name = self.resource(node.arguments[0], "string")
                if name not in self.strings:
                    raise Unsupported("Missing string resource: " + name)
                return self.strings[name]
        if (isinstance(node, J.This) and self.activity_this(node.qualifier)
                and len(node.selectors or []) == 2
                and isinstance(node.selectors[0], J.MethodInvocation)
                and node.selectors[0].member == "getResources" and not node.selectors[0].arguments
                and isinstance(node.selectors[1], J.MethodInvocation)
                and node.selectors[1].member == "getString" and len(node.selectors[1].arguments) == 1):
            name = self.resource(node.selectors[1].arguments[0], "string")
            if name not in self.strings:
                raise Unsupported("Missing string resource: " + name)
            return self.strings[name]
        return None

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

    def _parse_uri_http(self, node):
        """Parse Uri.parse(\"http(s)://...\") returning a verified literal http(s) URL string."""
        if (isinstance(node, J.MethodInvocation) and not node.selectors and not node.type_arguments
                and not node.prefix_operators and not node.postfix_operators
                and node.member == "parse" and len(node.arguments) == 1
                and node.qualifier in {"Uri", "android.net.Uri"}):
            if node.qualifier == "Uri" and not self.resolves_type(J.ReferenceType(name="Uri"), "android.net.Uri"):
                raise Unsupported("Shadowed Uri class is unsupported")
            t, url = parse_scalar_literal(node.arguments[0])
            if t == "string" and (url.startswith("http://") or url.startswith("https://")):
                return url
        raise Unsupported("Only Uri.parse(\"http(s)://...\") is supported for external ACTION_VIEW intents")

    def _parse_outgoing_intent(self, node):
        """Parse explicit new Intent(this, Target.class) or bounded http(s) ACTION_VIEW Intent."""
        if (not isinstance(node, J.ClassCreator) or node.qualifier or node.body
                or node.constructor_type_arguments or node.prefix_operators or node.postfix_operators
                or not self.is_intent_type(node.type) or len(node.arguments) != 2):
            raise Unsupported("Only explicit new Intent(this, TargetActivity.class) is supported")
        arg0, arg1 = node.arguments
        # Check bounded external browser Intent("android.intent.action.VIEW", Uri.parse("http(s)://..."))
        is_action_view = False
        if isinstance(arg0, J.Literal) and arg0.value == '"android.intent.action.VIEW"':
            is_action_view = True
        elif (isinstance(arg0, J.MemberReference) and arg0.member == "ACTION_VIEW"
              and arg0.qualifier in {"Intent", "android.content.Intent"} and not arg0.selectors):
            is_action_view = True
        if is_action_view:
            if node.selectors:
                raise Unsupported("External ACTION_VIEW Intent must not chain extras")
            url = self._parse_uri_http(arg1)
            return {"kind": "open_url", "url": url, "launched": False}
        if not self._is_context_arg(arg0):
            raise Unsupported("Explicit Intent context must be Activity this or getApplicationContext()")
        target = self._parse_class_target(arg1)
        params = []
        self._apply_intent_puts(params, list(node.selectors or []))
        return {"kind": "outgoing", "target": target, "params": params, "launched": False}

    def _resolve_math_context_arg(self, node):
        if (isinstance(node, J.MemberReference) and not node.selectors
                and not node.prefix_operators and not node.postfix_operators
                and node.member == "DECIMAL64" and node.qualifier in {"MathContext", "java.math.MathContext"}):
            if node.qualifier == "java.math.MathContext" or self.resolves_type(J.ReferenceType(name="MathContext"), "java.math.MathContext"):
                return 16
        raise Unsupported("Only MathContext.DECIMAL64 is supported")

    def _is_benign_stderr_log(self, stmt):
        if not isinstance(stmt, J.StatementExpression) or not isinstance(stmt.expression, J.MethodInvocation):
            return False
        inv = stmt.expression
        if (inv.qualifier in {"System.err", "System.out", "java.lang.System.err", "java.lang.System.out"}
                and inv.member in {"println", "print"} and len(inv.arguments) == 1
                and not inv.selectors and not inv.type_arguments and self.java_lang_name("System")):
            return True
        return False

    def _eval_value_helper_body(self, method, widget_bindings, expr_bindings):
        saved_wp = self.widget_params
        saved_ep = self.expr_params
        saved_scalars = self.local_scalars
        saved_caller_types = self.caller_local_types
        saved_listener = self.in_listener
        saved_startup = getattr(self, "in_startup", False)
        saved_allow_locals = self.allow_startup_locals
        self.caller_local_types = {**saved_caller_types, **saved_scalars}
        self.widget_params = dict(widget_bindings)
        self.expr_params = dict(expr_bindings)
        self.local_scalars = {}
        self.in_listener = False
        self.in_startup = False
        self.allow_startup_locals = False
        try:
            body = list(method.body or [])
            if len(body) == 1 and isinstance(body[0], J.ReturnStatement) and body[0].expression is not None:
                return self.expr(body[0].expression)
            if len(body) == 1 and isinstance(body[0], J.TryStatement):
                ts = body[0]
                if ts.resources or ts.finally_block is not None or len(ts.catches or []) != 1:
                    raise Unsupported("Unsupported try statement in value helper: " + method.name)
                caught = ts.catches[0]
                cp = caught.parameter
                ok_parse = (
                    cp.types in (["ParseException"], ["java.text.ParseException"])
                    and (cp.types == ["java.text.ParseException"] or self.resolves_type(J.ReferenceType(name="ParseException"), "java.text.ParseException"))
                )
                ok_exc = cp.types in (["Exception"], ["java.lang.Exception"]) and self.java_lang_name("Exception")
                if (not (ok_parse or ok_exc) or cp.modifiers or cp.annotations):
                    raise Unsupported("Unsupported catch type in value helper: " + method.name)
                self.reject_variable_use(caught.block, cp.name)
                if len(ts.block or []) != 1 or not isinstance(ts.block[0], J.ReturnStatement) or ts.block[0].expression is None:
                    raise Unsupported("Try block in value helper must be a single return statement")
                catch_stmts = [s for s in (caught.block or []) if not self._is_benign_stderr_log(s)]
                if len(catch_stmts) != 1 or not isinstance(catch_stmts[0], J.ReturnStatement) or catch_stmts[0].expression is None:
                    raise Unsupported("Catch block in value helper must end with a single return statement")
                return {"kind": "try_expr", "try": self.expr(ts.block[0].expression), "catch": self.expr(catch_stmts[0].expression)}
            raise Unsupported("Unsupported value helper body: " + method.name)
        finally:
            self.widget_params = saved_wp
            self.expr_params = saved_ep
            self.local_scalars = saved_scalars
            self.caller_local_types = saved_caller_types
            self.in_listener = saved_listener
            self.in_startup = saved_startup
            self.allow_startup_locals = saved_allow_locals

    def _call_value_helper(self, method_name, call_args, *, owner_inner=None):
        if owner_inner is not None:
            inner_methods = {m.name: m for m in owner_inner.methods}
            if method_name not in inner_methods:
                raise Unsupported("Unknown inner helper method: " + method_name)
            method = inner_methods[method_name]
            if method.modifiers != {"private"} or method.return_type is None or method.throws or method.type_parameters:
                raise Unsupported("Unsupported inner value helper: " + method_name)
            stack_key = f"{owner_inner.name}.{method_name}"
        else:
            method = self.methods[method_name]
            allowed_mod = (
                method.modifiers == {"private"}
                or (method.modifiers == {"public"} and method_name in self.listener_called_helpers and method_name not in RESERVED_LIFECYCLE_METHODS)
            )
            if not allowed_mod or method.return_type is None or method.throws or method.type_parameters or method.body is None:
                raise Unsupported("Unsupported Activity value helper: " + method_name)
            stack_key = method_name
            self.used_methods.add(method_name)
        if stack_key in self.helper_stack or len(self.helper_stack) >= 10:
            raise Unsupported("Recursive value helper call: " + stack_key)
        if len(call_args) != len(method.parameters):
            raise Unsupported("Value helper argument count mismatch: " + method_name)
        widget_bindings = {}
        expr_bindings = {}
        for param, arg in zip(method.parameters, call_args):
            if param.varargs or param.annotations:
                raise Unsupported("Unsupported value helper parameter")
            if self.is_view_or_widget_type(param.type):
                wid = self.resolve_widget_id_arg(arg)
                if wid is None:
                    raise Unsupported("Widget parameter requires a known widget reference")
                widget_bindings[param.name] = wid
            else:
                st = self._scalar_local_type(param.type)
                if st is None:
                    raise Unsupported("Unsupported value helper parameter type")
                expr_bindings[param.name] = self.expr(arg)
        self.helper_stack.append(stack_key)
        saved_inner = self.current_inner_class
        self.current_inner_class = owner_inner
        try:
            return self._eval_value_helper_body(method, widget_bindings, expr_bindings)
        finally:
            self.current_inner_class = saved_inner
            self.helper_stack.pop()

    def _direct_value_call(self, n):
        """Return (call_node, trailing_selectors, is_activity_outer) for an Activity/inner value helper call."""
        if (isinstance(n, J.This) and self.activity_this(n.qualifier)
                and not n.prefix_operators and not n.postfix_operators
                and n.selectors and isinstance(n.selectors[0], J.MethodInvocation)):
            c = n.selectors[0]
            if c.qualifier in {None, ""} and c.member in self.methods:
                return c, list(n.selectors[1:]), True
        if isinstance(n, J.MethodInvocation) and n.qualifier in {None, "", "this"}:
            if not (self.in_listener and n.qualifier == "this"):
                if n.member in self.methods:
                    return n, list(n.selectors or []), True
            if self.current_inner_class is not None and any(m.name == n.member for m in self.current_inner_class.methods):
                return n, list(n.selectors or []), False
        return None, [], False

    def expr(self, n):
        if getattr(n, "postfix_operators", None):
            raise Unsupported("Side effects in expressions are unsupported")
        if isinstance(n, J.Cast):
            if isinstance(n.type, J.BasicType) and not n.type.dimensions and n.type.name in {"int", "long", "double"} and not getattr(n, "selectors", None):
                result = {"kind": "cast", "target_type": n.type.name, "expr": self.expr(n.expression)}
            else:
                result = self.input_expression(n)
        elif isinstance(n, J.TernaryExpression):
            result = {
                "kind": "ternary",
                "condition": self.expr(n.condition),
                "then": self.expr(n.if_true),
                "else": self.expr(n.if_false),
            }
        elif isinstance(n, J.ClassCreator) and isinstance(n.type, J.ReferenceType) and self.type_name(n.type) in self.helpers:
            hname = self.type_name(n.type)
            helper = self.helpers[hname]
            if not getattr(helper, "is_value_class", False) or n.body or n.qualifier or n.constructor_type_arguments:
                raise Unsupported("Unsupported helper class instantiation: " + hname)
            sels = list(n.selectors or [])
            if not sels or not isinstance(sels[0], J.MethodInvocation) or sels[0].type_arguments:
                raise Unsupported("Value helper instantiation must invoke a pure method")
            if len(n.arguments) != len(helper.ctor_fields):
                raise Unsupported("Value helper constructor argument count mismatch: " + hname)
            ctor_args = [self.expr(a) for a in n.arguments]
            call0 = sels[0]
            method_def = helper.methods.get(call0.member)
            if method_def is None or len(call0.arguments) != len(method_def.parameters):
                raise Unsupported("Unknown value helper method or argument mismatch: " + call0.member)
            mc_precisions = {}
            extra_args = []
            for idx, (p, a) in enumerate(zip(method_def.parameters, call0.arguments)):
                if helper._resolves_type(p.type, "java.math.MathContext"):
                    mc_precisions[idx] = self._resolve_math_context_arg(a)
                else:
                    extra_args.append(self.expr(a))
            meta = helper.translate_method(call0.member, self.ir, mc_precisions=mc_precisions)
            cur = {"kind": "call", "function": meta["ir_name"], "args": ctor_args + extra_args}
            for sel in sels[1:]:
                if not isinstance(sel, J.MethodInvocation) or sel.type_arguments:
                    raise Unsupported("Unsupported selector after value helper call")
                if sel.member == "doubleValue" and not sel.arguments:
                    cur = {"kind": "bd_to_double", "expr": cur}
                elif sel.member == "stripTrailingZeros" and not sel.arguments:
                    cur = {"kind": "bd_strip_zeros", "expr": cur}
                else:
                    raise Unsupported("Unsupported selector on value helper result: " + sel.member)
            result = cur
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
                w1 = self.resolve_widget_id_arg(n.operandl) if n.operator in {"==", "!="} else None
                w2 = self.resolve_widget_id_arg(n.operandr) if (w1 is not None and n.operator in {"==", "!="}) else None
                if w1 is not None and w2 is not None:
                    result = {"kind": "literal", "value": (w1 == w2) if n.operator == "==" else (w1 != w2)}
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
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"Double", "java.lang.Double"}
              and self.plain_call(n, "valueOf", 1) and self.java_lang_name("Double")):
            arg_e = self.expr(n.arguments[0])
            arg_t = self._infer_expr_type(arg_e)
            if arg_t == "string":
                result = {"kind": "parse_double_general", "expr": arg_e}
            elif arg_t in {"int", "long", "double"}:
                result = arg_e if arg_t == "double" else {"kind": "cast", "target_type": "double", "expr": arg_e}
            else:
                raise Unsupported("Unsupported Double.valueOf argument type: " + arg_t)
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"Double", "java.lang.Double"}
              and n.member == "valueOf" and len(n.arguments) == 1 and len(n.selectors or []) == 1
              and self.plain_call(n.selectors[0], "doubleValue", 0) and self.java_lang_name("Double")):
            arg_e = self.expr(n.arguments[0])
            arg_t = self._infer_expr_type(arg_e)
            if arg_t == "string":
                result = {"kind": "parse_double_general", "expr": arg_e}
            elif arg_t in {"int", "long", "double"}:
                result = arg_e if arg_t == "double" else {"kind": "cast", "target_type": "double", "expr": arg_e}
            else:
                raise Unsupported("Unsupported Double.valueOf().doubleValue() argument type: " + arg_t)
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"BigDecimal", "java.math.BigDecimal"}
              and self.plain_call(n, "valueOf", 1)
              and (n.qualifier == "java.math.BigDecimal" or self.resolves_type(J.ReferenceType(name="BigDecimal"), "java.math.BigDecimal"))):
            result = {"kind": "bd_from_double", "expr": self.expr(n.arguments[0])}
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
              and n.qualifier in self.helpers and not getattr(self.helpers[n.qualifier], "is_value_class", False)):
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
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in self.editable_params
              and not n.selectors and not n.type_arguments):
            wid = self.editable_params[n.qualifier]
            if n.member == "length" and not n.arguments:
                result = {"kind": "string_len", "expr": {"kind": "widget_text", "id": wid}}
            elif n.member == "toString" and not n.arguments:
                result = {"kind": "widget_text", "id": wid}
            else:
                raise Unsupported("Unsupported Editable method: " + n.member)
        elif (isinstance(n, J.MethodInvocation) and not n.selectors and not n.type_arguments
              and n.qualifier in (self.local_scalars.keys() | self.expr_params.keys())):
            base_e = self.expr_params[n.qualifier] if n.qualifier in self.expr_params else {"kind": "local", "name": n.qualifier}
            if n.member == "isEmpty" and not n.arguments:
                result = {"kind": "string_is_empty", "expr": base_e}
            elif n.member == "length" and not n.arguments:
                result = {"kind": "string_len", "expr": base_e}
            elif n.member == "equals" and len(n.arguments) == 1:
                result = {"kind": "string_eq", "left": base_e, "right": self.expr(n.arguments[0])}
            elif n.member == "doubleValue" and not n.arguments and self.local_scalars.get(n.qualifier) == "double":
                result = base_e
            else:
                raise Unsupported("Unsupported local method: " + n.member)
        elif self._resolve_get_resources_string(n) is not None:
            result = {"kind": "literal", "value": self._resolve_get_resources_string(n)}
        elif self._resolve_shared_model_call(n) is not None:
            helper, mname, margs = self._resolve_shared_model_call(n)
            meta = helper.translate_method(mname, self.ir, mark_used=True)
            if len(margs) != meta["param_count"]:
                raise Unsupported("Shared model call argument count mismatch: " + mname)
            result = {"kind": "call", "function": meta["ir_name"], "args": [self.expr(a) for a in margs]}
        elif (isinstance(n, J.MethodInvocation) and not n.selectors and not n.type_arguments
              and n.qualifier in self.local_decimal_formats):
            df = self.local_decimal_formats[n.qualifier]
            if n.member == "format" and len(n.arguments) == 1:
                result = {
                    "kind": "decimal_format",
                    "expr": self.expr(n.arguments[0]),
                    "min_fraction_digits": df["min_fraction_digits"],
                    "max_fraction_digits": df["max_fraction_digits"],
                    "grouping": df["grouping"],
                }
            elif n.member == "parse" and len(n.arguments) == 1:
                result = {"kind": "decimal_parse", "expr": self.expr(n.arguments[0]), "grouping": df["grouping"]}
            else:
                raise Unsupported("Unsupported local DecimalFormat call: " + n.member)
        else:
            vcall, vsels, is_outer = self._direct_value_call(n)
            if vcall is not None:
                res = self._call_value_helper(vcall.member, vcall.arguments, owner_inner=None if is_outer else self.current_inner_class)
                for sel in vsels:
                    if isinstance(sel, J.MethodInvocation) and sel.member == "doubleValue" and not sel.arguments and not sel.type_arguments:
                        if self._infer_expr_type(res) == "decimal":
                            res = {"kind": "bd_to_double", "expr": res}
                    else:
                        raise Unsupported("Unsupported selector after value helper call")
                result = res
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
                          and n.qualifier in {None, ""} and n.member in self.expr_params):
                        result = self.expr_params[n.member]
                    elif (isinstance(n, J.MemberReference) and not n.selectors
                          and n.qualifier in {None, ""} and n.member in self.local_scalars):
                        result = {"kind": "local", "name": n.member}
                    elif (isinstance(n, J.MemberReference) and not n.selectors
                          and n.qualifier in self.local_arrays and n.member == "length"):
                        result = {"kind": "literal", "value": len(self.local_arrays[n.qualifier])}
                    else:
                        name, calls = self.chain(n)
                        if not calls and name in self.states and self.states[name] != "string_set":
                            result = {"kind": "state", "name": name}
                        elif name in self.states and self.states[name] == "string_set" and len(calls) == 1 and isinstance(calls[0], J.MethodInvocation):
                            c = calls[0]
                            if c.member == "isEmpty" and not c.arguments:
                                result = {"kind": "set_is_empty", "set": name}
                            elif c.member == "contains" and len(c.arguments) == 1:
                                wid = self.resolve_widget_id_arg(c.arguments[0])
                                elem = {"kind": "literal", "value": wid} if wid is not None else self.expr(c.arguments[0])
                                result = {"kind": "set_contains", "set": name, "expr": elem}
                            elif c.member == "containsAll" and len(c.arguments) == 1:
                                other_name = self.field(c.arguments[0])
                                if self.states.get(other_name) != "string_set":
                                    raise Unsupported("Set.containsAll requires another string_set field")
                                result = {"kind": "set_contains_all", "set": name, "other": other_name}
                            else:
                                raise Unsupported("Unsupported Set query method: " + c.member)
                        elif name in self.decimal_formats and len(calls) >= 1 and isinstance(calls[0], J.MethodInvocation):
                            df = self.decimal_formats[name]
                            c = calls[0]
                            if c.member == "format" and len(c.arguments) == 1 and len(calls) == 1:
                                result = {
                                    "kind": "decimal_format",
                                    "expr": self.expr(c.arguments[0]),
                                    "min_fraction_digits": df["min_fraction_digits"],
                                    "max_fraction_digits": df["max_fraction_digits"],
                                    "grouping": df["grouping"],
                                }
                            elif c.member == "parse" and len(c.arguments) == 1 and (len(calls) == 1 or (len(calls) == 2 and self.plain_call(calls[1], "doubleValue", 0))):
                                result = {"kind": "decimal_parse", "expr": self.expr(c.arguments[0]), "grouping": df["grouping"]}
                            else:
                                raise Unsupported("Unsupported DecimalFormat call: " + c.member)
                        elif name in self.widget_params or name in self.bindings or (self.allow_startup_locals and name in self.local_bindings):
                            ident, wcalls = self.widget_receiver(n)
                            if (len(wcalls) == 1 and self.plain_call(wcalls[0], "equals", 1) and wcalls[0].qualifier in {None, ""}):
                                other_wid = self.resolve_widget_id_arg(wcalls[0].arguments[0])
                                if other_wid is None:
                                    raise Unsupported("Widget.equals requires another known widget reference")
                                result = {
                                    "kind": "string_eq",
                                    "left": {"kind": "literal", "value": ident},
                                    "right": {"kind": "literal", "value": other_wid},
                                }
                            elif (widgets(self.page)[ident]["type"] == "picker" and len(wcalls) == 1
                                  and self.plain_call(wcalls[0], "getValue", 0) and wcalls[0].qualifier in {None, ""}):
                                result = {"kind": "picker_value", "id": ident}
                            elif (widgets(self.page)[ident]["type"] == "slider" and len(wcalls) == 1
                                  and self.plain_call(wcalls[0], "getMax", 0) and wcalls[0].qualifier in {None, ""}):
                                result = {"kind": "slider_max", "id": ident}
                            elif (widgets(self.page)[ident]["type"] == "slider" and len(wcalls) == 1
                                  and self.plain_call(wcalls[0], "getProgress", 0) and wcalls[0].qualifier in {None, ""}):
                                result = {"kind": "slider_value", "id": ident}
                            else:
                                result = self.input_expression(n)
                        else:
                            raise Unsupported("Unknown expression or call: " + name)
        for op in reversed(getattr(n, "prefix_operators", []) or []):
            result = {"kind": "unary", "operator": op, "operand": result}
        return result

    def bind_widget(self, value, declared):
        allowed = {
            "TextView": {"text", "button", "input"}, "EditText": {"input"}, "Button": {"button"},
            "NumberPicker": {"picker"}, "SeekBar": {"slider"}, "ListView": {"list"},
            "WebView": {"webview"},
        }
        if (isinstance(value, J.MemberReference) and value.qualifier in {None, ""}
                and not value.selectors and not value.prefix_operators and not value.postfix_operators
                and value.member in self.local_bindings):
            ident = self.local_bindings[value.member]
            if widgets(self.page)[ident]["type"] not in allowed[declared]:
                raise Unsupported("Local widget binding does not match declared field type")
            return ident
        if self.is_list_activity and declared == "ListView":
            lv_call = self.direct_activity_call(value)
            if lv_call is not None and self.plain_call(lv_call, "getListView", 0):
                controls = widgets(self.page)
                if "list" not in controls or controls["list"]["type"] != "list":
                    raise Unsupported("ListActivity.getListView() requires @android:id/list ListView in layout")
                return "list"
        cast = declared
        if isinstance(value, J.Cast):
            if (getattr(value, "selectors", None) or getattr(value, "prefix_operators", None)
                    or getattr(value, "postfix_operators", None)):
                raise Unsupported("Widget binding must be a plain findViewById cast")
            cast = self.widget_type(value.type)
            value = value.expression
        ident = self.lookup_widget(value, cast)
        if widgets(self.page)[ident]["type"] not in allowed[declared]:
            raise Unsupported("findViewById declaration does not match layout widget")
        return ident

    def is_listener_type(self, reference):
        return self.is_nested_type(reference, "android.view.View", "OnClickListener")

    def is_value_change_listener_type(self, reference):
        return self.is_nested_type(reference, "android.widget.NumberPicker", "OnValueChangeListener")

    def _fresh_handler_name(self, prefix="hq_listener_"):
        index = len(self.dynamic_handlers)
        name = prefix + str(index)
        while name in self.application_methods or name in self.dynamic_handlers:
            index += 1
            name = prefix + str(index)
        return name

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
        # Allow private zero-arg factory method returning new View.OnClickListener() { ... }
        fcall = self.direct_activity_call(creator)
        if fcall is not None and self.plain_call(fcall, fcall.member, 0) and fcall.member in self.methods:
            fm = self.methods[fcall.member]
            if (fm.modifiers == {"private"} and not fm.parameters and not fm.throws and not fm.type_parameters
                    and fm.return_type is not None and self.is_listener_type(fm.return_type)
                    and fm.body and len(fm.body) == 1 and isinstance(fm.body[0], J.ReturnStatement)
                    and fm.body[0].expression is not None):
                self.used_methods.add(fcall.member)
                creator = fm.body[0].expression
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
        name = self._fresh_handler_name("hq_listener_")
        self.dynamic_handlers[name] = ("click", method, {"widget_params": {parameter: ident}})
        control["on_click"] = name

    def register_text_watcher(self, ident, creator, captured_widgets=None):
        control = widgets(self.page)[ident]
        if control["type"] not in {"text", "button", "input"} or "on_text_changed" in control:
            raise Unsupported("TextWatcher requires an unbound TextView/EditText")
        if (not isinstance(creator, J.ClassCreator) or creator.qualifier or creator.arguments
                or creator.constructor_type_arguments or creator.prefix_operators or creator.postfix_operators
                or creator.selectors or not self.is_text_watcher_type(creator.type)
                or not creator.body or any(not isinstance(m, J.MethodDeclaration) for m in creator.body)):
            raise Unsupported("Only a plain anonymous TextWatcher is supported")
        by_name = {}
        for m in creator.body:
            if m.name in by_name or m.modifiers != {"public"} or m.return_type is not None or m.throws or m.type_parameters or m.body is None:
                raise Unsupported("Unsupported TextWatcher method: " + m.name)
            by_name[m.name] = m
        if set(by_name) != {"beforeTextChanged", "onTextChanged", "afterTextChanged"}:
            raise Unsupported("TextWatcher must implement beforeTextChanged, onTextChanged, and afterTextChanged")
        if by_name["beforeTextChanged"].body or by_name["onTextChanged"].body:
            raise Unsupported("Only empty beforeTextChanged/onTextChanged with afterTextChanged is supported")
        after_m = by_name["afterTextChanged"]
        if len(after_m.parameters) != 1 or after_m.parameters[0].varargs or not self.is_editable_type(after_m.parameters[0].type):
            raise Unsupported("afterTextChanged must take a single Editable parameter")
        ed_param = after_m.parameters[0].name
        if ed_param in self.states or ed_param in self.field_types or ed_param in (captured_widgets or {}):
            raise Unsupported("TextWatcher Editable parameter shadowing unsupported")
        name = self._fresh_handler_name("hq_watcher_")
        self.dynamic_handlers[name] = ("text_watcher", after_m, {
            "widget_params": dict(captured_widgets or {}),
            "editable_params": {ed_param: ident},
        })
        control["on_text_changed"] = name

    def register_focus_listener(self, ident, listener_node):
        control = widgets(self.page)[ident]
        if control["type"] not in {"text", "button", "input"} or "on_focus_change" in control:
            raise Unsupported("OnFocusChangeListener requires an unbound TextView/EditText")
        inner_cls = None
        if (isinstance(listener_node, J.MemberReference) and listener_node.qualifier in {None, ""}
                and not listener_node.selectors and not listener_node.prefix_operators and not listener_node.postfix_operators
                and listener_node.member in self.local_focus_listeners):
            inner_cls = self.inner_focus_classes[self.local_focus_listeners[listener_node.member]]
            method = next(m for m in inner_cls.methods if m.name == "onFocusChange")
        elif (isinstance(listener_node, J.ClassCreator) and not listener_node.qualifier and not listener_node.arguments
              and not listener_node.constructor_type_arguments and not listener_node.prefix_operators
              and not listener_node.postfix_operators and not listener_node.selectors
              and self.is_focus_listener_type(listener_node.type)
              and listener_node.body and len(listener_node.body) == 1
              and isinstance(listener_node.body[0], J.MethodDeclaration)):
            method = listener_node.body[0]
        else:
            raise Unsupported("Only a validated inner or anonymous View.OnFocusChangeListener is supported")
        if (method.name != "onFocusChange" or method.return_type is not None or method.modifiers != {"public"}
                or method.type_parameters or method.throws or method.body is None
                or len(method.parameters) != 2 or any(p.varargs for p in method.parameters)
                or not self.resolves_type(method.parameters[0].type, "android.view.View")
                or not (isinstance(method.parameters[1].type, J.BasicType) and method.parameters[1].type.name == "boolean" and not method.parameters[1].type.dimensions)):
            raise Unsupported("Callback must be public void onFocusChange(View, boolean)")
        view_p, focus_p = method.parameters[0].name, method.parameters[1].name
        for p in (view_p, focus_p):
            if p in self.states or p in self.field_types or p == self.startup_parameter:
                raise Unsupported("OnFocusChangeListener parameter shadowing unsupported")
        if view_p == focus_p:
            raise Unsupported("Duplicate OnFocusChangeListener parameter names")
        name = self._fresh_handler_name("hq_focus_")
        self.dynamic_handlers[name] = ("focus", method, {
            "widget_params": {view_p: ident},
            "focus_param": focus_p,
            "inner_cls": inner_cls,
        })
        control["on_focus_change"] = name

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

    def _structure_helper_returns(self, ops):
        """Rewrite guard `if (cond) { return_void } REST` into `if (cond) {} else { REST }` for safe helper inlining."""
        out = []
        i = 0
        while i < len(ops):
            cur = ops[i]
            if (cur["op"] == "if" and cur.get("then") == [{"op": "return_void"}]
                    and not cur.get("else")):
                rest = self._structure_helper_returns(ops[i + 1:])
                out.append({"op": "if", "condition": cur["condition"], "then": [], "else": rest})
                return out
            out.append(cur)
            i += 1
        return out

    def expand_helper(self, call, *, owner_inner=None):
        if owner_inner is not None:
            inner_methods = {m.name: m for m in owner_inner.methods}
            method = inner_methods[call.member]
            allowed_modifiers = method.modifiers == {"private"}
            stack_key = f"{owner_inner.name}.{call.member}"
        else:
            method = self.methods[call.member]
            allowed_modifiers = (
                method.modifiers == {"private"}
                or (method.modifiers == {"public"} and call.member in self.listener_called_helpers and call.member not in RESERVED_LIFECYCLE_METHODS)
            )
            stack_key = call.member
        if (call.selectors or call.type_arguments or call.prefix_operators or call.postfix_operators
                or not allowed_modifiers or method.return_type is not None
                or method.type_parameters or method.throws or method.body is None
                or len(call.arguments) != len(method.parameters) or len(method.parameters) > 1):
            raise Unsupported("Only private zero-argument or single-widget-argument void helpers (or listener-invoked JADX-promoted helpers) can be expanded")
        new_widget_params = {}
        if len(method.parameters) == 1:
            param = method.parameters[0]
            if param.varargs or param.annotations or not self.is_view_or_widget_type(param.type):
                raise Unsupported("Only View/TextView/EditText widget parameters are supported in void helpers")
            wid = self.resolve_widget_id_arg(call.arguments[0])
            if wid is None:
                raise Unsupported("Void helper widget argument must resolve to a known layout widget")
            new_widget_params[param.name] = wid
        if stack_key in self.helper_stack or len(self.helper_stack) >= 10:
            raise Unsupported("Recursive or deep helper calls are unsupported")
        if owner_inner is None:
            self.used_methods.add(call.member)
        self.helper_stack.append(stack_key)
        listener, locals_allowed, in_startup = self.in_listener, self.allow_startup_locals, getattr(self, "in_startup", False)
        saved_scalars, saved_prefs, saved_editors, saved_intents = self.local_scalars, self.local_prefs, self.local_editors, self.local_intents
        saved_wp, saved_ep, saved_edp, saved_inner = self.widget_params, self.expr_params, self.editable_params, self.current_inner_class
        self.in_listener = owner_inner is not None
        self.allow_startup_locals, self.in_startup = False, False
        self.local_scalars, self.local_prefs, self.local_editors, self.local_intents = {}, {}, {}, {}
        self.widget_params, self.expr_params, self.editable_params = new_widget_params, {}, {}
        self.current_inner_class = owner_inner
        try:
            return self._structure_helper_returns(self.statements(method.body))
        finally:
            self.in_listener, self.allow_startup_locals, self.in_startup = listener, locals_allowed, in_startup
            self.local_scalars, self.local_prefs, self.local_editors, self.local_intents = saved_scalars, saved_prefs, saved_editors, saved_intents
            self.widget_params, self.expr_params, self.editable_params, self.current_inner_class = saved_wp, saved_ep, saved_edp, saved_inner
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

    def register_seekbar_listener(self, ident, creator):
        control = widgets(self.page)[ident]
        if control["type"] != "slider" or "on_change" in control:
            raise Unsupported("SeekBar listener requires an unbound SeekBar")
        if (isinstance(creator, J.This) and self.activity_this(creator.qualifier)
                and not creator.selectors and not creator.prefix_operators and not creator.postfix_operators):
            if not self.implements_seekbar_listener:
                raise Unsupported("SeekBar.setOnSeekBarChangeListener(this) requires implements SeekBar.OnSeekBarChangeListener")
            if "onProgressChanged" not in self.methods:
                raise Unsupported("Missing onProgressChanged method for SeekBar listener")
            name = self._fresh_handler_name("hq_seek_")
            control["on_change"] = name
            self.dynamic_handlers[name] = ("seekbar", self.methods["onProgressChanged"], ident)
            return
        raise Unsupported("Only Activity SeekBar.OnSeekBarChangeListener (this) is supported")

    def register_item_click_listener(self, ident, creator):
        control = widgets(self.page)[ident]
        if control["type"] != "list" or "on_item_click" in control:
            raise Unsupported("OnItemClickListener requires an unbound ListView")
        if (not isinstance(creator, J.ClassCreator) or creator.qualifier or creator.arguments
                or creator.selectors or creator.prefix_operators or creator.postfix_operators
                or creator.constructor_type_arguments or not self.is_item_click_listener_type(creator.type)
                or not creator.body or len(creator.body) != 1
                or not isinstance(creator.body[0], J.MethodDeclaration)):
            raise Unsupported("Only direct anonymous AdapterView.OnItemClickListener with one method is supported")
        method = creator.body[0]
        if (method.name != "onItemClick" or method.return_type is not None or method.modifiers != {"public"}
                or method.type_parameters or method.throws or method.body is None
                or len(method.parameters) != 4 or any(p.varargs or p.annotations for p in method.parameters)):
            raise Unsupported("Invalid onItemClick listener signature")
        p_adapter, p_view, p_pos, p_id = method.parameters
        if (not self.is_adapter_view_type(p_adapter.type)
                or not self.resolves_type(p_view.type, "android.view.View")
                or not (isinstance(p_pos.type, J.BasicType) and p_pos.type.name == "int" and not p_pos.type.dimensions)
                or not (isinstance(p_id.type, J.BasicType) and p_id.type.name == "long" and not p_id.type.dimensions)):
            raise Unsupported("Invalid onItemClick parameter types")
        self.reject_variable_use(method.body, p_adapter.name)
        self.reject_variable_use(method.body, p_view.name)
        self.reject_variable_use(method.body, p_id.name)
        if p_pos.name in self.states or p_pos.name in self.field_types or p_pos.name in self.bindings:
            raise Unsupported("onItemClick position parameter shadows Activity field")
        name = self._fresh_handler_name("hq_item_")
        control["on_item_click"] = name
        self.dynamic_handlers[name] = ("list_item_click", method, p_pos.name)

    def _parse_visibility_arg(self, node):
        if isinstance(node, J.MemberReference) and not node.selectors and not node.prefix_operators and not node.postfix_operators:
            if node.qualifier in {"View", "android.view.View"} and node.member in {"VISIBLE", "INVISIBLE", "GONE"}:
                return {"VISIBLE": "visible", "INVISIBLE": "invisible", "GONE": "gone"}[node.member]
        val = self.const_int(node)
        if val == 0:
            return "visible"
        if val == 4:
            return "invisible"
        if val == 8:
            return "gone"
        raise Unsupported("Unsupported View visibility constant: " + str(val))

    def _parse_toast_show(self, node):
        """Recognize Toast.makeText(ctx, expr, durationInt).show()."""
        if (isinstance(node, J.MethodInvocation) and node.qualifier in {"Toast", "android.widget.Toast"}
                and node.member == "makeText" and len(node.arguments) == 3
                and len(node.selectors or []) == 1 and self.plain_call(node.selectors[0], "show", 0)
                and not node.type_arguments):
            if node.qualifier == "Toast" and not self.resolves_type(J.ReferenceType(name="Toast"), "android.widget.Toast"):
                raise Unsupported("Shadowed Toast class is unsupported")
            if not self._is_context_arg(node.arguments[0]):
                raise Unsupported("Toast.makeText context must be this or getApplicationContext()")
            self.const_int(node.arguments[2])  # validate duration constant
            self.used_toast = True
            return self.expr(node.arguments[1])
        return None

    def _is_unused_double_value_of(self, node):
        if (isinstance(node, J.MethodInvocation) and node.qualifier in {"Double", "java.lang.Double"}
                and self.plain_call(node, "valueOf", 1) and self.java_lang_name("Double")
                and isinstance(node.arguments[0], J.Literal)):
            return True
        return False

    def _parse_set_list_adapter(self, call):
        """Recognize setListAdapter(new ArrayAdapter(this, android.R.layout.simple_list_item_1, sharedModel.getNames()))."""
        if not self.is_list_activity or not self.plain_call(call, "setListAdapter", 1):
            return None
        arg = call.arguments[0]
        if (not isinstance(arg, J.ClassCreator) or arg.qualifier or arg.body or arg.selectors
                or arg.constructor_type_arguments or not self.is_array_adapter_type(arg.type)
                or len(arg.arguments) != 3):
            raise Unsupported("setListAdapter requires new ArrayAdapter(this, layoutRes, stringArray)")
        ctx_arg, layout_arg, data_arg = arg.arguments
        if not self._is_context_arg(ctx_arg):
            raise Unsupported("ArrayAdapter context must be this or getApplicationContext()")
        # Validate layout resource is a constant int (e.g. android.R.layout.simple_list_item_1 or numeric literal)
        if not (isinstance(layout_arg, J.Literal) or (isinstance(layout_arg, J.MemberReference) and (layout_arg.qualifier or "").endswith("R.layout"))):
            raise Unsupported("ArrayAdapter layout resource must be a constant layout ID")
        mc = self._resolve_shared_model_call(data_arg)
        if mc is None:
            raise Unsupported("ArrayAdapter items must come from a validated shared model String[] getter")
        helper, mname, margs = mc
        if margs:
            raise Unsupported("ArrayAdapter model getter must take zero arguments")
        arr_name = helper.get_array_getter(mname, self.ir)
        if arr_name is None:
            raise Unsupported("Shared model method is not a constant String[] getter: " + mname)
        controls = widgets(self.page)
        if "list" not in controls or controls["list"]["type"] != "list":
            raise Unsupported("setListAdapter requires @android:id/list ListView in layout")
        return arr_name

    def _fuse_nav_finish(self, ops):
        out = []
        i = 0
        while i < len(ops):
            cur = ops[i]
            if cur["op"] == "navigate" and i + 1 < len(ops) and ops[i + 1]["op"] == "finish":
                fused = dict(cur)
                fused["finish_current"] = True
                out.append(fused)
                i += 2
                continue
            out.append(cur)
            i += 1
        return out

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
            if name in {"Double", "java.lang.Double"} and self.java_lang_name("Double"):
                return "double"
        return None

    def _check_name_free(self, name):
        if (name in self.states or name in self.field_types or name in self.pref_fields
                or name in self.decimal_formats or name in self.local_decimal_formats
                or name in self.local_focus_listeners or name in self.local_web_settings
                or name in self.local_bindings or name in self.local_prefs or name in self.local_editors
                or name in self.local_intents or name in self.widget_params or name in self.editable_params
                or name in self.local_resources or name in self.local_arrays or name in self.local_scalars
                or name == getattr(self, "startup_parameter", None)):
            raise Unsupported("Invalid or shadowing local variable: " + name)

    def _apply_web_setting(self, ident, call):
        ctrl = widgets(self.page)[ident]
        if ctrl["type"] != "webview":
            raise Unsupported("WebSettings target is not a WebView")
        if call.type_arguments or call.selectors or len(call.arguments) != 1:
            raise Unsupported("Unsupported WebSettings method call: " + str(call.member))
        m = call.member
        if m in {"setJavaScriptEnabled", "setDomStorageEnabled", "setAllowFileAccess",
                 "setMediaPlaybackRequiresUserGesture", "setDatabaseEnabled",
                 "setBuiltInZoomControls", "setDisplayZoomControls", "setSupportZoom",
                 "setLoadWithOverviewMode", "setUseWideViewPort"}:
            bt, bv = parse_scalar_literal(call.arguments[0])
            if bt != "bool":
                raise Unsupported(f"WebSettings.{m} requires boolean literal")
            if m == "setJavaScriptEnabled":
                ctrl["js_enabled"] = bv
            elif m == "setDomStorageEnabled":
                ctrl["dom_storage"] = bv
            elif m == "setAllowFileAccess":
                ctrl["file_access"] = bv
            elif m == "setMediaPlaybackRequiresUserGesture":
                ctrl["media_gesture"] = bv
            elif m == "setDatabaseEnabled":
                ctrl["dom_storage"] = ctrl["dom_storage"] or bv
                self.used_webview_settings_approx = True
            else:
                self.used_webview_settings_approx = True
            return
        if m == "setCacheMode":
            self.const_int(call.arguments[0])
            self.used_webview_settings_approx = True
            return
        raise Unsupported("Unsupported WebSettings configuration method: " + m)

    def _validate_webview_client_arg(self, arg):
        if (not isinstance(arg, J.ClassCreator) or arg.qualifier or arg.body
                or arg.arguments or arg.selectors or arg.prefix_operators
                or arg.postfix_operators or arg.constructor_type_arguments):
            raise Unsupported("WebView.setWebViewClient requires new WebViewClient() or validated local WebViewClient helper")
        if self.is_webview_client_type(arg.type):
            return
        if isinstance(arg.type, J.ReferenceType) and not arg.type.dimensions and not arg.type.arguments:
            cname = self.type_name(arg.type)
            helper = self.helpers.get(cname)
            if helper is not None and getattr(helper, "is_webview_client", False):
                helper.mark_used()
                return
        raise Unsupported("Unsupported custom WebViewClient implementation")

    def _parse_asset_url(self, arg):
        url = self.const_string(arg)
        prefix = "file:///android_asset/"
        if not url.startswith(prefix):
            raise Unsupported("Strict WebView only supports local file:///android_asset/ URLs, got: " + url)
        rel = validate_asset_relpath(url[len(prefix):].lstrip("/"))
        asset_file = self.resources / "assets" / rel
        if not asset_file.is_file():
            raise Unsupported("WebView loadUrl references missing local asset: " + rel)
        return rel

    def statements(self, statements, startup=False, top_level=True):
        operations = []
        saved_prefs = dict(self.local_prefs)
        saved_editors = dict(self.local_editors)
        saved_intents = dict(self.local_intents)
        saved_resources = set(self.local_resources)
        saved_arrays = dict(self.local_arrays)
        saved_scalars = dict(self.local_scalars)
        saved_local_dfs = dict(self.local_decimal_formats)
        saved_widget_params = dict(self.widget_params)
        saved_focus_listeners = dict(self.local_focus_listeners)
        saved_web_settings = dict(self.local_web_settings)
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
                    if startup and top_level and self.is_web_settings_type(statement.type):
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            if d.dimensions or d.initializer is None:
                                raise Unsupported("WebSettings local requires webView.getSettings() initializer")
                            w_id, w_calls = self.widget_receiver(d.initializer)
                            if (widgets(self.page)[w_id]["type"] != "webview" or len(w_calls) != 1
                                    or not self.plain_call(w_calls[0], "getSettings", 0) or w_calls[0].qualifier not in {None, ""}):
                                raise Unsupported("WebSettings local must come from webView.getSettings()")
                            self.local_web_settings[d.name] = w_id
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
                    if self.is_decimal_format_type(statement.type):
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            if d.dimensions or d.initializer is None:
                                raise Unsupported("DecimalFormat local requires initializer")
                            if self.is_decimal_format_get_instance(d.initializer):
                                self.local_decimal_formats[d.name] = {"min_fraction_digits": 0, "max_fraction_digits": 3, "grouping": True}
                            elif (isinstance(d.initializer, J.ClassCreator) and not d.initializer.body
                                  and not d.initializer.qualifier and not d.initializer.selectors
                                  and self.is_decimal_format_type(d.initializer.type)
                                  and len(d.initializer.arguments) == 1):
                                pt, pv = parse_scalar_literal(d.initializer.arguments[0])
                                if pt != "string":
                                    raise Unsupported("DecimalFormat constructor requires string literal pattern")
                                min_f, max_f, grp = parse_decimal_format_pattern(pv, Unsupported)
                                self.local_decimal_formats[d.name] = {"min_fraction_digits": min_f, "max_fraction_digits": max_f, "grouping": grp}
                            else:
                                raise Unsupported("Unsupported DecimalFormat local initializer")
                            self.used_locale_decimal_format = True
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
                    if (startup and top_level and isinstance(statement.type, J.ReferenceType)
                            and not statement.type.dimensions and not statement.type.arguments
                            and self.type_name(statement.type) in self.inner_focus_classes):
                        cls_name = self.type_name(statement.type)
                        for d in statement.declarators:
                            self._check_name_free(d.name)
                            init = d.initializer
                            if (d.dimensions or not isinstance(init, J.ClassCreator) or init.body
                                    or init.arguments or init.selectors or init.qualifier
                                    or not isinstance(init.type, J.ReferenceType)
                                    or self.type_name(init.type) != cls_name):
                                raise Unsupported("Inner focus listener local requires new " + cls_name + "()")
                            self.local_focus_listeners[d.name] = cls_name
                        continue
                    if (not startup and self.is_view_or_widget_type(statement.type)
                            and len(statement.declarators) == 1):
                        d = statement.declarators[0]
                        init = d.initializer
                        if isinstance(init, J.Cast) and self.is_view_or_widget_type(init.type):
                            init = init.expression
                        wid = self.resolve_widget_id_arg(init)
                        if wid is not None and not d.dimensions:
                            self._check_name_free(d.name)
                            self.widget_params[d.name] = wid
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
                    cond_e = self.expr(statement.condition)
                    if cond_e.get("kind") == "literal" and type(cond_e.get("value")) is bool:
                        taken = body(statement.then_statement) if cond_e["value"] else (body(statement.else_statement) if statement.else_statement else [])
                        operations.extend(self.statements(taken, startup=startup, top_level=False))
                    else:
                        operations.append({
                            "op": "if",
                            "condition": cond_e,
                            "then": self.statements(body(statement.then_statement), startup=startup, top_level=False),
                            "else": self.statements(body(statement.else_statement), startup=startup, top_level=False) if statement.else_statement else [],
                        })
                    continue
                if isinstance(statement, J.ReturnStatement) and statement.expression is None:
                    if startup:
                        raise Unsupported("Early returns during onCreate are unsupported")
                    operations.append({"op": "return_void"})
                    continue
                if not isinstance(statement, J.StatementExpression):
                    raise Unsupported("Unsupported Java statement: " + type(statement).__name__)
                n = statement.expression
                if self._is_unused_double_value_of(n):
                    continue
                toast_e = self._parse_toast_show(n)
                if toast_e is not None:
                    operations.append({"op": "toast", "expr": toast_e})
                    continue
                sm_call = self._resolve_shared_model_call(n)
                if sm_call is not None:
                    helper, mname, margs = sm_call
                    meta = helper.translate_method(mname, self.ir, mark_used=True)
                    if len(margs) != meta["param_count"]:
                        raise Unsupported("Shared model call argument count mismatch: " + mname)
                    operations.append({"op": "call_void", "function": meta["ir_name"], "args": [self.expr(a) for a in margs]})
                    continue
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
                if (self.current_inner_class is not None and isinstance(n, J.MethodInvocation)
                        and n.qualifier in {None, "", "this"} and not n.selectors
                        and any(m.name == n.member for m in self.current_inner_class.methods)):
                    operations.extend(self.expand_helper(n, owner_inner=self.current_inner_class))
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
                        if it.get("kind") == "open_url" and arg.member in owned_intents:
                            it["launched"] = True
                            self.used_external_view_intent = True
                            operations.append({"op": "open_url", "url": it["url"]})
                            continue
                        if it.get("kind") != "outgoing" or arg.member not in owned_intents:
                            raise Unsupported("startActivity requires a local explicit outgoing Intent")
                        it["launched"] = True
                        operations.append({"op": "navigate", "target": it["target"], "params": list(it["params"])})
                    else:
                        it = self._parse_outgoing_intent(arg)
                        if it.get("kind") == "open_url":
                            self.used_external_view_intent = True
                            operations.append({"op": "open_url", "url": it["url"]})
                        else:
                            operations.append({"op": "navigate", "target": it["target"], "params": list(it["params"])})
                    continue
                if startup and top_level and call is not None and self.is_list_activity and self.plain_call(call, "setListAdapter", 1):
                    arr_name = self._parse_set_list_adapter(call)
                    operations.append({"op": "set_list_items", "target": "list", "array": arr_name})
                    continue
                if call is not None and call.member in self.methods and (not startup or self.layout_seen):
                    operations.extend(self.expand_helper(call))
                    continue
                if isinstance(n, J.MethodInvocation) and n.qualifier in self.local_web_settings:
                    if not startup or not top_level:
                        raise Unsupported("WebSettings configuration must be top-level in onCreate")
                    self._apply_web_setting(self.local_web_settings[n.qualifier], n)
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
                    # Shared static stateful model singleton instantiation: myData = new Data(this);
                    if (n.type == "=" and isinstance(n.expressionl, J.MemberReference) and not n.expressionl.selectors
                            and n.expressionl.qualifier in {None, "", self.activity_name}
                            and (self.activity_name, n.expressionl.member) in self.shared_models):
                        _, helper = self.shared_models[(self.activity_name, n.expressionl.member)]
                        rhs = n.value
                        if (not isinstance(rhs, J.ClassCreator) or rhs.qualifier or rhs.body or rhs.selectors
                                or rhs.constructor_type_arguments or not isinstance(rhs.type, J.ReferenceType)
                                or self.type_name(rhs.type) != helper.name):
                            raise Unsupported("Shared model singleton must be assigned via new " + helper.name + "(...)")
                        if helper.ctor_takes_context:
                            if len(rhs.arguments) != 1 or not self._is_context_arg(rhs.arguments[0]):
                                raise Unsupported("Shared model constructor requires Activity this or getApplicationContext()")
                        elif rhs.arguments:
                            raise Unsupported("Shared model constructor takes no arguments")
                        operations.extend(helper.reset_ops())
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
                # Set mutations on string_set Activity state (e.g. dirtyTextViews.add(tv))
                try:
                    sname, scalls = self.chain(n)
                except Unsupported:
                    sname, scalls = None, []
                if sname is not None and self.states.get(sname) == "string_set" and len(scalls) == 1 and isinstance(scalls[0], J.MethodInvocation):
                    sc = scalls[0]
                    if sc.member in {"add", "remove"} and len(sc.arguments) == 1 and not sc.type_arguments:
                        wid = self.resolve_widget_id_arg(sc.arguments[0])
                        elem = {"kind": "literal", "value": wid} if wid is not None else self.expr(sc.arguments[0])
                        operations.append({"op": "set_" + sc.member, "set": sname, "expr": elem})
                        continue
                    if sc.member == "clear" and not sc.arguments and not sc.type_arguments:
                        operations.append({"op": "set_clear", "set": sname})
                        continue
                    raise Unsupported("Unsupported Set mutation: " + sc.member)
                ident, calls = self.widget_receiver(n)
                if (len(calls) == 1 and self.plain_call(calls[0], "setOnClickListener", 1)
                        and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("Listener registration must be top-level in onCreate")
                    self.register_listener(ident, calls[0].arguments[0])
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setOnFocusChangeListener", 1)
                        and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("Focus listener registration must be top-level in onCreate")
                    self.register_focus_listener(ident, calls[0].arguments[0])
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "addTextChangedListener", 1)
                        and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("TextWatcher registration must be top-level in onCreate")
                    self.register_text_watcher(ident, calls[0].arguments[0])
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
                if (len(calls) == 1 and self.plain_call(calls[0], "setOnSeekBarChangeListener", 1)
                        and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("SeekBar listener registration must be top-level in onCreate")
                    self.register_seekbar_listener(ident, calls[0].arguments[0])
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setOnItemClickListener", 1)
                        and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("ListView listener registration must be top-level in onCreate")
                    self.register_item_click_listener(ident, calls[0].arguments[0])
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setMax", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "slider"):
                    operations.append({"op": "set_slider_max", "target": ident, "expr": self.expr(calls[0].arguments[0])})
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setProgress", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "slider"):
                    operations.append({
                        "op": "set_slider_value",
                        "target": ident,
                        "expr": self.expr(calls[0].arguments[0]),
                        "fire_change": not startup and not self.in_seekbar_listener,
                    })
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setVisibility", 1)
                        and calls[0].qualifier in (None, "")):
                    vis = self._parse_visibility_arg(calls[0].arguments[0])
                    operations.append({"op": "set_visibility", "target": ident, "value": vis})
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setSelection", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "list"):
                    operations.append({"op": "set_list_selection", "target": ident, "expr": self.expr(calls[0].arguments[0])})
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setTextFilterEnabled", 1)
                        and calls[0].qualifier in (None, "") and widgets(self.page)[ident]["type"] == "list"):
                    bt, _ = parse_scalar_literal(calls[0].arguments[0])
                    if bt != "bool":
                        raise Unsupported("setTextFilterEnabled requires boolean literal")
                    self.used_list_text_filter = True
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setEnabled", 1)
                        and calls[0].qualifier in (None, "")):
                    operations.append({"op": "set_enabled", "target": ident, "expr": self.expr(calls[0].arguments[0])})
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "requestFocus", 0)
                        and calls[0].qualifier in (None, "")):
                    operations.append({"op": "request_focus", "target": ident})
                    continue
                if (len(calls) == 1 and self.plain_call(calls[0], "setText", 1)
                        and calls[0].qualifier in (None, "")):
                    operations.append({"op": "set_text", "target": ident, "expr": self.expr(calls[0].arguments[0])})
                elif (widgets(self.page)[ident]["type"] == "webview" and len(calls) == 2
                        and self.plain_call(calls[0], "getSettings", 0) and calls[0].qualifier in (None, "")
                        and isinstance(calls[1], J.MethodInvocation)):
                    if not startup or not top_level:
                        raise Unsupported("WebSettings configuration must be top-level in onCreate")
                    self._apply_web_setting(ident, calls[1])
                elif (widgets(self.page)[ident]["type"] == "webview" and len(calls) == 1
                        and self.plain_call(calls[0], "setWebViewClient", 1) and calls[0].qualifier in (None, "")):
                    if not startup or not top_level:
                        raise Unsupported("WebView.setWebViewClient must be top-level in onCreate")
                    self._validate_webview_client_arg(calls[0].arguments[0])
                elif (widgets(self.page)[ident]["type"] == "webview" and len(calls) == 1
                        and self.plain_call(calls[0], "loadUrl", 1) and calls[0].qualifier in (None, "")):
                    rel_asset = self._parse_asset_url(calls[0].arguments[0])
                    ctrl = widgets(self.page)[ident]
                    self.used_webview = True
                    if startup and top_level:
                        if "entry_asset" in ctrl:
                            raise Unsupported("Multiple startup WebView.loadUrl calls are unsupported")
                        ctrl["entry_asset"] = rel_asset
                    else:
                        operations.append({"op": "web_load", "target": ident, "asset": rel_asset})
                else:
                    raise Unsupported("Unsupported call or statement")
            for ed_name in owned_editors:
                if self.local_editors[ed_name]["edits"]:
                    raise Unsupported("Uncommitted SharedPreferences.Editor edits: " + ed_name)
            for iname in owned_intents:
                if not self.local_intents[iname].get("launched"):
                    raise Unsupported("Outgoing Intent was never launched with startActivity: " + iname)
            return self._fuse_nav_finish(operations)
        finally:
            self.local_prefs = saved_prefs
            self.local_editors = saved_editors
            self.local_intents = saved_intents
            self.local_resources = saved_resources
            self.local_arrays = saved_arrays
            self.local_scalars = saved_scalars
            self.local_decimal_formats = saved_local_dfs
            self.widget_params = saved_widget_params
            self.local_focus_listeners = saved_focus_listeners
            self.local_web_settings = saved_web_settings

    def _collect_listener_helper_calls(self, cls):
        """Record Activity helper calls made from anonymous listeners and validated inner listener classes."""
        def scan_stmts(stmts):
            for stmt in stmts or []:
                for _, inner in stmt:
                    if (isinstance(inner, J.This)
                            and inner.qualifier in {self.activity_name, self.activity_qualified}
                            and inner.selectors
                            and isinstance(inner.selectors[0], J.MethodInvocation)
                            and len(inner.selectors[0].arguments) <= 1):
                        self.listener_called_helpers.add(inner.selectors[0].member)

        for method in cls.methods:
            for stmt in method.body or []:
                for _, node in stmt:
                    if isinstance(node, J.ClassCreator) and node.body:
                        for item in node.body:
                            if isinstance(item, J.MethodDeclaration) and item.body:
                                scan_stmts(item.body)
            if self.implements_seekbar_listener and method.name == "onProgressChanged" and method.body:
                for stmt in method.body:
                    for _, node in stmt:
                        if isinstance(node, J.MethodInvocation) and node.qualifier in {None, "", "this"} and not node.arguments:
                            self.listener_called_helpers.add(node.member)
        for inner_cls in self.inner_focus_classes.values():
            for item in inner_cls.methods:
                scan_stmts(item.body)

    def _validate_inner_focus_class(self, inner):
        if ("private" not in inner.modifiers or inner.extends or not inner.implements
                or len(inner.implements) != 1 or not self.is_focus_listener_type(inner.implements[0])):
            raise Unsupported("Only private nested View.OnFocusChangeListener classes are supported: " + inner.name)
        if inner.fields or any(not isinstance(it, (J.ConstructorDeclaration, J.MethodDeclaration)) for it in inner.body):
            raise Unsupported("Nested focus listener class must not declare fields or nested types: " + inner.name)
        for ctor in inner.constructors:
            if ctor.parameters or ctor.throws or ctor.type_parameters or ctor.body:
                raise Unsupported("Nested focus listener constructor must be empty zero-arg: " + inner.name)
        names = [m.name for m in inner.methods]
        if len(names) != len(set(names)) or "onFocusChange" not in names:
            raise Unsupported("Nested focus listener requires unique methods including onFocusChange: " + inner.name)
        for m in inner.methods:
            if m.throws or m.type_parameters or "synchronized" in m.modifiers or "native" in m.modifiers or m.body is None:
                raise Unsupported("Unsupported method in nested focus listener: " + m.name)
            if m.name != "onFocusChange" and m.modifiers != {"private"}:
                raise Unsupported("Helper methods in nested focus listener must be private: " + m.name)

    def _apply_activity_constructor(self, ctor):
        if ctor.parameters or ctor.throws or ctor.type_parameters or ctor.body is None:
            raise Unsupported("Only a plain zero-arg Activity constructor is supported")
        for stmt in ctor.body:
            if not isinstance(stmt, J.StatementExpression):
                raise Unsupported("Unsupported statement in Activity constructor")
            n = stmt.expression
            if isinstance(n, J.Assignment) and n.type == "=":
                target = self.field(n.expressionl)
                if (target in self.field_types and isinstance(n.value, J.Literal) and n.value.value == "null"
                        and not n.value.prefix_operators and not n.value.postfix_operators):
                    continue
                raise Unsupported("Activity constructor assignment may only initialize widget fields to null")
            fname, calls = self.chain(n)
            if fname in self.decimal_formats and len(calls) == 1 and isinstance(calls[0], J.MethodInvocation):
                c = calls[0]
                df = self.decimal_formats[fname]
                if c.member == "setMinimumFractionDigits" and len(c.arguments) == 1:
                    val = self.const_int(c.arguments[0])
                    if not 0 <= val <= 12:
                        raise Unsupported("DecimalFormat minimum fraction digits out of range")
                    df["min_fraction_digits"] = val
                    if df["max_fraction_digits"] < val:
                        df["max_fraction_digits"] = val
                    continue
                if c.member == "setMaximumFractionDigits" and len(c.arguments) == 1:
                    val = self.const_int(c.arguments[0])
                    if not 0 <= val <= 12:
                        raise Unsupported("DecimalFormat maximum fraction digits out of range")
                    df["max_fraction_digits"] = val
                    continue
                if c.member == "setGroupingUsed" and len(c.arguments) == 1:
                    bt, bv = parse_scalar_literal(c.arguments[0])
                    if bt != "bool":
                        raise Unsupported("setGroupingUsed requires bool literal")
                    df["grouping"] = bv
                    continue
            raise Unsupported("Unsupported statement in Activity constructor")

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

    def _parse_menu_xml(self, menu_name):
        path = self.resources / "res/menu" / (menu_name + ".xml")
        if not path.exists():
            raise Unsupported("Missing menu XML resource: " + menu_name)
        root = ET.parse(path).getroot()
        if root.tag != "menu":
            raise Unsupported("Invalid menu XML root: " + root.tag)
        items = []
        seen = set()
        for child in root:
            if child.tag != "item" or len(child):
                raise Unsupported("Only flat <item> entries are supported in options menu")
            allowed_attrs = {"id", "title", "icon", "showAsAction", "orderInCategory"}
            for k in child.attrib:
                if k.removeprefix(ANDROID) not in allowed_attrs:
                    raise Unsupported("Unsupported menu item attribute: " + k.removeprefix(ANDROID))
            raw_id = child.get(ANDROID + "id", "").rsplit("/", 1)[-1]
            if not raw_id or not IDENTIFIER.fullmatch(raw_id) or raw_id in seen:
                raise Unsupported("Invalid or duplicate menu item id: " + raw_id)
            seen.add(raw_id)
            raw_title = child.get(ANDROID + "title", "")
            if raw_title.startswith("@string/"):
                key = raw_title.split("/", 1)[1]
                if key not in self.strings:
                    raise Unsupported("Missing menu item string resource: " + key)
                title = self.strings[key]
            elif raw_title.startswith("@"):
                raise Unsupported("Unsupported menu title resource: " + raw_title)
            else:
                title = raw_title
            items.append((raw_id, title))
        if not items:
            raise Unsupported("Inflated options menu must contain at least one item")
        return items

    def _translate_options_menu(self, create_m, select_m):
        if (create_m.modifiers != {"public"} or not isinstance(create_m.return_type, J.BasicType)
                or create_m.return_type.name != "boolean" or len(create_m.parameters) != 1
                or create_m.parameters[0].varargs or not self.resolves_type(create_m.parameters[0].type, "android.view.Menu")
                or create_m.throws or create_m.type_parameters or not create_m.body or len(create_m.body) != 2):
            raise Unsupported("Unsupported onCreateOptionsMenu signature or body")
        menu_param = create_m.parameters[0].name
        s0, s1 = create_m.body
        if not (isinstance(s0, J.StatementExpression) and isinstance(s1, J.ReturnStatement)
                and isinstance(s1.expression, J.Literal) and s1.expression.value == "true"):
            raise Unsupported("onCreateOptionsMenu must inflate a menu resource and return true")
        inf = s0.expression
        inflate_call = None
        if (isinstance(inf, J.MethodInvocation) and inf.qualifier in {None, "", "this"}
                and inf.member == "getMenuInflater" and not inf.arguments
                and len(inf.selectors or []) == 1 and isinstance(inf.selectors[0], J.MethodInvocation)):
            inflate_call = inf.selectors[0]
        if (inflate_call is None or inflate_call.member != "inflate" or len(inflate_call.arguments) != 2
                or inflate_call.selectors or inflate_call.type_arguments):
            raise Unsupported("onCreateOptionsMenu must call getMenuInflater().inflate(R.menu.*, menu)")
        menu_name = self.resource(inflate_call.arguments[0], "menu")
        arg1 = inflate_call.arguments[1]
        if not (isinstance(arg1, J.MemberReference) and not arg1.qualifier and not arg1.selectors and arg1.member == menu_param):
            raise Unsupported("MenuInflater.inflate must receive the menu parameter")
        menu_items = self._parse_menu_xml(menu_name)
        if select_m is None:
            raise Unsupported("Inflated options menu requires onOptionsItemSelected(MenuItem)")
        if (select_m.modifiers != {"public"} or not isinstance(select_m.return_type, J.BasicType)
                or select_m.return_type.name != "boolean" or len(select_m.parameters) != 1
                or select_m.parameters[0].varargs or not self.resolves_type(select_m.parameters[0].type, "android.view.MenuItem")
                or select_m.throws or select_m.type_parameters or not select_m.body):
            raise Unsupported("Unsupported onOptionsItemSelected signature")
        item_param = select_m.parameters[0].name
        body = list(select_m.body)
        sw = None
        if len(body) == 1 and isinstance(body[0], J.SwitchStatement):
            sw = body[0]
            cond = sw.expression
            if not (isinstance(cond, J.MethodInvocation) and cond.qualifier == item_param
                    and self.plain_call(cond, "getItemId", 0)):
                raise Unsupported("onOptionsItemSelected switch must dispatch on menuItem.getItemId()")
        elif (len(body) == 2 and isinstance(body[0], J.LocalVariableDeclaration) and isinstance(body[1], J.SwitchStatement)):
            decl = body[0]
            if (len(decl.declarators) != 1 or not (isinstance(decl.type, J.BasicType) and decl.type.name == "int")
                    or not isinstance(decl.declarators[0].initializer, J.MethodInvocation)):
                raise Unsupported("Unsupported local in onOptionsItemSelected")
            init = decl.declarators[0].initializer
            if init.qualifier != item_param or not self.plain_call(init, "getItemId", 0):
                raise Unsupported("onOptionsItemSelected local must be menuItem.getItemId()")
            sw = body[1]
            if not (isinstance(sw.expression, J.MemberReference) and not sw.expression.qualifier
                    and not sw.expression.selectors and sw.expression.member == decl.declarators[0].name):
                raise Unsupported("onOptionsItemSelected switch must dispatch on itemId local")
        else:
            raise Unsupported("onOptionsItemSelected must consist of a switch on menuItem.getItemId()")

        item_map = dict(menu_items)
        handled_ids = set()
        menu_handlers = {}
        for case in sw.cases:
            if not case.case:
                # default branch: must return super.onOptionsItemSelected(item_param);
                if (len(case.statements) != 1 or not isinstance(case.statements[0], J.ReturnStatement)
                        or not isinstance(case.statements[0].expression, J.SuperMethodInvocation)):
                    raise Unsupported("onOptionsItemSelected default case must return super.onOptionsItemSelected(item)")
                sup = case.statements[0].expression
                if (sup.member != "onOptionsItemSelected" or len(sup.arguments) != 1
                        or not (isinstance(sup.arguments[0], J.MemberReference) and not sup.arguments[0].qualifier
                                and sup.arguments[0].member == item_param)):
                    raise Unsupported("onOptionsItemSelected default case must delegate unchanged MenuItem to super")
                continue
            if len(case.case) != 1:
                raise Unsupported("Fall-through multi-label menu switch cases are unsupported")
            mid = self.resource(case.case[0], "id")
            if mid not in item_map or mid in handled_ids:
                raise Unsupported("Unknown or duplicate menu case id: " + mid)
            handled_ids.add(mid)
            cstmts = list(case.statements or [])
            if (not cstmts or not isinstance(cstmts[-1], J.ReturnStatement)
                    or not isinstance(cstmts[-1].expression, J.Literal) or cstmts[-1].expression.value != "true"):
                raise Unsupported("Each onOptionsItemSelected case must end with return true")
            self.reject_variable_use(cstmts[:-1], item_param)
            menu_handlers[mid] = self.statements(cstmts[:-1], startup=False)

        if handled_ids != set(item_map):
            raise Unsupported("Every inflated menu item must be handled in onOptionsItemSelected")

        existing_ids = set(widgets(self.page))
        menu_row_id = "options_menu"
        if menu_row_id in existing_ids:
            raise Unsupported("Layout ID collides with options_menu")
        buttons = []
        for mid, title in menu_items:
            if mid in existing_ids:
                raise Unsupported("Menu item ID collides with layout widget ID: " + mid)
            hname = "menu_" + mid
            buttons.append({"type": "button", "id": mid, "text": title, "on_click": hname})
            self.page["handlers"].append({"name": hname, "operations": menu_handlers[mid]})
            self.menu_items.append(hname)
        menu_row = {"type": "row", "id": menu_row_id, "text": "", "children": buttons}
        root_ui = self.page["ui"]
        if root_ui["type"] == "column":
            root_ui["children"].insert(0, menu_row)
        else:
            self.page["ui"] = {"type": "column", "id": "hq_menu_root", "text": "", "children": [menu_row, root_ui]}

    def _is_super_on_key_down(self, stmt, key_param, event_param):
        if isinstance(stmt, J.BlockStatement):
            if len(stmt.statements) != 1:
                return False
            stmt = stmt.statements[0]
        if not isinstance(stmt, J.ReturnStatement) or not isinstance(stmt.expression, J.SuperMethodInvocation):
            return False
        sup = stmt.expression
        if sup.member != "onKeyDown" or len(sup.arguments) != 2:
            return False
        a0, a1 = sup.arguments
        return (isinstance(a0, J.MemberReference) and not a0.qualifier and not a0.selectors and a0.member == key_param
                and isinstance(a1, J.MemberReference) and not a1.qualifier and not a1.selectors and a1.member == event_param)

    def _is_keycode_back_cmp(self, expr, key_param, op):
        if not isinstance(expr, J.BinaryOperation) or expr.operator != op:
            return False
        def is_k(n):
            return isinstance(n, J.MemberReference) and not n.qualifier and not n.selectors and n.member == key_param
        def is_back(n):
            if isinstance(n, J.Literal):
                try:
                    t, v = parse_scalar_literal(n)
                    return t == "int" and v == 4
                except Unsupported:
                    return False
            return (isinstance(n, J.MemberReference) and n.member == "KEYCODE_BACK"
                    and n.qualifier in {"KeyEvent", "android.view.KeyEvent"} and not n.selectors)
        return (is_k(expr.operandl) and is_back(expr.operandr)) or (is_k(expr.operandr) and is_back(expr.operandl))

    def _translate_on_key_down(self, method):
        if (method.modifiers != {"public"} or not isinstance(method.return_type, J.BasicType)
                or method.return_type.name != "boolean" or len(method.parameters) != 2
                or any(p.varargs or p.annotations for p in method.parameters)
                or not (isinstance(method.parameters[0].type, J.BasicType) and method.parameters[0].type.name == "int")
                or not self.resolves_type(method.parameters[1].type, "android.view.KeyEvent")
                or method.throws or method.type_parameters or not method.body):
            raise Unsupported("Unsupported onKeyDown signature")
        kparam, eparam = method.parameters[0].name, method.parameters[1].name
        body = list(method.body)
        back_stmts = None
        if (len(body) >= 2 and isinstance(body[0], J.IfStatement) and body[0].else_statement is None
                and self._is_keycode_back_cmp(body[0].condition, kparam, "!=")
                and self._is_super_on_key_down(body[0].then_statement, kparam, eparam)
                and isinstance(body[-1], J.ReturnStatement) and isinstance(body[-1].expression, J.Literal)
                and body[-1].expression.value == "true"):
            back_stmts = body[1:-1]
        elif (len(body) == 2 and isinstance(body[0], J.IfStatement) and body[0].else_statement is None
              and self._is_keycode_back_cmp(body[0].condition, kparam, "==")
              and self._is_super_on_key_down(body[1], kparam, eparam)):
            tstmts = body[0].then_statement.statements if isinstance(body[0].then_statement, J.BlockStatement) else [body[0].then_statement]
            if (tstmts and isinstance(tstmts[-1], J.ReturnStatement) and isinstance(tstmts[-1].expression, J.Literal)
                    and tstmts[-1].expression.value == "true"):
                back_stmts = tstmts[:-1]
        if back_stmts is None:
            raise Unsupported("onKeyDown only supports bounded KEYCODE_BACK (4) override delegating other keys to super")
        self.reject_variable_use(back_stmts, kparam)
        self.reject_variable_use(back_stmts, eparam)
        self.page["on_back"] = self.statements(back_stmts, startup=False)

    def _translate_on_back_pressed(self, method):
        if (method.modifiers != {"public"} or method.return_type is not None or method.parameters
                or method.throws or method.type_parameters or not method.body or len(method.body) != 1
                or not isinstance(method.body[0], J.IfStatement)):
            raise Unsupported("onBackPressed only supports bounded WebView canGoBack/goBack/super.onBackPressed pattern")
        if_stmt = method.body[0]
        if if_stmt.else_statement is None:
            raise Unsupported("onBackPressed WebView pattern requires else super.onBackPressed()")
        ident, cond_calls = self.widget_receiver(if_stmt.condition)
        if (widgets(self.page)[ident]["type"] != "webview" or len(cond_calls) != 1
                or not self.plain_call(cond_calls[0], "canGoBack", 0) or cond_calls[0].qualifier not in {None, ""}):
            raise Unsupported("onBackPressed condition must be webView.canGoBack()")
        then_stmts = if_stmt.then_statement.statements if isinstance(if_stmt.then_statement, J.BlockStatement) else [if_stmt.then_statement]
        else_stmts = if_stmt.else_statement.statements if isinstance(if_stmt.else_statement, J.BlockStatement) else [if_stmt.else_statement]
        if len(then_stmts) != 1 or not isinstance(then_stmts[0], J.StatementExpression):
            raise Unsupported("onBackPressed then branch must be a single webView.goBack() statement")
        go_id, go_calls = self.widget_receiver(then_stmts[0].expression)
        if (go_id != ident or len(go_calls) != 1
                or not self.plain_call(go_calls[0], "goBack", 0) or go_calls[0].qualifier not in {None, ""}):
            raise Unsupported("onBackPressed then branch must call goBack() on the same WebView")
        if (len(else_stmts) != 1 or not isinstance(else_stmts[0], J.StatementExpression)
                or not isinstance(else_stmts[0].expression, J.SuperMethodInvocation)):
            raise Unsupported("onBackPressed else branch must call super.onBackPressed()")
        sup = else_stmts[0].expression
        if (sup.member != "onBackPressed" or sup.arguments or sup.qualifier or sup.selectors
                or sup.prefix_operators or sup.postfix_operators):
            raise Unsupported("onBackPressed else branch must be plain super.onBackPressed()")
        if "on_back" in self.page:
            raise Unsupported("Multiple back-key overrides (onKeyDown + onBackPressed) are unsupported")
        self.page["on_back"] = [{"op": "web_go_back_or_exit", "target": ident}]

    def translate(self, java):
        tree = javalang.parse.parse(java)
        self.imports = tree.imports
        if len(tree.types) != 1 or not isinstance(tree.types[0], J.ClassDeclaration):
            raise Unsupported("Single Java class required")
        cls = tree.types[0]
        self.activity_name = cls.name
        pkg_name = tree.package.name if tree.package else self.ir["source"]["package_name"]
        self.activity_qualified = pkg_name + "." + cls.name
        if not cls.extends:
            raise Unsupported("Only direct android.app.Activity or android.app.ListActivity is supported")
        if self.resolves_type(cls.extends, "android.app.ListActivity"):
            self.is_list_activity = True
        elif not self.resolves_type(cls.extends, "android.app.Activity"):
            raise Unsupported("Only direct android.app.Activity or android.app.ListActivity is supported")
        if cls.implements:
            for iface in cls.implements:
                if self.is_listener_type(iface):
                    self.implements_click_listener = True
                elif self.is_seekbar_listener_type(iface):
                    self.implements_seekbar_listener = True
                else:
                    raise Unsupported("Only View.OnClickListener and SeekBar.OnSeekBarChangeListener interfaces are supported")
        if any(not isinstance(item, (J.FieldDeclaration, J.MethodDeclaration, J.ConstructorDeclaration, J.ClassDeclaration)) for item in cls.body):
            raise Unsupported("Initializers and unsupported members require analysis")
        for item in cls.body:
            if isinstance(item, J.ClassDeclaration):
                self._validate_inner_focus_class(item)
                if item.name in self.inner_focus_classes:
                    raise Unsupported("Duplicate nested class: " + item.name)
                self.inner_focus_classes[item.name] = item
        for field in cls.fields:
            if "static" in field.modifiers:
                if (len(field.declarators) == 1 and not field.type.dimensions and not field.declarators[0].dimensions
                        and field.declarators[0].initializer is None
                        and (self.activity_name, field.declarators[0].name) in self.shared_models):
                    continue
                if "final" not in field.modifiers or field.type.dimensions or any(d.dimensions for d in field.declarators):
                    raise Unsupported("Only static final scalar constants or validated shared model singletons are supported")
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
            if self.is_widget_or_string_set_type(field.type):
                for d in field.declarators:
                    if d.initializer is None or not self.is_hashset_creator(d.initializer):
                        raise Unsupported("Set field must be initialized with new HashSet()")
                    self.states[d.name] = "string_set"
                    self.page["state"].append({"name": d.name, "type": "string_set", "initial": []})
                continue
            if self.is_decimal_format_type(field.type):
                for d in field.declarators:
                    if d.initializer is None or not self.is_decimal_format_get_instance(d.initializer):
                        raise Unsupported("DecimalFormat field must use DecimalFormat.getInstance()")
                    self.decimal_formats[d.name] = {"min_fraction_digits": 0, "max_fraction_digits": 3, "grouping": True}
                    self.used_locale_decimal_format = True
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
        if len(cls.constructors) > 1:
            raise Unsupported("Multiple explicit Activity constructors unsupported")
        if len(cls.constructors) == 1:
            self._apply_activity_constructor(cls.constructors[0])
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
        self._collect_listener_helper_calls(cls)
        self.allow_startup_locals = True
        self.in_startup = True
        self.page["on_start"] = self.statements(startup.body, startup=True)
        self.in_startup = False
        self.allow_startup_locals = False

        if "onCreateOptionsMenu" in methods:
            om = methods["onCreateOptionsMenu"]
            if (om.modifiers == {"public"} and isinstance(om.return_type, J.BasicType) and om.return_type.name == "boolean"
                    and len(om.parameters) == 1 and not om.parameters[0].varargs
                    and self.resolves_type(om.parameters[0].type, "android.view.Menu")
                    and not om.throws and not om.type_parameters
                    and om.body and len(om.body) == 1
                    and isinstance(om.body[0], J.ReturnStatement)
                    and isinstance(om.body[0].expression, J.Literal)
                    and om.body[0].expression.value in {"true", "false"}):
                methods.pop("onCreateOptionsMenu")
                self.used_empty_options_menu = True
            else:
                methods.pop("onCreateOptionsMenu")
                select_m = methods.pop("onOptionsItemSelected", None)
                self._translate_options_menu(om, select_m)

        if "onKeyDown" in methods:
            kd = methods.pop("onKeyDown")
            self._translate_on_key_down(kd)

        if "onBackPressed" in methods:
            bp = methods.pop("onBackPressed")
            self._translate_on_back_pressed(bp)

        if self.implements_seekbar_listener:
            for noop_name in ("onStartTrackingTouch", "onStopTrackingTouch"):
                if noop_name in methods:
                    nm = methods.pop(noop_name)
                    if (nm.modifiers != {"public"} or nm.return_type is not None or len(nm.parameters) != 1
                            or not self.resolves_type(nm.parameters[0].type, "android.widget.SeekBar")
                            or nm.throws or nm.type_parameters or nm.body):
                        raise Unsupported("SeekBar tracking touch callbacks must be empty: " + noop_name)
            if "onProgressChanged" in methods:
                pc = methods.pop("onProgressChanged")
                if (pc.modifiers != {"public"} or pc.return_type is not None or len(pc.parameters) != 3
                        or any(p.varargs or p.annotations for p in pc.parameters)
                        or not self.resolves_type(pc.parameters[0].type, "android.widget.SeekBar")
                        or not (isinstance(pc.parameters[1].type, J.BasicType) and pc.parameters[1].type.name == "int")
                        or not (isinstance(pc.parameters[2].type, J.BasicType) and pc.parameters[2].type.name == "boolean")
                        or pc.throws or pc.type_parameters or pc.body is None):
                    raise Unsupported("Unsupported onProgressChanged signature")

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
            for key in ("on_click", "on_change", "on_text_changed", "on_focus_change", "on_item_click"):
                if key in node:
                    out.add(node[key])
            for child in node.get("children", []):
                out |= callbacks(child)
            return out

        required = callbacks(self.page["ui"]) - self.dynamic_handlers.keys() - set(self.menu_items)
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
        for name, (hkind, method, meta) in self.dynamic_handlers.items():
            if hkind == "picker":
                self.local_scalars = {meta: "int"}
                ops = self.statements(method.body)
                self.local_scalars = {}
                self.page["handlers"].append({"name": name, "param": meta, "param_type": "int", "operations": ops})
            elif hkind == "seekbar":
                sb_param, prog_param, user_param = (p.name for p in method.parameters)
                self.in_listener = False
                self.in_seekbar_listener = True
                self.widget_params = {sb_param: meta}
                self.local_scalars = {prog_param: "int"}
                self.expr_params = {user_param: {"kind": "literal", "value": True}}
                ops = self.statements(method.body)
                self.widget_params = {}
                self.local_scalars = {}
                self.expr_params = {}
                self.in_seekbar_listener = False
                self.in_listener = True
                self.page["handlers"].append({"name": name, "param": prog_param, "param_type": "int", "operations": ops})
            elif hkind == "list_item_click":
                self.local_scalars = {meta: "int"}
                ops = self.statements(method.body)
                self.local_scalars = {}
                self.page["handlers"].append({"name": name, "param": meta, "param_type": "int", "operations": ops})
            elif hkind == "text_watcher":
                self.widget_params = dict(meta["widget_params"])
                self.editable_params = dict(meta["editable_params"])
                ops = self.statements(method.body)
                self.widget_params = {}
                self.editable_params = {}
                self.page["handlers"].append({"name": name, "operations": ops})
            elif hkind == "focus":
                self.widget_params = dict(meta["widget_params"])
                self.local_scalars = {meta["focus_param"]: "bool"}
                self.current_inner_class = meta["inner_cls"]
                ops = self.statements(method.body)
                self.widget_params = {}
                self.local_scalars = {}
                self.current_inner_class = None
                self.page["handlers"].append({"name": name, "param": meta["focus_param"], "param_type": "bool", "operations": ops})
            else:
                self.widget_params = dict(meta["widget_params"]) if isinstance(meta, dict) else {}
                ops = self.statements(method.body)
                self.widget_params = {}
                self.page["handlers"].append({"name": name, "operations": ops})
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
        if self.used_empty_options_menu:
            self._warn_once(
                "EMPTY_OPTIONS_MENU_IGNORED",
                "Recognized empty no-op onCreateOptionsMenu(Menu) returning a boolean literal without menu inflation.",
            )
        if self.used_cosmetic_image:
            self._warn_once(
                "COSMETIC_IMAGE_IGNORED",
                "Static decorative ImageView elements without listeners or Java bindings were omitted from functional UI layout.",
            )
        if self.used_toast:
            self._warn_once(
                "TOAST_DISPLAY_APPROXIMATED",
                "Android Toast.makeText(...).show() notifications are mapped to HarmonyOS promptAction.showToast; transient toast rendering is not asserted in static layout snapshots.",
            )
        if self.used_external_view_intent:
            self._warn_once(
                "EXTERNAL_VIEW_INTENT_UNVERIFIED",
                "External http(s) ACTION_VIEW Intent is mapped to HarmonyOS ohos.want.action.viewData; live external browser launch is not verified in closed-world emulator tests.",
            )
        if self.used_list_text_filter:
            self._warn_once(
                "LIST_TEXT_FILTER_IGNORED",
                "Android ListView.setTextFilterEnabled(...) keyboard type-to-filter hint is omitted on HarmonyOS List.",
            )
        if self.used_webview:
            self._warn_once(
                "WEBVIEW_EMBEDDED_RUNTIME",
                "Migrated local assets/ WebView host to HarmonyOS @kit.ArkWeb (Web + resources/rawfile); in-page HTML/CSS/JavaScript runtime behavior executes inside ArkWeb and is not verified by the host Java IR interpreter.",
            )
        if self.used_webview_settings_approx:
            self._warn_once(
                "WEBVIEW_SETTINGS_APPROXIMATED",
                "Auxiliary Android WebSettings display/zoom/cache hints are approximated by HarmonyOS ArkWeb defaults.",
            )
        if self.used_locale_decimal_format or any(getattr(h, "used_locale_format", False) for h in self.helpers.values()):
            self._warn_once(
                "LOCALE_US_DECIMAL_FORMAT",
                "Bounded String.format(\"%.Nf\", double) / DecimalFormat uses US dot-decimal and comma-grouping formatting; locale-specific separators are not migrated.",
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
    flags = {"single_instance": False, "custom_intent_filter": False, "orientation": "unspecified"}
    orient_map = {
        "unspecified": "unspecified", "-1": "unspecified",
        "landscape": "landscape", "0": "landscape",
        "portrait": "portrait", "1": "portrait",
        "fullSensor": "auto_rotation", "10": "auto_rotation",
        "sensorLandscape": "auto_rotation_landscape", "6": "auto_rotation_landscape",
        "userLandscape": "auto_rotation_landscape", "11": "auto_rotation_landscape",
        "sensorPortrait": "auto_rotation_portrait", "7": "auto_rotation_portrait",
        "userPortrait": "auto_rotation_portrait", "12": "auto_rotation_portrait",
    }
    for attribute, defaults in (("launchMode", {"standard", "0"}),
                                ("documentLaunchMode", {"none", "0"}),
                                ("configChanges", {"", "0"}),
                                ("screenOrientation", {"unspecified", "-1"})):
        if ANDROID + attribute in activity.attrib and activity.get(ANDROID + attribute) not in defaults:
            raw_val = activity.get(ANDROID + attribute)
            if attribute == "launchMode" and not is_entry and raw_val in {"singleInstance", "3"}:
                flags["single_instance"] = True
            elif attribute == "screenOrientation" and raw_val in orient_map:
                flags["orientation"] = orient_map[raw_val]
            else:
                raise Unsupported("Activity " + attribute + " requires lifecycle migration")
    if not is_entry:
        for flt in activity.findall("intent-filter"):
            if flt.findall("data"):
                raise Unsupported("Secondary Activity <intent-filter> with <data> deep links is unsupported")
            actions = [a.get(ANDROID + "name", "") for a in flt.findall("action")]
            cats = {c.get(ANDROID + "name", "") for c in flt.findall("category")}
            if (not actions or any(a.startswith("android.intent.action.") for a in actions)
                    or cats - {"android.intent.category.DEFAULT"}):
                raise Unsupported("Unsupported secondary Activity <intent-filter>")
            flags["custom_intent_filter"] = True
    if activity.get(ANDROID + "parentActivityName"):
        raise Unsupported("Parent Activity navigation is unsupported")
    return flags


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

        # Pre-load ids and default strings for helper classes and Activity labels
        public = resources / "res/values/public.xml"
        ids = {int(e.attrib["id"], 16): (e.attrib["type"], e.attrib["name"]) for e in ET.parse(public).getroot() if "id" in e.attrib} if public.exists() else {}
        strings = {}
        values_dir = resources / "res/values"
        if values_dir.is_dir():
            for f in sorted(values_dir.glob("*.xml")):
                for e in ET.parse(f).getroot():
                    if e.tag == "string" and "name" in e.attrib:
                        strings[e.attrib["name"]] = unescape_android_xml_text("".join(e.itertext()))

        raw_app_label = app.get(ANDROID + "label", "")
        if raw_app_label.startswith("@string/"):
            app_label = strings.get(raw_app_label.split("/", 1)[1], "")
        elif raw_app_label and not raw_app_label.startswith("@"):
            app_label = raw_app_label
        else:
            app_label = ""
        if app_label and len(app_label) <= 40 and all(ord(c) >= 32 for c in app_label):
            ir["source"]["app_label"] = app_label

        declared = []
        seen_ids = set()
        page_targets = {}
        any_single_instance = False
        any_custom_intent_filter = False
        app_orientation = "unspecified"
        for elem in activities:
            is_entry = elem is entry_elem
            mflags = validate_manifest_contract(app, elem, is_entry=is_entry)
            any_single_instance = any_single_instance or mflags["single_instance"]
            any_custom_intent_filter = any_custom_intent_filter or mflags["custom_intent_filter"]
            orient = mflags["orientation"]
            if orient != "unspecified":
                if app_orientation not in {"unspecified", orient}:
                    raise Unsupported("Conflicting per-Activity screenOrientation values require per-page orientation support")
                app_orientation = orient
            qual = _resolve_activity_name(elem.attrib[ANDROID + "name"], package)
            simple = qual.rsplit(".", 1)[-1]
            if not IDENTIFIER.fullmatch(simple) or simple in seen_ids:
                raise Unsupported("Duplicate or invalid Activity simple name: " + simple)
            seen_ids.add(simple)
            src_path = decoded / "sources" / (qual.replace(".", "/") + ".java")
            title = None
            raw_label = elem.get(ANDROID + "label", "")
            raw_theme = elem.get(ANDROID + "theme", "")
            if not is_entry and raw_label and "NoTitleBar" not in raw_theme and "NoActionBar" not in raw_theme:
                if raw_label.startswith("@string/"):
                    key = raw_label.split("/", 1)[1]
                    if key in strings:
                        title = strings[key]
                elif not raw_label.startswith("@"):
                    title = raw_label
            declared.append({
                "id": simple, "activity": qual, "source": src_path, "is_entry": is_entry,
                "single_instance": mflags["single_instance"], "title": title,
            })
            page_targets[simple] = simple
            page_targets[qual] = simple

        entry_info = next(d for d in declared if d["is_entry"])
        ir["source"]["activity"] = entry_info["activity"]
        if len(declared) > 1:
            ir["source"]["activities"] = [d["activity"] for d in declared]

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
                helper = load_helper_class(java_text, entry_pkg, package, ids, strings)
                if helper.name in helpers:
                    raise Unsupported("Duplicate helper class: " + helper.name)
                helpers[helper.name] = helper
                continue
            raise Unsupported("Additional application/library classes require analysis: " + f.name)

        # Scan declared Activities for public static <StatefulModelHelper> singleton declarations
        shared_models = {}
        for d in declared:
            act_tree = javalang.parse.parse(d["source"].read_text(encoding="utf-8"))
            if len(act_tree.types) == 1 and isinstance(act_tree.types[0], J.ClassDeclaration):
                act_cls = act_tree.types[0]
                for field in act_cls.fields:
                    if ("static" in field.modifiers and "final" not in field.modifiers
                            and isinstance(field.type, J.ReferenceType) and not field.type.dimensions
                            and not field.type.arguments and len(field.declarators) == 1
                            and not field.declarators[0].dimensions and field.declarators[0].initializer is None):
                        tname = Translator.type_name(field.type).rsplit(".", 1)[-1]
                        if tname in helpers and isinstance(helpers[tname], StatefulModelHelper):
                            fname = field.declarators[0].name
                            prefix = f"{act_cls.name}_{fname}"
                            helpers[tname].ensure_bound(prefix, ir)
                            shared_models[(act_cls.name, fname)] = (prefix, helpers[tname])

        if len(declared) == 1:
            Translator(ir, resources, helpers=helpers, page_ir=ir, page_targets=page_targets, shared_models=shared_models, page_meta=declared[0]).translate(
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
                Translator(ir, resources, helpers=helpers, page_ir=p_ir, page_targets=page_targets, shared_models=shared_models, page_meta=d).translate(
                    d["source"].read_text(encoding="utf-8")
                )
                pages.append(p_ir)
            ir["entry_page"] = entry_info["id"]
            ir["pages"] = pages
            entry_page_ir = next(p for p in pages if p["id"] == entry_info["id"])
            for k in ("ui", "state", "on_start", "handlers"):
                ir[k] = entry_page_ir[k]

            # Enforce fail-closed singleInstance contract: every entry/exit of a singleInstance secondary page must replace/finish
            si_pages = {d["id"] for d in declared if d["single_instance"]}
            if si_pages:
                def _walk_navs(node, src_page):
                    if isinstance(node, dict):
                        if node.get("op") == "navigate":
                            if node["target"] in si_pages and not node.get("finish_current", False):
                                raise Unsupported("singleInstance secondary Activity must be entered via startActivity + finish()")
                            if src_page in si_pages and not node.get("finish_current", False):
                                raise Unsupported("singleInstance secondary Activity must exit via startActivity + finish() or finish()")
                        for v in node.values():
                            _walk_navs(v, src_page)
                    elif isinstance(node, list):
                        for item in node:
                            _walk_navs(item, src_page)
                for p in pages:
                    _walk_navs(p, p["id"])

        if any_single_instance:
            ir["diagnostics"].append({
                "severity": "warning",
                "code": "SINGLE_INSTANCE_SECONDARY_APPROXIMATED",
                "message": "Secondary Activity launchMode=\"singleInstance\" (verified replace-only entry/exit, no onNewIntent) is approximated via HarmonyOS single-instance router.replaceUrl.",
            })
        if any_custom_intent_filter:
            ir["diagnostics"].append({
                "severity": "warning",
                "code": "CUSTOM_INTENT_FILTER_IGNORED",
                "message": "Non-launcher custom DEFAULT <intent-filter> declarations on secondary Activities are not exported externally; internal explicit Intent navigation is migrated.",
            })

        for helper in helpers.values():
            if getattr(helper, "is_webview_client", False):
                if not getattr(helper, "used", False):
                    raise Unsupported("Unreferenced WebViewClient helper class requires analysis: " + helper.name)
                continue
            required_helper_methods = set(helper.methods) - getattr(helper, "optional_methods", set())
            if not helper.used_methods or not (required_helper_methods <= helper.used_methods):
                raise Unsupported("Unreferenced helper class or methods require analysis: " + helper.name)

        if app_orientation != "unspecified":
            ir["orientation"] = app_orientation

        all_pages_for_wv = ir["pages"] if "pages" in ir else [ir]
        webview_nodes = [
            w for p in all_pages_for_wv for w in widgets(p).values() if w["type"] == "webview"
        ]
        if webview_nodes:
            for wv in webview_nodes:
                if "entry_asset" not in wv:
                    raise Unsupported("WebView widget must load a verified local file:///android_asset/ entry URL in onCreate: " + wv["id"])
            assets_root = resources / "assets"
            if not assets_root.is_dir():
                raise Unsupported("WebView APK missing decoded resources/assets directory")
            rawfile_assets = []
            total_asset_bytes = 0
            for af in sorted(p for p in assets_root.rglob("*") if p.is_file()):
                rel = validate_asset_relpath(af.relative_to(assets_root).as_posix())
                data = af.read_bytes()
                total_asset_bytes += len(data)
                if len(rawfile_assets) >= 500 or total_asset_bytes > 50 * 1024 * 1024:
                    raise Unsupported("WebView assets/ exceeds strict rawfile budget (<=500 files, <=50 MiB)")
                rawfile_assets.append({
                    "path": rel,
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                })
            ir["rawfile_assets"] = rawfile_assets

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
