"""Conservative APK-only frontend using JADX and a bounded Java AST translator.

No package-name templates, original source lookup, or AI-generated fallback.
Unsupported behavior fails closed. Decompiled code is evidence, not original code.
"""
from pathlib import Path
from copy import copy
from tempfile import TemporaryDirectory
import hashlib
import json
import math
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET
import javalang
from javalang import tree as J
from .semantics import Unsupported, validate_ir, widgets, IDENTIFIER

ANDROID = "{http://schemas.android.com/apk/res/android}"
ROOT = Path(__file__).resolve().parents[2]


def error(code, message, location=None):
    d = {"severity": "error", "code": code, "message": message}
    if location: d["location"] = str(location)
    return d


def empty_ir(sha):
    return {"schema_version": "0.1", "source": {"sha256": sha}, "status": "blocked",
            "ui": {"type": "column", "id": "root", "children": []},
            "state": [], "on_start": [], "handlers": [], "diagnostics": []}


class Translator:
    def __init__(self, ir, resources):
        self.ir = ir
        self.resources = resources
        self.bindings = {}
        self.states = {}
        self.field_types = {}
        self.local_bindings = {}
        self.allow_startup_locals = False
        self.in_listener = False
        self.dynamic_handlers = {}
        self.methods = {}
        self.used_methods = set()
        self.helper_stack = []
        self.synthetic_accessors = {}
        self.implements_click_listener = False
        self.layout_seen = False
        self.ids = {}
        public = resources / "res/values/public.xml"
        if public.exists():
            self.ids = {int(e.attrib["id"], 16): (e.attrib["type"], e.attrib["name"]) for e in ET.parse(public).getroot() if "id" in e.attrib}
        self.strings = {}
        for f in (resources / "res/values").glob("*.xml"):
            for e in ET.parse(f).getroot():
                if e.tag == "string": self.strings[e.attrib["name"]] = "".join(e.itertext())

    def resource(self, node, expected):
        if (getattr(node, "prefix_operators", None) or getattr(node, "postfix_operators", None)
                or getattr(node, "selectors", None)):
            raise Unsupported("Resource references must not have operators or selectors")
        if isinstance(node, J.MemberReference) and node.qualifier in {"R." + expected, self.ir["source"]["package_name"] + ".R." + expected}:
            return node.member
        if isinstance(node, J.Literal):
            value = int(node.value, 0)
            t, name = self.ids.get(value, (None, None))
            if t == expected: return name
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

    def widget_type(self, reference):
        for name in ("TextView", "EditText", "Button"):
            if self.resolves_type(reference, "android.widget." + name):
                return name
        raise Unsupported("Widget type must resolve to android.widget.TextView/EditText/Button")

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
        controls = widgets(self.ir)
        allowed = {"TextView": {"text", "button", "input"}, "EditText": {"input"}, "Button": {"button"}}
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
        if (widgets(self.ir)[ident]["type"] != "input" or len(calls) != 2
                or not self.plain_call(calls[0], "getText", 0)
                or not self.plain_call(calls[1], "toString", 0)
                or any(call.qualifier not in (None, "") for call in calls)):
            raise Unsupported("Only input getText().toString() expressions are supported")
        return {"kind": "input", "id": ident}

    def layout(self, name):
        path = self.resources / "res/layout" / (name + ".xml")
        if not path.exists(): raise Unsupported("Missing default XML layout")
        all_ids = set()
        def visit(e, position="root"):
            types = {"LinearLayout": "column", "TableLayout": "column", "TableRow": "row",
                     "TextView": "text", "EditText": "input", "Button": "button"}
            if e.tag not in types: raise Unsupported("Unsupported layout widget: " + e.tag)
            t = types[e.tag]
            if e.tag == "LinearLayout" and e.get(ANDROID + "orientation", "horizontal") == "horizontal": t = "row"
            ident = e.get(ANDROID + "id", "").rsplit("/", 1)[-1] or position
            if not IDENTIFIER.fullmatch(ident) or ident in all_ids: raise Unsupported("Invalid/duplicate resource ID")
            all_ids.add(ident)
            text = e.get(ANDROID + "text", "")
            if text.startswith("@string/"):
                key = text.split("/", 1)[1]
                if key not in self.strings: raise Unsupported("Missing string resource")
                text = self.strings[key]
            elif text.startswith("@"): raise Unsupported("Unsupported text resource")
            result = {"type": t, "id": ident, "text": text}
            allowed = {"id", "orientation", "layout_width", "layout_height", "text", "onClick"}
            cosmetic = {"padding", "paddingTop", "paddingBottom", "paddingLeft", "paddingRight",
                        "layout_weight", "textColor", "textSize", "baselineAligned"}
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
                    if e.attrib[key] != "1": raise Unsupported("Table cell spans require grid layout support")
                elif short not in allowed | cosmetic:
                    raise Unsupported("Unsupported layout attribute: " + short)
            if e.tag == "TableLayout" and any(child.tag != "TableRow" for child in e):
                raise Unsupported("Only TableLayout rows without spanning are supported")
            if ANDROID + "onClick" in e.attrib:
                if t != "button": raise Unsupported("Only Button XML click events are supported")
                result["on_click"] = e.attrib[ANDROID + "onClick"]
            if t in {"column", "row"}:
                result["children"] = [visit(child, f"{ident}_{i}") for i, child in enumerate(e)]
            elif len(e): raise Unsupported("Leaf widget has children")
            return result
        self.ir["ui"] = visit(ET.parse(path).getroot())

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
            if first.member not in self.states and first.member not in self.field_types:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            return n.selectors[0].member, list(n.selectors[1:])
        if isinstance(n, J.MemberReference) and n.qualifier in {None, "", "this"}:
            if self.in_listener and n.qualifier == "this":
                raise Unsupported("Anonymous listener this is not the Activity")
            if n.qualifier == "this" and n.member not in self.states and n.member not in self.field_types:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            return n.member, list(n.selectors or [])
        if isinstance(n, J.MethodInvocation) and n.qualifier:
            if self.in_listener and (n.qualifier == "this" or n.qualifier.startswith("this.")):
                raise Unsupported("Anonymous listener this is not the Activity")
            if n.qualifier.startswith("this.") and n.qualifier[5:] not in self.field_types:
                raise Unsupported("Explicit Activity this cannot refer to a startup local")
            call = copy(n)
            call.qualifier = ""
            call.selectors = []
            return n.qualifier.removeprefix("this."), [call, *(n.selectors or [])]
        raise Unsupported("Unsupported field/call receiver")

    def field(self, node):
        name, calls = self.chain(node)
        if calls: raise Unsupported("Not a plain field")
        return name

    def expr(self, n):
        if getattr(n, "postfix_operators", None): raise Unsupported("Side effects in expressions are unsupported")
        if isinstance(n, J.Cast):
            result = self.input_expression(n)
        elif isinstance(n, J.Literal):
            value = n.value
            if value.startswith('"'): value = json.loads(value)
            elif value in {"true", "false"}: value = value == "true"
            else:
                if value.lower().endswith(("l", "f")): raise Unsupported("long/float literals are unsupported")
                if "." in value or "e" in value.lower() and not value.lower().startswith("0x") or value.lower().endswith("d"):
                    value = float(value.rstrip("dD").replace("_", ""))
                    if not math.isfinite(value): raise Unsupported("Nonfinite floating literals are unsupported")
                else:
                    value = int(value.replace("_", ""), 0) if value.startswith(("0x", "0X", "0b", "0B")) else int(value)
                # Java permits -2147483648 only with its unary minus.
                if type(value) is int and value == 2**31 and getattr(n, "prefix_operators", []) == ["-"]:
                    return {"kind": "literal", "value": -(2**31)}
            result = {"kind": "literal", "value": value}
        elif isinstance(n, J.BinaryOperation):
            result = {"kind": "binary", "operator": n.operator, "left": self.expr(n.operandl), "right": self.expr(n.operandr)}
        elif isinstance(n, J.MethodInvocation) and n.qualifier == "String" and n.member == "valueOf" and len(n.arguments) == 1 and not n.selectors:
            result = {"kind": "to_string", "expr": self.expr(n.arguments[0])}
        elif isinstance(n, J.MethodInvocation) and n.qualifier == "Integer" and n.member == "parseInt" and len(n.arguments) == 1 and not n.selectors:
            result = {"kind": "parse_int", "expr": self.expr(n.arguments[0])}
        elif (isinstance(n, J.MethodInvocation) and n.qualifier in {"Double", "java.lang.Double"}
              and self.plain_call(n, "parseDouble", 1) and self.java_lang_name("Double")):
            source = self.expr(n.arguments[0])
            if (source.get("kind") != "input"
                    or widgets(self.ir)[source["id"]].get("input_filter") != "digits"):
                raise Unsupported("Double.parseDouble requires a direct inputType=number digit input")
            result = {"kind": "parse_double", "expr": source}
        else:
            name, calls = self.chain(n)
            if not calls and name in self.states:
                result = {"kind": "state", "name": name}
            elif name in self.bindings or (self.allow_startup_locals and name in self.local_bindings):
                result = self.input_expression(n)
            else: raise Unsupported("Unknown expression or call: " + name)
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
        allowed = {"TextView": {"text", "button", "input"}, "EditText": {"input"}, "Button": {"button"}}
        if widgets(self.ir)[ident]["type"] not in allowed[declared]:
            raise Unsupported("findViewById declaration does not match layout widget")
        return ident

    def is_listener_type(self, reference):
        name = self.type_name(reference)
        if name == "View.OnClickListener":
            return self.resolves_type(J.ReferenceType(name="View"), "android.view.View")
        return self.resolves_type(reference, "android.view.View.OnClickListener")

    def register_listener(self, ident, creator):
        control = widgets(self.ir)[ident]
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
        for statement in method.body:
            for _, node in statement:
                qualifier = getattr(node, "qualifier", None)
                if ((isinstance(node, J.MemberReference) and node.member == parameter and not qualifier)
                        or qualifier == parameter or (isinstance(qualifier, str) and qualifier.startswith(parameter + "."))):
                    raise Unsupported("Callback View parameter use is unsupported")
        index = len(self.dynamic_handlers)
        name = "hq_listener_" + str(index)
        while name in self.application_methods or name in self.dynamic_handlers:
            index += 1
            name = "hq_listener_" + str(index)
        self.dynamic_handlers[name] = method
        control["on_click"] = name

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
            if self.in_listener and node.qualifier == "this": return None
            return node
        if (isinstance(node, J.This) and self.activity_this(node.qualifier)
                and not node.prefix_operators and not node.postfix_operators
                and len(node.selectors or []) == 1 and isinstance(node.selectors[0], J.MethodInvocation)):
            call = node.selectors[0]
            if call.qualifier in {None, ""}: return call
        return None

    def expand_helper(self, call):
        method = self.methods[call.member]
        if (not self.plain_call(call, call.member, 0) or method.modifiers != {"private"}
                or method.return_type is not None or method.parameters or method.type_parameters
                or method.throws or method.body is None):
            raise Unsupported("Only private zero-argument void helpers can be expanded")
        if call.member in self.helper_stack or len(self.helper_stack) >= 10:
            raise Unsupported("Recursive or deep helper calls are unsupported")
        self.used_methods.add(call.member)
        self.helper_stack.append(call.member)
        listener, locals_allowed = self.in_listener, self.allow_startup_locals
        self.in_listener, self.allow_startup_locals = False, False
        try:
            return self.statements(method.body)
        finally:
            self.in_listener, self.allow_startup_locals = listener, locals_allowed
            self.helper_stack.pop()

    def reject_variable_use(self, statements, name):
        for statement in statements or []:
            for _, node in statement:
                qualifier = getattr(node, "qualifier", None)
                if ((isinstance(node, J.MemberReference) and node.member == name and not qualifier)
                        or qualifier == name or (isinstance(qualifier, str) and qualifier.startswith(name + "."))):
                    raise Unsupported("Unsupported callback/catch variable use: " + name)

    def statements(self, statements, startup=False, top_level=True):
        operations = []
        for statement in statements or []:
            if isinstance(statement, J.BlockStatement):
                operations.extend(self.statements(statement.statements, startup, top_level=False))
                continue
            if isinstance(statement, J.LocalVariableDeclaration):
                if not startup or not top_level or statement.modifiers - {"final"} or statement.annotations:
                    raise Unsupported("Only top-level onCreate widget locals are supported")
                declared = self.widget_type(statement.type)
                for declaration in statement.declarators:
                    name = declaration.name
                    if (declaration.dimensions or declaration.initializer is None
                            or name in self.states or name in self.field_types or name in self.local_bindings
                            or name == self.startup_parameter):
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
                        or parameter.name in self.local_bindings):
                    raise Unsupported("Only an unused, unshadowed java.lang.Exception catch is supported")
                self.reject_variable_use(caught.block, parameter.name)
                operations.append({"op": "try", "body": self.statements(statement.block),
                                   "catch": self.statements(caught.block)})
                continue
            if isinstance(statement, J.IfStatement):
                def body(s): return s.statements if isinstance(s, J.BlockStatement) else [s]
                operations.append({"op": "if", "condition": self.expr(statement.condition),
                                   "then": self.statements(body(statement.then_statement)),
                                   "else": self.statements(body(statement.else_statement)) if statement.else_statement else []})
                continue
            if isinstance(statement, J.ReturnStatement) and statement.expression is None:
                raise Unsupported("Early returns are unsupported")
            if not isinstance(statement, J.StatementExpression): raise Unsupported("Unsupported Java statement: " + type(statement).__name__)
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
            if not startup and call is not None and call.member in self.methods:
                operations.extend(self.expand_helper(call))
                continue
            if startup and isinstance(n, J.SuperMethodInvocation) and n.member == "onCreate" and len(n.arguments) == 1 and isinstance(n.arguments[0], J.MemberReference) and n.arguments[0].member == self.startup_parameter and not n.arguments[0].qualifier and not n.arguments[0].selectors:
                continue
            if startup and isinstance(n, J.MethodInvocation) and n.member == "setContentView" and n.qualifier in {None, "", "this"} and len(n.arguments) == 1:
                if self.layout_seen: raise Unsupported("Multiple setContentView calls require lifecycle analysis")
                self.layout(self.resource(n.arguments[0], "layout"))
                self.layout_seen = True
                continue
            if isinstance(n, J.Assignment):
                target = self.field(n.expressionl)
                if startup and target in self.field_types and n.type == "=":
                    if target in self.bindings:
                        raise Unsupported("Widget field rebinding requires alias/lifecycle analysis")
                    self.bindings[target] = self.bind_widget(n.value, self.field_types[target])
                    continue
                if target not in self.states: raise Unsupported("Unknown state assignment: " + target)
                expression = self.expr(n.value)
                if n.type != "=":
                    if n.type not in {"+=", "-=", "*=", "/=", "%="}: raise Unsupported("Unsupported assignment operator")
                    expression = {"kind": "binary", "operator": n.type[0], "left": {"kind": "state", "name": target}, "right": expression}
                operations.append({"op": "assign", "target": target, "expr": expression})
                continue
            if (getattr(n, "postfix_operators", []) or getattr(n, "prefix_operators", [])) in (["++"], ["--"]):
                name = self.field(n)
                op = "+" if (getattr(n, "postfix_operators", []) or n.prefix_operators) == ["++"] else "-"
                operations.append({"op": "assign", "target": name, "expr": {"kind": "binary", "operator": op, "left": {"kind": "state", "name": name}, "right": {"kind": "literal", "value": 1}}})
                continue
            ident, calls = self.widget_receiver(n)
            if (len(calls) == 1 and self.plain_call(calls[0], "setOnClickListener", 1)
                    and calls[0].qualifier in (None, "")):
                if not startup or not top_level:
                    raise Unsupported("Listener registration must be top-level in onCreate")
                self.register_listener(ident, calls[0].arguments[0])
                continue
            if (len(calls) == 1 and self.plain_call(calls[0], "setText", 1)
                    and calls[0].qualifier in (None, "")):
                operations.append({"op": "set_text", "target": ident, "expr": self.expr(calls[0].arguments[0])})
            else: raise Unsupported("Unsupported call or statement")
        return operations

    def translate(self, java):
        tree = javalang.parse.parse(java)
        self.imports = tree.imports
        if len(tree.types) != 1 or not isinstance(tree.types[0], J.ClassDeclaration): raise Unsupported("Single Java class required")
        cls = tree.types[0]
        self.activity_name = cls.name
        self.activity_qualified = self.ir["source"]["package_name"] + "." + cls.name
        if not cls.extends or not self.resolves_type(cls.extends, "android.app.Activity"): raise Unsupported("Only direct android.app.Activity is supported")
        if cls.implements:
            if len(cls.implements) != 1 or not self.is_listener_type(cls.implements[0]):
                raise Unsupported("Only the bounded View.OnClickListener interface is supported")
            self.implements_click_listener = True
        if any(not isinstance(item, (J.FieldDeclaration, J.MethodDeclaration)) for item in cls.body):
            raise Unsupported("Initializers, constructors and nested classes require analysis")
        for field in cls.fields:
            if "static" in field.modifiers: raise Unsupported("Static fields unsupported")
            if field.type.dimensions or any(d.dimensions for d in field.declarators): raise Unsupported("Array fields unsupported")
            typ = field.type.name
            if typ in {"int", "String"}:
                for d in field.declarators:
                    self.states[d.name] = "int" if typ == "int" else "string"
                    if d.initializer is None:
                        if typ == "String": raise Unsupported("Null String state unsupported")
                        initial = 0
                    else:
                        exp = self.expr(d.initializer)
                        if exp["kind"] == "unary" and exp["operator"] == "-" and exp["operand"]["kind"] == "literal":
                            exp = {"kind": "literal", "value": -exp["operand"]["value"]}
                        if exp["kind"] != "literal": raise Unsupported("Nonliteral field initializer")
                        initial = exp["value"]
                    self.ir["state"].append({"name": d.name, "type": self.states[d.name], "initial": initial})
            elif any(d.initializer is not None for d in field.declarators):
                raise Unsupported("Widget field initializers require lifecycle analysis")
            else:
                typ = self.widget_type(field.type)
                for d in field.declarators: self.field_types[d.name] = typ
        if cls.constructors: raise Unsupported("Explicit constructors unsupported")
        methods = {m.name: m for m in cls.methods}
        self.application_methods = set(methods)
        if len(methods) != len(cls.methods): raise Unsupported("Overloaded callbacks unsupported")
        self.methods = methods
        for method in cls.methods:
            bridge = self.recognize_update_bridge(method)
            if bridge is not None:
                self.synthetic_accessors[method.name] = bridge
        if "onCreate" not in methods: raise Unsupported("No onCreate")
        startup = methods.pop("onCreate")
        if (startup.return_type is not None or len(startup.parameters) != 1
                or startup.parameters[0].varargs
                or not self.resolves_type(startup.parameters[0].type, "android.os.Bundle")
                or startup.modifiers not in ({"public"}, {"protected"})):
            raise Unsupported("Unsupported onCreate signature")
        self.startup_parameter = startup.parameters[0].name
        if self.startup_parameter in self.states or self.startup_parameter in self.field_types:
            raise Unsupported("Startup parameter shadowing requires symbol resolution")
        self.check_startup_super(startup.body)
        self.allow_startup_locals = True
        self.ir["on_start"] = self.statements(startup.body, startup=True)
        self.allow_startup_locals = False
        def callbacks(node):
            out = {node["on_click"]} if "on_click" in node else set()
            for child in node.get("children", []): out |= callbacks(child)
            return out
        required = callbacks(self.ir["ui"]) - self.dynamic_handlers.keys()
        if not required <= methods.keys(): raise Unsupported("Missing click handler method")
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
            self.ir["handlers"].append({"name": name, "operations": self.statements(method.body)})
        self.in_listener = True
        self.allow_startup_locals = True
        for name, method in self.dynamic_handlers.items():
            self.ir["handlers"].append({"name": name, "operations": self.statements(method.body)})
        self.in_listener = False
        self.allow_startup_locals = False
        if set(methods) != required | self.used_methods:
            raise Unsupported("Unknown/unreferenced application methods or missing handlers")

    def check_startup_super(self, statements):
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
                 if isinstance(node, J.SuperMethodInvocation) and node.member == "onCreate"]
        if (len(calls) != 1 or not isinstance(first, J.SuperMethodInvocation)
                or first is not calls[0] or first.qualifier or first.selectors
                or first.prefix_operators or first.postfix_operators or len(first.arguments) != 1):
            raise Unsupported("onCreate requires exactly one first, unconditional super.onCreate call")
        argument = first.arguments[0]
        if (not isinstance(argument, J.MemberReference) or argument.member != self.startup_parameter
                or argument.qualifier or argument.selectors or argument.prefix_operators
                or argument.postfix_operators):
            raise Unsupported("super.onCreate must receive the unchanged startup parameter")


def validate_manifest_contract(app, activity):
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
    if activity.get(ANDROID + "exported", "true") != "true":
        raise Unsupported("Nonexported or resource-dependent Activity cannot become a public entry")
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


def analyze_decoded(decoded, sha="test-only"):
    decoded = Path(decoded)
    ir = empty_ir(sha)
    try:
        resources = decoded / "resources"
        manifest = ET.parse(resources / "AndroidManifest.xml").getroot()
        package = manifest.attrib["package"]
        ir["source"]["package_name"] = package
        for tag in ["uses-permission", "uses-permission-sdk-23"]:
            if manifest.findall(tag): raise Unsupported("Permissions outside initial subset")
        app = manifest.find("application")
        if app is None: raise Unsupported("No application")
        components = [f"{tag.capitalize()} {node.get(ANDROID + 'name', '')}".strip()
                      for tag in ("service", "receiver", "provider", "activity-alias")
                      for node in app.findall(tag)]
        if components:
            raise Unsupported("Unsupported manifest components: " + ", ".join(components))
        if app.get(ANDROID + "name"): raise Unsupported("Custom Application lifecycle unsupported")
        activities = app.findall("activity")
        if len(activities) != 1: raise Unsupported("Exactly one Activity supported")
        validate_manifest_contract(app, activities[0])
        activity = activities[0].attrib[ANDROID + "name"]
        if activity.startswith("."): activity = package + activity
        elif "." not in activity: activity = package + "." + activity
        ir["source"]["activity"] = activity
        source = decoded / "sources" / (activity.replace(".", "/") + ".java")
        allowed_source = {source.resolve()}
        for f in (decoded / "sources").rglob("*.java"):
            if f.resolve() not in allowed_source and f.name != "R.java":
                raise Unsupported("Additional application/library classes require analysis: " + f.name)
        Translator(ir, resources).translate(source.read_text(encoding="utf-8"))
        ir["status"] = "supported"
        validate_ir(ir)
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
            if any(n.startswith("/") or ":" in n or ".." in n.split("/") for n in names): raise Unsupported("Unsafe APK paths")
            if "classes.dex" not in names or "AndroidManifest.xml" not in names: raise Unsupported("APK missing manifest or DEX")
            if any(n.startswith("lib/") and n.endswith(".so") for n in names): raise Unsupported("JNI/native libraries unsupported")
            if any(re.fullmatch(r"classes(?:[2-9]|[1-9][0-9]+)\.dex", n) for n in names): raise Unsupported("Multidex unsupported")
            if not z.read("classes.dex").startswith(b"dex\n"): raise Unsupported("Invalid DEX header")
        java = shutil.which("java")
        if not java: raise Unsupported("Java runtime not found")
        jar = Path(jadx_path) if jadx_path else next((ROOT / "tools/jadx/lib").glob("jadx-*-all.jar"), None)
        if not jar or not jar.is_file(): raise Unsupported("JADX jar missing; run scripts/bootstrap_tools.py")
        temp_parent = Path(work_dir) if work_dir else ROOT / "tools/work"
        temp_parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="hq-decode-", dir=temp_parent) as temp:
            command = [java, "-Xmx1024m", "-cp", str(jar.resolve()), "jadx.cli.JadxCLI", "--no-debug-info", "--threads-count", "2", "-d", temp, str(apk)]
            process = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            if process.returncode: raise Unsupported("JADX failed: " + (process.stderr + process.stdout)[-1500:])
            ir = analyze_decoded(temp, sha)
            ir["source"]["frontend"] = jar.name + " + javalang-0.13.0; APK-only"
    except (Unsupported, zipfile.BadZipFile, subprocess.TimeoutExpired, OSError) as exc:
        ir["diagnostics"].append(error("APK_FRONTEND_BLOCKED", str(exc)))
    return ir
