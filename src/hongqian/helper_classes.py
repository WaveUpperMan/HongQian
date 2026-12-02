"""Bounded, fail-closed translator for BuildConfig and pure static helper classes.

Only same-package constant-only BuildConfig classes and stateless static utility
classes with constant arrays and bounded scalar/StringBuilder logic are accepted.
Anything else blocks conversion.
"""
from copy import copy
import json
import math
import re
import javalang
from javalang import tree as J
from .semantics import Unsupported


def parse_scalar_literal(node):
    """Parse a constant Java scalar literal (with optional unary minus) into (ir_type, value)."""
    if getattr(node, "postfix_operators", None) or getattr(node, "selectors", None):
        raise Unsupported("Constant literal must not have postfix operators or selectors")
    prefixes = list(getattr(node, "prefix_operators", None) or [])
    if not isinstance(node, J.Literal):
        raise Unsupported("Expected scalar literal constant")
    raw = node.value
    if raw.startswith('"'):
        if prefixes:
            raise Unsupported("String literal must not have prefix operators")
        return "string", json.loads(raw)
    if raw in {"true", "false"}:
        val = raw == "true"
        for op in reversed(prefixes):
            if op != "!":
                raise Unsupported("Unsupported boolean prefix operator")
            val = not val
        return "bool", val
    if raw == "null":
        raise Unsupported("Null literal constant is unsupported")
    if raw.lower().endswith("f"):
        raise Unsupported("float literals are unsupported")
    if raw.lower().endswith("l"):
        digits = raw[:-1].replace("_", "")
        val = int(digits, 0) if digits.startswith(("0x", "0X", "0b", "0B")) else int(digits)
        if prefixes == ["-"]:
            val = -val
        elif prefixes:
            raise Unsupported("Unsupported long literal prefix")
        if not (-(2**63) <= val < 2**63):
            raise Unsupported("long literal out of int64 range")
        return "long", val
    if "." in raw or ("e" in raw.lower() and not raw.lower().startswith("0x")) or raw.lower().endswith("d"):
        val = float(raw.rstrip("dD").replace("_", ""))
        if prefixes == ["-"]:
            val = -val
        elif prefixes:
            raise Unsupported("Unsupported double literal prefix")
        if not math.isfinite(val):
            raise Unsupported("Nonfinite double literal is unsupported")
        return "double", val
    digits = raw.replace("_", "")
    val = int(digits, 0) if digits.startswith(("0x", "0X", "0b", "0B")) else int(digits)
    if prefixes == ["-"]:
        val = -val
    elif prefixes:
        raise Unsupported("Unsupported int literal prefix")
    if not (-(2**31) <= val < 2**31):
        raise Unsupported("int literal out of int32 range")
    return "int", val


def validate_build_config(java_text, expected_package):
    """Accept BuildConfig.java only when it is pure compile-time literal constants."""
    tree = javalang.parse.parse(java_text)
    pkg = tree.package.name if tree.package else ""
    if pkg != expected_package:
        raise Unsupported("BuildConfig package mismatch: " + pkg)
    if len(tree.types) != 1 or not isinstance(tree.types[0], J.ClassDeclaration):
        raise Unsupported("BuildConfig must contain a single class")
    cls = tree.types[0]
    if cls.name != "BuildConfig" or cls.extends or cls.implements or cls.constructors or cls.methods:
        raise Unsupported("BuildConfig must be a plain constant-only class")
    if any(not isinstance(item, J.FieldDeclaration) for item in cls.body):
        raise Unsupported("BuildConfig contains non-field members")
    for field in cls.fields:
        if not {"public", "static", "final"} <= field.modifiers:
            raise Unsupported("BuildConfig fields must be public static final")
        if field.type.dimensions or any(d.dimensions for d in field.declarators):
            raise Unsupported("BuildConfig array fields are unsupported")
        for d in field.declarators:
            if d.initializer is None:
                raise Unsupported("BuildConfig constant requires initializer")
            parse_scalar_literal(d.initializer)


class PureStaticHelper:
    """Validated same-package stateless static utility class."""

    def __init__(self, java_text, expected_package, package_name, ids, strings):
        self.package_name = package_name
        self.ids = ids
        self.strings = strings
        tree = javalang.parse.parse(java_text)
        pkg = tree.package.name if tree.package else ""
        if pkg != expected_package:
            raise Unsupported("Helper class must belong to application package: " + pkg)
        if len(tree.types) != 1 or not isinstance(tree.types[0], J.ClassDeclaration):
            raise Unsupported("Helper file must contain one class")
        cls = tree.types[0]
        if cls.extends or cls.implements or cls.constructors:
            raise Unsupported("Helper class must not extend/implement or declare constructors: " + cls.name)
        if any(not isinstance(item, (J.FieldDeclaration, J.MethodDeclaration)) for item in cls.body):
            raise Unsupported("Helper class contains unsupported members: " + cls.name)
        self.name = cls.name
        self.is_value_class = False
        self.optional_methods = set()
        self.imports = tree.imports
        self.constants = {}
        self.arrays = {}
        self.methods = {}
        self.used_methods = set()
        self.translated_methods = {}
        self.translating_stack = []
        self.used_locale_format = False

        for field in cls.fields:
            if "static" not in field.modifiers or "final" not in field.modifiers:
                raise Unsupported("Helper fields must be static final: " + cls.name)
            dims = list(field.type.dimensions or [])
            for d in field.declarators:
                total_dims = dims + list(d.dimensions or [])
                if d.initializer is None:
                    raise Unsupported("Helper static final field requires initializer")
                if not total_dims:
                    t, v = parse_scalar_literal(d.initializer)
                    self.constants[d.name] = (t, v)
                elif len(total_dims) == 1:
                    elem_t = self._scalar_type(field.type, allow_array=True)
                    if elem_t not in {"int", "double", "string"}:
                        raise Unsupported("Unsupported helper constant array type: " + elem_t)
                    init = d.initializer
                    if isinstance(init, J.ArrayCreator):
                        if init.initializer is None or len(init.dimensions or []) != 1:
                            raise Unsupported("Helper constant array requires 1D array initializer")
                        init = init.initializer
                    if not isinstance(init, J.ArrayInitializer) or not init.initializers:
                        raise Unsupported("Helper constant array must have nonempty initializer")
                    values = []
                    for item in init.initializers:
                        it, iv = parse_scalar_literal(item)
                        if elem_t == "double" and it == "int":
                            iv = float(iv)
                        elif it != elem_t:
                            raise Unsupported("Helper array element type mismatch")
                        values.append(iv)
                    self.arrays[d.name] = {"element_type": elem_t, "values": values}
                else:
                    raise Unsupported("Multidimensional helper arrays are unsupported")

        for method in cls.methods:
            if ("static" not in method.modifiers or method.return_type is None
                    or method.type_parameters or method.throws or method.body is None):
                raise Unsupported("Helper methods must be non-void static methods without throws: " + method.name)
            if method.name in self.methods:
                raise Unsupported("Overloaded helper methods are unsupported: " + method.name)
            self.methods[method.name] = method

    @staticmethod
    def _type_name(reference):
        parts = []
        while reference is not None:
            if not isinstance(reference, J.ReferenceType) or reference.arguments:
                raise Unsupported("Generic/unsupported reference type in helper")
            parts.append(reference.name)
            reference = reference.sub_type
        return ".".join(parts)

    def _resolves_type(self, reference, qualified):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions:
            return False
        name = self._type_name(reference)
        if "." in name:
            return name == qualified
        simple = qualified.rsplit(".", 1)[1]
        if name != simple:
            return False
        explicit = {i.path for i in self.imports if not i.static and not i.wildcard and i.path.rsplit(".", 1)[1] == simple}
        if explicit:
            return explicit == {qualified}
        return any(not i.static and i.wildcard and i.path == qualified.rsplit(".", 1)[0] for i in self.imports)

    def _java_lang_name(self, simple):
        explicit = {i.path for i in self.imports if not i.static and not i.wildcard and i.path.rsplit(".", 1)[-1] == simple}
        return not explicit or explicit == {"java.lang." + simple}

    def _scalar_type(self, ref, allow_array=False):
        if not allow_array and getattr(ref, "dimensions", None):
            raise Unsupported("Array types are unsupported here")
        if isinstance(ref, J.BasicType):
            if ref.name in {"int", "long", "double", "boolean"}:
                return "bool" if ref.name == "boolean" else ref.name
            raise Unsupported("Unsupported basic type in helper: " + ref.name)
        if isinstance(ref, J.ReferenceType):
            name = self._type_name(ref)
            if name in {"String", "java.lang.String"} and self._java_lang_name("String"):
                return "string"
        raise Unsupported("Unsupported type in helper")

    def _is_string_builder(self, ref):
        if not isinstance(ref, J.ReferenceType) or ref.dimensions:
            return False
        name = self._type_name(ref)
        return name in {"StringBuilder", "java.lang.StringBuilder"} and self._java_lang_name("StringBuilder")

    def _resolve_string_resource(self, node):
        if (getattr(node, "prefix_operators", None) or getattr(node, "postfix_operators", None)
                or getattr(node, "selectors", None)):
            raise Unsupported("Resource reference must be plain")
        if isinstance(node, J.MemberReference) and node.qualifier in {"R.string", self.package_name + ".R.string"}:
            if node.member not in self.strings:
                raise Unsupported("Missing string resource: " + node.member)
            return self.strings[node.member]
        if isinstance(node, J.Literal):
            t, name = self.ids.get(int(node.value, 0), (None, None))
            if t == "string" and name in self.strings:
                return self.strings[name]
        raise Unsupported("Cannot resolve R.string resource in helper")

    def translate_method(self, method_name, ir):
        if method_name in self.translated_methods:
            return self.translated_methods[method_name]
        if method_name not in self.methods:
            raise Unsupported(f"Unknown helper method {self.name}.{method_name}")
        if method_name in self.translating_stack:
            raise Unsupported("Recursive helper methods are unsupported: " + method_name)
        method = self.methods[method_name]
        self.translating_stack.append(method_name)
        try:
            ret_t = self._scalar_type(method.return_type)
            context_param = None
            params = []
            locals_types = {}
            context_positions = []
            for idx, p in enumerate(method.parameters):
                if p.varargs or p.annotations:
                    raise Unsupported("Unsupported helper parameter modifiers/varargs")
                if self._resolves_type(p.type, "android.content.Context"):
                    if context_param is not None:
                        raise Unsupported("Multiple Context parameters in helper unsupported")
                    context_param = p.name
                    context_positions.append(idx)
                else:
                    pt = self._scalar_type(p.type)
                    params.append({"name": p.name, "type": pt})
                    locals_types[p.name] = pt
            sb_locals = set()
            ops = self._translate_block(method.body, locals_types, sb_locals, context_param, ir)
            ir_fn_name = f"{self.name}_{method_name}"
            ir.setdefault("functions", []).append({
                "name": ir_fn_name,
                "params": params,
                "return_type": ret_t,
                "operations": ops,
            })
            meta = {"ir_name": ir_fn_name, "context_positions": context_positions, "total_params": len(method.parameters)}
            self.translated_methods[method_name] = meta
            self.used_methods.add(method_name)
            return meta
        finally:
            self.translating_stack.pop()

    def _ensure_array(self, arr_name, ir):
        ir_arr_name = f"{self.name}_{arr_name}"
        ir.setdefault("arrays", {})[ir_arr_name] = self.arrays[arr_name]
        return ir_arr_name

    def _expr(self, node, locals_types, sb_locals, context_param, ir):
        if getattr(node, "postfix_operators", None):
            raise Unsupported("Postfix operators in helper expression unsupported")
        if isinstance(node, J.Literal):
            t, v = parse_scalar_literal(node)
            return {"kind": "long_literal", "value": v} if t == "long" else {"kind": "literal", "value": v}
        if isinstance(node, J.Cast):
            dst_t = self._scalar_type(node.type)
            if dst_t not in {"int", "long", "double"}:
                raise Unsupported("Only numeric casts are supported in helper")
            res = {"kind": "cast", "target_type": dst_t, "expr": self._expr(node.expression, locals_types, sb_locals, context_param, ir)}
        elif isinstance(node, J.TernaryExpression):
            res = {
                "kind": "ternary",
                "condition": self._expr(node.condition, locals_types, sb_locals, context_param, ir),
                "then": self._expr(node.if_true, locals_types, sb_locals, context_param, ir),
                "else": self._expr(node.if_false, locals_types, sb_locals, context_param, ir),
            }
        elif isinstance(node, J.BinaryOperation):
            res = {
                "kind": "binary",
                "operator": node.operator,
                "left": self._expr(node.operandl, locals_types, sb_locals, context_param, ir),
                "right": self._expr(node.operandr, locals_types, sb_locals, context_param, ir),
            }
        elif isinstance(node, J.MemberReference):
            if node.qualifier not in {None, "", self.name}:
                raise Unsupported("Unsupported qualified member in helper: " + str(node.qualifier))
            sels = list(node.selectors or [])
            if len(sels) == 1 and isinstance(sels[0], J.ArraySelector) and node.member in self.arrays:
                ir_arr = self._ensure_array(node.member, ir)
                res = {"kind": "array_get", "array": ir_arr, "index": self._expr(sels[0].index, locals_types, sb_locals, context_param, ir)}
            elif not sels and node.member in locals_types:
                res = {"kind": "local", "name": node.member}
            elif not sels and node.member in self.constants:
                t, v = self.constants[node.member]
                res = {"kind": "long_literal", "value": v} if t == "long" else {"kind": "literal", "value": v}
            elif not sels and node.member == context_param:
                raise Unsupported("Context parameter may only be used for getString(R.string.*)")
            else:
                raise Unsupported("Unknown member reference in helper: " + node.member)
        elif isinstance(node, J.MethodInvocation):
            if node.selectors or node.type_arguments:
                raise Unsupported("Chained/generic method expression in helper unsupported: " + node.member)
            q = node.qualifier or ""
            if context_param and q == context_param and node.member == "getString" and len(node.arguments) == 1:
                res = {"kind": "literal", "value": self._resolve_string_resource(node.arguments[0])}
            elif q in sb_locals and node.member == "toString" and not node.arguments:
                res = {"kind": "local", "name": q}
            elif q in {"Long", "java.lang.Long"} and node.member == "toString" and len(node.arguments) == 1 and self._java_lang_name("Long"):
                res = {"kind": "to_string", "expr": self._expr(node.arguments[0], locals_types, sb_locals, context_param, ir)}
            elif q in {"Integer", "java.lang.Integer"} and node.member == "toString" and len(node.arguments) == 1 and self._java_lang_name("Integer"):
                res = {"kind": "to_string", "expr": self._expr(node.arguments[0], locals_types, sb_locals, context_param, ir)}
            elif q in {"String", "java.lang.String"} and node.member == "valueOf" and len(node.arguments) == 1 and self._java_lang_name("String"):
                res = {"kind": "to_string", "expr": self._expr(node.arguments[0], locals_types, sb_locals, context_param, ir)}
            elif q in {"String", "java.lang.String"} and node.member == "format" and len(node.arguments) == 2 and self._java_lang_name("String"):
                fmt_t, fmt_s = parse_scalar_literal(node.arguments[0])
                m = re.fullmatch(r"%\.([0-6])f", fmt_s) if fmt_t == "string" else None
                if not m:
                    raise Unsupported("Only bounded String.format(\"%.Nf\", double) with N in 0..6 is supported")
                arg = node.arguments[1]
                if (isinstance(arg, J.MethodInvocation) and arg.qualifier in {"Double", "java.lang.Double"}
                        and arg.member == "valueOf" and len(arg.arguments) == 1 and not arg.selectors
                        and self._java_lang_name("Double")):
                    arg = arg.arguments[0]
                self.used_locale_format = True
                res = {"kind": "format_fixed", "decimals": int(m.group(1)), "expr": self._expr(arg, locals_types, sb_locals, context_param, ir)}
            elif q in {"", self.name} and node.member in self.methods:
                meta = self.translate_method(node.member, ir)
                if len(node.arguments) != meta["total_params"]:
                    raise Unsupported("Helper method argument count mismatch: " + node.member)
                args = []
                for idx, a in enumerate(node.arguments):
                    if idx in meta["context_positions"]:
                        if not (isinstance(a, J.MemberReference) and a.member == context_param and not a.qualifier and not a.selectors):
                            raise Unsupported("Helper context forwarding must pass the unchanged Context parameter")
                    else:
                        args.append(self._expr(a, locals_types, sb_locals, context_param, ir))
                res = {"kind": "call", "function": meta["ir_name"], "args": args}
            else:
                raise Unsupported(f"Unsupported helper call: {q}.{node.member}")
        else:
            raise Unsupported("Unsupported expression in helper: " + type(node).__name__)

        for op in reversed(getattr(node, "prefix_operators", None) or []):
            res = {"kind": "unary", "operator": op, "operand": res}
        return res

    def _translate_block(self, statements, outer_locals, outer_sbs, context_param, ir):
        locals_types = dict(outer_locals)
        sb_locals = set(outer_sbs)
        ops = []
        for stmt in statements or []:
            if isinstance(stmt, J.BlockStatement):
                ops.extend(self._translate_block(stmt.statements, locals_types, sb_locals, context_param, ir))
                continue
            if isinstance(stmt, J.LocalVariableDeclaration):
                if stmt.modifiers - {"final"} or stmt.annotations or len(stmt.declarators) != 1:
                    raise Unsupported("Unsupported local variable declaration in helper")
                d = stmt.declarators[0]
                if d.dimensions or d.initializer is None or d.name in locals_types or d.name == context_param:
                    raise Unsupported("Invalid/shadowing local in helper: " + d.name)
                if self._is_string_builder(stmt.type):
                    init = d.initializer
                    if (not isinstance(init, J.ClassCreator) or init.body or init.arguments
                            or init.selectors or not self._is_string_builder(init.type)):
                        raise Unsupported("Only new StringBuilder() is supported")
                    locals_types[d.name] = "string"
                    sb_locals.add(d.name)
                    ops.append({"op": "local_decl", "name": d.name, "type": "string", "expr": {"kind": "literal", "value": ""}})
                else:
                    lt = self._scalar_type(stmt.type)
                    expr = self._expr(d.initializer, locals_types, sb_locals, context_param, ir)
                    locals_types[d.name] = lt
                    ops.append({"op": "local_decl", "name": d.name, "type": lt, "expr": expr})
                continue
            if isinstance(stmt, J.IfStatement):
                def body(s):
                    return s.statements if isinstance(s, J.BlockStatement) else [s]
                ops.append({
                    "op": "if",
                    "condition": self._expr(stmt.condition, locals_types, sb_locals, context_param, ir),
                    "then": self._translate_block(body(stmt.then_statement), locals_types, sb_locals, context_param, ir),
                    "else": self._translate_block(body(stmt.else_statement), locals_types, sb_locals, context_param, ir) if stmt.else_statement else [],
                })
                continue
            if isinstance(stmt, J.ReturnStatement):
                if stmt.expression is None:
                    raise Unsupported("Void return unsupported in pure helper")
                ops.append({"op": "return", "expr": self._expr(stmt.expression, locals_types, sb_locals, context_param, ir)})
                continue
            if isinstance(stmt, J.StatementExpression):
                expr_node = stmt.expression
                if isinstance(expr_node, J.Assignment) and expr_node.type == "=":
                    lhs = expr_node.expressionl
                    if isinstance(lhs, J.MemberReference) and not lhs.qualifier and not lhs.selectors and lhs.member in locals_types and lhs.member not in sb_locals:
                        ops.append({"op": "local_assign", "name": lhs.member, "expr": self._expr(expr_node.value, locals_types, sb_locals, context_param, ir)})
                        continue
                    raise Unsupported("Unsupported assignment in helper")
                if isinstance(expr_node, J.MethodInvocation) and expr_node.qualifier in sb_locals and expr_node.member == "append":
                    target_sb = expr_node.qualifier
                    chain_calls = [copy(expr_node)]
                    chain_calls[0].selectors = []
                    chain_calls.extend(expr_node.selectors or [])
                    for call in chain_calls:
                        if not isinstance(call, J.MethodInvocation) or call.member != "append" or len(call.arguments) != 1 or call.type_arguments:
                            raise Unsupported("Only chained StringBuilder.append(arg) calls are supported")
                        arg_expr = self._expr(call.arguments[0], locals_types, sb_locals, context_param, ir)
                        ops.append({
                            "op": "local_assign",
                            "name": target_sb,
                            "expr": {
                                "kind": "binary",
                                "operator": "+",
                                "left": {"kind": "local", "name": target_sb},
                                "right": {"kind": "to_string", "expr": arg_expr},
                            },
                        })
                    continue
                raise Unsupported("Unsupported statement expression in helper")
            raise Unsupported("Unsupported statement in helper: " + type(stmt).__name__)
        return ops


class PureValueHelper:
    """Validated same-package immutable value helper class (private final fields, single constructor, pure methods)."""

    def __init__(self, java_text, expected_package, package_name, ids, strings):
        self.package_name = package_name
        self.ids = ids
        self.strings = strings
        tree = javalang.parse.parse(java_text)
        pkg = tree.package.name if tree.package else ""
        if pkg != expected_package:
            raise Unsupported("Helper class must belong to application package: " + pkg)
        if len(tree.types) != 1 or not isinstance(tree.types[0], J.ClassDeclaration):
            raise Unsupported("Helper file must contain one class")
        cls = tree.types[0]
        if cls.extends or cls.implements:
            raise Unsupported("Value helper class must not extend or implement: " + cls.name)
        if any(not isinstance(item, (J.FieldDeclaration, J.ConstructorDeclaration, J.MethodDeclaration)) for item in cls.body):
            raise Unsupported("Value helper class contains unsupported members: " + cls.name)
        if len(cls.constructors) != 1:
            raise Unsupported("Value helper class requires exactly one constructor: " + cls.name)

        self.name = cls.name
        self.is_value_class = True
        self.imports = tree.imports
        self.constants = {}
        self.field_types = {}
        self.ctor_fields = []
        self.methods = {}
        self.optional_methods = set()
        self.used_methods = set()
        self.translated_methods = {}
        self.translating_stack = []
        self.used_locale_format = False

        for field in cls.fields:
            if "static" in field.modifiers:
                if "final" not in field.modifiers or field.type.dimensions or any(d.dimensions for d in field.declarators):
                    raise Unsupported("Value helper static fields must be scalar static final: " + cls.name)
                for d in field.declarators:
                    if d.initializer is None:
                        raise Unsupported("Value helper static final constant requires initializer")
                    self.constants[d.name] = parse_scalar_literal(d.initializer)
                continue
            if not {"private", "final"} <= field.modifiers:
                raise Unsupported("Value helper instance fields must be private final: " + cls.name)
            if field.type.dimensions or any(d.dimensions for d in field.declarators):
                raise Unsupported("Value helper array fields are unsupported: " + cls.name)
            ft = self._value_type(field.type)
            for d in field.declarators:
                if d.initializer is not None:
                    raise Unsupported("Value helper instance fields must be initialized in constructor: " + d.name)
                self.field_types[d.name] = ft

        ctor = cls.constructors[0]
        if ctor.throws or ctor.type_parameters or ctor.body is None or "private" in ctor.modifiers:
            raise Unsupported("Unsupported value helper constructor: " + cls.name)
        ctor_params = {}
        ctor_param_order = []
        for p in ctor.parameters:
            if p.varargs or p.annotations or p.name in ctor_params:
                raise Unsupported("Invalid value helper constructor parameter")
            pt = self._value_type(p.type)
            ctor_params[p.name] = pt
            ctor_param_order.append(p.name)
        assigned = {}
        for stmt in ctor.body:
            if (not isinstance(stmt, J.StatementExpression) or not isinstance(stmt.expression, J.Assignment)
                    or stmt.expression.type != "="):
                raise Unsupported("Value helper constructor may only assign private final fields")
            lhs = stmt.expression.expressionl
            rhs = stmt.expression.value
            if isinstance(lhs, J.This) and not lhs.qualifier and len(lhs.selectors or []) == 1 and isinstance(lhs.selectors[0], J.MemberReference):
                fname = lhs.selectors[0].member
            elif isinstance(lhs, J.MemberReference) and lhs.qualifier in {None, "", "this"} and not lhs.selectors:
                fname = lhs.member
            else:
                raise Unsupported("Value helper constructor assignment target must be this.<field>")
            if fname not in self.field_types or fname in assigned:
                raise Unsupported("Invalid/duplicate field assignment in value helper constructor: " + fname)
            if (not isinstance(rhs, J.MemberReference) or rhs.qualifier or rhs.selectors
                    or rhs.prefix_operators or rhs.postfix_operators or rhs.member not in ctor_params):
                raise Unsupported("Value helper constructor must assign parameters directly to fields")
            if ctor_params[rhs.member] != self.field_types[fname]:
                raise Unsupported("Value helper constructor parameter/field type mismatch: " + fname)
            assigned[fname] = rhs.member
        if set(assigned) != set(self.field_types) or len(assigned) != len(ctor_param_order):
            raise Unsupported("Value helper constructor must initialize every private final field from its parameters")
        param_to_field = {p: f for f, p in assigned.items()}
        if len(param_to_field) != len(ctor_param_order):
            raise Unsupported("Value helper constructor parameters must map 1-to-1 to fields")
        self.ctor_fields = [(param_to_field[p], self.field_types[param_to_field[p]]) for p in ctor_param_order]

        for method in cls.methods:
            if ("static" in method.modifiers or "synchronized" in method.modifiers
                    or "native" in method.modifiers or method.return_type is None
                    or method.type_parameters or method.throws or method.body is None):
                raise Unsupported("Value helper methods must be pure non-void instance methods: " + method.name)
            if method.name in self.methods:
                raise Unsupported("Overloaded value helper methods are unsupported: " + method.name)
            self.methods[method.name] = method
            if method.name == "toString" and not method.parameters and self._value_type(method.return_type) == "string":
                self._validate_pure_tostring(method)
                self.optional_methods.add("toString")

    def _resolves_type(self, reference, qualified):
        if not isinstance(reference, J.ReferenceType) or reference.dimensions:
            return False
        name = PureStaticHelper._type_name(reference)
        if "." in name:
            return name == qualified
        simple = qualified.rsplit(".", 1)[1]
        if name != simple:
            return False
        explicit = {i.path for i in self.imports if not i.static and not i.wildcard and i.path.rsplit(".", 1)[1] == simple}
        if explicit:
            return explicit == {qualified}
        return any(not i.static and i.wildcard and i.path == qualified.rsplit(".", 1)[0] for i in self.imports)

    def _java_lang_name(self, simple):
        explicit = {i.path for i in self.imports if not i.static and not i.wildcard and i.path.rsplit(".", 1)[-1] == simple}
        return not explicit or explicit == {"java.lang." + simple}

    def _value_type(self, ref):
        if getattr(ref, "dimensions", None):
            raise Unsupported("Array types are unsupported in value helper")
        if isinstance(ref, J.BasicType):
            if ref.name in {"int", "long", "double", "boolean"}:
                return "bool" if ref.name == "boolean" else ref.name
            raise Unsupported("Unsupported basic type in value helper: " + ref.name)
        if isinstance(ref, J.ReferenceType):
            if self._resolves_type(ref, "java.math.BigDecimal"):
                return "decimal"
            name = PureStaticHelper._type_name(ref)
            if name in {"String", "java.lang.String"} and self._java_lang_name("String"):
                return "string"
        raise Unsupported("Unsupported type in value helper")

    def _validate_pure_tostring(self, method):
        if len(method.body) != 1 or not isinstance(method.body[0], J.ReturnStatement) or method.body[0].expression is None:
            raise Unsupported("Value helper toString() must be a single pure return statement")
        expr = method.body[0].expression
        if (not isinstance(expr, J.ClassCreator) or expr.body
                or not isinstance(expr.type, J.ReferenceType)
                or PureStaticHelper._type_name(expr.type) not in {"StringBuilder", "java.lang.StringBuilder"}
                or not self._java_lang_name("StringBuilder")):
            raise Unsupported("Unsupported value helper toString() implementation")
        sels = list(expr.selectors or [])
        if not sels or not isinstance(sels[-1], J.MethodInvocation) or sels[-1].member != "toString" or sels[-1].arguments:
            raise Unsupported("Value helper toString() must end with .toString()")
        for call in sels[:-1]:
            if not isinstance(call, J.MethodInvocation) or call.member != "append" or len(call.arguments) != 1:
                raise Unsupported("Value helper toString() may only chain StringBuilder.append")
            arg = call.arguments[0]
            if isinstance(arg, J.Literal):
                continue
            if isinstance(arg, J.This) and not arg.qualifier and len(arg.selectors or []) == 1 and isinstance(arg.selectors[0], J.MemberReference) and arg.selectors[0].member in self.field_types:
                continue
            if isinstance(arg, J.MemberReference) and arg.qualifier in {None, "", "this"} and not arg.selectors and arg.member in self.field_types:
                continue
            if (isinstance(arg, J.MethodInvocation) and arg.qualifier in {None, ""} and arg.member == "getClass"
                    and not arg.arguments and len(arg.selectors or []) == 1
                    and isinstance(arg.selectors[0], J.MethodInvocation) and arg.selectors[0].member == "getName"
                    and not arg.selectors[0].arguments):
                continue
            raise Unsupported("Unsupported argument in value helper toString()")

    def _resolve_math_context(self, node, mc_params):
        if isinstance(node, J.MemberReference) and not node.selectors and not node.prefix_operators and not node.postfix_operators:
            if not node.qualifier and node.member in mc_params:
                return mc_params[node.member]
            if node.member == "DECIMAL64" and node.qualifier in {"MathContext", "java.math.MathContext"}:
                if self._resolves_type(J.ReferenceType(name=node.qualifier), "java.math.MathContext") or node.qualifier == "java.math.MathContext":
                    return 16
        raise Unsupported("Only MathContext.DECIMAL64 is supported for BigDecimal division")

    def _apply_decimal_chain(self, base_expr, selectors, locals_types, mc_params):
        cur = base_expr
        for sel in selectors:
            if not isinstance(sel, J.MethodInvocation) or sel.type_arguments:
                raise Unsupported("Unsupported selector on BigDecimal in value helper")
            if sel.member in {"add", "subtract", "multiply"} and len(sel.arguments) == 1:
                op = {"add": "+", "subtract": "-", "multiply": "*"}[sel.member]
                rhs = self._expr(sel.arguments[0], locals_types, mc_params)
                cur = {"kind": "bd_op", "operator": op, "left": cur, "right": rhs, "precision": 0}
            elif sel.member == "divide" and len(sel.arguments) == 2:
                rhs = self._expr(sel.arguments[0], locals_types, mc_params)
                prec = self._resolve_math_context(sel.arguments[1], mc_params)
                cur = {"kind": "bd_op", "operator": "/", "left": cur, "right": rhs, "precision": prec}
            elif sel.member == "stripTrailingZeros" and not sel.arguments:
                cur = {"kind": "bd_strip_zeros", "expr": cur}
            elif sel.member == "doubleValue" and not sel.arguments:
                cur = {"kind": "bd_to_double", "expr": cur}
            else:
                raise Unsupported("Unsupported BigDecimal method in value helper: " + sel.member)
        return cur

    def _expr(self, node, locals_types, mc_params):
        if getattr(node, "postfix_operators", None):
            raise Unsupported("Postfix operators in value helper unsupported")
        if isinstance(node, J.Literal):
            t, v = parse_scalar_literal(node)
            return {"kind": "long_literal", "value": v} if t == "long" else {"kind": "literal", "value": v}
        if isinstance(node, J.This) and not node.qualifier and node.selectors:
            first = node.selectors[0]
            if isinstance(first, J.MemberReference) and not first.qualifier and not first.selectors and first.member in self.field_types:
                base = {"kind": "local", "name": first.member}
                rest = list(node.selectors[1:])
                res = self._apply_decimal_chain(base, rest, locals_types, mc_params) if rest else base
            else:
                raise Unsupported("Unsupported this selector in value helper")
        elif isinstance(node, J.MemberReference):
            if node.qualifier not in {None, "", "this", self.name}:
                raise Unsupported("Unsupported qualified member in value helper: " + str(node.qualifier))
            sels = list(node.selectors or [])
            if node.member in locals_types:
                base = {"kind": "local", "name": node.member}
                res = self._apply_decimal_chain(base, sels, locals_types, mc_params) if sels else base
            elif node.member in self.constants and not sels:
                t, v = self.constants[node.member]
                res = {"kind": "long_literal", "value": v} if t == "long" else {"kind": "literal", "value": v}
            else:
                raise Unsupported("Unknown member in value helper: " + node.member)
        elif isinstance(node, J.MethodInvocation):
            q = node.qualifier or ""
            if q in {"BigDecimal", "java.math.BigDecimal"} and node.member == "valueOf" and len(node.arguments) == 1:
                if not (q == "java.math.BigDecimal" or self._resolves_type(J.ReferenceType(name="BigDecimal"), "java.math.BigDecimal")):
                    raise Unsupported("Shadowed BigDecimal unsupported")
                base = {"kind": "bd_from_double", "expr": self._expr(node.arguments[0], locals_types, mc_params)}
                sels = list(node.selectors or [])
                res = self._apply_decimal_chain(base, sels, locals_types, mc_params) if sels else base
            elif q.removeprefix("this.") in locals_types and locals_types[q.removeprefix("this.")] == "decimal":
                base = {"kind": "local", "name": q.removeprefix("this.")}
                first = copy(node)
                first.qualifier = ""
                first.selectors = []
                res = self._apply_decimal_chain(base, [first, *(node.selectors or [])], locals_types, mc_params)
            else:
                raise Unsupported(f"Unsupported method call in value helper: {q}.{node.member}")
        elif isinstance(node, J.BinaryOperation):
            res = {
                "kind": "binary",
                "operator": node.operator,
                "left": self._expr(node.operandl, locals_types, mc_params),
                "right": self._expr(node.operandr, locals_types, mc_params),
            }
        else:
            raise Unsupported("Unsupported expression in value helper: " + type(node).__name__)
        for op in reversed(getattr(node, "prefix_operators", None) or []):
            res = {"kind": "unary", "operator": op, "operand": res}
        return res

    def translate_method(self, method_name, ir, mc_precisions=None):
        mc_precisions = dict(mc_precisions or {})
        key = (method_name, tuple(sorted(mc_precisions.items())))
        if key in self.translated_methods:
            return self.translated_methods[key]
        if method_name not in self.methods:
            raise Unsupported(f"Unknown value helper method {self.name}.{method_name}")
        if method_name in self.translating_stack:
            raise Unsupported("Recursive value helper method unsupported: " + method_name)
        method = self.methods[method_name]
        self.translating_stack.append(method_name)
        try:
            ret_t = self._value_type(method.return_type)
            params = [{"name": fn, "type": ft} for fn, ft in self.ctor_fields]
            locals_types = dict(self.field_types)
            mc_params = {}
            mc_positions = {}
            for idx, p in enumerate(method.parameters):
                if p.varargs or p.annotations or p.name in locals_types:
                    raise Unsupported("Invalid/shadowing parameter in value helper method")
                if self._resolves_type(p.type, "java.math.MathContext"):
                    if idx not in mc_precisions:
                        raise Unsupported("Missing MathContext precision binding for " + method_name)
                    mc_params[p.name] = mc_precisions[idx]
                    mc_positions[idx] = p.name
                else:
                    pt = self._value_type(p.type)
                    params.append({"name": p.name, "type": pt})
                    locals_types[p.name] = pt
            ops = []
            for stmt in method.body:
                if isinstance(stmt, J.ReturnStatement) and stmt.expression is not None:
                    ops.append({"op": "return", "expr": self._expr(stmt.expression, locals_types, mc_params)})
                else:
                    raise Unsupported("Only pure return statements are supported in value helper methods")
            ir_fn_name = f"{self.name}_{method_name}"
            ir.setdefault("functions", []).append({
                "name": ir_fn_name,
                "params": params,
                "return_type": ret_t,
                "operations": ops,
            })
            meta = {
                "ir_name": ir_fn_name,
                "return_type": ret_t,
                "mc_positions": set(mc_positions),
                "total_method_params": len(method.parameters),
            }
            self.translated_methods[key] = meta
            self.used_methods.add(method_name)
            return meta
        finally:
            self.translating_stack.pop()


def load_helper_class(java_text, expected_package, package_name, ids, strings):
    """Load either a PureStaticHelper (stateless) or PureValueHelper (immutable value class)."""
    tree = javalang.parse.parse(java_text)
    if len(tree.types) == 1 and isinstance(tree.types[0], J.ClassDeclaration) and tree.types[0].constructors:
        return PureValueHelper(java_text, expected_package, package_name, ids, strings)
    return PureStaticHelper(java_text, expected_package, package_name, ids, strings)
