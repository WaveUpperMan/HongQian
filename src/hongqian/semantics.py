"""Small typed IR, Java scalar/storage semantics, and an explicitly HOST-ONLY oracle.

This interpreter checks our IR contract. It is not Android or HarmonyOS device
execution and must never be reported as cross-platform behavioral equivalence.
"""
from copy import deepcopy
import math
import re
from .floating import (
    double_divide,
    double_string,
    double_to_int32,
    double_to_int64,
    format_fixed,
    parse_digit_double,
)


class Unsupported(ValueError):
    pass


class BehaviorError(ValueError):
    pass


class _ReturnSignal(Exception):
    def __init__(self, value):
        self.value = value


IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
NUMERIC_TYPES = {"int", "long", "double"}
SCALAR_TYPES = {"int", "long", "double", "string", "bool"}
PREF_TYPES = {"int", "string", "bool"}


def int32(n):
    return ((n + 2**31) % 2**32) - 2**31


def int64(n):
    return ((n + 2**63) % 2**64) - 2**63


def java_string(value, value_type=None):
    if value_type == "bool" or type(value) is bool:
        return "true" if value else "false"
    if value_type == "double" or type(value) is float:
        return double_string(float(value))
    return str(value)


# BMP decimal-digit blocks verified against JDK 21 Character.digit(char, 10).
# Java parseInt consumes UTF-16 chars, so astral numeric code points are rejected.
JAVA_DIGIT_STARTS = (48, 1632, 1776, 1984, 2406, 2534, 2662, 2790, 2918,
                     3046, 3174, 3302, 3430, 3558, 3664, 3792, 3872, 4160,
                     4240, 6112, 6160, 6470, 6608, 6784, 6800, 6992, 7088,
                     7232, 7248, 42528, 43216, 43264, 43472, 43504, 43600,
                     44016, 65296)


def parse_int(value):
    if not isinstance(value, str) or not value:
        raise BehaviorError("Java Integer.parseInt: invalid decimal input")
    negative = value[0] == "-"
    index = 1 if value[0] in "+-" else 0
    if index == len(value):
        raise BehaviorError("Java Integer.parseInt: invalid decimal input")
    limit, result = (2**31 if negative else 2**31 - 1), 0
    for char in value[index:]:
        code = ord(char)
        digit = next((code - start for start in JAVA_DIGIT_STARTS if 0 <= code - start < 10), -1)
        if digit < 0:
            raise BehaviorError("Java Integer.parseInt: invalid decimal input")
        if result > (limit - digit) // 10:
            raise BehaviorError("Java Integer.parseInt: int32 overflow")
        result = result * 10 + digit
    return -result if negative else result


def validate_store_name(name):
    if not isinstance(name, str) or not name or len(name.encode("utf-8")) > 200:
        raise Unsupported("Storage store name must be a nonempty UTF-8 string <= 200 bytes")
    if "/" in name or "\\" in name or "\x00" in name or ".." in name:
        raise Unsupported("Storage store name contains unsafe path characters")


def widgets(ir):
    result = {}

    def visit(node, depth=0):
        if depth > 30 or not isinstance(node, dict):
            raise Unsupported("Invalid/deep UI tree")
        ident = node.get("id")
        if not isinstance(ident, str) or not IDENTIFIER.fullmatch(ident):
            raise Unsupported("Invalid UI identifier")
        if ident in result:
            raise Unsupported("Duplicate UI identifier: " + ident)
        kind = node.get("type")
        if kind not in {"column", "row", "text", "button", "input", "picker"}:
            raise Unsupported("Unsupported widget")
        if not isinstance(node.get("text", ""), str):
            raise Unsupported("Widget text must be a string")
        if "input_filter" in node and (kind != "input" or node["input_filter"] != "digits"):
            raise Unsupported("Unsupported input filter")
        if kind == "picker":
            lo, hi, init = node.get("min"), node.get("max"), node.get("initial")
            if (type(lo) is not int or type(hi) is not int or type(init) is not int
                    or not (-(2**31) <= lo <= init <= hi < 2**31)):
                raise Unsupported("Picker requires valid int32 min <= initial <= max")
            if "labels" in node:
                labels = node["labels"]
                if (not isinstance(labels, list) or len(labels) != hi - lo + 1
                        or any(not isinstance(item, str) for item in labels)):
                    raise Unsupported("Picker labels must match min..max length with strings")
        result[ident] = node
        children = node.get("children", [])
        if not isinstance(children, list) or (children and kind not in {"column", "row"}):
            raise Unsupported("Invalid children")
        for child in children:
            visit(child, depth + 1)

    visit(ir.get("ui"))
    reserved = set()
    for ident, node in result.items():
        if node["type"] == "picker":
            for suffix in ("_dec", "_inc", "_picker"):
                derived = ident + suffix
                if derived in result or derived in reserved:
                    raise Unsupported("Picker auxiliary widget ID collides: " + derived)
                reserved.add(derived)
    return result


def _numeric_promotion(left, right):
    if left == "double" or right == "double":
        return "double"
    if left == "long" or right == "long":
        return "long"
    return "int"


def expression_type(expr, states, controls, depth=0, *, env=None):
    if depth > 30 or not isinstance(expr, dict):
        raise Unsupported("Invalid/deep expression")
    env = env or {}
    locals_map = env.get("locals", {})
    stores = env.get("stores", set())
    arrays = env.get("arrays", {})
    functions = env.get("functions", {})
    allow_activity = env.get("allow_activity", True)

    kind = expr.get("kind")
    if kind == "literal":
        v = expr.get("value")
        if type(v) is bool:
            return "bool"
        if type(v) is int and -(2**31) <= v < 2**31:
            return "int"
        if type(v) is float and math.isfinite(v):
            return "double"
        if isinstance(v, str):
            return "string"
        raise Unsupported("Unsupported literal")
    if kind == "long_literal":
        v = expr.get("value")
        if type(v) is int and -(2**63) <= v < 2**63:
            return "long"
        raise Unsupported("Unsupported long literal")
    if kind == "state":
        if not allow_activity or expr.get("name") not in states:
            raise Unsupported("Unknown state")
        return states[expr["name"]]
    if kind == "local":
        name = expr.get("name")
        if name not in locals_map:
            raise Unsupported("Unknown local: " + str(name))
        return locals_map[name]
    if kind == "input":
        if not allow_activity or expr.get("id") not in controls or controls[expr["id"]]["type"] != "input":
            raise Unsupported("Unknown input")
        return "string"
    if kind == "picker_value":
        if not allow_activity or expr.get("id") not in controls or controls[expr["id"]]["type"] != "picker":
            raise Unsupported("Unknown picker")
        return "int"
    if kind == "array_get":
        arr_name = expr.get("array")
        if arr_name not in arrays:
            raise Unsupported("Unknown constant array: " + str(arr_name))
        if expression_type(expr.get("index"), states, controls, depth + 1, env=env) != "int":
            raise Unsupported("Array index must be int")
        return arrays[arr_name]["element_type"]
    if kind == "call":
        fn_name = expr.get("function")
        if fn_name not in functions:
            raise Unsupported("Unknown IR function: " + str(fn_name))
        fn = functions[fn_name]
        args = expr.get("args")
        if not isinstance(args, list) or len(args) != len(fn["params"]):
            raise Unsupported("IR function argument count mismatch")
        for arg, param in zip(args, fn["params"]):
            at = expression_type(arg, states, controls, depth + 1, env=env)
            pt = param["type"]
            if at != pt and not (pt == "double" and at in {"int", "long"}) and not (pt == "long" and at == "int"):
                raise Unsupported("IR function argument type mismatch")
        return fn["return_type"]
    if kind == "cast":
        target = expr.get("target_type")
        if target not in NUMERIC_TYPES:
            raise Unsupported("Unsupported cast target type")
        src = expression_type(expr.get("expr"), states, controls, depth + 1, env=env)
        if src not in NUMERIC_TYPES:
            raise Unsupported("Cast requires numeric operand")
        return target
    if kind == "ternary":
        if expression_type(expr.get("condition"), states, controls, depth + 1, env=env) != "bool":
            raise Unsupported("Ternary condition must be bool")
        lt = expression_type(expr.get("then"), states, controls, depth + 1, env=env)
        rt = expression_type(expr.get("else"), states, controls, depth + 1, env=env)
        if lt == rt:
            return lt
        if lt in NUMERIC_TYPES and rt in NUMERIC_TYPES:
            return _numeric_promotion(lt, rt)
        raise Unsupported("Incompatible ternary branch types")
    if kind == "format_fixed":
        decimals = expr.get("decimals")
        if type(decimals) is not int or not 0 <= decimals <= 6:
            raise Unsupported("format_fixed requires decimals in 0..6")
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) not in NUMERIC_TYPES:
            raise Unsupported("format_fixed requires numeric operand")
        return "string"
    if kind == "pref_get":
        if not allow_activity:
            raise Unsupported("Storage read not allowed in pure function")
        store = expr.get("store")
        if store not in stores:
            raise Unsupported("Undeclared storage store: " + str(store))
        if expression_type(expr.get("key"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("pref_get key must be string")
        vt = expr.get("value_type")
        if vt not in PREF_TYPES:
            raise Unsupported("Unsupported pref_get value_type")
        if expression_type(expr.get("default"), states, controls, depth + 1, env=env) != vt:
            raise Unsupported("pref_get default must match value_type")
        return vt
    if kind == "has_saved_state":
        if not allow_activity:
            raise Unsupported("Saved state check not allowed in pure function")
        return "bool"
    if kind == "saved_state_get":
        if not allow_activity:
            raise Unsupported("Saved state read not allowed in pure function")
        if expression_type(expr.get("key"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("saved_state_get key must be string")
        vt = expr.get("value_type")
        if vt not in PREF_TYPES:
            raise Unsupported("Unsupported saved_state_get value_type")
        if expression_type(expr.get("default"), states, controls, depth + 1, env=env) != vt:
            raise Unsupported("saved_state_get default must match value_type")
        return vt
    if kind == "parse_double":
        value = expr.get("expr")
        if (not allow_activity or not isinstance(value, dict) or value.get("kind") != "input"
                or controls.get(value.get("id"), {}).get("input_filter") != "digits"):
            raise Unsupported("parse_double requires a proven digits-filtered input")
        expression_type(value, states, controls, depth + 1, env=env)
        return "double"
    if kind in {"parse_int", "to_string"}:
        t = expression_type(expr.get("expr"), states, controls, depth + 1, env=env)
        if kind == "parse_int" and t != "string":
            raise Unsupported("parse_int requires string")
        return "int" if kind == "parse_int" else "string"
    if kind == "unary":
        t = expression_type(expr.get("operand"), states, controls, depth + 1, env=env)
        if expr.get("operator") == "-" and t in NUMERIC_TYPES:
            return t
        if (expr.get("operator"), t) == ("!", "bool"):
            return "bool"
        raise Unsupported("Unsupported unary operation")
    if kind == "binary":
        left = expression_type(expr.get("left"), states, controls, depth + 1, env=env)
        right = expression_type(expr.get("right"), states, controls, depth + 1, env=env)
        op = expr.get("operator")
        if op == "+" and "string" in (left, right):
            return "string"
        if op in {"+", "-", "*", "/", "%"} and left in NUMERIC_TYPES and right in NUMERIC_TYPES:
            return _numeric_promotion(left, right)
        if op in {"<", "<=", ">", ">="} and left in NUMERIC_TYPES and right in NUMERIC_TYPES:
            return "bool"
        if op in {"==", "!="} and (
            (left in NUMERIC_TYPES and right in NUMERIC_TYPES)
            or (left == right == "bool")
        ):
            return "bool"
        if op in {"&&", "||"} and left == right == "bool":
            return "bool"
        raise Unsupported("Unsupported typed binary operation")
    raise Unsupported("Unknown expression kind: " + str(kind))


def _definite_return(ops):
    for o in ops:
        if o["op"] == "return":
            return True
        if o["op"] == "if" and _definite_return(o["then"]) and _definite_return(o.get("else", [])):
            return True
    return False


def _collect_calls(node):
    found = set()
    if isinstance(node, dict):
        if node.get("kind") == "call" and isinstance(node.get("function"), str):
            found.add(node["function"])
        for v in node.values():
            found |= _collect_calls(v)
    elif isinstance(node, list):
        for item in node:
            found |= _collect_calls(item)
    return found


def validate_ir(ir):
    if not isinstance(ir, dict) or ir.get("schema_version") != "0.1" or ir.get("status") != "supported":
        raise Unsupported("Only supported IR v0.1 may be generated/executed")
    if not isinstance(ir.get("diagnostics", []), list) or any(not isinstance(d, dict) for d in ir.get("diagnostics", [])):
        raise Unsupported("Invalid diagnostics")
    if any(d.get("severity") == "error" for d in ir.get("diagnostics", [])):
        raise Unsupported("IR has blocking diagnostics")
    controls = widgets(ir)
    states = {}
    if not isinstance(ir.get("state"), list) or not isinstance(ir.get("handlers"), list):
        raise Unsupported("State/handlers must be lists")
    for state in ir["state"]:
        if not isinstance(state, dict):
            raise Unsupported("Invalid state")
        n, t, v = state.get("name"), state.get("type"), state.get("initial")
        if not isinstance(n, str) or not IDENTIFIER.fullmatch(n) or n in states:
            raise Unsupported("Invalid/duplicate state identifier")
        if t not in PREF_TYPES or expression_type({"kind": "literal", "value": v}, {}, {}) != t:
            raise Unsupported("Invalid state initializer")
        states[n] = t

    stores = set()
    raw_storage = ir.get("storage", [])
    if not isinstance(raw_storage, list):
        raise Unsupported("storage must be a list")
    for entry in raw_storage:
        if not isinstance(entry, dict) or entry.get("kind") != "preferences":
            raise Unsupported("Unsupported storage descriptor")
        store = entry.get("store")
        validate_store_name(store)
        if store in stores:
            raise Unsupported("Duplicate storage store: " + store)
        stores.add(store)

    arrays = {}
    raw_arrays = ir.get("arrays", {})
    if not isinstance(raw_arrays, dict):
        raise Unsupported("arrays must be an object")
    for arr_name, spec in raw_arrays.items():
        if not isinstance(arr_name, str) or not IDENTIFIER.fullmatch(arr_name) or not isinstance(spec, dict):
            raise Unsupported("Invalid constant array entry")
        elem = spec.get("element_type")
        vals = spec.get("values")
        if elem not in {"int", "double", "string"} or not isinstance(vals, list) or not vals or len(vals) > 10000:
            raise Unsupported("Invalid constant array specification")
        for v in vals:
            if expression_type({"kind": "literal", "value": v}, {}, {}) != elem:
                raise Unsupported("Constant array element type mismatch")
        arrays[arr_name] = {"element_type": elem, "values": vals}

    functions = {}
    raw_functions = ir.get("functions", [])
    if not isinstance(raw_functions, list):
        raise Unsupported("functions must be a list")
    for fn in raw_functions:
        if not isinstance(fn, dict):
            raise Unsupported("Invalid function")
        name = fn.get("name")
        if not isinstance(name, str) or not IDENTIFIER.fullmatch(name) or name in functions:
            raise Unsupported("Invalid/duplicate function name")
        ret = fn.get("return_type")
        if ret not in SCALAR_TYPES:
            raise Unsupported("Unsupported function return type")
        params = fn.get("params")
        if not isinstance(params, list):
            raise Unsupported("Function params must be a list")
        seen_params = set()
        for p in params:
            if (not isinstance(p, dict) or not isinstance(p.get("name"), str)
                    or not IDENTIFIER.fullmatch(p["name"]) or p["name"] in seen_params
                    or p.get("type") not in SCALAR_TYPES):
                raise Unsupported("Invalid function parameter")
            seen_params.add(p["name"])
        functions[name] = fn

    # Check function call graph is acyclic (no recursion)
    visiting, visited = set(), set()

    def check_acyclic(name):
        if name in visiting:
            raise Unsupported("Recursive IR functions are unsupported")
        if name in visited:
            return
        visiting.add(name)
        for callee in _collect_calls(functions[name].get("operations", [])):
            if callee in functions:
                check_acyclic(callee)
        visiting.remove(name)
        visited.add(name)

    for fn_name in functions:
        check_acyclic(fn_name)

    def check_assignable(target_type, expr_type):
        if target_type == expr_type:
            return True
        if target_type == "double" and expr_type in {"int", "long"}:
            return True
        if target_type == "long" and expr_type == "int":
            return True
        return False

    def validate_ops(items, env, *, return_type=None, depth=0):
        if not isinstance(items, list) or len(items) > 1000 or depth > 30:
            raise Unsupported("Invalid operation list")
        local_env = {**env, "locals": dict(env["locals"])}
        for operation in items:
            if not isinstance(operation, dict):
                raise Unsupported("Invalid operation")
            op = operation.get("op")
            if op == "local_decl":
                name = operation.get("name")
                t = operation.get("type")
                if (not isinstance(name, str) or not IDENTIFIER.fullmatch(name)
                        or t not in SCALAR_TYPES or name in local_env["locals"]
                        or (local_env["allow_activity"] and name in states)):
                    raise Unsupported("Invalid/shadowing local declaration: " + str(name))
                et = expression_type(operation.get("expr"), states, controls, env=local_env)
                if not check_assignable(t, et):
                    raise Unsupported("Local initializer type mismatch")
                local_env["locals"][name] = t
            elif op == "local_assign":
                name = operation.get("name")
                if name not in local_env["locals"]:
                    raise Unsupported("Unknown local assignment: " + str(name))
                et = expression_type(operation.get("expr"), states, controls, env=local_env)
                if not check_assignable(local_env["locals"][name], et):
                    raise Unsupported("Local assignment type mismatch")
            elif op == "return":
                if return_type is None:
                    raise Unsupported("return is only allowed inside pure IR functions")
                et = expression_type(operation.get("expr"), states, controls, env=local_env)
                if not check_assignable(return_type, et):
                    raise Unsupported("Return expression type mismatch")
            elif op in {"assign", "set_text", "set_picker"}:
                if not local_env["allow_activity"]:
                    raise Unsupported("Activity mutations are not allowed inside pure functions")
                t = expression_type(operation.get("expr"), states, controls, env=local_env)
                target = operation.get("target")
                if op == "assign" and (target not in states or states[target] != t):
                    raise Unsupported("Invalid state assignment")
                if op == "set_text" and (target not in controls or controls[target]["type"] not in {"text", "button", "input"} or t != "string"):
                    raise Unsupported("set_text requires text widget and string")
                if op == "set_picker" and (target not in controls or controls[target]["type"] != "picker" or t != "int"):
                    raise Unsupported("set_picker requires picker widget and int")
            elif op == "pref_commit":
                if not local_env["allow_activity"]:
                    raise Unsupported("Storage commit not allowed inside pure functions")
                store = operation.get("store")
                if store not in stores:
                    raise Unsupported("Undeclared storage store in pref_commit: " + str(store))
                edits = operation.get("edits")
                if not isinstance(edits, list) or len(edits) > 200:
                    raise Unsupported("Invalid pref_commit edits list")
                for edit in edits:
                    if not isinstance(edit, dict):
                        raise Unsupported("Invalid pref_commit edit")
                    action = edit.get("action")
                    if action == "clear":
                        continue
                    if action == "remove":
                        if expression_type(edit.get("key"), states, controls, env=local_env) != "string":
                            raise Unsupported("pref_commit remove key must be string")
                    elif action == "put":
                        if expression_type(edit.get("key"), states, controls, env=local_env) != "string":
                            raise Unsupported("pref_commit put key must be string")
                        vt = edit.get("value_type")
                        if vt not in PREF_TYPES:
                            raise Unsupported("Unsupported pref_commit put value_type")
                        if expression_type(edit.get("value"), states, controls, env=local_env) != vt:
                            raise Unsupported("pref_commit put value type mismatch")
                    else:
                        raise Unsupported("Unknown pref_commit edit action: " + str(action))
            elif op == "if":
                if expression_type(operation.get("condition"), states, controls, env=local_env) != "bool":
                    raise Unsupported("if requires bool")
                validate_ops(operation.get("then"), local_env, return_type=return_type, depth=depth + 1)
                validate_ops(operation.get("else", []), local_env, return_type=return_type, depth=depth + 1)
            elif op == "try":
                if not local_env["allow_activity"]:
                    raise Unsupported("try is not allowed inside pure functions")
                validate_ops(operation.get("body"), local_env, return_type=return_type, depth=depth + 1)
                validate_ops(operation.get("catch"), local_env, return_type=return_type, depth=depth + 1)
            else:
                raise Unsupported("Unknown operation: " + str(op))

    for fn in raw_functions:
        fn_env = {
            "locals": {p["name"]: p["type"] for p in fn["params"]},
            "stores": set(),
            "arrays": arrays,
            "functions": functions,
            "allow_activity": False,
        }
        validate_ops(fn.get("operations"), fn_env, return_type=fn["return_type"])
        if not _definite_return(fn["operations"]):
            raise Unsupported("IR function must return on all control-flow paths: " + fn["name"])

    base_env = {
        "locals": {},
        "stores": stores,
        "arrays": arrays,
        "functions": functions,
        "allow_activity": True,
    }
    validate_ops(ir.get("on_start", []), base_env)
    validate_ops(ir.get("on_pause", []), base_env)

    raw_save = ir.get("on_save_instance_state", [])
    if not isinstance(raw_save, list):
        raise Unsupported("on_save_instance_state must be a list")
    for entry in raw_save:
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or not entry["key"]:
            raise Unsupported("Invalid on_save_instance_state entry")
        vt = entry.get("value_type")
        if vt not in PREF_TYPES:
            raise Unsupported("Unsupported on_save_instance_state value_type")
        if expression_type(entry.get("expr"), states, controls, env=base_env) != vt:
            raise Unsupported("on_save_instance_state expr type mismatch")

    handlers = {}
    for handler in ir.get("handlers", []):
        if not isinstance(handler, dict):
            raise Unsupported("Invalid handler")
        n = handler.get("name")
        if not isinstance(n, str) or not IDENTIFIER.fullmatch(n) or n in handlers:
            raise Unsupported("Invalid/duplicate handler")
        h_env = {**base_env, "locals": {}}
        if "param" in handler or "param_type" in handler:
            pname, ptype = handler.get("param"), handler.get("param_type")
            if (not isinstance(pname, str) or not IDENTIFIER.fullmatch(pname)
                    or pname in states or ptype != "int"):
                raise Unsupported("Handler parameter must be unshadowed int")
            h_env["locals"] = {pname: ptype}
        validate_ops(handler.get("operations"), h_env)
        handlers[n] = handler

    for w in controls.values():
        if "on_click" in w:
            if w["type"] != "button" or w["on_click"] not in handlers or "param" in handlers[w["on_click"]]:
                raise Unsupported("Invalid click handler")
        if "on_change" in w:
            if w["type"] != "picker" or w["on_change"] not in handlers or handlers[w["on_change"]].get("param_type") != "int":
                raise Unsupported("Invalid picker change handler")
    return states, controls


def _coerce_value(target_type, value):
    if target_type == "double":
        return float(value)
    if target_type == "long":
        return int64(int(value))
    if target_type == "int":
        return int32(int(value))
    return value


def run_trace(ir, actions, storage=None, saved_state=None):
    state_types, control = validate_ir(ir)
    arrays = ir.get("arrays", {})
    functions = {fn["name"]: fn for fn in ir.get("functions", [])}
    handlers = {h["name"]: h for h in ir["handlers"]}
    stores = {entry["store"]: {} for entry in ir.get("storage", [])}
    if storage is not None:
        for store_name, kvs in storage.items():
            if store_name in stores:
                stores[store_name] = deepcopy(kvs)

    state = {}
    text = {}
    pickers = {}
    active_saved = deepcopy(saved_state) if saved_state is not None else None

    def picker_display(ident):
        node = control[ident]
        val = pickers[ident]
        if "labels" in node:
            return node["labels"][val - node["min"]]
        return str(val)

    def make_env(locals_types, allow_activity=True):
        return {
            "locals": locals_types,
            "stores": set(stores),
            "arrays": arrays,
            "functions": functions,
            "allow_activity": allow_activity,
        }

    def evaluate(e, locals_vals, locals_types, allow_activity=True):
        kind = e["kind"]
        if kind == "literal":
            return e["value"]
        if kind == "long_literal":
            return int64(e["value"])
        if kind == "state":
            return state[e["name"]]
        if kind == "local":
            return locals_vals[e["name"]]
        if kind == "input":
            return text[e["id"]]
        if kind == "picker_value":
            return pickers[e["id"]]
        if kind == "array_get":
            arr = arrays[e["array"]]["values"]
            idx = evaluate(e["index"], locals_vals, locals_types, allow_activity)
            if idx < 0 or idx >= len(arr):
                raise BehaviorError("Java ArrayIndexOutOfBoundsException")
            return arr[idx]
        if kind == "call":
            fn = functions[e["function"]]
            arg_vals = [
                _coerce_value(p["type"], evaluate(arg, locals_vals, locals_types, allow_activity))
                for arg, p in zip(e["args"], fn["params"])
            ]
            fn_locals = {p["name"]: v for p, v in zip(fn["params"], arg_vals)}
            fn_types = {p["name"]: p["type"] for p in fn["params"]}
            try:
                execute(fn["operations"], fn_locals, fn_types, allow_activity=False, return_type=fn["return_type"])
            except _ReturnSignal as sig:
                return sig.value
            raise BehaviorError("IR function exited without returning")
        if kind == "cast":
            val = evaluate(e["expr"], locals_vals, locals_types, allow_activity)
            src_t = expression_type(e["expr"], state_types, control, env=make_env(locals_types, allow_activity))
            dst_t = e["target_type"]
            if dst_t == "double":
                return float(val)
            if dst_t == "int":
                if src_t == "double":
                    return double_to_int32(val)
                return int32(val)
            if dst_t == "long":
                if src_t == "double":
                    return double_to_int64(val)
                return int64(val)
            raise BehaviorError("Unsupported cast")
        if kind == "ternary":
            cond = evaluate(e["condition"], locals_vals, locals_types, allow_activity)
            branch = e["then"] if cond else e["else"]
            res_t = expression_type(e, state_types, control, env=make_env(locals_types, allow_activity))
            return _coerce_value(res_t, evaluate(branch, locals_vals, locals_types, allow_activity))
        if kind == "format_fixed":
            val = float(evaluate(e["expr"], locals_vals, locals_types, allow_activity))
            return format_fixed(val, e["decimals"])
        if kind == "pref_get":
            key = evaluate(e["key"], locals_vals, locals_types, allow_activity)
            default = evaluate(e["default"], locals_vals, locals_types, allow_activity)
            store = stores[e["store"]]
            if key not in store:
                return default
            stored_t, stored_v = store[key]
            if stored_t != e["value_type"]:
                raise BehaviorError("Java ClassCastException on SharedPreferences key: " + key)
            return stored_v
        if kind == "has_saved_state":
            return active_saved is not None
        if kind == "saved_state_get":
            key = evaluate(e["key"], locals_vals, locals_types, allow_activity)
            default = evaluate(e["default"], locals_vals, locals_types, allow_activity)
            if active_saved is None or key not in active_saved:
                return default
            stored_t, stored_v = active_saved[key]
            return stored_v if stored_t == e["value_type"] else default
        if kind == "to_string":
            src_t = expression_type(e["expr"], state_types, control, env=make_env(locals_types, allow_activity))
            return java_string(evaluate(e["expr"], locals_vals, locals_types, allow_activity), src_t)
        if kind == "parse_int":
            return parse_int(evaluate(e["expr"], locals_vals, locals_types, allow_activity))
        if kind == "parse_double":
            return parse_digit_double(evaluate(e["expr"], locals_vals, locals_types, allow_activity), BehaviorError)
        if kind == "unary":
            v = evaluate(e["operand"], locals_vals, locals_types, allow_activity)
            if e["operator"] == "-":
                et = expression_type(e, state_types, control, env=make_env(locals_types, allow_activity))
                if et == "double":
                    return -v
                if et == "long":
                    return int64(-v)
                return int32(-v)
            return not v
        op = e["operator"]
        a = evaluate(e["left"], locals_vals, locals_types, allow_activity)
        if op == "&&":
            return a and evaluate(e["right"], locals_vals, locals_types, allow_activity)
        if op == "||":
            return a or evaluate(e["right"], locals_vals, locals_types, allow_activity)
        b = evaluate(e["right"], locals_vals, locals_types, allow_activity)
        env = make_env(locals_types, allow_activity)
        lt = expression_type(e["left"], state_types, control, env=env)
        rt = expression_type(e["right"], state_types, control, env=env)
        if op == "+" and "string" in (lt, rt):
            return java_string(a, lt) + java_string(b, rt)
        if op in {"+", "-", "*", "/", "%"}:
            res_t = expression_type(e, state_types, control, env=env)
            if res_t == "double":
                af, bf = float(a), float(b)
                if op == "+": return af + bf
                if op == "-": return af - bf
                if op == "*": return af * bf
                if op == "/": return double_divide(af, bf)
                if bf == 0 or math.isinf(af) or math.isnan(af) or math.isnan(bf): return math.nan
                if math.isinf(bf): return af
                return math.fmod(af, bf)
            wrap = int64 if res_t == "long" else int32
            if op == "+": return wrap(a + b)
            if op == "-": return wrap(a - b)
            if op == "*": return wrap(a * b)
            if b == 0:
                raise BehaviorError("Java ArithmeticException: divide by zero")
            q = (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
            return wrap(q if op == "/" else a - q * b)
        if lt == "double" or rt == "double":
            a, b = float(a), float(b)
        return {"==": lambda: a == b, "!=": lambda: a != b, "<": lambda: a < b,
                "<=": lambda: a <= b, ">": lambda: a > b, ">=": lambda: a >= b}[op]()

    def execute(ops, locals_vals, locals_types, allow_activity=True, return_type=None):
        lv = dict(locals_vals)
        lt = dict(locals_types)
        for o in ops:
            op = o["op"]
            if op == "local_decl":
                val = _coerce_value(o["type"], evaluate(o["expr"], lv, lt, allow_activity))
                lv[o["name"]] = val
                lt[o["name"]] = o["type"]
            elif op == "local_assign":
                val = _coerce_value(lt[o["name"]], evaluate(o["expr"], lv, lt, allow_activity))
                lv[o["name"]] = val
            elif op == "return":
                val = _coerce_value(return_type, evaluate(o["expr"], lv, lt, allow_activity))
                raise _ReturnSignal(val)
            elif op == "assign":
                state[o["target"]] = evaluate(o["expr"], lv, lt, allow_activity)
            elif op == "set_text":
                value = evaluate(o["expr"], lv, lt, allow_activity)
                if control[o["target"]].get("input_filter") == "digits":
                    value = re.sub(r"[^0-9]", "", value)
                text[o["target"]] = value
            elif op == "set_picker":
                node = control[o["target"]]
                val = evaluate(o["expr"], lv, lt, allow_activity)
                if val < node["min"]:
                    val = node["min"]
                elif val > node["max"]:
                    val = node["max"]
                pickers[o["target"]] = val
                text[o["target"]] = picker_display(o["target"])
            elif op == "pref_commit":
                store = stores[o["store"]]
                has_clear = any(ed["action"] == "clear" for ed in o["edits"])
                staged_ops = []
                for ed in o["edits"]:
                    if ed["action"] == "clear":
                        continue
                    k = evaluate(ed["key"], lv, lt, allow_activity)
                    if ed["action"] == "remove":
                        staged_ops.append(("remove", k, None, None))
                    else:
                        v = evaluate(ed["value"], lv, lt, allow_activity)
                        staged_ops.append(("put", k, ed["value_type"], v))
                if has_clear:
                    store.clear()
                for act, k, vt, v in staged_ops:
                    if act == "remove":
                        store.pop(k, None)
                    else:
                        store[k] = (vt, v)
            elif op == "try":
                try:
                    execute(o["body"], lv, lt, allow_activity, return_type)
                except BehaviorError:
                    execute(o["catch"], lv, lt, allow_activity, return_type)
            else:
                branch = o["then"] if evaluate(o["condition"], lv, lt, allow_activity) else o.get("else", [])
                execute(branch, lv, lt, allow_activity, return_type)
            for k in locals_vals:
                if k in lv:
                    locals_vals[k] = lv[k]

    def cold_start(keep_saved=False):
        nonlocal state, text, pickers, active_saved
        if not keep_saved:
            active_saved = None
        state = {s["name"]: s["initial"] for s in ir["state"]}
        pickers = {k: v["initial"] for k, v in control.items() if v["type"] == "picker"}
        text = {k: v.get("text", "") for k, v in control.items() if v["type"] in {"text", "button", "input"}}
        for k in pickers:
            text[k] = picker_display(k)
        execute(ir.get("on_start", []), {}, {})

    def snapshot():
        snap = {"state": deepcopy(state), "text": deepcopy(text)}
        if pickers:
            snap["picker"] = deepcopy(pickers)
        if stores:
            snap["storage"] = {s: {k: v for k, (_, v) in kvs.items()} for s, kvs in stores.items()}
        return snap

    cold_start(keep_saved=True)
    snapshots = [snapshot()]
    for action in actions:
        if set(action) == {"input", "text"} and action["input"] in control and control[action["input"]]["type"] == "input" and isinstance(action["text"], str):
            value = action["text"]
            if control[action["input"]].get("input_filter") == "digits":
                value = re.sub(r"[^0-9]", "", value)
            text[action["input"]] = value
        elif set(action) == {"click"} and action["click"] in control and "on_click" in control[action["click"]]:
            execute(handlers[control[action["click"]]["on_click"]]["operations"], {}, {})
        elif (set(action) == {"select", "value"} and action["select"] in control
              and control[action["select"]]["type"] == "picker" and type(action["value"]) is int):
            ident = action["select"]
            node = control[ident]
            val = action["value"]
            if val < node["min"] or val > node["max"]:
                raise BehaviorError("Picker value out of range")
            old_val = pickers[ident]
            pickers[ident] = val
            text[ident] = picker_display(ident)
            if "on_change" in node and old_val != val:
                h = handlers[node["on_change"]]
                execute(h["operations"], {h["param"]: val}, {h["param"]: h["param_type"]})
        elif action == {"pause": True}:
            execute(ir.get("on_pause", []), {}, {})
        elif action == {"restart": True}:
            cold_start(keep_saved=False)
        else:
            raise BehaviorError("Invalid trace action")
        snapshots.append(snapshot())
    return {"execution": "host_ir_interpreter_only", "device_execution": False, "snapshots": snapshots}
