"""Small typed IR, Java int32 semantics, and an explicitly HOST-ONLY oracle.

This interpreter checks our IR contract. It is not Android or HarmonyOS device
execution and must never be reported as cross-platform behavioral equivalence.
"""
from copy import deepcopy
import math
import re
from .floating import double_string, parse_digit_double, double_divide


class Unsupported(ValueError):
    pass


class BehaviorError(ValueError):
    pass


IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def int32(n):
    return ((n + 2**31) % 2**32) - 2**31


def java_string(value):
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is float:
        return double_string(value)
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
        if node.get("type") not in {"column", "row", "text", "button", "input"}:
            raise Unsupported("Unsupported widget")
        if not isinstance(node.get("text", ""), str):
            raise Unsupported("Widget text must be a string")
        if 'input_filter' in node and (node['type'] != 'input' or node['input_filter'] != 'digits'):
            raise Unsupported("Unsupported input filter")
        result[ident] = node
        children = node.get("children", [])
        if not isinstance(children, list) or (children and node["type"] not in {"column", "row"}):
            raise Unsupported("Invalid children")
        for child in children:
            visit(child, depth + 1)
    visit(ir.get("ui"))
    return result


def expression_type(expr, states, controls, depth=0):
    if depth > 30 or not isinstance(expr, dict):
        raise Unsupported("Invalid/deep expression")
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
    if kind == "state":
        if expr.get("name") not in states:
            raise Unsupported("Unknown state")
        return states[expr["name"]]
    if kind == "input":
        if expr.get("id") not in controls or controls[expr["id"]]["type"] != "input":
            raise Unsupported("Unknown input")
        return "string"
    if kind == 'parse_double':
        value = expr.get('expr')
        if (not isinstance(value, dict) or value.get('kind') != 'input'
                or controls.get(value.get('id'), {}).get('input_filter') != 'digits'):
            raise Unsupported('parse_double requires a proven digits-filtered input')
        expression_type(value, states, controls, depth + 1)
        return 'double'
    if kind in {"parse_int", "to_string"}:
        t = expression_type(expr.get("expr"), states, controls, depth + 1)
        if kind == "parse_int" and t != "string":
            raise Unsupported("parse_int requires string")
        return "int" if kind == "parse_int" else "string"
    if kind == "unary":
        t = expression_type(expr.get("operand"), states, controls, depth + 1)
        if expr.get('operator') == '-' and t in {'int', 'double'}:
            return t
        if (expr.get("operator"), t) == ("!", "bool"):
            return "bool"
        raise Unsupported("Unsupported unary operation")
    if kind == "binary":
        left = expression_type(expr.get("left"), states, controls, depth + 1)
        right = expression_type(expr.get("right"), states, controls, depth + 1)
        op = expr.get("operator")
        if op == "+" and "string" in (left, right):
            return "string"
        if op in {"+", "-", "*", "/", "%"} and left == right == "int":
            return "int"
        if op in {'+', '-', '*', '/', '%'} and left in {'int', 'double'} and right in {'int', 'double'}:
            return 'double'
        if op in {"<", "<=", ">", ">="} and left in {'int', 'double'} and right in {'int', 'double'}:
            return "bool"
        if op in {"==", "!="} and left == right and left != "string":
            return "bool"
        if op in {"&&", "||"} and left == right == "bool":
            return "bool"
        raise Unsupported("Unsupported typed binary operation")
    raise Unsupported("Unknown expression kind: " + str(kind))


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
        if not isinstance(state, dict): raise Unsupported("Invalid state")
        n, t, v = state.get("name"), state.get("type"), state.get("initial")
        if not isinstance(n, str) or not IDENTIFIER.fullmatch(n) or n in states:
            raise Unsupported("Invalid/duplicate state identifier")
        if t not in {"int", "string"} or expression_type({"kind": "literal", "value": v}, {}, {}) != t:
            raise Unsupported("Invalid state initializer")
        states[n] = t
    def operations(items, depth=0):
        if not isinstance(items, list) or len(items) > 1000 or depth > 30:
            raise Unsupported("Invalid operation list")
        for operation in items:
            if not isinstance(operation, dict): raise Unsupported("Invalid operation")
            op = operation.get("op")
            if op in {"assign", "set_text"}:
                t = expression_type(operation.get("expr"), states, controls)
                target = operation.get("target")
                if op == "assign" and (target not in states or states[target] != t):
                    raise Unsupported("Invalid state assignment")
                if op == "set_text" and (target not in controls or controls[target]["type"] not in {"text", "button", "input"} or t != "string"):
                    raise Unsupported("set_text requires text widget and string")
            elif op == "if":
                if expression_type(operation.get("condition"), states, controls) != "bool":
                    raise Unsupported("if requires bool")
                operations(operation.get("then"), depth + 1)
                operations(operation.get("else", []), depth + 1)
            elif op == 'try':
                operations(operation.get('body'), depth + 1)
                operations(operation.get('catch'), depth + 1)
            else:
                raise Unsupported("Unknown operation: " + str(op))
    operations(ir.get("on_start", []))
    handlers = set()
    for handler in ir.get("handlers", []):
        if not isinstance(handler, dict): raise Unsupported("Invalid handler")
        n = handler.get("name")
        if not isinstance(n, str) or not IDENTIFIER.fullmatch(n) or n in handlers:
            raise Unsupported("Invalid/duplicate handler")
        handlers.add(n)
        operations(handler.get("operations"))
    for w in controls.values():
        if "on_click" in w and (w["type"] != "button" or w["on_click"] not in handlers):
            raise Unsupported("Invalid click handler")
    return states, controls


def run_trace(ir, actions):
    state_types, control = validate_ir(ir)
    state = {s["name"]: s["initial"] for s in ir["state"]}
    control = widgets(ir)
    text = {k: v.get("text", "") for k, v in control.items() if v["type"] in {"text", "button", "input"}}
    handlers = {h["name"]: h["operations"] for h in ir["handlers"]}
    def evaluate(e):
        kind = e["kind"]
        if kind == "literal": return e["value"]
        if kind == "state": return state[e["name"]]
        if kind == "input": return text[e["id"]]
        if kind == "to_string": return java_string(evaluate(e["expr"]))
        if kind == "parse_int": return parse_int(evaluate(e["expr"]))
        if kind == 'parse_double': return parse_digit_double(evaluate(e['expr']), BehaviorError)
        if kind == "unary":
            v = evaluate(e["operand"])
            if e['operator'] == '-':
                return -v if expression_type(e, state_types, control) == 'double' else int32(-v)
            return not v
        op = e["operator"]
        a = evaluate(e["left"])
        if op == "&&": return a and evaluate(e["right"])
        if op == "||": return a or evaluate(e["right"])
        b = evaluate(e["right"])
        if (op in {'+', '-', '*', '/', '%'}
                and expression_type(e, state_types, control) == 'double'):
            a, b = float(a), float(b)
            if op == '+': return a + b
            if op == '-': return a - b
            if op == '*': return a * b
            if op == '/': return double_divide(a, b)
            if b == 0 or math.isinf(a) or math.isnan(a) or math.isnan(b): return math.nan
            if math.isinf(b): return a
            return math.fmod(a, b)
        if op == "+": return java_string(a) + java_string(b) if isinstance(a, str) or isinstance(b, str) else int32(a + b)
        if op == "-": return int32(a - b)
        if op == "*": return int32(a * b)
        if op in {"/", "%"}:
            if b == 0: raise BehaviorError("Java ArithmeticException: divide by zero")
            q = (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
            return int32(q if op == "/" else a - q * b)
        return {"==": lambda: a == b, "!=": lambda: a != b, "<": lambda: a < b,
                "<=": lambda: a <= b, ">": lambda: a > b, ">=": lambda: a >= b}[op]()
    def execute(ops):
        for o in ops:
            if o["op"] == "assign": state[o["target"]] = evaluate(o["expr"])
            elif o["op"] == "set_text":
                value = evaluate(o['expr'])
                if control[o['target']].get('input_filter') == 'digits':
                    value = re.sub(r'[^0-9]', '', value)
                text[o['target']] = value
            elif o['op'] == 'try':
                try:
                    execute(o['body'])
                except BehaviorError:
                    execute(o['catch'])
            else: execute(o["then"] if evaluate(o["condition"]) else o.get("else", []))
    execute(ir.get("on_start", []))
    def snapshot(): return {"state": deepcopy(state), "text": deepcopy(text)}
    snapshots = [snapshot()]
    for action in actions:
        if set(action) == {"input", "text"} and action["input"] in control and control[action["input"]]["type"] == "input" and isinstance(action["text"], str):
            value = action['text']
            if control[action['input']].get('input_filter') == 'digits':
                value = re.sub(r'[^0-9]', '', value)
            text[action["input"]] = value
        elif set(action) == {"click"} and action["click"] in control and "on_click" in control[action["click"]]:
            execute(handlers[control[action["click"]]["on_click"]])
        else: raise BehaviorError("Invalid trace action")
        snapshots.append(snapshot())
    return {"execution": "host_ir_interpreter_only", "device_execution": False, "snapshots": snapshots}
