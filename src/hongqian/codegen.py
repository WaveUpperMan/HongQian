"""Generate a native ArkUI project from validated, bounded IR.

Generation is not a successful HarmonyOS build. No certificate is embedded.
"""
import base64
import hashlib
import json
from pathlib import Path
import re
import zipfile
from .decimal_math import ARKTS_DECIMAL
from .floating import ARKTS_DOUBLE
from .semantics import (
    JAVA_DIGIT_STARTS,
    expression_type,
    validate_ir,
    widgets,
)


def quoted(value):
    return json.dumps(value, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def store_pref_name(store_name):
    """Map an arbitrary validated Android preference store name to a safe ArkData Preferences filename."""
    return "hq_pref_" + hashlib.sha256(store_name.encode("utf-8")).hexdigest()[:16]


def _ts_type(ir_type):
    return {"int": "number", "double": "number", "long": "bigint", "string": "string", "bool": "boolean", "decimal": "JavaBigDecimal", "void": "void"}[ir_type]


def _has_kind_or_type(node, predicate):
    if isinstance(node, dict):
        if predicate(node):
            return True
        return any(_has_kind_or_type(v, predicate) for v in node.values())
    if isinstance(node, list):
        return any(_has_kind_or_type(v, predicate) for v in node)
    return False


def _ir_feature_flags(ir):
    arrays = ir.get("arrays", {})
    arrays2d = ir.get("arrays2d", {})
    shared_state = ir.get("shared_state", [])
    shared_types = {s["name"]: s["type"] for s in shared_state}
    functions = {fn["name"]: fn for fn in ir.get("functions", [])}
    stores = {entry["store"] for entry in ir.get("storage", [])}
    has_open_url = _has_kind_or_type(ir, lambda d: d.get("op") == "open_url")
    has_webview = _has_kind_or_type(ir, lambda d: d.get("type") == "webview")
    has_decimal = _has_kind_or_type(
        ir,
        lambda d: (
            d.get("kind") in {
                "bd_from_double", "bd_op", "bd_strip_zeros", "bd_to_double",
                "decimal_format", "decimal_parse", "parse_double_general", "parse_float32",
            }
            or d.get("type") == "decimal"
            or d.get("return_type") == "decimal"
        ),
    )
    has_double = has_decimal or _has_kind_or_type(
        ir,
        lambda d: (
            d.get("kind") in {"parse_double", "format_fixed"}
            or (d.get("kind") == "literal" and type(d.get("value")) is float)
            or (d.get("kind") == "cast" and d.get("target_type") == "double")
            or d.get("type") == "double"
            or d.get("element_type") == "double"
            or d.get("return_type") == "double"
        ),
    )
    has_long = _has_kind_or_type(
        ir,
        lambda d: (
            d.get("kind") == "long_literal"
            or (d.get("kind") == "cast" and d.get("target_type") == "long")
            or d.get("type") == "long"
            or d.get("return_type") == "long"
        ),
    )
    return {
        "arrays": arrays,
        "arrays2d": arrays2d,
        "shared_state": shared_state,
        "shared_types": shared_types,
        "functions": functions,
        "stores": stores,
        "has_storage": bool(stores),
        "has_open_url": has_open_url,
        "has_webview": has_webview,
        "has_arrays": bool(arrays),
        "has_arrays2d": bool(arrays2d),
        "has_shared": bool(shared_state),
        "has_functions": bool(functions),
        "has_double": has_double,
        "has_long": has_long,
        "has_decimal": has_decimal,
    }


def _emit_helpers(ir, flags, *, export_prefix="", route_helper=False):
    lines = []
    if flags["has_storage"] or flags["has_open_url"]:
        kit_imports = ["common", "Want"] if flags["has_open_url"] else ["common"]
        lines.append("import { " + ", ".join(kit_imports) + " } from '@kit.AbilityKit';")
        if flags["has_storage"]:
            lines.append("import { preferences } from '@kit.ArkData';")
        lines.append("")
    lines += [
        f"{export_prefix}class JavaInt {{",
        "  static add(a: number, b: number): number { return (a + b) | 0; }",
        "  static sub(a: number, b: number): number { return (a - b) | 0; }",
        "  static mul(a: number, b: number): number { return Math.imul(a, b); }",
        "  static neg(a: number): number { return (-a) | 0; }",
        "  static div(a: number, b: number): number {",
        "    if (b === 0) { throw new Error('Java ArithmeticException: divide by zero'); }",
        "    return Math.trunc(a / b) | 0;", "  }",
        "  static rem(a: number, b: number): number {",
        "    if (b === 0) { throw new Error('Java ArithmeticException: divide by zero'); }",
        "    return (a % b) | 0;", "  }",
        "  static digit(code: number): number {",
        "    for (const start of " + json.dumps(JAVA_DIGIT_STARTS) + ") {",
        "      const digit: number = code - start;",
        "      if (digit >= 0 && digit < 10) { return digit; }",
        "    }", "    return -1;", "  }",
        "  static parse(value: string): number {",
        "    if (value.length === 0) { throw new Error('Java NumberFormatException'); }",
        "    const negative: boolean = value.charCodeAt(0) === 45;",
        "    let index: number = (negative || value.charCodeAt(0) === 43) ? 1 : 0;",
        "    if (index === value.length) { throw new Error('Java NumberFormatException'); }",
        "    const limit: number = negative ? 2147483648 : 2147483647;",
        "    let result: number = 0;",
        "    for (; index < value.length; index++) {",
        "      const digit: number = JavaInt.digit(value.charCodeAt(index));",
        "      if (digit < 0 || result > Math.floor((limit - digit) / 10)) { throw new Error('Java NumberFormatException'); }",
        "      result = result * 10 + digit;",
        "    }", "    return (negative ? -result : result) | 0;", "  }", "}", "",
    ]
    if flags["has_long"]:
        lines += [
            f"{export_prefix}class JavaLong {{",
            "  static add(a: bigint, b: bigint): bigint { return BigInt.asIntN(64, a + b); }",
            "  static sub(a: bigint, b: bigint): bigint { return BigInt.asIntN(64, a - b); }",
            "  static mul(a: bigint, b: bigint): bigint { return BigInt.asIntN(64, a * b); }",
            "  static neg(a: bigint): bigint { return BigInt.asIntN(64, -a); }",
            "  static div(a: bigint, b: bigint): bigint {",
            "    if (b === 0n) { throw new Error('Java ArithmeticException: divide by zero'); }",
            "    return BigInt.asIntN(64, a / b);",
            "  }",
            "  static rem(a: bigint, b: bigint): bigint {",
            "    if (b === 0n) { throw new Error('Java ArithmeticException: divide by zero'); }",
            "    return BigInt.asIntN(64, a % b);",
            "  }",
            "  static fromDouble(value: number): bigint {",
            "    if (Number.isNaN(value)) { return 0n; }",
            "    if (value >= 9223372036854775808.0) { return 9223372036854775807n; }",
            "    if (value <= -9223372036854775808.0) { return -9223372036854775808n; }",
            "    return BigInt(Math.trunc(value));",
            "  }",
            "}",
            "",
        ]
    if flags["has_double"]:
        dbl_lines = ARKTS_DOUBLE.splitlines()
        if export_prefix and dbl_lines and dbl_lines[0].startswith("class "):
            dbl_lines[0] = export_prefix + dbl_lines[0]
        lines += dbl_lines + [""]
    if flags["has_decimal"]:
        dec_lines = [
            (export_prefix + ln if export_prefix and ln.startswith("class ") else ln)
            for ln in ARKTS_DECIMAL.splitlines()
        ]
        lines += dec_lines + [""]
    if flags["has_arrays"] or flags["has_arrays2d"]:
        lines += [
            f"{export_prefix}class JavaArray {{",
            "  static getNumber(arr: number[], index: number): number {",
            "    if (index < 0 || index >= arr.length) { throw new Error('Java ArrayIndexOutOfBoundsException'); }",
            "    return arr[index];",
            "  }",
            "  static getString(arr: string[], index: number): string {",
            "    if (index < 0 || index >= arr.length) { throw new Error('Java ArrayIndexOutOfBoundsException'); }",
            "    return arr[index];",
            "  }",
        ]
        if flags["has_arrays2d"]:
            lines += [
                "  static getNumber2D(arr: number[][], row: number, col: number): number {",
                "    if (row < 0 || row >= arr.length || col < 0 || col >= arr[row].length) { throw new Error('Java ArrayIndexOutOfBoundsException'); }",
                "    return arr[row][col];",
                "  }",
                "  static getString2D(arr: string[][], row: number, col: number): string {",
                "    if (row < 0 || row >= arr.length || col < 0 || col >= arr[row].length) { throw new Error('Java ArrayIndexOutOfBoundsException'); }",
                "    return arr[row][col];",
                "  }",
            ]
        lines += ["}", ""]
        for arr_name, spec in flags["arrays"].items():
            ts_elem = "string" if spec["element_type"] == "string" else "number"
            vals = ", ".join(quoted(v) for v in spec["values"])
            lines.append(f"{export_prefix}const HQ_ARR_{arr_name}: {ts_elem}[] = [{vals}];")
        for arr_name, spec in flags["arrays2d"].items():
            ts_elem = "string" if spec["element_type"] == "string" else "number"
            rows_code = ", ".join("[" + ", ".join(quoted(v) for v in row) + "]" for row in spec["rows"])
            lines.append(f"{export_prefix}const HQ_ARR2D_{arr_name}: {ts_elem}[][] = [{rows_code}];")
        lines.append("")
    if flags["has_shared"]:
        lines.append(f"{export_prefix}class HqShared {{")
        for st in flags["shared_state"]:
            init_val = f"BigInt({quoted(str(st['initial']))})" if st["type"] == "long" else quoted(st["initial"])
            lines.append(f"  static s_{st['name']}: {_ts_type(st['type'])} = {init_val};")
        lines += ["}", ""]
    if flags["has_open_url"]:
        lines += [
            f"{export_prefix}class HqUrlHelper {{",
            "  static open(url: string): void {",
            "    try {",
            "      const ctx: common.UIAbilityContext | undefined = AppStorage.get<common.UIAbilityContext>('hqContext');",
            "      if (ctx !== undefined) {",
            "        const want: Want = { action: 'ohos.want.action.viewData', entities: ['entity.system.browsable'], uri: url };",
            "        ctx.startAbility(want);",
            "      }",
            "    } catch (_hqUrlErr) {}",
            "  }",
            "}",
            "",
        ]
    if flags["has_storage"]:
        lines += [
            f"{export_prefix}class JavaPrefs {{",
            "  static open(storeName: string): preferences.Preferences {",
            "    const ctx: common.UIAbilityContext | undefined = AppStorage.get<common.UIAbilityContext>('hqContext');",
            "    if (ctx === undefined) { throw new Error('HongQian: missing UIAbilityContext for preferences'); }",
            "    return preferences.getPreferencesSync(ctx, { name: storeName });",
            "  }",
            "  static getInt(storeName: string, key: string, defValue: number): number {",
            "    const v: preferences.ValueType = JavaPrefs.open(storeName).getSync(key, defValue);",
            "    return typeof v === 'number' ? (v | 0) : defValue;",
            "  }",
            "  static getString(storeName: string, key: string, defValue: string): string {",
            "    const v: preferences.ValueType = JavaPrefs.open(storeName).getSync(key, defValue);",
            "    return typeof v === 'string' ? v : defValue;",
            "  }",
            "  static getBool(storeName: string, key: string, defValue: boolean): boolean {",
            "    const v: preferences.ValueType = JavaPrefs.open(storeName).getSync(key, defValue);",
            "    return typeof v === 'boolean' ? v : defValue;",
            "  }",
            "}",
            "",
        ]
    if route_helper:
        lines += [
            f"{export_prefix}class HqRouteHelper {{",
            "  static getInt(raw: Object | undefined, key: string, defValue: number): number {",
            "    if (raw === undefined || raw === null) { return defValue; }",
            "    const rec: Record<string, string | number | boolean> = raw as Record<string, string | number | boolean>;",
            "    const v: string | number | boolean | undefined = rec['i:' + key];",
            "    return typeof v === 'number' ? (v | 0) : defValue;",
            "  }",
            "  static getString(raw: Object | undefined, key: string, defValue: string): string {",
            "    if (raw === undefined || raw === null) { return defValue; }",
            "    const rec: Record<string, string | number | boolean> = raw as Record<string, string | number | boolean>;",
            "    const v: string | number | boolean | undefined = rec['s:' + key];",
            "    return typeof v === 'string' ? v : defValue;",
            "  }",
            "  static getBool(raw: Object | undefined, key: string, defValue: boolean): boolean {",
            "    if (raw === undefined || raw === null) { return defValue; }",
            "    const rec: Record<string, string | number | boolean> = raw as Record<string, string | number | boolean>;",
            "    const v: string | number | boolean | undefined = rec['b:' + key];",
            "    return typeof v === 'boolean' ? v : defValue;",
            "  }",
            "}",
            "",
        ]
    if flags["has_functions"]:
        _, _, ops_emitter = _make_emitters({}, {}, flags, {})
        lines.append(f"{export_prefix}class HqFunctions {{")
        for fn in ir.get("functions", []):
            allow_sh = fn.get("allow_shared", False)
            params = ", ".join(f"l_{p['name']}: {_ts_type(p['type'])}" for p in fn["params"])
            fn_env = {
                "locals": {p["name"]: p["type"] for p in fn["params"]},
                "stores": flags["stores"] if allow_sh else set(),
                "arrays": flags["arrays"],
                "arrays2d": flags["arrays2d"],
                "shared_states": flags["shared_types"] if allow_sh else {},
                "functions": flags["functions"],
                "allow_activity": False,
                "allow_shared": allow_sh,
            }
            lines += [
                f"  static f_{fn['name']}({params}): {_ts_type(fn['return_type'])} {{",
                *ops_emitter(fn["operations"], fn_env, level=2, return_type=fn["return_type"]),
                "  }",
            ]
        lines += ["}", ""]
    return lines


def _make_emitters(states, controls, flags, page_urls, has_pause=False):
    arrays = flags["arrays"]
    arrays2d = flags["arrays2d"]
    shared_types = flags["shared_types"]
    functions = flags["functions"]

    def type_of(e, env):
        return expression_type(e, states, controls, env=env)

    def coerce(code, src_t, dst_t):
        if src_t == dst_t:
            return code
        if dst_t == "long":
            if src_t == "int":
                return "BigInt(" + code + ")"
            if src_t == "double":
                return "JavaLong.fromDouble(" + code + ")"
        if dst_t == "double":
            if src_t == "long":
                return "Number(" + code + ")"
            if src_t == "int":
                return code
        if dst_t == "int":
            if src_t == "long":
                return "(Number(BigInt.asIntN(32, " + code + ")) | 0)"
            if src_t == "double":
                return "JavaDouble.toInt32(" + code + ")"
        return code

    def as_text(e, env):
        t = type_of(e, env)
        c = expr(e, env)
        if t == "double":
            return "JavaDouble.text(" + c + ")"
        if t == "long":
            return c + ".toString()"
        return "String(" + c + ")"

    def expr(e, env):
        kind = e["kind"]
        if kind == "literal":
            return quoted(e["value"])
        if kind == "long_literal":
            return "BigInt(" + quoted(str(e["value"])) + ")"
        if kind == "state":
            return "this.s_" + e["name"]
        if kind == "shared_state":
            return "HqShared.s_" + e["name"]
        if kind == "local":
            return "l_" + e["name"]
        if kind == "input":
            return "this.w_" + e["id"]
        if kind == "widget_text":
            return "this.w_" + e["id"]
        if kind == "string_len":
            return "((" + expr(e["expr"], env) + ").length | 0)"
        if kind == "string_is_empty":
            return "((" + expr(e["expr"], env) + ").length === 0)"
        if kind == "string_eq":
            if e["left"].get("kind") == "literal" and e["right"].get("kind") == "literal":
                return "true" if e["left"]["value"] == e["right"]["value"] else "false"
            return "(" + expr(e["left"], env) + " === " + expr(e["right"], env) + ")"
        if kind == "set_is_empty":
            return "(this.s_" + e["set"] + ".size === 0)"
        if kind == "set_contains":
            return "this.s_" + e["set"] + ".has(" + expr(e["expr"], env) + ")"
        if kind == "set_contains_all":
            return "this.hqSetContainsAll(this.s_" + e["set"] + ", this.s_" + e["other"] + ")"
        if kind == "decimal_format":
            val = coerce(expr(e["expr"], env), type_of(e["expr"], env), "double")
            grp = "true" if e["grouping"] else "false"
            return f"JavaDecimalFormat.format({val}, {e['min_fraction_digits']}, {e['max_fraction_digits']}, {grp})"
        if kind == "decimal_parse":
            grp = "true" if e["grouping"] else "false"
            return "JavaDecimalFormat.parse(" + expr(e["expr"], env) + ", " + grp + ")"
        if kind == "parse_double_general":
            return "JavaDecimalFormat.parseDouble(" + expr(e["expr"], env) + ")"
        if kind == "parse_float32":
            return "JavaDecimalFormat.parseFloat(" + expr(e["expr"], env) + ")"
        if kind == "bd_from_double":
            val = coerce(expr(e["expr"], env), type_of(e["expr"], env), "double")
            return "JavaBigDecimal.fromDouble(" + val + ")"
        if kind == "bd_op":
            lhs = expr(e["left"], env)
            rhs = expr(e["right"], env)
            bop = e["operator"]
            if bop == "/":
                return f"JavaBigDecimal.div({lhs}, {rhs}, {e.get('precision', 16)})"
            fn_map = {"+": "add", "-": "sub", "*": "mul"}
            return f"JavaBigDecimal.{fn_map[bop]}({lhs}, {rhs})"
        if kind == "bd_strip_zeros":
            return "JavaBigDecimal.strip(" + expr(e["expr"], env) + ")"
        if kind == "bd_to_double":
            return "JavaBigDecimal.toDouble(" + expr(e["expr"], env) + ")"
        if kind == "try_expr":
            res_t = type_of(e, env)
            try_c = coerce(expr(e["try"], env), type_of(e["try"], env), res_t)
            catch_c = coerce(expr(e["catch"], env), type_of(e["catch"], env), res_t)
            return f"(((): {_ts_type(res_t)} => {{ try {{ return {try_c}; }} catch (_hqE) {{ return {catch_c}; }} }})())"
        if kind == "picker_value":
            return "this.w_" + e["id"] + "_val"
        if kind == "slider_max":
            return "this.w_" + e["id"] + "_max"
        if kind == "slider_value":
            return "this.w_" + e["id"] + "_val"
        if kind == "array_get":
            elem = arrays[e["array"]]["element_type"]
            helper = "getString" if elem == "string" else "getNumber"
            return "JavaArray." + helper + "(HQ_ARR_" + e["array"] + ", " + expr(e["index"], env) + ")"
        if kind == "array_len":
            return "(HQ_ARR_" + e["array"] + ".length | 0)"
        if kind == "array2d_get":
            elem = arrays2d[e["array"]]["element_type"]
            helper = "getString2D" if elem == "string" else "getNumber2D"
            return "JavaArray." + helper + "(HQ_ARR2D_" + e["array"] + ", " + expr(e["row"], env) + ", " + expr(e["col"], env) + ")"
        if kind == "array2d_len":
            return "(HQ_ARR2D_" + e["array"] + ".length | 0)"
        if kind == "call":
            fn = functions[e["function"]]
            rendered_args = [
                coerce(expr(arg, env), type_of(arg, env), p["type"])
                for arg, p in zip(e["args"], fn["params"])
            ]
            return "HqFunctions.f_" + e["function"] + "(" + ", ".join(rendered_args) + ")"
        if kind == "cast":
            src_t = type_of(e["expr"], env)
            return coerce(expr(e["expr"], env), src_t, e["target_type"])
        if kind == "ternary":
            res_t = type_of(e, env)
            cond = expr(e["condition"], env)
            lt = coerce(expr(e["then"], env), type_of(e["then"], env), res_t)
            rt = coerce(expr(e["else"], env), type_of(e["else"], env), res_t)
            return "(" + cond + " ? " + lt + " : " + rt + ")"
        if kind == "format_fixed":
            val = coerce(expr(e["expr"], env), type_of(e["expr"], env), "double")
            return "JavaDouble.formatFixed(" + val + ", " + str(e["decimals"]) + ")"
        if kind == "pref_get":
            fn_name = {"int": "getInt", "string": "getString", "bool": "getBool"}[e["value_type"]]
            return (
                "JavaPrefs." + fn_name + "(" + quoted(store_pref_name(e["store"]))
                + ", " + expr(e["key"], env) + ", " + expr(e["default"], env) + ")"
            )
        if kind == "has_saved_state":
            return "false"
        if kind == "saved_state_get":
            return expr(e["default"], env)
        if kind == "intent_extra":
            fn_name = {"int": "getInt", "string": "getString", "bool": "getBool"}[e["value_type"]]
            return (
                "HqRouteHelper." + fn_name + "(this.getUIContext().getRouter().getParams(), "
                + expr(e["key"], env) + ", " + expr(e["default"], env) + ")"
            )
        if kind == "to_string":
            return as_text(e["expr"], env)
        if kind == "parse_int":
            return "JavaInt.parse(" + expr(e["expr"], env) + ")"
        if kind == "parse_double":
            return "JavaDouble.parseDigits(" + expr(e["expr"], env) + ")"
        if kind == "unary":
            v = expr(e["operand"], env)
            if e["operator"] == "-":
                et = type_of(e, env)
                if et == "double":
                    return "(-" + v + ")"
                if et == "long":
                    return "JavaLong.neg(" + v + ")"
                return "JavaInt.neg(" + v + ")"
            return "(!" + v + ")"
        op = e["operator"]
        lt = type_of(e["left"], env)
        rt = type_of(e["right"], env)
        t = type_of(e, env)
        if op == "+" and t == "string":
            return "(" + as_text(e["left"], env) + " + " + as_text(e["right"], env) + ")"
        if op in {"+", "-", "*", "/", "%"}:
            a = coerce(expr(e["left"], env), lt, t)
            b = coerce(expr(e["right"], env), rt, t)
            if t == "double":
                return "(" + a + " " + op + " " + b + ")"
            helpers = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem"}
            cls = "JavaLong" if t == "long" else "JavaInt"
            return cls + "." + helpers[op] + "(" + a + ", " + b + ")"
        if op in {"<", "<=", ">", ">=", "==", "!="}:
            if lt in {"int", "long", "double"} and rt in {"int", "long", "double"}:
                cmp_t = "double" if "double" in (lt, rt) else "long" if "long" in (lt, rt) else "int"
                a = coerce(expr(e["left"], env), lt, cmp_t)
                b = coerce(expr(e["right"], env), rt, cmp_t)
            else:
                a, b = expr(e["left"], env), expr(e["right"], env)
            return "(" + a + " " + {"==": "===", "!=": "!=="}.get(op, op) + " " + b + ")"
        a, b = expr(e["left"], env), expr(e["right"], env)
        return "(" + a + " " + op + " " + b + ")"

    counter = [0]

    def ops(items, env, level=2, return_type=None):
        lines = []
        indent = "  " * level
        local_env = {**env, "locals": dict(env["locals"])}
        for o in items:
            op = o["op"]
            if op == "local_decl":
                val = coerce(expr(o["expr"], local_env), type_of(o["expr"], local_env), o["type"])
                lines.append(indent + "let l_" + o["name"] + ": " + _ts_type(o["type"]) + " = " + val + ";")
                local_env["locals"][o["name"]] = o["type"]
            elif op == "local_assign":
                dst_t = local_env["locals"][o["name"]]
                val = coerce(expr(o["expr"], local_env), type_of(o["expr"], local_env), dst_t)
                lines.append(indent + "l_" + o["name"] + " = " + val + ";")
            elif op == "return":
                val = coerce(expr(o["expr"], local_env), type_of(o["expr"], local_env), return_type)
                lines.append(indent + "return " + val + ";")
            elif op == "return_void":
                lines.append(indent + "return;")
            elif op == "assign_shared":
                dst_t = shared_types[o["target"]]
                val = coerce(expr(o["expr"], local_env), type_of(o["expr"], local_env), dst_t)
                lines.append(indent + "HqShared.s_" + o["target"] + " = " + val + ";")
            elif op == "call_void":
                fn = functions[o["function"]]
                rendered_args = [
                    coerce(expr(arg, local_env), type_of(arg, local_env), p["type"])
                    for arg, p in zip(o["args"], fn["params"])
                ]
                lines.append(indent + "HqFunctions.f_" + o["function"] + "(" + ", ".join(rendered_args) + ");")
            elif op in {"assign", "set_text"}:
                prefix = "s_" if op == "assign" else "w_"
                value = expr(o["expr"], local_env)
                if op == "set_text":
                    if controls[o["target"]].get("input_filter") == "digits":
                        value = "(" + value + ").replace(/[^0-9]/g, '')"
                    if "on_text_changed" in controls[o["target"]]:
                        lines.append(indent + "this.hqSetText_" + o["target"] + "(" + value + ");")
                    else:
                        lines.append(indent + "this.w_" + o["target"] + " = " + value + ";")
                else:
                    lines.append(indent + "this." + prefix + o["target"] + " = " + value + ";")
            elif op == "set_enabled":
                lines.append(indent + "this.e_" + o["target"] + " = " + expr(o["expr"], local_env) + ";")
            elif op == "set_visibility":
                vis_map = {"visible": "Visibility.Visible", "invisible": "Visibility.Hidden", "gone": "Visibility.None"}
                lines.append(indent + "this.v_" + o["target"] + " = " + vis_map[o["value"]] + ";")
            elif op == "set_slider_max":
                val = expr(o["expr"], local_env)
                lines.append(indent + f"this.w_{o['target']}_max = Math.max(0, ({val}) | 0);")
                lines.append(indent + f"if (this.w_{o['target']}_val > this.w_{o['target']}_max) {{ this.w_{o['target']}_val = this.w_{o['target']}_max; }}")
            elif op == "set_slider_value":
                val = expr(o["expr"], local_env)
                if o.get("fire_change", False) and "on_change" in controls[o["target"]]:
                    lines.append(indent + f"this.stepSlider_{o['target']}({val});")
                else:
                    lines.append(indent + f"this.w_{o['target']}_val = Math.min(this.w_{o['target']}_max, Math.max(0, ({val}) | 0));")
            elif op == "set_list_items":
                lines.append(indent + f"this.w_{o['target']}_items = HQ_ARR_{o['array']};")
            elif op == "set_list_selection":
                val = expr(o["expr"], local_env)
                lines.append(indent + f"this.w_{o['target']}_sel = Math.max(0, ({val}) | 0);")
            elif op == "toast":
                val = expr(o["expr"], local_env)
                lines.append(indent + f"try {{ this.getUIContext().getPromptAction().showToast({{ message: {val} }}); }} catch (_hqToastErr) {{}}")
            elif op == "open_url":
                lines.append(indent + f"HqUrlHelper.open({quoted(o['url'])});")
            elif op == "request_focus":
                t_id = quoted(o["target"])
                lines.append(indent + f"this.hqSetFocus({t_id});")
                lines.append(indent + f"try {{ this.getUIContext().getFocusController().requestFocus({t_id}); }} catch (_hqFocusErr) {{}}")
            elif op == "set_add":
                lines.append(indent + "this.s_" + o["set"] + ".add(" + expr(o["expr"], local_env) + ");")
            elif op == "set_remove":
                lines.append(indent + "this.s_" + o["set"] + ".delete(" + expr(o["expr"], local_env) + ");")
            elif op == "set_clear":
                lines.append(indent + "this.s_" + o["set"] + ".clear();")
            elif op == "set_picker":
                node = controls[o["target"]]
                val = expr(o["expr"], local_env)
                lines.append(
                    indent + "this.w_" + o["target"] + "_val = Math.min(" + str(node["max"])
                    + ", Math.max(" + str(node["min"]) + ", " + val + "));"
                )
            elif op == "pref_commit":
                cid = counter[0]
                counter[0] += 1
                store_var = "hqStore" + str(cid)
                has_clear = any(ed["action"] == "clear" for ed in o["edits"])
                lines.append(indent + "{")
                inner = indent + "  "
                evals = []
                for idx, ed in enumerate(o["edits"]):
                    if ed["action"] == "clear":
                        continue
                    kvar = f"hqKey{cid}_{idx}"
                    lines.append(inner + f"const {kvar}: string = " + expr(ed["key"], local_env) + ";")
                    if ed["action"] == "remove":
                        evals.append(("remove", kvar, None))
                    else:
                        vvar = f"hqVal{cid}_{idx}"
                        vtype = _ts_type(ed["value_type"])
                        lines.append(inner + f"const {vvar}: {vtype} = " + expr(ed["value"], local_env) + ";")
                        evals.append(("put", kvar, vvar))
                lines.append(inner + f"const {store_var}: preferences.Preferences = JavaPrefs.open(" + quoted(store_pref_name(o["store"])) + ");")
                if has_clear:
                    lines.append(inner + f"{store_var}.clearSync();")
                for act, kvar, vvar in evals:
                    if act == "remove":
                        lines.append(inner + f"{store_var}.deleteSync({kvar});")
                    else:
                        lines.append(inner + f"{store_var}.putSync({kvar}, {vvar});")
                lines.append(inner + f"{store_var}.flushSync();")
                lines.append(indent + "}")
            elif op == "navigate":
                nid = counter[0]
                counter[0] += 1
                pvar = f"hqNav{nid}"
                url = page_urls[o["target"]]
                method_name = "replaceUrl" if o.get("finish_current", False) else "pushUrl"
                lines.append(indent + "{")
                inner = indent + "  "
                lines.append(inner + f"const {pvar}: Record<string, string | number | boolean> = {{}};")
                tag_map = {"int": "i:", "string": "s:", "bool": "b:"}
                for p in o.get("params", []):
                    tag = tag_map[p["value_type"]]
                    lines.append(inner + f"{pvar}[{quoted(tag)} + " + expr(p["key"], local_env) + "] = " + expr(p["expr"], local_env) + ";")
                if has_pause:
                    lines.append(inner + "this.hqRunPause();")
                lines.append(inner + f"this.getUIContext().getRouter().{method_name}({{ url: {quoted(url)}, params: {pvar} }});")
                lines.append(indent + "}")
            elif op == "finish":
                lines.append(indent + "this.getUIContext().getRouter().back();")
            elif op == "web_load":
                lines.append(indent + f"try {{ this.hqWeb_{o['target']}.loadUrl($rawfile({quoted(o['asset'])})); }} catch (_hqWebErr) {{}}")
            elif op == "web_go_back_or_exit":
                lines += [
                    indent + "try {",
                    indent + f"  if (this.hqWeb_{o['target']}.accessBackward()) {{",
                    indent + f"    this.hqWeb_{o['target']}.backward();",
                    indent + "    return true;",
                    indent + "  }",
                    indent + "} catch (_hqBackErr) {}",
                    indent + "return false;",
                ]
            elif op == "try":
                lines += [indent + "try {", *ops(o["body"], local_env, level + 1, return_type), indent + "} catch (hqError) {",
                          *ops(o["catch"], local_env, level + 1, return_type), indent + "}"]
            else:
                lines += [indent + "if (" + expr(o["condition"], local_env) + ") {",
                          *ops(o["then"], local_env, level + 1, return_type), indent + "} else {",
                          *ops(o.get("else", []), local_env, level + 1, return_type), indent + "}"]
        return lines

    return type_of, expr, ops


def _render_struct(page_spec, struct_name, flags, page_urls):
    controls = widgets(page_spec)
    states = {s["name"]: s["type"] for s in page_spec["state"]}
    has_pause = bool(page_spec.get("on_pause"))
    _, _, ops = _make_emitters(states, controls, flags, page_urls, has_pause=has_pause)
    base_env = {
        "locals": {},
        "stores": flags["stores"],
        "arrays": flags["arrays"],
        "arrays2d": flags["arrays2d"],
        "shared_states": flags["shared_types"],
        "functions": flags["functions"],
        "allow_activity": True,
        "allow_shared": True,
    }
    lines = []
    for ident, w in controls.items():
        if w["type"] == "picker" and "labels" in w:
            vals = ", ".join(quoted(v) for v in w["labels"])
            lines.append(f"const HQ_PICKER_{ident}: string[] = [{vals}];")
    if any(w["type"] == "picker" and "labels" in w for w in controls.values()):
        lines.append("")

    has_enabled = any(w.get("enabled") is False for w in controls.values()) or _has_kind_or_type(page_spec, lambda d: d.get("op") == "set_enabled")
    has_visibility = any(w.get("visible") in {"invisible", "gone"} for w in controls.values()) or _has_kind_or_type(page_spec, lambda d: d.get("op") == "set_visibility")
    has_string_set = any(s["type"] == "string_set" for s in page_spec["state"])
    has_focus = (
        any("on_focus_change" in w or w.get("initial_focus") is True for w in controls.values())
        or _has_kind_or_type(page_spec, lambda d: d.get("op") == "request_focus")
    )
    compact = sum(1 for w in controls.values() if w["type"] in {"text", "input", "button", "picker", "slider"}) > 8
    init_focus = next((ident for ident, w in controls.items() if w.get("initial_focus") is True), "")

    vis_enum = {"visible": "Visibility.Visible", "invisible": "Visibility.Hidden", "gone": "Visibility.None"}

    lines += ["@Entry", "@Component", f"struct {struct_name} {{"]
    for s in page_spec["state"]:
        if s["type"] == "string_set":
            init_items = ", ".join(quoted(v) for v in s["initial"])
            arg = f"[{init_items}]" if init_items else ""
            lines.append(f"  private s_{s['name']}: Set<string> = new Set<string>({arg});")
        else:
            lines.append("  @State private s_" + s["name"] + ": " + _ts_type(s["type"]) + " = " + quoted(s["initial"]) + ";")
    for ident, w in controls.items():
        if w["type"] in {"text", "input", "button"}:
            lines.append("  @State private w_" + ident + ": string = " + quoted(w.get("text", "")) + ";")
            if "on_text_changed" in w:
                lines.append("  private hqLast_" + ident + ": string = " + quoted(w.get("text", "")) + ";")
        elif w["type"] == "picker":
            lines.append("  @State private w_" + ident + "_val: number = " + str(w["initial"]) + ";")
        elif w["type"] == "slider":
            lines.append("  @State private w_" + ident + "_val: number = " + str(w.get("initial", 0)) + ";")
            lines.append("  @State private w_" + ident + "_max: number = " + str(w.get("max", 100)) + ";")
        elif w["type"] == "list":
            init_arr = f"HQ_ARR_{w['items_array']}" if "items_array" in w else "[]"
            lines.append(f"  @State private w_{ident}_items: string[] = {init_arr};")
            lines.append(f"  @State private w_{ident}_sel: number = {w.get('selected', 0)};")
            lines.append(f"  private hqScroll_{ident}: Scroller = new Scroller();")
        elif w["type"] == "webview":
            lines.append(f"  private hqWeb_{ident}: webview.WebviewController = new webview.WebviewController();")
        if has_enabled and w["type"] in {"text", "input", "button", "picker", "slider"}:
            en_val = "false" if w.get("enabled") is False else "true"
            lines.append("  @State private e_" + ident + ": boolean = " + en_val + ";")
        if has_visibility and w["type"] in {"text", "input", "button", "picker", "slider", "list", "webview"}:
            lines.append("  @State private v_" + ident + ": Visibility = " + vis_enum[w.get("visible", "visible")] + ";")
    if has_focus:
        lines.append("  private hqFocused: string = " + quoted(init_focus) + ";")
    if has_pause:
        lines.append("  private hqPauseDone: boolean = false;")
    if has_string_set:
        lines += [
            "",
            "  private hqSetContainsAll(target: Set<string>, required: Set<string>): boolean {",
            "    let ok: boolean = true;",
            "    required.forEach((item: string) => {",
            "      if (!target.has(item)) { ok = false; }",
            "    });",
            "    return ok;",
            "  }",
        ]
    if has_focus:
        focus_handlers = [(ident, w["on_focus_change"]) for ident, w in controls.items() if "on_focus_change" in w]
        lines += [
            "",
            "  private hqSetFocus(target: string): void {",
            "    if (this.hqFocused === target) { return; }",
            "    const prev: string = this.hqFocused;",
            "    this.hqFocused = target;",
        ]
        for ident, hname in focus_handlers:
            lines.append(f"    if (prev === {quoted(ident)}) {{ this.h_{hname}(false); }}")
        for ident, hname in focus_handlers:
            lines.append(f"    if (target === {quoted(ident)}) {{ this.h_{hname}(true); }}")
        lines.append("  }")
    for ident, w in controls.items():
        if "on_text_changed" in w:
            lines += [
                "",
                f"  private hqSetText_{ident}(value: string): void {{",
                f"    this.hqLast_{ident} = value;",
                f"    this.w_{ident} = value;",
                f"    this.h_{w['on_text_changed']}();",
                "  }",
            ]
    appear_ops = (["    this.hqPauseDone = false;"] if has_pause else []) + ops(page_spec.get("on_start", []), base_env)
    lines += ["", "  aboutToAppear(): void {", *appear_ops, "  }"]
    if page_spec.get("on_resume") or has_pause:
        show_ops = (["    this.hqPauseDone = false;"] if has_pause else []) + ops(page_spec.get("on_resume", []), base_env)
        lines += ["", "  onPageShow(): void {", *show_ops, "  }"]
    if has_pause:
        lines += [
            "",
            "  private hqRunPause(): void {",
            "    if (this.hqPauseDone) { return; }",
            "    this.hqPauseDone = true;",
            *ops(page_spec.get("on_pause", []), base_env),
            "  }",
            "",
            "  onPageHide(): void {",
            "    this.hqRunPause();",
            "  }",
        ]
    if page_spec.get("on_back"):
        back_ops = page_spec.get("on_back", [])
        ends_with_web_back = bool(back_ops) and back_ops[-1].get("op") == "web_go_back_or_exit"
        lines += [
            "",
            "  onBackPress(): boolean {",
            *ops(back_ops, base_env),
            *([] if ends_with_web_back else ["    return true;"]),
            "  }",
        ]
    for ident, w in controls.items():
        if w["type"] == "picker":
            if "labels" in w:
                lines.append(f"  private pickerText_{ident}(): string {{ return HQ_PICKER_{ident}[this.w_{ident}_val - {w['min']}]; }}")
            else:
                lines.append(f"  private pickerText_{ident}(): string {{ return String(this.w_{ident}_val); }}")
            span = w["max"] - w["min"] + 1
            wrap_cond = "true" if (w["max"] - w["min"]) >= 3 else "false"
            step_lines = [
                f"  private step_{ident}(delta: number): void {{",
                f"    let next: number = this.w_{ident}_val + delta;",
                f"    if ({wrap_cond}) {{",
                f"      next = {w['min']} + (((next - {w['min']}) % {span}) + {span}) % {span};",
                "    } else {",
                f"      if (next < {w['min']}) {{ next = {w['min']}; }}",
                f"      if (next > {w['max']}) {{ next = {w['max']}; }}",
                "    }",
                f"    if (next !== this.w_{ident}_val) {{",
                f"      this.w_{ident}_val = next;",
            ]
            if "on_change" in w:
                step_lines.append(f"      this.h_{w['on_change']}(next);")
            step_lines += ["    }", "  }"]
            lines += ["", *step_lines]
        elif w["type"] == "slider":
            sl_lines = [
                f"  private stepSlider_{ident}(nextRaw: number): void {{",
                f"    let next: number = (nextRaw | 0);",
                "    if (next < 0) { next = 0; }",
                f"    if (next > this.w_{ident}_max) {{ next = this.w_{ident}_max; }}",
                f"    this.w_{ident}_val = next;",
            ]
            if "on_change" in w:
                sl_lines.append(f"    this.h_{w['on_change']}(next);")
            sl_lines.append("  }")
            lines += ["", *sl_lines]
    for handler in page_spec["handlers"]:
        if "param" in handler:
            h_env = {**base_env, "locals": {handler["param"]: handler["param_type"]}}
            sig = f"l_{handler['param']}: {_ts_type(handler['param_type'])}"
        else:
            h_env = base_env
            sig = ""
        lines += ["", f"  private h_{handler['name']}({sig}): void {{", *ops(handler["operations"], h_env), "  }"]

    def _contains_expandable(node):
        if node.get("type") in {"list", "webview"}:
            return True
        return any(_contains_expandable(ch) for ch in node.get("children", []))

    def ui(w, level, in_row=False):
        i = "  " * level
        ident = quoted(w["id"])
        weight = ".layoutWeight(1)" if in_row else ""
        en_mod = f".enabled(this.e_{w['id']})" if has_enabled and w["type"] in {"text", "input", "button", "picker", "slider"} else ""
        vis_mod = f".visibility(this.v_{w['id']})" if has_visibility and w["type"] in {"text", "input", "button", "picker", "slider", "list", "webview"} else ""
        row_space = "6" if compact else "12"
        txt_size = "16" if compact else "22"
        ctl_h = ".height(38)" if compact else ""
        if w["type"] in {"column", "row"}:
            parts = [i + ("Column" if w["type"] == "column" else "Row") + f"({{ space: {row_space} }}) {{"]
            for child in w.get("children", []):
                parts += ui(child, level + 1, w["type"] == "row")
            has_exp = _contains_expandable(w)
            exp_fill = ".layoutWeight(1)" if (not in_row and has_exp) else (".height('100%')" if (in_row and has_exp) else "")
            return parts + [i + "}.id(" + ident + ")" + (weight or ".width('100%')") + exp_fill]
        if w["type"] == "webview":
            entry_asset = w.get("entry_asset", "index.html")
            js_acc = "true" if w.get("js_enabled", False) else "false"
            dom_acc = "true" if w.get("dom_storage", False) else "false"
            file_acc = "true" if w.get("file_access", True) else "false"
            media_acc = "true" if w.get("media_gesture", True) else "false"
            size_mod = ".layoutWeight(1).height('100%')" if in_row else ".width('100%').layoutWeight(1)"
            return [
                i + f"Web({{ src: $rawfile({quoted(entry_asset)}), controller: this.hqWeb_{w['id']} }})",
                i + f"  .id({ident}){size_mod}{vis_mod}",
                i + f"  .javaScriptAccess({js_acc})",
                i + f"  .domStorageAccess({dom_acc})",
                i + f"  .fileAccess({file_acc})",
                i + "  .imageAccess(true)",
                i + f"  .mediaPlayGestureAccess({media_acc})",
            ]
        if w["type"] == "picker":
            dec_id = quoted(w["id"] + "_dec")
            inc_id = quoted(w["id"] + "_inc")
            row_id = quoted(w["id"] + "_picker")
            return [
                i + "Row({ space: 12 }) {",
                i + f"  Button('-').id({dec_id}){en_mod}.onClick(() => {{ this.step_{w['id']}(-1); }})",
                i + f"  Text(this.pickerText_{w['id']}()).id({ident}).fontSize(22).layoutWeight(1).textAlign(TextAlign.Center)",
                i + f"  Button('+').id({inc_id}){en_mod}.onClick(() => {{ this.step_{w['id']}(1); }})",
                i + f"}}.id({row_id})" + (weight or ".width('100%')") + vis_mod,
            ]
        if w["type"] == "slider":
            dec_id = quoted(w["id"] + "_dec")
            inc_id = quoted(w["id"] + "_inc")
            val_id = quoted(w["id"] + "_val")
            row_id = quoted(w["id"] + "_slider")
            return [
                i + "Row({ space: 6 }) {",
                i + f"  Button('-').id({dec_id}){ctl_h}{en_mod}.onClick(() => {{ this.stepSlider_{w['id']}(this.w_{w['id']}_val - 1); }})",
                i + f"  Slider({{ value: this.w_{w['id']}_val, min: 0, max: Math.max(1, this.w_{w['id']}_max), step: 1 }}).id({ident}).layoutWeight(1){en_mod}{vis_mod}",
                i + f"    .onChange((value: number, mode: SliderChangeMode) => {{ if (mode === SliderChangeMode.End || mode === SliderChangeMode.Click) {{ this.stepSlider_{w['id']}(Math.round(value) | 0); }} }})",
                i + f"  Text(String(this.w_{w['id']}_val)).id({val_id}).fontSize(14).width(32).textAlign(TextAlign.Center)",
                i + f"  Button('+').id({inc_id}){ctl_h}{en_mod}.onClick(() => {{ this.stepSlider_{w['id']}(this.w_{w['id']}_val + 1); }})",
                i + f"}}.id({row_id})" + (weight or ".width('100%')") + vis_mod,
            ]
        if w["type"] == "list":
            click_code = f".onClick(() => {{ this.h_{w['on_item_click']}(idx | 0); }})" if "on_item_click" in w else ""
            item_prefix = quoted(w["id"] + "_item_")
            list_size = ".layoutWeight(1).height('100%')" if in_row else ".width('100%').layoutWeight(1)"
            return [
                i + f"List({{ space: 4, scroller: this.hqScroll_{w['id']} }}) {{",
                i + f"  ForEach(this.w_{w['id']}_items, (item: string, idx: number) => {{",
                i + "    ListItem() {",
                i + f"      Button(item).id({item_prefix} + String(idx)).width('100%').height(44){click_code}",
                i + "    }",
                i + "  }, (item: string, idx: number) => String(idx) + ':' + item)",
                i + f"}}.id({ident}){list_size}{vis_mod}",
                i + f"  .onAppear(() => {{ if (this.w_{w['id']}_sel > 0) {{ try {{ this.hqScroll_{w['id']}.scrollToIndex(this.w_{w['id']}_sel); }} catch (_hqScErr) {{}} }} }})",
            ]
        base = "this.w_" + w["id"]
        if w["type"] == "text":
            return [i + "Text(" + base + ").id(" + ident + ").fontSize(" + txt_size + ")" + weight + en_mod + vis_mod]
        if w["type"] == "input":
            filters = ".type(InputType.Number).inputFilter('[0-9]*')" if w.get("input_filter") == "digits" else ""
            value = "value.replace(/[^0-9]/g, '')" if w.get("input_filter") == "digits" else "value"
            hint_arg = f", placeholder: {quoted(w['hint'])}" if "hint" in w else ""
            if "on_text_changed" in w:
                on_chg = (
                    f"const nextVal: string = {value}; "
                    f"if (nextVal !== this.hqLast_{w['id']}) {{ "
                    f"this.hqLast_{w['id']} = nextVal; {base} = nextVal; this.h_{w['on_text_changed']}(); }}"
                )
            else:
                on_chg = base + " = " + value + ";"
            out = [
                i + f"TextInput({{ text: {base}{hint_arg} }}).id({ident}){weight}{ctl_h}{en_mod}{vis_mod}{filters}",
                i + "  .onChange((value: string) => { " + on_chg + " })",
            ]
            if has_focus:
                out.append(i + f"  .onFocus(() => {{ this.hqSetFocus({ident}); }})")
                out.append(i + f"  .onBlur(() => {{ if (this.hqFocused === {ident}) {{ this.hqSetFocus(''); }} }})")
            return out
        line = i + "Button(" + base + ").id(" + ident + ")" + weight + ctl_h + en_mod + vis_mod
        if "on_click" in w:
            line += ".onClick(() => { this.h_" + w["on_click"] + "(); })"
        return [line]

    leaf_controls = [w for w in controls.values() if w["type"] not in {"column", "row"}]
    is_fullscreen_webview = len(leaf_controls) == 1 and leaf_controls[0]["type"] == "webview"
    outer_space = "0" if is_fullscreen_webview else ("8" if compact else "16")
    outer_pad = "0" if is_fullscreen_webview else ("12" if compact else "24")
    lines += ["", "  build() {", f"    Column({{ space: {outer_space} }}) {{", *ui(page_spec["ui"], 3), f"    }}.padding({outer_pad}).width('100%').height('100%')", "  }", "}", ""]
    return lines


def _extract_icon_png(apk_path):
    """Best-effort extraction of an existing raster PNG launcher icon from the source APK."""
    if not apk_path:
        return None
    p = Path(apk_path)
    if not p.is_file():
        return None
    density_rank = {"xxxhdpi": 5, "xxhdpi": 4, "xhdpi": 3, "hdpi": 2, "mdpi": 1}
    try:
        with zipfile.ZipFile(p) as z:
            candidates = []
            for info in z.infolist():
                n = info.filename.replace("\\", "/")
                nl = n.lower()
                if not nl.endswith(".png") or info.file_size <= 0 or info.file_size > 2 * 1024 * 1024:
                    continue
                if "ic_launcher" not in nl or "foreground" in nl or "background" in nl or "monochrome" in nl:
                    continue
                if not (nl.startswith("res/mipmap") or nl.startswith("res/drawable")):
                    continue
                rank = 0
                for dkey, rval in density_rank.items():
                    if dkey in nl:
                        rank = rval
                        break
                candidates.append((rank, 0 if "round" not in nl else -1, info.file_size, info))
            candidates.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
            for _, _, _, info in candidates:
                raw = z.read(info)
                if raw.startswith(b"\x89PNG\r\n\x1a\n"):
                    return raw
    except (OSError, zipfile.BadZipFile):
        return None
    return None


def render_pages(ir):
    """Return (main_pages_src_list, {relative_ets_path: source_text})."""
    validate_ir(ir)
    flags = _ir_feature_flags(ir)
    if "pages" not in ir:
        has_route = _has_kind_or_type(ir, lambda d: d.get("kind") == "intent_extra")
        lines = ["// Generated from APK-only IR. Device behavior has not been verified."]
        if flags["has_webview"]:
            lines.append("import { webview } from '@kit.ArkWeb';")
        lines += _emit_helpers(ir, flags, export_prefix="", route_helper=has_route)
        lines += _render_struct(ir, "Index", flags, {})
        return ["pages/Index"], {"entry/src/main/ets/pages/Index.ets": "\n".join(lines)}

    entry_id = ir["entry_page"]
    page_urls = {}
    main_pages = ["pages/Index"]
    for p in ir["pages"]:
        if p["id"] == entry_id:
            page_urls[p["id"]] = "pages/Index"
        else:
            url = "pages/Page_" + p["id"]
            page_urls[p["id"]] = url
            main_pages.append(url)

    runtime_lines = ["// Shared generated runtime for multi-page APK-only IR."]
    runtime_lines += _emit_helpers(ir, flags, export_prefix="export ", route_helper=True)
    files = {"entry/src/main/ets/pages/HqRuntime.ets": "\n".join(runtime_lines)}

    exports = ["JavaInt", "HqRouteHelper"]
    if flags["has_long"]:
        exports.append("JavaLong")
    if flags["has_double"]:
        exports.append("JavaDouble")
    if flags["has_decimal"]:
        exports.extend(["JavaBigDecimal", "JavaDecimalFormat"])
    if flags["has_arrays"] or flags["has_arrays2d"]:
        exports.append("JavaArray")
        exports.extend("HQ_ARR_" + name for name in flags["arrays"])
        exports.extend("HQ_ARR2D_" + name for name in flags["arrays2d"])
    if flags["has_shared"]:
        exports.append("HqShared")
    if flags["has_open_url"]:
        exports.append("HqUrlHelper")
    if flags["has_storage"]:
        exports.append("JavaPrefs")
    if flags["has_functions"]:
        exports.append("HqFunctions")

    for p in ir["pages"]:
        is_entry = p["id"] == entry_id
        struct_name = "Index" if is_entry else "Page_" + p["id"]
        rel_path = "entry/src/main/ets/pages/" + struct_name + ".ets"
        page_lines = ["// Generated from APK-only IR. Device behavior has not been verified."]
        if _has_kind_or_type(p, lambda d: d.get("type") == "webview"):
            page_lines.append("import { webview } from '@kit.ArkWeb';")
        if _has_kind_or_type(p, lambda d: d.get("op") == "pref_commit"):
            page_lines.append("import { preferences } from '@kit.ArkData';")
        page_lines.append("import { " + ", ".join(exports) + " } from './HqRuntime';")
        page_lines.append("")
        page_lines += _render_struct(p, struct_name, flags, page_urls)
        files[rel_path] = "\n".join(page_lines)

    return main_pages, files


def render_page(ir):
    _, files = render_pages(ir)
    return files["entry/src/main/ets/pages/Index.ets"]


def generate_project(ir, output_dir, sdk_version="6.0.0(20)", source_apk=None):
    """Generate a project with sdk_version as its minimum compatible SDK.

    HarmonyOS compilation uses the SDK bundled with the active toolchain;
    compileSdkVersion and targetSdkVersion are intentionally left to its defaults.
    """
    validate_ir(ir)
    if not isinstance(sdk_version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:\([0-9]+\))?", sdk_version):
        raise ValueError("Expected minimum SDK version such as 6.0.0(20) or 26.0.0")
    main_pages, ets_files = render_pages(ir)
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Refusing nonempty project directory")
    output.mkdir(parents=True, exist_ok=True)

    def write(path, data):
        p = output / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def write_bytes(path, raw):
        p = output / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)

    bundle = "org.hongqian.migrated.p" + ir["source"]["sha256"][:12].lower()
    if not re.fullmatch(r"org\.hongqian\.migrated\.p[a-f0-9]{12}", bundle):
        raise ValueError("Invalid APK hash")
    app_label = ir.get("source", {}).get("app_label") or "HongQian Migrated"
    write("AppScope/app.json5", {"app": {"bundleName": bundle, "vendor": "HongQian", "versionCode": 1000000, "versionName": "0.1.0", "icon": "$media:app_icon", "label": "$string:app_name"}})
    icon_png = _extract_icon_png(source_apk)
    icon_svg = '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" rx="48" fill="#2356cf"/><path d="M56 64h28v48h88V64h28v128h-28v-52H84v52H56z" fill="white"/></svg>'
    if icon_png is not None:
        write_bytes("AppScope/resources/base/media/app_icon.png", icon_png)
    else:
        write("AppScope/resources/base/media/app_icon.svg", icon_svg)
    write("AppScope/resources/base/element/string.json", {"string": [{"name": "app_name", "value": app_label}]})
    write("build-profile.json5", {"app": {"signingConfigs": [], "products": [{"name": "default", "compatibleSdkVersion": sdk_version, "runtimeOS": "HarmonyOS"}], "buildModeSet": [{"name": "debug"}, {"name": "release"}]}, "modules": [{"name": "entry", "srcPath": "./entry", "targets": [{"name": "default", "applyToProducts": ["default"]}]}]})
    write("oh-package.json5", {"modelVersion": "6.0.0", "name": "hongqian-migrated", "version": "0.1.0", "description": "Generated native ArkUI application; unverified until built and tested", "dependencies": {}, "devDependencies": {}})
    write("hvigor/hvigor-config.json5", {"modelVersion": "6.0.0", "dependencies": {}, "execution": {"analyze": "normal", "daemon": True, "incremental": True, "parallel": True, "typeCheck": False}, "logging": {"level": "info"}})
    write("hvigorfile.ts", "import { appTasks } from '@ohos/hvigor-ohos-plugin';\nexport default { system: appTasks, plugins: [] };\n")
    write("entry/hvigorfile.ts", "import { hapTasks } from '@ohos/hvigor-ohos-plugin';\nexport default { system: hapTasks, plugins: [] };\n")
    write("entry/build-profile.json5", {"apiType": "stageMode", "buildOption": {}, "targets": [{"name": "default"}]})
    write("entry/oh-package.json5", {"name": "entry", "version": "0.1.0", "description": "Native migrated entry", "dependencies": {}})
    entry_ability_cfg = {
        "name": "EntryAbility",
        "srcEntry": "./ets/entryability/EntryAbility.ets",
        "description": "$string:module_desc",
        "icon": "$media:app_icon",
        "label": "$string:app_name",
        "startWindowIcon": "$media:app_icon",
        "startWindowBackground": "$color:start_window_background",
        "exported": True,
        "skills": [{"entities": ["entity.system.home"], "actions": ["ohos.want.action.home"]}],
    }
    orient = ir.get("orientation")
    if orient and orient != "unspecified":
        entry_ability_cfg["orientation"] = orient
    write("entry/src/main/module.json5", {"module": {"name": "entry", "type": "entry", "description": "$string:module_desc", "mainElement": "EntryAbility", "deviceTypes": ["phone", "tablet"], "deliveryWithInstall": True, "installationFree": False, "pages": "$profile:main_pages", "abilities": [entry_ability_cfg]}})
    if icon_png is not None:
        write_bytes("entry/src/main/resources/base/media/app_icon.png", icon_png)
    else:
        write("entry/src/main/resources/base/media/app_icon.svg", icon_svg)
    write("entry/src/main/resources/base/element/string.json", {"string": [{"name": "app_name", "value": app_label}, {"name": "module_desc", "value": "APK-only migration prototype"}]})
    write("entry/src/main/resources/base/element/color.json", {"color": [{"name": "start_window_background", "value": "#FFFFFF"}]})
    write("entry/src/main/resources/base/profile/main_pages.json", {"src": main_pages})
    if ir.get("rawfile_assets"):
        zf = zipfile.ZipFile(source_apk) if source_apk else None
        try:
            for item in ir["rawfile_assets"]:
                rel = item["path"]
                if "content_base64" in item:
                    raw = base64.b64decode(item["content_base64"])
                elif zf is not None:
                    zip_key = "assets/" + rel
                    try:
                        raw = zf.read(zip_key)
                    except KeyError as exc:
                        raise ValueError("Source APK missing rawfile asset: " + zip_key) from exc
                else:
                    raise ValueError("source_apk is required to package rawfile_assets into HarmonyOS project")
                if len(raw) != item["bytes"] or hashlib.sha256(raw).hexdigest().lower() != item["sha256"].lower():
                    raise ValueError("Rawfile asset digest/size mismatch: " + rel)
                write_bytes("entry/src/main/resources/rawfile/" + rel, raw)
        finally:
            if zf is not None:
                zf.close()
    if ir.get("storage") or _has_kind_or_type(ir, lambda d: d.get("op") == "open_url"):
        entry_ability = (
            "import { AbilityConstant, common, UIAbility, Want } from '@kit.AbilityKit';\n"
            "import { window } from '@kit.ArkUI';\n\n"
            "export default class EntryAbility extends UIAbility {\n"
            "  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {\n"
            "    AppStorage.setOrCreate<common.UIAbilityContext>('hqContext', this.context);\n"
            "  }\n\n"
            "  onWindowStageCreate(windowStage: window.WindowStage): void {\n"
            "    AppStorage.setOrCreate<common.UIAbilityContext>('hqContext', this.context);\n"
            "    windowStage.loadContent('pages/Index');\n"
            "  }\n"
            "}\n"
        )
    else:
        entry_ability = (
            "import { UIAbility } from '@kit.AbilityKit';\n"
            "import { window } from '@kit.ArkUI';\n\n"
            "export default class EntryAbility extends UIAbility {\n"
            "  onWindowStageCreate(windowStage: window.WindowStage): void {\n"
            "    windowStage.loadContent('pages/Index');\n"
            "  }\n"
            "}\n"
        )
    write("entry/src/main/ets/entryability/EntryAbility.ets", entry_ability)
    for rel_path, source_text in ets_files.items():
        write(rel_path, source_text)
    write("migration-ir.json", ir)
    write("MIGRATION_STATUS.json", {"source_apk_sha256": ir["source"]["sha256"], "native_project_generated": True, "harmony_build": "not_run", "signing": "not_run", "installation": "not_run", "harmony_emulator_behavior": "not_run", "harmony_device_behavior": "not_run", "device_behavior_comparison": "not_run", "sdk_version_requested": sdk_version})
    write("README.md", "# Generated HarmonyOS project\n\nGenerated from an APK-only bounded IR. Open this folder in DevEco Studio.\nInstall the configured SDK, synchronize dependencies, configure your own HarmonyOS\ndebug signature, then build and run. No signing key or original Android identity\nis included. Generation alone does not prove compilation or behavioral parity.\n\nSee MIGRATION_STATUS.json for actual verification status. Basic layout and theme\nfidelity are not verified. Java arithmetic errors are surfaced, not silently\nconverted to NaN. A successful build and real-device comparison remain required.\n")
    return output
