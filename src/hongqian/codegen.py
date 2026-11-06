"""Generate a native ArkUI project from validated, bounded IR.

Generation is not a successful HarmonyOS build. No certificate is embedded.
"""
from pathlib import Path
import json
from .semantics import validate_ir, widgets, expression_type, JAVA_DIGIT_STARTS
from .floating import ARKTS_DOUBLE


def quoted(value):
    return json.dumps(value, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def render_page(ir):
    states, controls = validate_ir(ir)
    def as_text(e):
        return ('JavaDouble.text(' if expression_type(e, states, controls) == 'double' else 'String(') + expr(e) + ')'
    def expr(e):
        kind = e["kind"]
        if kind == "literal": return quoted(e["value"])
        if kind == "state": return "this.s_" + e["name"]
        if kind == "input": return "this.w_" + e["id"]
        if kind == "to_string": return as_text(e['expr'])
        if kind == "parse_int": return "JavaInt.parse(" + expr(e["expr"]) + ")"
        if kind == 'parse_double': return 'JavaDouble.parseDigits(' + expr(e['expr']) + ')'
        if kind == "unary":
            v = expr(e["operand"])
            if e['operator'] == '-':
                return '(-' + v + ')' if expression_type(e, states, controls) == 'double' else 'JavaInt.neg(' + v + ')'
            return '(!' + v + ')'
        a, b, op = expr(e["left"]), expr(e["right"]), e["operator"]
        t = expression_type(e, states, controls)
        if op == "+" and t == "string": return '(' + as_text(e['left']) + ' + ' + as_text(e['right']) + ')'
        if t == 'double' and op in {'+', '-', '*', '/', '%'}:
            return '(' + a + ' ' + op + ' ' + b + ')'
        helpers = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem"}
        if op in helpers: return "JavaInt." + helpers[op] + "(" + a + ", " + b + ")"
        return "(" + a + " " + {"==": "===", "!=": "!=="}.get(op, op) + " " + b + ")"
    def ops(items, level=2):
        lines = []
        indent = "  " * level
        for o in items:
            if o["op"] in {"assign", "set_text"}:
                prefix = "s_" if o["op"] == "assign" else "w_"
                value = expr(o['expr'])
                if o['op'] == 'set_text' and controls[o['target']].get('input_filter') == 'digits':
                    value = '(' + value + ").replace(/[^0-9]/g, '')"
                lines.append(indent + "this." + prefix + o["target"] + " = " + value + ";")
            elif o['op'] == 'try':
                lines += [indent + 'try {', *ops(o['body'], level + 1), indent + '} catch (hqError) {',
                          *ops(o['catch'], level + 1), indent + '}']
            else:
                lines += [indent + "if (" + expr(o["condition"]) + ") {", *ops(o["then"], level + 1), indent + "} else {", *ops(o.get("else", []), level + 1), indent + "}"]
        return lines
    lines = ["// Generated from APK-only IR. Device behavior has not been verified.", "class JavaInt {",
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
             "    }", "    return (negative ? -result : result) | 0;", "  }", "}", ""]
    def has_double(node):
        if isinstance(node, dict):
            return node.get('kind') == 'parse_double' or (node.get('kind') == 'literal' and type(node.get('value')) is float) or any(has_double(v) for v in node.values())
        return isinstance(node, list) and any(has_double(v) for v in node)
    if has_double(ir):
        lines += ARKTS_DOUBLE.splitlines() + ['']
    lines += ['@Entry', '@Component', 'struct Index {']
    for s in ir["state"]:
        lines.append("  @State private s_" + s["name"] + ": " + ("number" if s["type"] == "int" else "string") + " = " + quoted(s["initial"]) + ";")
    for ident, w in controls.items():
        if w["type"] in {"text", "input", "button"}:
            lines.append("  @State private w_" + ident + ": string = " + quoted(w.get("text", "")) + ";")
    lines += ["", "  aboutToAppear(): void {", *ops(ir.get("on_start", [])), "  }"]
    for handler in ir["handlers"]:
        lines += ["", "  private h_" + handler["name"] + "(): void {", *ops(handler["operations"]), "  }"]
    def ui(w, level, in_row=False):
        i = "  " * level
        ident = quoted(w["id"])
        weight = '.layoutWeight(1)' if in_row else ''
        if w["type"] in {"column", "row"}:
            parts = [i + ("Column" if w["type"] == "column" else "Row") + "({ space: 12 }) {"]
            for child in w.get("children", []): parts += ui(child, level + 1, w['type'] == 'row')
            return parts + [i + '}.id(' + ident + ')' + (weight or ".width('100%')")]
        base = "this.w_" + w["id"]
        if w["type"] == "text": return [i + "Text(" + base + ").id(" + ident + ").fontSize(22)" + weight]
        if w["type"] == "input":
            filters = ".type(InputType.Number).inputFilter('[0-9]*')" if w.get('input_filter') == 'digits' else ''
            value = "value.replace(/[^0-9]/g, '')" if w.get('input_filter') == 'digits' else 'value'
            return [i + 'TextInput({ text: ' + base + ' }).id(' + ident + ')' + weight + filters,
                    i + '  .onChange((value: string) => { ' + base + ' = ' + value + '; })']
        line = i + "Button(" + base + ").id(" + ident + ")" + weight
        if "on_click" in w: line += ".onClick(() => { this.h_" + w["on_click"] + "(); })"
        return [line]
    lines += ["", "  build() {", "    Column({ space: 16 }) {", *ui(ir["ui"], 3), "    }.padding(24).width('100%').height('100%')", "  }", "}", ""]
    return "\n".join(lines)


def generate_project(ir, output_dir, sdk_version="6.0.0(20)"):
    """Generate a project with sdk_version as its minimum compatible SDK.

    HarmonyOS compilation uses the SDK bundled with the active toolchain;
    compileSdkVersion and targetSdkVersion are intentionally left to its defaults.
    """
    validate_ir(ir)
    # Validate before creating any files, including against path/SDK injection.
    import re
    if not isinstance(sdk_version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:\([0-9]+\))?", sdk_version):
        raise ValueError("Expected minimum SDK version such as 6.0.0(20) or 26.0.0")
    page = render_page(ir)
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()): raise FileExistsError("Refusing nonempty project directory")
    output.mkdir(parents=True, exist_ok=True)
    def write(path, data):
        p = output / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    bundle = "org.hongqian.migrated.p" + ir["source"]["sha256"][:12].lower()
    if not re.fullmatch(r"org\.hongqian\.migrated\.p[a-f0-9]{12}", bundle): raise ValueError("Invalid APK hash")
    write("AppScope/app.json5", {"app": {"bundleName": bundle, "vendor": "HongQian", "versionCode": 1000000, "versionName": "0.1.0", "icon": "$media:app_icon", "label": "$string:app_name"}})
    icon = '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" rx="48" fill="#2356cf"/><path d="M56 64h28v48h88V64h28v128h-28v-52H84v52H56z" fill="white"/></svg>'
    write("AppScope/resources/base/media/app_icon.svg", icon)
    write("AppScope/resources/base/element/string.json", {"string": [{"name": "app_name", "value": "HongQian Migrated"}]})
    write("build-profile.json5", {"app": {"signingConfigs": [], "products": [{"name": "default", "compatibleSdkVersion": sdk_version, "runtimeOS": "HarmonyOS"}], "buildModeSet": [{"name": "debug"}, {"name": "release"}]}, "modules": [{"name": "entry", "srcPath": "./entry", "targets": [{"name": "default", "applyToProducts": ["default"]}]}]})
    write("oh-package.json5", {"modelVersion": "6.0.0", "name": "hongqian-migrated", "version": "0.1.0", "description": "Generated native ArkUI application; unverified until built and tested", "dependencies": {}, "devDependencies": {}})
    write("hvigor/hvigor-config.json5", {"modelVersion": "6.0.0", "dependencies": {}, "execution": {"analyze": "normal", "daemon": True, "incremental": True, "parallel": True, "typeCheck": False}, "logging": {"level": "info"}})
    write("hvigorfile.ts", "import { appTasks } from '@ohos/hvigor-ohos-plugin';\nexport default { system: appTasks, plugins: [] };\n")
    write("entry/hvigorfile.ts", "import { hapTasks } from '@ohos/hvigor-ohos-plugin';\nexport default { system: hapTasks, plugins: [] };\n")
    write("entry/build-profile.json5", {"apiType": "stageMode", "buildOption": {}, "targets": [{"name": "default"}]})
    write("entry/oh-package.json5", {"name": "entry", "version": "0.1.0", "description": "Native migrated entry", "dependencies": {}})
    write("entry/src/main/module.json5", {"module": {"name": "entry", "type": "entry", "description": "$string:module_desc", "mainElement": "EntryAbility", "deviceTypes": ["phone", "tablet"], "deliveryWithInstall": True, "installationFree": False, "pages": "$profile:main_pages", "abilities": [{"name": "EntryAbility", "srcEntry": "./ets/entryability/EntryAbility.ets", "description": "$string:module_desc", "icon": "$media:app_icon", "label": "$string:app_name", "startWindowIcon": "$media:app_icon", "startWindowBackground": "$color:start_window_background", "exported": True, "skills": [{"entities": ["entity.system.home"], "actions": ["ohos.want.action.home"]}]}]}})
    write("entry/src/main/resources/base/media/app_icon.svg", icon)
    write("entry/src/main/resources/base/element/string.json", {"string": [{"name": "app_name", "value": "HongQian Migrated"}, {"name": "module_desc", "value": "APK-only migration prototype"}]})
    write("entry/src/main/resources/base/element/color.json", {"color": [{"name": "start_window_background", "value": "#FFFFFF"}]})
    write("entry/src/main/resources/base/profile/main_pages.json", {"src": ["pages/Index"]})
    write("entry/src/main/ets/entryability/EntryAbility.ets", "import { UIAbility } from '@kit.AbilityKit';\nimport { window } from '@kit.ArkUI';\n\nexport default class EntryAbility extends UIAbility {\n  onWindowStageCreate(windowStage: window.WindowStage): void {\n    windowStage.loadContent('pages/Index');\n  }\n}\n")
    write("entry/src/main/ets/pages/Index.ets", page)
    write("migration-ir.json", ir)
    write("MIGRATION_STATUS.json", {"source_apk_sha256": ir["source"]["sha256"], "native_project_generated": True, "harmony_build": "not_run", "signing": "not_run", "installation": "not_run", "harmony_emulator_behavior": "not_run", "harmony_device_behavior": "not_run", "device_behavior_comparison": "not_run", "sdk_version_requested": sdk_version})
    write("README.md", "# Generated HarmonyOS project\n\nGenerated from an APK-only bounded IR. Open this folder in DevEco Studio.\nInstall the configured SDK, synchronize dependencies, configure your own HarmonyOS\ndebug signature, then build and run. No signing key or original Android identity\nis included. Generation alone does not prove compilation or behavioral parity.\n\nSee MIGRATION_STATUS.json for actual verification status. Basic layout and theme\nfidelity are not verified. Java arithmetic errors are surfaced, not silently\nconverted to NaN. A successful build and real-device comparison remain required.\n")
    return output
