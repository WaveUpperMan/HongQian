"""Small typed IR, Java scalar/storage semantics, and an explicitly HOST-ONLY oracle.

This interpreter checks our IR contract. It is not Android or HarmonyOS device
execution and must never be reported as cross-platform behavioral equivalence.
"""
from copy import deepcopy
import math
import re
from .decimal_math import (
    JavaBigDecimal,
    decimal_format_us,
    decimal_parse_us,
    parse_double_general,
    parse_float32,
)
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


class _VoidReturnSignal(Exception):
    pass


IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
NUMERIC_TYPES = {"int", "long", "double"}
SCALAR_TYPES = {"int", "long", "double", "string", "bool", "decimal"}
SHARED_TYPES = {"int", "long", "double", "string", "bool"}
PREF_TYPES = {"int", "string", "bool"}
STATE_TYPES = {"int", "string", "bool", "string_set"}
VISIBILITY_VALUES = {"visible", "invisible", "gone"}
LEAF_WIDGET_TYPES = {"text", "button", "input", "picker", "slider", "list", "webview"}
ORIENTATION_VALUES = {
    "unspecified", "portrait", "landscape",
    "auto_rotation_landscape", "auto_rotation_portrait", "auto_rotation",
}
FORBIDDEN_ASSET_EXTS = (".so", ".dex", ".apk", ".jar", ".odex", ".vdex", ".art")


def validate_asset_relpath(rel_path):
    if not isinstance(rel_path, str) or not rel_path or len(rel_path.encode("utf-8")) > 256:
        raise Unsupported("Asset path must be a nonempty UTF-8 string <= 256 bytes")
    if rel_path.startswith("/") or "\\" in rel_path or "\x00" in rel_path or ":" in rel_path:
        raise Unsupported("Asset path contains unsafe characters: " + rel_path)
    parts = rel_path.split("/")
    if any(p in {"", ".", ".."} for p in parts):
        raise Unsupported("Asset path must be canonical relative path: " + rel_path)
    if rel_path.lower().endswith(FORBIDDEN_ASSET_EXTS):
        raise Unsupported("Executable/native binary inside assets/ is unsupported: " + rel_path)
    return rel_path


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


def widgets(ir, page_id=None):
    if page_id is not None and isinstance(ir, dict) and "pages" in ir:
        for page in ir["pages"]:
            if isinstance(page, dict) and page.get("id") == page_id:
                return widgets(page)
        raise Unsupported("Unknown IR page: " + str(page_id))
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
        if kind not in {"column", "row", "text", "button", "input", "picker", "slider", "list", "webview"}:
            raise Unsupported("Unsupported widget")
        if not isinstance(node.get("text", ""), str):
            raise Unsupported("Widget text must be a string")
        if "enabled" in node and type(node["enabled"]) is not bool:
            raise Unsupported("Widget enabled must be bool")
        if "visible" in node and (kind not in LEAF_WIDGET_TYPES or node["visible"] not in VISIBILITY_VALUES):
            raise Unsupported("Widget visible must be visible/invisible/gone on leaf widget")
        if "hint" in node and (kind != "input" or not isinstance(node["hint"], str)):
            raise Unsupported("Widget hint requires input widget and string")
        if "initial_focus" in node and (type(node["initial_focus"]) is not bool or kind not in {"text", "button", "input"}):
            raise Unsupported("Widget initial_focus must be bool on leaf text/button/input")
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
        if kind == "slider":
            lo, hi, init = node.get("min", 0), node.get("max", 100), node.get("initial", 0)
            if (type(lo) is not int or type(hi) is not int or type(init) is not int
                    or lo != 0 or not (0 <= init <= hi < 2**31)):
                raise Unsupported("Slider requires min=0 and valid int32 0 <= initial <= max")
        if kind == "list":
            if "items_array" in node and (not isinstance(node["items_array"], str) or not IDENTIFIER.fullmatch(node["items_array"])):
                raise Unsupported("List items_array must be a valid array identifier")
            if "selected" in node and (type(node["selected"]) is not int or node["selected"] < 0):
                raise Unsupported("List selected must be non-negative int")
        if kind == "webview":
            if "entry_asset" in node:
                validate_asset_relpath(node["entry_asset"])
            for flag in ("js_enabled", "dom_storage", "file_access", "media_gesture"):
                if flag in node and type(node[flag]) is not bool:
                    raise Unsupported(f"WebView {flag} must be bool")
        result[ident] = node
        children = node.get("children", [])
        if not isinstance(children, list) or (children and kind not in {"column", "row"}):
            raise Unsupported("Invalid children")
        for child in children:
            visit(child, depth + 1)

    visit(ir.get("ui"))
    if sum(1 for node in result.values() if node.get("initial_focus") is True) > 1:
        raise Unsupported("At most one widget may declare initial_focus")
    reserved = set()
    for ident, node in result.items():
        if node["type"] == "picker":
            for suffix in ("_dec", "_inc", "_picker"):
                derived = ident + suffix
                if derived in result or derived in reserved:
                    raise Unsupported("Picker auxiliary widget ID collides: " + derived)
                reserved.add(derived)
        elif node["type"] == "slider":
            for suffix in ("_dec", "_inc", "_val", "_slider"):
                derived = ident + suffix
                if derived in result or derived in reserved:
                    raise Unsupported("Slider auxiliary widget ID collides: " + derived)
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
    arrays2d = env.get("arrays2d", {})
    shared_states = env.get("shared_states", {})
    functions = env.get("functions", {})
    allow_activity = env.get("allow_activity", True)
    allow_shared = env.get("allow_shared", allow_activity)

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
        if not allow_activity or expr.get("name") not in states or states[expr["name"]] not in PREF_TYPES:
            raise Unsupported("Unknown state")
        return states[expr["name"]]
    if kind == "shared_state":
        name = expr.get("name")
        if not (allow_activity or allow_shared) or name not in shared_states:
            raise Unsupported("Unknown shared state: " + str(name))
        return shared_states[name]
    if kind == "local":
        name = expr.get("name")
        if name not in locals_map:
            raise Unsupported("Unknown local: " + str(name))
        return locals_map[name]
    if kind == "input":
        if not allow_activity or expr.get("id") not in controls or controls[expr["id"]]["type"] != "input":
            raise Unsupported("Unknown input")
        return "string"
    if kind == "widget_text":
        if (not allow_activity or expr.get("id") not in controls
                or controls[expr["id"]]["type"] not in {"text", "button", "input"}):
            raise Unsupported("Unknown text widget")
        return "string"
    if kind == "string_len":
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("string_len requires string")
        return "int"
    if kind == "string_is_empty":
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("string_is_empty requires string")
        return "bool"
    if kind == "string_eq":
        if (expression_type(expr.get("left"), states, controls, depth + 1, env=env) != "string"
                or expression_type(expr.get("right"), states, controls, depth + 1, env=env) != "string"):
            raise Unsupported("string_eq requires two strings")
        return "bool"
    if kind == "set_is_empty":
        sname = expr.get("set")
        if not allow_activity or states.get(sname) != "string_set":
            raise Unsupported("Unknown string_set state: " + str(sname))
        return "bool"
    if kind == "set_contains":
        sname = expr.get("set")
        if not allow_activity or states.get(sname) != "string_set":
            raise Unsupported("Unknown string_set state: " + str(sname))
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("set_contains requires string element")
        return "bool"
    if kind == "set_contains_all":
        sname, oname = expr.get("set"), expr.get("other")
        if not allow_activity or states.get(sname) != "string_set" or states.get(oname) != "string_set":
            raise Unsupported("set_contains_all requires two string_set states")
        return "bool"
    if kind == "decimal_format":
        min_f = expr.get("min_fraction_digits")
        max_f = expr.get("max_fraction_digits")
        grp = expr.get("grouping")
        if (type(min_f) is not int or type(max_f) is not int or type(grp) is not bool
                or not (0 <= min_f <= max_f <= 12)):
            raise Unsupported("Invalid decimal_format parameters")
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) not in NUMERIC_TYPES:
            raise Unsupported("decimal_format requires numeric operand")
        return "string"
    if kind == "decimal_parse":
        if type(expr.get("grouping")) is not bool:
            raise Unsupported("decimal_parse requires bool grouping")
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("decimal_parse requires string")
        return "double"
    if kind == "parse_double_general":
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("parse_double_general requires string")
        return "double"
    if kind == "parse_float32":
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("parse_float32 requires string")
        return "double"
    if kind == "bd_from_double":
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) not in NUMERIC_TYPES:
            raise Unsupported("bd_from_double requires numeric operand")
        return "decimal"
    if kind == "bd_op":
        op = expr.get("operator")
        prec = expr.get("precision", 0)
        if op not in {"+", "-", "*", "/"} or type(prec) is not int:
            raise Unsupported("Invalid bd_op")
        if op == "/" and prec != 16:
            raise Unsupported("bd_op division requires MathContext.DECIMAL64 precision=16")
        if op != "/" and prec != 0:
            raise Unsupported("Non-division bd_op requires precision=0")
        if (expression_type(expr.get("left"), states, controls, depth + 1, env=env) != "decimal"
                or expression_type(expr.get("right"), states, controls, depth + 1, env=env) != "decimal"):
            raise Unsupported("bd_op requires decimal operands")
        return "decimal"
    if kind == "bd_strip_zeros":
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "decimal":
            raise Unsupported("bd_strip_zeros requires decimal operand")
        return "decimal"
    if kind == "bd_to_double":
        if expression_type(expr.get("expr"), states, controls, depth + 1, env=env) != "decimal":
            raise Unsupported("bd_to_double requires decimal operand")
        return "double"
    if kind == "try_expr":
        lt = expression_type(expr.get("try"), states, controls, depth + 1, env=env)
        rt = expression_type(expr.get("catch"), states, controls, depth + 1, env=env)
        if lt == rt:
            return lt
        if lt in NUMERIC_TYPES and rt in NUMERIC_TYPES:
            return _numeric_promotion(lt, rt)
        raise Unsupported("try_expr branches must have compatible types")
    if kind == "picker_value":
        if not allow_activity or expr.get("id") not in controls or controls[expr["id"]]["type"] != "picker":
            raise Unsupported("Unknown picker")
        return "int"
    if kind in {"slider_max", "slider_value"}:
        if not allow_activity or expr.get("id") not in controls or controls[expr["id"]]["type"] != "slider":
            raise Unsupported("Unknown slider")
        return "int"
    if kind == "array_get":
        arr_name = expr.get("array")
        if arr_name not in arrays:
            raise Unsupported("Unknown constant array: " + str(arr_name))
        if expression_type(expr.get("index"), states, controls, depth + 1, env=env) != "int":
            raise Unsupported("Array index must be int")
        return arrays[arr_name]["element_type"]
    if kind == "array_len":
        arr_name = expr.get("array")
        if arr_name not in arrays:
            raise Unsupported("Unknown constant array: " + str(arr_name))
        return "int"
    if kind == "array2d_get":
        arr_name = expr.get("array")
        if arr_name not in arrays2d:
            raise Unsupported("Unknown constant 2D array: " + str(arr_name))
        if (expression_type(expr.get("row"), states, controls, depth + 1, env=env) != "int"
                or expression_type(expr.get("col"), states, controls, depth + 1, env=env) != "int"):
            raise Unsupported("2D array indices must be int")
        return arrays2d[arr_name]["element_type"]
    if kind == "array2d_len":
        arr_name = expr.get("array")
        if arr_name not in arrays2d:
            raise Unsupported("Unknown constant 2D array: " + str(arr_name))
        return "int"
    if kind == "call":
        fn_name = expr.get("function")
        if fn_name not in functions:
            raise Unsupported("Unknown IR function: " + str(fn_name))
        fn = functions[fn_name]
        if fn["return_type"] == "void":
            raise Unsupported("Void IR function cannot be called as expression: " + fn_name)
        if fn.get("allow_shared") and not (allow_activity or allow_shared):
            raise Unsupported("Pure function cannot call shared-state function: " + fn_name)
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
        if not (allow_activity or allow_shared):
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
    if kind == "intent_extra":
        if not allow_activity:
            raise Unsupported("Intent extra read not allowed in pure function")
        if expression_type(expr.get("key"), states, controls, depth + 1, env=env) != "string":
            raise Unsupported("intent_extra key must be string")
        vt = expr.get("value_type")
        if vt not in PREF_TYPES:
            raise Unsupported("Unsupported intent_extra value_type")
        if expression_type(expr.get("default"), states, controls, depth + 1, env=env) != vt:
            raise Unsupported("intent_extra default must match value_type")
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
        if (node.get("kind") == "call" or node.get("op") == "call_void") and isinstance(node.get("function"), str):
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

    if "orientation" in ir:
        if ir["orientation"] not in ORIENTATION_VALUES:
            raise Unsupported("Unsupported IR orientation: " + str(ir["orientation"]))

    rawfile_paths = set()
    if "rawfile_assets" in ir:
        raw_assets = ir["rawfile_assets"]
        if not isinstance(raw_assets, list) or len(raw_assets) > 500:
            raise Unsupported("rawfile_assets must be a list of <= 500 asset descriptors")
        total_asset_bytes = 0
        for item in raw_assets:
            if not isinstance(item, dict):
                raise Unsupported("Invalid rawfile_assets entry")
            ap = validate_asset_relpath(item.get("path"))
            if ap in rawfile_paths:
                raise Unsupported("Duplicate rawfile_assets path: " + ap)
            sz = item.get("bytes")
            digest = item.get("sha256")
            if type(sz) is not int or sz < 0 or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                raise Unsupported("Invalid rawfile_assets metadata for: " + ap)
            if "content_base64" in item and not isinstance(item["content_base64"], str):
                raise Unsupported("Invalid rawfile_assets content_base64 for: " + ap)
            total_asset_bytes += sz
            if total_asset_bytes > 50 * 1024 * 1024:
                raise Unsupported("rawfile_assets total size exceeds 50 MiB limit")
            rawfile_paths.add(ap)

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

    arrays2d = {}
    raw_arrays2d = ir.get("arrays2d", {})
    if not isinstance(raw_arrays2d, dict):
        raise Unsupported("arrays2d must be an object")
    for arr_name, spec in raw_arrays2d.items():
        if not isinstance(arr_name, str) or not IDENTIFIER.fullmatch(arr_name) or not isinstance(spec, dict):
            raise Unsupported("Invalid constant 2D array entry")
        elem = spec.get("element_type")
        rows = spec.get("rows")
        if elem not in {"int", "double", "string"} or not isinstance(rows, list) or not rows or len(rows) > 5000:
            raise Unsupported("Invalid constant 2D array specification")
        for row in rows:
            if not isinstance(row, list) or not row or len(row) > 200:
                raise Unsupported("Invalid constant 2D array row")
            for v in row:
                if expression_type({"kind": "literal", "value": v}, {}, {}) != elem:
                    raise Unsupported("Constant 2D array element type mismatch")
        arrays2d[arr_name] = {"element_type": elem, "rows": rows}

    shared_states = {}
    raw_shared = ir.get("shared_state", [])
    if not isinstance(raw_shared, list):
        raise Unsupported("shared_state must be a list")
    for st in raw_shared:
        if not isinstance(st, dict):
            raise Unsupported("Invalid shared_state entry")
        n, t, v = st.get("name"), st.get("type"), st.get("initial")
        if not isinstance(n, str) or not IDENTIFIER.fullmatch(n) or n in shared_states or t not in SHARED_TYPES:
            raise Unsupported("Invalid/duplicate shared_state identifier or type")
        if t == "long":
            if type(v) is not int or not (-(2**63) <= v < 2**63):
                raise Unsupported("Invalid shared_state long initializer")
        elif expression_type({"kind": "literal", "value": v}, {}, {}) != t:
            raise Unsupported("Invalid shared_state initializer")
        shared_states[n] = t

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
        allow_sh = fn.get("allow_shared", False)
        if type(allow_sh) is not bool:
            raise Unsupported("Function allow_shared must be bool")
        ret = fn.get("return_type")
        if ret == "void":
            if not allow_sh:
                raise Unsupported("Void IR functions require allow_shared=true")
        elif ret not in SCALAR_TYPES:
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

    def validate_ops(items, env, *, p_states, p_controls, p_ids, return_type=None, depth=0):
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
                        or (local_env["allow_activity"] and name in p_states)):
                    raise Unsupported("Invalid/shadowing local declaration: " + str(name))
                et = expression_type(operation.get("expr"), p_states, p_controls, env=local_env)
                if not check_assignable(t, et):
                    raise Unsupported("Local initializer type mismatch")
                local_env["locals"][name] = t
            elif op == "local_assign":
                name = operation.get("name")
                if name not in local_env["locals"]:
                    raise Unsupported("Unknown local assignment: " + str(name))
                et = expression_type(operation.get("expr"), p_states, p_controls, env=local_env)
                if not check_assignable(local_env["locals"][name], et):
                    raise Unsupported("Local assignment type mismatch")
            elif op == "return":
                if return_type is None or return_type == "void":
                    raise Unsupported("return with value is only allowed inside non-void IR functions")
                et = expression_type(operation.get("expr"), p_states, p_controls, env=local_env)
                if not check_assignable(return_type, et):
                    raise Unsupported("Return expression type mismatch")
            elif op == "return_void":
                if not (local_env["allow_activity"] and return_type is None) and not (local_env.get("allow_shared") and return_type == "void"):
                    raise Unsupported("return_void is only allowed inside Activity handlers or void shared functions")
            elif op == "assign_shared":
                if not (local_env["allow_activity"] or local_env.get("allow_shared")):
                    raise Unsupported("Shared state mutation not allowed inside pure functions")
                target = operation.get("target")
                if target not in shared_states:
                    raise Unsupported("Unknown shared state target: " + str(target))
                et = expression_type(operation.get("expr"), p_states, p_controls, env=local_env)
                if not check_assignable(shared_states[target], et):
                    raise Unsupported("Shared state assignment type mismatch")
            elif op == "call_void":
                fn_name = operation.get("function")
                if fn_name not in functions:
                    raise Unsupported("Unknown IR function in call_void: " + str(fn_name))
                fn = functions[fn_name]
                if fn.get("allow_shared") and not (local_env["allow_activity"] or local_env.get("allow_shared")):
                    raise Unsupported("Pure function cannot call shared-state function: " + fn_name)
                args = operation.get("args")
                if not isinstance(args, list) or len(args) != len(fn["params"]):
                    raise Unsupported("call_void argument count mismatch")
                for arg, param in zip(args, fn["params"]):
                    at = expression_type(arg, p_states, p_controls, env=local_env)
                    if not check_assignable(param["type"], at):
                        raise Unsupported("call_void argument type mismatch")
            elif op in {"assign", "set_text", "set_picker", "set_enabled", "set_slider_max", "set_slider_value", "set_list_selection"}:
                if not local_env["allow_activity"]:
                    raise Unsupported("Activity mutations are not allowed inside pure functions")
                t = expression_type(operation.get("expr"), p_states, p_controls, env=local_env)
                target = operation.get("target")
                if op == "assign" and (target not in p_states or p_states[target] not in PREF_TYPES or p_states[target] != t):
                    raise Unsupported("Invalid state assignment")
                if op == "set_text" and (target not in p_controls or p_controls[target]["type"] not in {"text", "button", "input"} or t != "string"):
                    raise Unsupported("set_text requires text widget and string")
                if op == "set_picker" and (target not in p_controls or p_controls[target]["type"] != "picker" or t != "int"):
                    raise Unsupported("set_picker requires picker widget and int")
                if op == "set_enabled" and (target not in p_controls or p_controls[target]["type"] not in {"text", "button", "input", "picker", "slider"} or t != "bool"):
                    raise Unsupported("set_enabled requires widget and bool")
                if op in {"set_slider_max", "set_slider_value"} and (target not in p_controls or p_controls[target]["type"] != "slider" or t != "int"):
                    raise Unsupported(op + " requires slider widget and int")
                if op == "set_slider_value" and "fire_change" in operation and type(operation["fire_change"]) is not bool:
                    raise Unsupported("set_slider_value fire_change must be bool")
                if op == "set_list_selection" and (target not in p_controls or p_controls[target]["type"] != "list" or t != "int"):
                    raise Unsupported("set_list_selection requires list widget and int")
            elif op == "set_visibility":
                if not local_env["allow_activity"]:
                    raise Unsupported("set_visibility not allowed inside pure functions")
                target = operation.get("target")
                val = operation.get("value")
                if target not in p_controls or p_controls[target]["type"] not in LEAF_WIDGET_TYPES or val not in VISIBILITY_VALUES:
                    raise Unsupported("Invalid set_visibility target or value")
            elif op == "set_list_items":
                if not local_env["allow_activity"]:
                    raise Unsupported("set_list_items not allowed inside pure functions")
                target = operation.get("target")
                arr_name = operation.get("array")
                if target not in p_controls or p_controls[target]["type"] != "list":
                    raise Unsupported("set_list_items requires list widget")
                if arr_name not in arrays or arrays[arr_name]["element_type"] != "string":
                    raise Unsupported("set_list_items requires string constant array")
            elif op == "toast":
                if not local_env["allow_activity"]:
                    raise Unsupported("toast not allowed inside pure functions")
                if expression_type(operation.get("expr"), p_states, p_controls, env=local_env) != "string":
                    raise Unsupported("toast requires string expression")
            elif op == "open_url":
                if not local_env["allow_activity"]:
                    raise Unsupported("open_url not allowed inside pure functions")
                url = operation.get("url")
                if not isinstance(url, str) or not (url.startswith("http://") or url.startswith("https://")):
                    raise Unsupported("open_url requires literal http(s) URL")
            elif op == "request_focus":
                if not local_env["allow_activity"]:
                    raise Unsupported("request_focus is not allowed inside pure functions")
                target = operation.get("target")
                if target not in p_controls or p_controls[target]["type"] not in {"text", "button", "input"}:
                    raise Unsupported("request_focus requires text/button/input widget")
            elif op in {"set_add", "set_remove"}:
                if not local_env["allow_activity"]:
                    raise Unsupported("Set mutations are not allowed inside pure functions")
                sname = operation.get("set")
                if p_states.get(sname) != "string_set":
                    raise Unsupported("Unknown string_set state: " + str(sname))
                if expression_type(operation.get("expr"), p_states, p_controls, env=local_env) != "string":
                    raise Unsupported(op + " requires string element")
            elif op == "set_clear":
                if not local_env["allow_activity"]:
                    raise Unsupported("Set mutations are not allowed inside pure functions")
                sname = operation.get("set")
                if p_states.get(sname) != "string_set":
                    raise Unsupported("Unknown string_set state: " + str(sname))
            elif op == "pref_commit":
                if not (local_env["allow_activity"] or local_env.get("allow_shared")):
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
                        if expression_type(edit.get("key"), p_states, p_controls, env=local_env) != "string":
                            raise Unsupported("pref_commit remove key must be string")
                    elif action == "put":
                        if expression_type(edit.get("key"), p_states, p_controls, env=local_env) != "string":
                            raise Unsupported("pref_commit put key must be string")
                        vt = edit.get("value_type")
                        if vt not in PREF_TYPES:
                            raise Unsupported("Unsupported pref_commit put value_type")
                        if expression_type(edit.get("value"), p_states, p_controls, env=local_env) != vt:
                            raise Unsupported("pref_commit put value type mismatch")
                    else:
                        raise Unsupported("Unknown pref_commit edit action: " + str(action))
            elif op == "navigate":
                if not local_env["allow_activity"]:
                    raise Unsupported("navigate not allowed inside pure functions")
                target = operation.get("target")
                if not isinstance(target, str) or target not in p_ids:
                    raise Unsupported("Unknown navigate target page: " + str(target))
                params = operation.get("params", [])
                if not isinstance(params, list) or len(params) > 50:
                    raise Unsupported("Invalid navigate params list")
                if "finish_current" in operation and type(operation["finish_current"]) is not bool:
                    raise Unsupported("navigate finish_current must be bool")
                for param in params:
                    if not isinstance(param, dict):
                        raise Unsupported("Invalid navigate param")
                    if expression_type(param.get("key"), p_states, p_controls, env=local_env) != "string":
                        raise Unsupported("navigate param key must be string")
                    vt = param.get("value_type")
                    if vt not in PREF_TYPES:
                        raise Unsupported("Unsupported navigate param value_type")
                    if expression_type(param.get("expr"), p_states, p_controls, env=local_env) != vt:
                        raise Unsupported("navigate param value type mismatch")
            elif op == "finish":
                if not local_env["allow_activity"]:
                    raise Unsupported("finish not allowed inside pure functions")
            elif op == "web_load":
                if not local_env["allow_activity"]:
                    raise Unsupported("web_load not allowed inside pure functions")
                target = operation.get("target")
                if target not in p_controls or p_controls[target]["type"] != "webview":
                    raise Unsupported("web_load requires webview widget")
                ap = validate_asset_relpath(operation.get("asset"))
                if ap not in rawfile_paths:
                    raise Unsupported("web_load references undeclared rawfile asset: " + ap)
            elif op == "web_go_back_or_exit":
                if not local_env["allow_activity"]:
                    raise Unsupported("web_go_back_or_exit not allowed inside pure functions")
                target = operation.get("target")
                if target not in p_controls or p_controls[target]["type"] != "webview":
                    raise Unsupported("web_go_back_or_exit requires webview widget")
            elif op == "if":
                if expression_type(operation.get("condition"), p_states, p_controls, env=local_env) != "bool":
                    raise Unsupported("if requires bool")
                validate_ops(operation.get("then"), local_env, p_states=p_states, p_controls=p_controls, p_ids=p_ids, return_type=return_type, depth=depth + 1)
                validate_ops(operation.get("else", []), local_env, p_states=p_states, p_controls=p_controls, p_ids=p_ids, return_type=return_type, depth=depth + 1)
            elif op == "try":
                if not local_env["allow_activity"]:
                    raise Unsupported("try is not allowed inside pure functions")
                validate_ops(operation.get("body"), local_env, p_states=p_states, p_controls=p_controls, p_ids=p_ids, return_type=return_type, depth=depth + 1)
                validate_ops(operation.get("catch"), local_env, p_states=p_states, p_controls=p_controls, p_ids=p_ids, return_type=return_type, depth=depth + 1)
            else:
                raise Unsupported("Unknown operation: " + str(op))

    for fn in raw_functions:
        allow_sh = fn.get("allow_shared", False)
        fn_env = {
            "locals": {p["name"]: p["type"] for p in fn["params"]},
            "stores": stores if allow_sh else set(),
            "arrays": arrays,
            "arrays2d": arrays2d,
            "shared_states": shared_states if allow_sh else {},
            "functions": functions,
            "allow_activity": False,
            "allow_shared": allow_sh,
        }
        validate_ops(fn.get("operations"), fn_env, p_states={}, p_controls={}, p_ids=set(), return_type=fn["return_type"])
        if fn["return_type"] != "void" and not _definite_return(fn["operations"]):
            raise Unsupported("IR function must return on all control-flow paths: " + fn["name"])

    def validate_page_spec(page_obj, page_ids):
        p_controls = widgets(page_obj)
        p_states = {}
        if not isinstance(page_obj.get("state"), list) or not isinstance(page_obj.get("handlers"), list):
            raise Unsupported("State/handlers must be lists")
        for st in page_obj["state"]:
            if not isinstance(st, dict):
                raise Unsupported("Invalid state")
            n, t, v = st.get("name"), st.get("type"), st.get("initial")
            if not isinstance(n, str) or not IDENTIFIER.fullmatch(n) or n in p_states:
                raise Unsupported("Invalid/duplicate state identifier")
            if t == "string_set":
                if (not isinstance(v, list) or len(v) > 200
                        or any(not isinstance(item, str) for item in v)
                        or len(set(v)) != len(v)):
                    raise Unsupported("Invalid string_set state initializer")
            elif t not in PREF_TYPES or expression_type({"kind": "literal", "value": v}, {}, {}) != t:
                raise Unsupported("Invalid state initializer")
            p_states[n] = t
        p_env = {
            "locals": {},
            "stores": stores,
            "arrays": arrays,
            "arrays2d": arrays2d,
            "shared_states": shared_states,
            "functions": functions,
            "allow_activity": True,
            "allow_shared": True,
        }
        validate_ops(page_obj.get("on_start", []), p_env, p_states=p_states, p_controls=p_controls, p_ids=page_ids)
        validate_ops(page_obj.get("on_resume", []), p_env, p_states=p_states, p_controls=p_controls, p_ids=page_ids)
        validate_ops(page_obj.get("on_pause", []), p_env, p_states=p_states, p_controls=p_controls, p_ids=page_ids)
        validate_ops(page_obj.get("on_back", []), p_env, p_states=p_states, p_controls=p_controls, p_ids=page_ids)
        raw_save = page_obj.get("on_save_instance_state", [])
        if not isinstance(raw_save, list):
            raise Unsupported("on_save_instance_state must be a list")
        for entry in raw_save:
            if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or not entry["key"]:
                raise Unsupported("Invalid on_save_instance_state entry")
            vt = entry.get("value_type")
            if vt not in PREF_TYPES:
                raise Unsupported("Unsupported on_save_instance_state value_type")
            if expression_type(entry.get("expr"), p_states, p_controls, env=p_env) != vt:
                raise Unsupported("on_save_instance_state expr type mismatch")
        p_handlers = {}
        for handler in page_obj.get("handlers", []):
            if not isinstance(handler, dict):
                raise Unsupported("Invalid handler")
            n = handler.get("name")
            if not isinstance(n, str) or not IDENTIFIER.fullmatch(n) or n in p_handlers:
                raise Unsupported("Invalid/duplicate handler")
            h_env = {**p_env, "locals": {}}
            if "param" in handler or "param_type" in handler:
                pname, ptype = handler.get("param"), handler.get("param_type")
                if (not isinstance(pname, str) or not IDENTIFIER.fullmatch(pname)
                        or pname in p_states or ptype not in {"int", "bool"}):
                    raise Unsupported("Handler parameter must be unshadowed int or bool")
                h_env["locals"] = {pname: ptype}
            validate_ops(handler.get("operations"), h_env, p_states=p_states, p_controls=p_controls, p_ids=page_ids)
            p_handlers[n] = handler
        for w in p_controls.values():
            if "on_click" in w:
                if w["type"] != "button" or w["on_click"] not in p_handlers or "param" in p_handlers[w["on_click"]]:
                    raise Unsupported("Invalid click handler")
            if "on_change" in w:
                if w["type"] not in {"picker", "slider"} or w["on_change"] not in p_handlers or p_handlers[w["on_change"]].get("param_type") != "int":
                    raise Unsupported("Invalid picker/slider change handler")
            if "on_item_click" in w:
                if w["type"] != "list" or w["on_item_click"] not in p_handlers or p_handlers[w["on_item_click"]].get("param_type") != "int":
                    raise Unsupported("Invalid list item click handler")
            if w["type"] == "list" and "items_array" in w:
                if w["items_array"] not in arrays or arrays[w["items_array"]]["element_type"] != "string":
                    raise Unsupported("List items_array must reference a string array")
            if "on_text_changed" in w:
                if w["type"] not in {"text", "button", "input"} or w["on_text_changed"] not in p_handlers or "param" in p_handlers[w["on_text_changed"]]:
                    raise Unsupported("Invalid text change handler")
            if "on_focus_change" in w:
                if w["type"] not in {"text", "button", "input"} or w["on_focus_change"] not in p_handlers or p_handlers[w["on_focus_change"]].get("param_type") != "bool":
                    raise Unsupported("Invalid focus change handler")
            if w["type"] == "webview" and "entry_asset" in w:
                if w["entry_asset"] not in rawfile_paths:
                    raise Unsupported("WebView entry_asset is not listed in rawfile_assets: " + w["entry_asset"])
        return p_states, p_controls

    if "pages" in ir:
        raw_pages = ir["pages"]
        if not isinstance(raw_pages, list) or not 2 <= len(raw_pages) <= 16:
            raise Unsupported("Multi-page IR requires 2..16 pages")
        page_ids = set()
        for p in raw_pages:
            if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not IDENTIFIER.fullmatch(p["id"]) or p["id"] in page_ids:
                raise Unsupported("Invalid or duplicate page identifier")
            page_ids.add(p["id"])
        entry_page = ir.get("entry_page")
        if entry_page not in page_ids:
            raise Unsupported("entry_page must reference a declared page")
        entry_states = entry_controls = None
        for p in raw_pages:
            ps, pc = validate_page_spec(p, page_ids)
            if p["id"] == entry_page:
                entry_states, entry_controls = ps, pc
        return entry_states, entry_controls

    return validate_page_spec(ir, set())


def _coerce_value(target_type, value):
    if target_type == "double":
        return float(value)
    if target_type == "long":
        return int64(int(value))
    if target_type == "int":
        return int32(int(value))
    return value


def run_trace(ir, actions, storage=None, saved_state=None):
    validate_ir(ir)
    arrays = ir.get("arrays", {})
    arrays2d = ir.get("arrays2d", {})
    shared_defs = ir.get("shared_state", [])
    shared_types = {s["name"]: s["type"] for s in shared_defs}
    shared_state = {}
    functions = {fn["name"]: fn for fn in ir.get("functions", [])}
    stores = {entry["store"]: {} for entry in ir.get("storage", [])}
    if storage is not None:
        for store_name, kvs in storage.items():
            if store_name in stores:
                stores[store_name] = deepcopy(kvs)

    def reset_shared():
        shared_state.clear()
        for s in shared_defs:
            shared_state[s["name"]] = deepcopy(s["initial"])

    reset_shared()
    last_toast = [None]
    last_url = [None]

    is_multipage = "pages" in ir
    if is_multipage:
        page_defs = {p["id"]: p for p in ir["pages"]}
        entry_id = ir["entry_page"]
    else:
        page_defs = {"Index": ir}
        entry_id = "Index"

    page_meta = {}
    for pid, pdef in page_defs.items():
        page_meta[pid] = {
            "def": pdef,
            "state_types": {s["name"]: s["type"] for s in pdef["state"]},
            "controls": widgets(pdef),
            "handlers": {h["name"]: h for h in pdef["handlers"]},
        }

    frames = []

    def picker_display(frame, ident):
        node = frame["meta"]["controls"][ident]
        val = frame["pickers"][ident]
        if "labels" in node:
            return node["labels"][val - node["min"]]
        return str(val)

    def make_env(locals_types, allow_activity=True, allow_shared=None):
        eff_shared = allow_activity if allow_shared is None else allow_shared
        return {
            "locals": locals_types,
            "stores": set(stores) if (allow_activity or eff_shared) else set(),
            "arrays": arrays,
            "arrays2d": arrays2d,
            "shared_states": shared_types if (allow_activity or eff_shared) else {},
            "functions": functions,
            "allow_activity": allow_activity,
            "allow_shared": eff_shared,
        }

    def evaluate(frame, e, locals_vals, locals_types, allow_activity=True, allow_shared=None):
        eff_shared = allow_activity if allow_shared is None else allow_shared
        meta = frame["meta"]
        st_types = meta["state_types"]
        ctrl = meta["controls"]
        kind = e["kind"]
        if kind == "literal":
            return e["value"]
        if kind == "long_literal":
            return int64(e["value"])
        if kind == "state":
            return frame["state"][e["name"]]
        if kind == "shared_state":
            return shared_state[e["name"]]
        if kind == "local":
            return locals_vals[e["name"]]
        if kind == "input":
            return frame["text"][e["id"]]
        if kind == "widget_text":
            return frame["text"][e["id"]]
        if kind == "string_len":
            return int32(len(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared)))
        if kind == "string_is_empty":
            return len(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared)) == 0
        if kind == "string_eq":
            return evaluate(frame, e["left"], locals_vals, locals_types, allow_activity, eff_shared) == evaluate(frame, e["right"], locals_vals, locals_types, allow_activity, eff_shared)
        if kind == "set_is_empty":
            return len(frame["state"][e["set"]]) == 0
        if kind == "set_contains":
            return evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared) in frame["state"][e["set"]]
        if kind == "set_contains_all":
            return frame["state"][e["other"]] <= frame["state"][e["set"]]
        if kind == "decimal_format":
            val = float(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared))
            return decimal_format_us(val, e["min_fraction_digits"], e["max_fraction_digits"], e["grouping"])
        if kind == "decimal_parse":
            s = evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared)
            return decimal_parse_us(s, e["grouping"], BehaviorError)
        if kind == "parse_double_general":
            s = evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared)
            return parse_double_general(s, BehaviorError)
        if kind == "parse_float32":
            s = evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared)
            return parse_float32(s, BehaviorError)
        if kind == "bd_from_double":
            val = float(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared))
            return JavaBigDecimal.from_double(val, BehaviorError)
        if kind == "bd_op":
            lhs = evaluate(frame, e["left"], locals_vals, locals_types, allow_activity, eff_shared)
            rhs = evaluate(frame, e["right"], locals_vals, locals_types, allow_activity, eff_shared)
            bop = e["operator"]
            if bop == "+":
                return lhs.add(rhs)
            if bop == "-":
                return lhs.sub(rhs)
            if bop == "*":
                return lhs.mul(rhs)
            return lhs.div(rhs, e.get("precision", 16), BehaviorError)
        if kind == "bd_strip_zeros":
            return evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared).strip_trailing_zeros()
        if kind == "bd_to_double":
            return evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared).to_double()
        if kind == "try_expr":
            res_t = expression_type(e, st_types, ctrl, env=make_env(locals_types, allow_activity, eff_shared))
            try:
                return _coerce_value(res_t, evaluate(frame, e["try"], locals_vals, locals_types, allow_activity, eff_shared))
            except BehaviorError:
                return _coerce_value(res_t, evaluate(frame, e["catch"], locals_vals, locals_types, allow_activity, eff_shared))
        if kind == "picker_value":
            return frame["pickers"][e["id"]]
        if kind == "slider_max":
            return frame["sliders"][e["id"]]["max"]
        if kind == "slider_value":
            return frame["sliders"][e["id"]]["value"]
        if kind == "array_get":
            arr = arrays[e["array"]]["values"]
            idx = evaluate(frame, e["index"], locals_vals, locals_types, allow_activity, eff_shared)
            if idx < 0 or idx >= len(arr):
                raise BehaviorError("Java ArrayIndexOutOfBoundsException")
            return arr[idx]
        if kind == "array_len":
            return int32(len(arrays[e["array"]]["values"]))
        if kind == "array2d_get":
            rows = arrays2d[e["array"]]["rows"]
            r = evaluate(frame, e["row"], locals_vals, locals_types, allow_activity, eff_shared)
            c = evaluate(frame, e["col"], locals_vals, locals_types, allow_activity, eff_shared)
            if r < 0 or r >= len(rows) or c < 0 or c >= len(rows[r]):
                raise BehaviorError("Java ArrayIndexOutOfBoundsException")
            return rows[r][c]
        if kind == "array2d_len":
            return int32(len(arrays2d[e["array"]]["rows"]))
        if kind == "call":
            fn = functions[e["function"]]
            arg_vals = [
                _coerce_value(p["type"], evaluate(frame, arg, locals_vals, locals_types, allow_activity, eff_shared))
                for arg, p in zip(e["args"], fn["params"])
            ]
            fn_locals = {p["name"]: v for p, v in zip(fn["params"], arg_vals)}
            fn_types = {p["name"]: p["type"] for p in fn["params"]}
            try:
                execute(frame, fn["operations"], fn_locals, fn_types, allow_activity=False, allow_shared=fn.get("allow_shared", False), return_type=fn["return_type"])
            except _ReturnSignal as sig:
                return sig.value
            raise BehaviorError("IR function exited without returning")
        if kind == "cast":
            val = evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared)
            src_t = expression_type(e["expr"], st_types, ctrl, env=make_env(locals_types, allow_activity, eff_shared))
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
            cond = evaluate(frame, e["condition"], locals_vals, locals_types, allow_activity, eff_shared)
            branch = e["then"] if cond else e["else"]
            res_t = expression_type(e, st_types, ctrl, env=make_env(locals_types, allow_activity, eff_shared))
            return _coerce_value(res_t, evaluate(frame, branch, locals_vals, locals_types, allow_activity, eff_shared))
        if kind == "format_fixed":
            val = float(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared))
            return format_fixed(val, e["decimals"])
        if kind == "pref_get":
            key = evaluate(frame, e["key"], locals_vals, locals_types, allow_activity, eff_shared)
            default = evaluate(frame, e["default"], locals_vals, locals_types, allow_activity, eff_shared)
            store = stores[e["store"]]
            if key not in store:
                return default
            stored_t, stored_v = store[key]
            if stored_t != e["value_type"]:
                raise BehaviorError("Java ClassCastException on SharedPreferences key: " + key)
            return stored_v
        if kind == "has_saved_state":
            return frame["saved"] is not None
        if kind == "saved_state_get":
            key = evaluate(frame, e["key"], locals_vals, locals_types, allow_activity, eff_shared)
            default = evaluate(frame, e["default"], locals_vals, locals_types, allow_activity, eff_shared)
            if frame["saved"] is None or key not in frame["saved"]:
                return default
            stored_t, stored_v = frame["saved"][key]
            return stored_v if stored_t == e["value_type"] else default
        if kind == "intent_extra":
            key = evaluate(frame, e["key"], locals_vals, locals_types, allow_activity, eff_shared)
            default = evaluate(frame, e["default"], locals_vals, locals_types, allow_activity, eff_shared)
            tagged = (e["value_type"], key)
            if tagged not in frame["params"]:
                return default
            return frame["params"][tagged]
        if kind == "to_string":
            src_t = expression_type(e["expr"], st_types, ctrl, env=make_env(locals_types, allow_activity, eff_shared))
            return java_string(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared), src_t)
        if kind == "parse_int":
            return parse_int(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared))
        if kind == "parse_double":
            return parse_digit_double(evaluate(frame, e["expr"], locals_vals, locals_types, allow_activity, eff_shared), BehaviorError)
        if kind == "unary":
            v = evaluate(frame, e["operand"], locals_vals, locals_types, allow_activity, eff_shared)
            if e["operator"] == "-":
                et = expression_type(e, st_types, ctrl, env=make_env(locals_types, allow_activity, eff_shared))
                if et == "double":
                    return -v
                if et == "long":
                    return int64(-v)
                return int32(-v)
            return not v
        op = e["operator"]
        a = evaluate(frame, e["left"], locals_vals, locals_types, allow_activity, eff_shared)
        if op == "&&":
            return a and evaluate(frame, e["right"], locals_vals, locals_types, allow_activity, eff_shared)
        if op == "||":
            return a or evaluate(frame, e["right"], locals_vals, locals_types, allow_activity, eff_shared)
        b = evaluate(frame, e["right"], locals_vals, locals_types, allow_activity, eff_shared)
        env = make_env(locals_types, allow_activity, eff_shared)
        lt = expression_type(e["left"], st_types, ctrl, env=env)
        rt = expression_type(e["right"], st_types, ctrl, env=env)
        if op == "+" and "string" in (lt, rt):
            return java_string(a, lt) + java_string(b, rt)
        if op in {"+", "-", "*", "/", "%"}:
            res_t = expression_type(e, st_types, ctrl, env=env)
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

    def _has_enabled_feature(node):
        if isinstance(node, dict):
            if node.get("enabled") is False or node.get("op") == "set_enabled":
                return True
            return any(_has_enabled_feature(v) for v in node.values())
        if isinstance(node, list):
            return any(_has_enabled_feature(v) for v in node)
        return False

    def _has_visibility_feature(node):
        if isinstance(node, dict):
            if node.get("visible") in {"invisible", "gone"} or node.get("op") == "set_visibility":
                return True
            return any(_has_visibility_feature(v) for v in node.values())
        if isinstance(node, list):
            return any(_has_visibility_feature(v) for v in node)
        return False

    track_enabled = _has_enabled_feature(ir)
    track_visibility = _has_visibility_feature(ir)

    def set_focus(frame, target_id, depth=0):
        if depth > 32:
            raise BehaviorError("Focus change callback recursion depth exceeded")
        if frame["focused"] == target_id:
            return
        prev = frame["focused"]
        frame["focused"] = target_id
        ctrl = frame["meta"]["controls"]
        hmap = frame["meta"]["handlers"]
        if prev is not None and "on_focus_change" in ctrl.get(prev, {}):
            h = hmap[ctrl[prev]["on_focus_change"]]
            run_handler(frame, h["operations"], {h["param"]: False}, {h["param"]: "bool"}, depth=depth + 1)
        if target_id is not None and "on_focus_change" in ctrl.get(target_id, {}):
            h = hmap[ctrl[target_id]["on_focus_change"]]
            run_handler(frame, h["operations"], {h["param"]: True}, {h["param"]: "bool"}, depth=depth + 1)

    def set_widget_text(frame, target_id, value, depth=0):
        if depth > 32:
            raise BehaviorError("TextWatcher callback recursion depth exceeded")
        ctrl = frame["meta"]["controls"]
        if ctrl[target_id].get("input_filter") == "digits":
            value = re.sub(r"[^0-9]", "", value)
        frame["text"][target_id] = value
        if "on_text_changed" in ctrl[target_id]:
            h = frame["meta"]["handlers"][ctrl[target_id]["on_text_changed"]]
            run_handler(frame, h["operations"], {}, {}, depth=depth + 1)

    def run_handler(frame, ops, locals_vals, locals_types, depth=0):
        try:
            execute(frame, ops, locals_vals, locals_types, depth=depth)
        except _VoidReturnSignal:
            pass

    def push_page(page_id, params=None, saved=None):
        meta = page_meta[page_id]
        pdef = meta["def"]
        ctrl = meta["controls"]
        init_state = {}
        for s in pdef["state"]:
            init_state[s["name"]] = set(s["initial"]) if s["type"] == "string_set" else s["initial"]
        init_focus = next((k for k, v in ctrl.items() if v.get("initial_focus") is True), None)
        frame = {
            "page_id": page_id,
            "meta": meta,
            "state": init_state,
            "pickers": {k: v["initial"] for k, v in ctrl.items() if v["type"] == "picker"},
            "sliders": {k: {"value": v.get("initial", 0), "max": v.get("max", 100)} for k, v in ctrl.items() if v["type"] == "slider"},
            "lists": {
                k: {
                    "items": list(arrays[v["items_array"]]["values"]) if "items_array" in v else [],
                    "selected": v.get("selected", 0),
                }
                for k, v in ctrl.items() if v["type"] == "list"
            },
            "webviews": {
                k: {
                    "current_asset": v.get("entry_asset"),
                    "history": [v["entry_asset"]] if v.get("entry_asset") else [],
                }
                for k, v in ctrl.items() if v["type"] == "webview"
            },
            "text": {k: v.get("text", "") for k, v in ctrl.items() if v["type"] in {"text", "button", "input"}},
            "enabled": {k: v.get("enabled", True) for k, v in ctrl.items() if v["type"] in {"text", "button", "input", "picker", "slider"}},
            "visibility": {k: v.get("visible", "visible") for k, v in ctrl.items() if v["type"] in LEAF_WIDGET_TYPES},
            "focused": init_focus,
            "params": dict(params or {}),
            "saved": deepcopy(saved) if saved is not None else None,
        }
        for k in frame["pickers"]:
            frame["text"][k] = picker_display(frame, k)
        frames.append(frame)
        run_handler(frame, pdef.get("on_start", []), {}, {})
        run_handler(frame, pdef.get("on_resume", []), {}, {})

    def pop_page():
        if len(frames) <= 1:
            raise BehaviorError("Cannot finish/back from root page in trace")
        top = frames[-1]
        run_handler(top, top["meta"]["def"].get("on_pause", []), {}, {})
        frames.pop()
        revealed = frames[-1]
        run_handler(revealed, revealed["meta"]["def"].get("on_resume", []), {}, {})

    def execute(frame, ops, locals_vals, locals_types, allow_activity=True, allow_shared=None, return_type=None, depth=0):
        eff_shared = allow_activity if allow_shared is None else allow_shared
        lv = dict(locals_vals)
        lt = dict(locals_types)
        ctrl = frame["meta"]["controls"]
        for o in ops:
            op = o["op"]
            if op == "local_decl":
                val = _coerce_value(o["type"], evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
                lv[o["name"]] = val
                lt[o["name"]] = o["type"]
            elif op == "local_assign":
                val = _coerce_value(lt[o["name"]], evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
                lv[o["name"]] = val
            elif op == "return":
                val = _coerce_value(return_type, evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
                raise _ReturnSignal(val)
            elif op == "return_void":
                raise _VoidReturnSignal()
            elif op == "assign":
                frame["state"][o["target"]] = evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared)
            elif op == "assign_shared":
                shared_state[o["target"]] = _coerce_value(shared_types[o["target"]], evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
            elif op == "call_void":
                fn = functions[o["function"]]
                arg_vals = [
                    _coerce_value(p["type"], evaluate(frame, arg, lv, lt, allow_activity, eff_shared))
                    for arg, p in zip(o["args"], fn["params"])
                ]
                fn_locals = {p["name"]: v for p, v in zip(fn["params"], arg_vals)}
                fn_types = {p["name"]: p["type"] for p in fn["params"]}
                try:
                    execute(frame, fn["operations"], fn_locals, fn_types, allow_activity=False, allow_shared=fn.get("allow_shared", False), return_type=fn["return_type"], depth=depth + 1)
                except (_VoidReturnSignal, _ReturnSignal):
                    pass
            elif op == "set_text":
                value = evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared)
                set_widget_text(frame, o["target"], value, depth=depth)
            elif op == "set_enabled":
                frame["enabled"][o["target"]] = bool(evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
            elif op == "set_visibility":
                frame["visibility"][o["target"]] = o["value"]
            elif op == "set_slider_max":
                mval = max(0, int32(evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared)))
                sl = frame["sliders"][o["target"]]
                sl["max"] = mval
                if sl["value"] > mval:
                    sl["value"] = mval
            elif op == "set_slider_value":
                sl = frame["sliders"][o["target"]]
                val = int32(evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
                val = max(0, min(sl["max"], val))
                old_val = sl["value"]
                sl["value"] = val
                if o.get("fire_change", False) and old_val != val and "on_change" in ctrl[o["target"]] and depth < 16:
                    h = frame["meta"]["handlers"][ctrl[o["target"]]["on_change"]]
                    run_handler(frame, h["operations"], {h["param"]: val}, {h["param"]: h["param_type"]}, depth=depth + 1)
            elif op == "set_list_items":
                frame["lists"][o["target"]]["items"] = list(arrays[o["array"]]["values"])
            elif op == "set_list_selection":
                frame["lists"][o["target"]]["selected"] = int32(evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
            elif op == "toast":
                last_toast[0] = evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared)
            elif op == "open_url":
                last_url[0] = o["url"]
            elif op == "request_focus":
                set_focus(frame, o["target"], depth=depth)
            elif op == "set_add":
                frame["state"][o["set"]].add(evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
            elif op == "set_remove":
                frame["state"][o["set"]].discard(evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared))
            elif op == "set_clear":
                frame["state"][o["set"]].clear()
            elif op == "set_picker":
                node = ctrl[o["target"]]
                val = evaluate(frame, o["expr"], lv, lt, allow_activity, eff_shared)
                if val < node["min"]:
                    val = node["min"]
                elif val > node["max"]:
                    val = node["max"]
                frame["pickers"][o["target"]] = val
                frame["text"][o["target"]] = picker_display(frame, o["target"])
            elif op == "pref_commit":
                store = stores[o["store"]]
                has_clear = any(ed["action"] == "clear" for ed in o["edits"])
                staged_ops = []
                for ed in o["edits"]:
                    if ed["action"] == "clear":
                        continue
                    k = evaluate(frame, ed["key"], lv, lt, allow_activity, eff_shared)
                    if ed["action"] == "remove":
                        staged_ops.append(("remove", k, None, None))
                    else:
                        v = evaluate(frame, ed["value"], lv, lt, allow_activity, eff_shared)
                        staged_ops.append(("put", k, ed["value_type"], v))
                if has_clear:
                    store.clear()
                for act, k, vt, v in staged_ops:
                    if act == "remove":
                        store.pop(k, None)
                    else:
                        store[k] = (vt, v)
            elif op == "navigate":
                finish_current = o.get("finish_current", False)
                if not finish_current and len(frames) >= 16:
                    raise BehaviorError("Page navigation stack depth limit exceeded")
                nav_params = {}
                for p in o.get("params", []):
                    pk = evaluate(frame, p["key"], lv, lt, allow_activity, eff_shared)
                    pv = evaluate(frame, p["expr"], lv, lt, allow_activity, eff_shared)
                    nav_params[(p["value_type"], pk)] = pv
                run_handler(frame, frame["meta"]["def"].get("on_pause", []), {}, {})
                if finish_current and frames:
                    frames.pop()
                push_page(o["target"], params=nav_params, saved=None)
            elif op == "finish":
                pop_page()
            elif op == "web_load":
                wv = frame["webviews"][o["target"]]
                asset = o["asset"]
                if wv["current_asset"] != asset:
                    wv["history"].append(asset)
                wv["current_asset"] = asset
            elif op == "web_go_back_or_exit":
                wv = frame["webviews"][o["target"]]
                if len(wv["history"]) > 1:
                    wv["history"].pop()
                    wv["current_asset"] = wv["history"][-1]
                elif len(frames) > 1:
                    pop_page()
                else:
                    wv["exited"] = True
            elif op == "try":
                try:
                    execute(frame, o["body"], lv, lt, allow_activity, eff_shared, return_type, depth=depth)
                except BehaviorError:
                    execute(frame, o["catch"], lv, lt, allow_activity, eff_shared, return_type, depth=depth)
            else:
                branch = o["then"] if evaluate(frame, o["condition"], lv, lt, allow_activity, eff_shared) else o.get("else", [])
                execute(frame, branch, lv, lt, allow_activity, eff_shared, return_type, depth=depth)
            for k in locals_vals:
                if k in lv:
                    locals_vals[k] = lv[k]

    def cold_start(keep_saved=False):
        frames.clear()
        reset_shared()
        push_page(entry_id, params={}, saved=saved_state if keep_saved else None)

    def snapshot():
        top = frames[-1]
        st_snap = {k: (sorted(v) if isinstance(v, set) else deepcopy(v)) for k, v in top["state"].items()}
        snap = {"state": st_snap, "text": deepcopy(top["text"])}
        if track_enabled:
            snap["enabled"] = deepcopy(top["enabled"])
        if track_visibility:
            snap["visible"] = {k: (v == "visible") for k, v in top["visibility"].items()}
        if is_multipage:
            snap["page"] = top["page_id"]
            snap["stack_depth"] = len(frames)
        if top["pickers"]:
            snap["picker"] = deepcopy(top["pickers"])
        if top["sliders"]:
            snap["slider"] = deepcopy(top["sliders"])
        if top["webviews"]:
            snap["webview"] = deepcopy(top["webviews"])
        if stores:
            snap["storage"] = {s: {k: v for k, (_, v) in kvs.items()} for s, kvs in stores.items()}
        return snap

    cold_start(keep_saved=True)
    snapshots = [snapshot()]
    for action in actions:
        top = frames[-1]
        ctrl = top["meta"]["controls"]
        hmap = top["meta"]["handlers"]
        if set(action) == {"input", "text"} and action["input"] in ctrl and ctrl[action["input"]]["type"] == "input" and isinstance(action["text"], str):
            ident = action["input"]
            if not top["enabled"].get(ident, True):
                raise BehaviorError("Cannot input into disabled widget: " + ident)
            set_focus(top, ident)
            set_widget_text(top, ident, action["text"])
        elif set(action) == {"click"} and action["click"] in ctrl and "on_click" in ctrl[action["click"]]:
            ident = action["click"]
            if top["enabled"].get(ident, True):
                run_handler(top, hmap[ctrl[ident]["on_click"]]["operations"], {}, {})
        elif (set(action) == {"select", "value"} and action["select"] in ctrl
              and ctrl[action["select"]]["type"] == "picker" and type(action["value"]) is int):
            ident = action["select"]
            node = ctrl[ident]
            val = action["value"]
            if val < node["min"] or val > node["max"]:
                raise BehaviorError("Picker value out of range")
            old_val = top["pickers"][ident]
            top["pickers"][ident] = val
            top["text"][ident] = picker_display(top, ident)
            if "on_change" in node and old_val != val:
                h = hmap[node["on_change"]]
                run_handler(top, h["operations"], {h["param"]: val}, {h["param"]: h["param_type"]})
        elif (set(action) == {"seek", "value"} and action["seek"] in ctrl
              and ctrl[action["seek"]]["type"] == "slider" and type(action["value"]) is int):
            ident = action["seek"]
            node = ctrl[ident]
            sl = top["sliders"][ident]
            val = max(0, min(sl["max"], action["value"]))
            sl["value"] = val
            if "on_change" in node:
                h = hmap[node["on_change"]]
                run_handler(top, h["operations"], {h["param"]: val}, {h["param"]: h["param_type"]})
        elif (set(action) == {"list_click", "index"} and action["list_click"] in ctrl
              and ctrl[action["list_click"]]["type"] == "list" and type(action["index"]) is int):
            ident = action["list_click"]
            node = ctrl[ident]
            lst = top["lists"][ident]
            idx = action["index"]
            if idx < 0 or idx >= len(lst["items"]):
                raise BehaviorError("List item index out of range: " + str(idx))
            if "on_item_click" in node:
                h = hmap[node["on_item_click"]]
                run_handler(top, h["operations"], {h["param"]: idx}, {h["param"]: h["param_type"]})
        elif action == {"pause": True}:
            run_handler(top, top["meta"]["def"].get("on_pause", []), {}, {})
        elif action == {"back": True}:
            on_back = top["meta"]["def"].get("on_back", [])
            if on_back:
                run_handler(top, on_back, {}, {})
            else:
                pop_page()
        elif action == {"restart": True}:
            cold_start(keep_saved=False)
        else:
            raise BehaviorError("Invalid trace action")
        snapshots.append(snapshot())
    return {"execution": "host_ir_interpreter_only", "device_execution": False, "snapshots": snapshots}
