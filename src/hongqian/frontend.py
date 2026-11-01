"""Conservative APK-only frontend using JADX and a bounded Java AST translator.

No package-name templates, original source lookup, or AI-generated fallback.
Unsupported behavior fails closed. Decompiled code is evidence, not original code.
"""
from pathlib import Path
from copy import copy
from tempfile import TemporaryDirectory
import hashlib
import json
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
            if (lookup.qualifier or lookup.prefix_operators or lookup.postfix_operators
                    or len(lookup.selectors or []) != 1):
                raise Unsupported("Unsupported findViewById receiver")
            lookup = lookup.selectors[0]
        if (not self.plain_call(lookup, "findViewById", 1)
                or lookup.qualifier not in (None, "", "this")):
            raise Unsupported("Only direct findViewById widget lookup is supported")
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
        if name not in self.bindings:
            raise Unsupported("Unknown widget receiver: " + name)
        return self.bindings[name], calls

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
            types = {"LinearLayout": "column", "TextView": "text", "EditText": "input", "Button": "button"}
            if e.tag not in types: raise Unsupported("Unsupported layout widget: " + e.tag)
            t = types[e.tag]
            if t == "column" and e.get(ANDROID + "orientation", "horizontal") == "horizontal": t = "row"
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
            for key in e.attrib:
                short = key.removeprefix(ANDROID)
                if short not in allowed:
                    raise Unsupported("Unsupported layout attribute: " + short)
            if ANDROID + "onClick" in e.attrib:
                if t != "button": raise Unsupported("Only Button XML click events are supported")
                result["on_click"] = e.attrib[ANDROID + "onClick"]
            if t in {"column", "row"}:
                result["children"] = [visit(child, f"{ident}_{i}") for i, child in enumerate(e)]
            elif len(e): raise Unsupported("Leaf widget has children")
            return result
        self.ir["ui"] = visit(ET.parse(path).getroot())

    @staticmethod
    def chain(n):
        if isinstance(n, J.This) and not n.qualifier and n.selectors and isinstance(n.selectors[0], J.MemberReference):
            return n.selectors[0].member, list(n.selectors[1:])
        if isinstance(n, J.MemberReference) and n.qualifier in {None, "", "this"}:
            return n.member, list(n.selectors or [])
        if isinstance(n, J.MethodInvocation) and n.qualifier:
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
                if value.lower().endswith(("l", "f", "d")) or "." in value: raise Unsupported("Only int32 literals supported")
                value = int(value.replace("_", ""), 0) if value.startswith(("0x", "0X", "0b", "0B")) else int(value)
                # Java permits -2147483648 only with its unary minus.
                if value == 2**31 and getattr(n, "prefix_operators", []) == ["-"]:
                    return {"kind": "literal", "value": -(2**31)}
            result = {"kind": "literal", "value": value}
        elif isinstance(n, J.BinaryOperation):
            result = {"kind": "binary", "operator": n.operator, "left": self.expr(n.operandl), "right": self.expr(n.operandr)}
        elif isinstance(n, J.MethodInvocation) and n.qualifier == "String" and n.member == "valueOf" and len(n.arguments) == 1 and not n.selectors:
            result = {"kind": "to_string", "expr": self.expr(n.arguments[0])}
        elif isinstance(n, J.MethodInvocation) and n.qualifier == "Integer" and n.member == "parseInt" and len(n.arguments) == 1 and not n.selectors:
            result = {"kind": "parse_int", "expr": self.expr(n.arguments[0])}
        else:
            name, calls = self.chain(n)
            if not calls and name in self.states:
                result = {"kind": "state", "name": name}
            elif name in self.bindings:
                result = self.input_expression(n)
            else: raise Unsupported("Unknown expression or call: " + name)
        for op in reversed(getattr(n, "prefix_operators", []) or []):
            result = {"kind": "unary", "operator": op, "operand": result}
        return result

    def statements(self, statements, startup=False):
        operations = []
        for statement in statements or []:
            if isinstance(statement, J.BlockStatement):
                operations.extend(self.statements(statement.statements, startup))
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
                    declared = self.field_types[target]
                    value = n.value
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
                    self.bindings[target] = ident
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
        if not cls.extends or not self.resolves_type(cls.extends, "android.app.Activity"): raise Unsupported("Only direct android.app.Activity is supported")
        if cls.implements: raise Unsupported("Interface callbacks are unsupported")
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
        if len(methods) != len(cls.methods): raise Unsupported("Overloaded callbacks unsupported")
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
        self.ir["on_start"] = self.statements(startup.body, startup=True)
        def callbacks(node):
            out = {node["on_click"]} if "on_click" in node else set()
            for child in node.get("children", []): out |= callbacks(child)
            return out
        required = callbacks(self.ir["ui"])
        if set(methods) != required: raise Unsupported("Unknown/unreferenced application methods or missing handlers")
        for name in sorted(required):
            method = methods[name]
            if (method.return_type is not None or len(method.parameters) != 1
                    or method.parameters[0].varargs
                    or not self.resolves_type(method.parameters[0].type, "android.view.View")
                    or method.modifiers != {"public"}):
                raise Unsupported("XML click handler must be public void method(View)")
            if method.parameters[0].name in self.states or method.parameters[0].name in self.bindings:
                raise Unsupported("Parameter shadowing requires symbol resolution")
            self.ir["handlers"].append({"name": name, "operations": self.statements(method.body)})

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
        if any(app.find(tag) is not None for tag in ["service", "receiver", "provider", "activity-alias"]):
            raise Unsupported("Service/receiver/provider/alias requires runtime migration")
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
