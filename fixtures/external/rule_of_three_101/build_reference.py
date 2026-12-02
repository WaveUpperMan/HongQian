"""Independent host oracle from unmodified Rule of Three v1.0.1 APK JADX source, never IR.

Compiles the freshly decompiled MainActivity, RuleOfThreeCalculator, and R.java
in JDK 21 (Locale.US) against narrow Android API stubs supporting TextWatcher,
View.OnFocusChangeListener, enabled state, and synchronous focus transitions.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

EXPECTED_APK_SHA256 = "b24ceb8f12ab00ba125a565cc01368f8f973035d019fedab50c97b15f2709629"
ANDROID = "{http://schemas.android.com/apk/res/android}"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def unescape_android_xml_text(text: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt in ("\\", '"', "'"):
                out.append(nxt)
                i += 2
                continue
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "t":
                out.append("\t")
                i += 2
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decoded", required=True, help="Fresh JADX --no-debug-info output from de.steinpfeffer.rdt_1.apk")
    parser.add_argument("--out", required=True, help="New evidence directory; use an ASCII path on D: locally")
    parser.add_argument("--write-frozen", action="store_true", help="Write ui-oracle.json next to this script (only for initial freeze)")
    args = parser.parse_args()

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    work = out / "work"
    decode = Path(args.decoded).resolve()
    pkg_dir = decode / "sources/de/steinpfeffer/rdt"
    res_dir = decode / "resources"
    src = work / "source"
    classes = work / "classes"
    classes.mkdir(parents=True, exist_ok=False)

    commands = []

    def run(argv, stdin=None):
        cp = subprocess.run(list(map(str, argv)), input=stdin, text=True, capture_output=True, encoding="utf-8", errors="replace", timeout=90)
        idx = len(commands) + 1
        (out / f"command-{idx:02d}.stdout.log").write_text(cp.stdout, encoding="utf-8")
        (out / f"command-{idx:02d}.stderr.log").write_text(cp.stderr, encoding="utf-8")
        commands.append({
            "argv": list(map(str, argv)),
            "returncode": cp.returncode,
            "stdin_sha256": hashlib.sha256(stdin.encode("utf-8")).hexdigest() if stdin is not None else None,
            "stdout_sha256": hashlib.sha256(cp.stdout.encode("utf-8")).hexdigest(),
            "stderr_sha256": hashlib.sha256(cp.stderr.encode("utf-8")).hexdigest(),
        })
        (out / "commands.json").write_text(json.dumps(commands, indent=2) + "\n", encoding="utf-8")
        if cp.returncode:
            raise RuntimeError(f"Reference command failed ({cp.returncode}): {cp.stderr}")
        return cp.stdout

    stubs = {
        "android/os/Bundle.java": "package android.os;\npublic class Bundle {}\n",
        "android/view/Menu.java": "package android.view;\npublic interface Menu {}\n",
        "android/text/Editable.java": (
            "package android.text;\n"
            "public class Editable implements CharSequence {\n"
            "  private final String value;\n"
            "  public Editable(String v) { this.value = v == null ? \"\" : v; }\n"
            "  @Override public int length() { return value.length(); }\n"
            "  @Override public char charAt(int i) { return value.charAt(i); }\n"
            "  @Override public CharSequence subSequence(int s, int e) { return value.subSequence(s, e); }\n"
            "  @Override public String toString() { return value; }\n"
            "}\n"
        ),
        "android/text/TextWatcher.java": (
            "package android.text;\n"
            "public interface TextWatcher {\n"
            "  void beforeTextChanged(CharSequence s, int start, int count, int after);\n"
            "  void onTextChanged(CharSequence s, int start, int before, int count);\n"
            "  void afterTextChanged(Editable s);\n"
            "}\n"
        ),
        "android/view/View.java": (
            "package android.view;\n"
            "public class View {\n"
            "  public static View CURRENT_FOCUS = null;\n"
            "  public interface OnClickListener { void onClick(View v); }\n"
            "  public interface OnFocusChangeListener { void onFocusChange(View v, boolean hasFocus); }\n"
            "  public final String name;\n"
            "  public boolean enabled = true;\n"
            "  public OnClickListener clickListener;\n"
            "  public OnFocusChangeListener focusListener;\n"
            "  public View(String name) { this.name = name; }\n"
            "  public void setEnabled(boolean e) { this.enabled = e; }\n"
            "  public boolean isEnabled() { return this.enabled; }\n"
            "  public void setOnClickListener(OnClickListener l) { this.clickListener = l; }\n"
            "  public void setOnFocusChangeListener(OnFocusChangeListener l) { this.focusListener = l; }\n"
            "  public boolean requestFocus() {\n"
            "    if (CURRENT_FOCUS == this) return true;\n"
            "    View prev = CURRENT_FOCUS;\n"
            "    CURRENT_FOCUS = this;\n"
            "    if (prev != null && prev.focusListener != null) prev.focusListener.onFocusChange(prev, false);\n"
            "    if (this.focusListener != null) this.focusListener.onFocusChange(this, true);\n"
            "    return true;\n"
            "  }\n"
            "  public void performClick() {\n"
            "    if (enabled && clickListener != null) clickListener.onClick(this);\n"
            "  }\n"
            "}\n"
        ),
        "android/widget/TextView.java": (
            "package android.widget;\n"
            "import android.text.Editable;\n"
            "import android.text.TextWatcher;\n"
            "import android.view.View;\n"
            "import java.util.*;\n"
            "public class TextView extends View {\n"
            "  protected String text;\n"
            "  protected final List<TextWatcher> watchers = new ArrayList<>();\n"
            "  public TextView(String name, String text) { super(name); this.text = text == null ? \"\" : text; }\n"
            "  public CharSequence getText() { return new Editable(text); }\n"
            "  public void setText(CharSequence value) {\n"
            "    String old = this.text;\n"
            "    String next = value == null ? \"\" : value.toString();\n"
            "    for (TextWatcher w : watchers) w.beforeTextChanged(old, 0, old.length(), next.length());\n"
            "    this.text = next;\n"
            "    for (TextWatcher w : watchers) w.onTextChanged(next, 0, old.length(), next.length());\n"
            "    Editable ed = new Editable(next);\n"
            "    for (TextWatcher w : watchers) w.afterTextChanged(ed);\n"
            "  }\n"
            "  public void addTextChangedListener(TextWatcher w) { watchers.add(w); }\n"
            "}\n"
        ),
        "android/widget/EditText.java": (
            "package android.widget;\n"
            "import android.text.Editable;\n"
            "public class EditText extends TextView {\n"
            "  public EditText(String name, String text) { super(name, text); }\n"
            "  @Override public Editable getText() { return new Editable(text); }\n"
            "}\n"
        ),
        "android/widget/Button.java": (
            "package android.widget;\n"
            "public class Button extends TextView {\n"
            "  public Button(String name, String text) { super(name, text); }\n"
            "}\n"
        ),
        "android/app/Activity.java": (
            "package android.app;\n"
            "import android.os.Bundle;\n"
            "import android.view.Menu;\n"
            "import android.view.View;\n"
            "import java.util.*;\n"
            "public class Activity {\n"
            "  public final Map<Integer, View> views = new LinkedHashMap<>();\n"
            "  public int contentLayout = 0;\n"
            "  protected void onCreate(Bundle b) {}\n"
            "  public void setContentView(int layout) { this.contentLayout = layout; }\n"
            "  public View findViewById(int id) { return views.get(id); }\n"
            "  public boolean onCreateOptionsMenu(Menu m) { return true; }\n"
            "  public void driveCreate(Bundle b) { onCreate(b); }\n"
            "}\n"
        ),
    }

    for rel, content in stubs.items():
        path = src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    # Copy unmodified freshly decoded Java files from the APK
    copied = {}
    for name in ("MainActivity.java", "RuleOfThreeCalculator.java", "R.java"):
        source_file = pkg_dir / name
        target_file = src / "de/steinpfeffer/rdt" / name
        target_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, target_file)
        copied[name] = digest(source_file)

    # Parse default strings and layout from decoded resources
    strings_root = ET.parse(res_dir / "res/values/strings.xml").getroot()
    strings = {el.attrib["name"]: unescape_android_xml_text("".join(el.itertext())) for el in strings_root.findall("string")}

    layout_root = ET.parse(res_dir / "res/layout/entry_form.xml").getroot()
    widgets = []
    initial_focus = None

    def resolve_text(raw: str | None) -> str:
        if not raw:
            return ""
        if raw.startswith("@string/"):
            return strings[raw.split("/", 1)[1]]
        return raw

    def walk(node):
        nonlocal initial_focus
        tag = node.tag.split("}")[-1]
        raw_id = node.attrib.get(f"{ANDROID}id", "")
        ident = raw_id.split("/", 1)[1] if "/" in raw_id else ""
        if tag in ("TextView", "EditText", "Button") and ident:
            enabled = node.attrib.get(f"{ANDROID}enabled", "true").lower() != "false"
            text = resolve_text(node.attrib.get(f"{ANDROID}text", ""))
            widgets.append({"id": ident, "tag": tag, "text": text, "enabled": enabled})
            for child in list(node):
                if child.tag.split("}")[-1] == "requestFocus":
                    initial_focus = ident
        for child in list(node):
            walk(child)

    walk(layout_root)

    # Build Java driver that instantiates the unmodified MainActivity under Locale.US
    init_lines = []
    for w in widgets:
        cls = w["tag"]
        txt = json.dumps(w["text"])
        en = "true" if w["enabled"] else "false"
        init_lines.append(
            f'      {{ {cls} v = new {cls}("{w["id"]}", {txt}); v.setEnabled({en}); '
            f'act.views.put(R.id.{w["id"]}, v); byName.put("{w["id"]}", v); }}'
        )
    focus_line = f'      View.CURRENT_FOCUS = byName.get("{initial_focus}");' if initial_focus else "      View.CURRENT_FOCUS = null;"

    driver_java = f"""
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import de.steinpfeffer.rdt.MainActivity;
import de.steinpfeffer.rdt.R;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class OracleDriver {{
  static String b64(String s) {{
    return Base64.getEncoder().encodeToString((s == null ? "" : s).getBytes(StandardCharsets.UTF_8));
  }}
  static String unb64(String s) {{
    return new String(Base64.getDecoder().decode(s), StandardCharsets.UTF_8);
  }}
  static void emitSnapshot(Map<String, View> byName) {{
    StringBuilder sb = new StringBuilder("SNAP");
    for (Map.Entry<String, View> e : byName.entrySet()) {{
      TextView tv = (TextView) e.getValue();
      sb.append("\\t").append(e.getKey())
        .append("=").append(b64(tv.getText().toString()))
        .append(":").append(tv.isEnabled() ? "1" : "0");
    }}
    System.out.println(sb.toString());
  }}
  public static void main(String[] args) throws Exception {{
    Locale.setDefault(Locale.US);
    BufferedReader br = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
    MainActivity act = null;
    Map<String, View> byName = null;
    String line;
    while ((line = br.readLine()) != null) {{
      if (line.isEmpty()) continue;
      String[] parts = line.split("\\t", -1);
      String cmd = parts[0];
      if (cmd.equals("START")) {{
        act = new MainActivity();
        byName = new LinkedHashMap<>();
{chr(10).join(init_lines)}
{focus_line}
        act.driveCreate(null);
        emitSnapshot(byName);
      }} else if (cmd.equals("INPUT")) {{
        EditText et = (EditText) byName.get(parts[1]);
        if (!et.isEnabled()) throw new IllegalStateException("EditText disabled: " + parts[1]);
        et.requestFocus();
        et.setText(unb64(parts[2]));
        emitSnapshot(byName);
      }} else if (cmd.equals("CLICK")) {{
        Button btn = (Button) byName.get(parts[1]);
        btn.performClick();
        emitSnapshot(byName);
      }} else {{
        throw new IllegalArgumentException("Unknown command: " + cmd);
      }}
    }}
  }}
}}
"""
    (src / "OracleDriver.java").write_text(driver_java, encoding="utf-8")

    java_files = sorted(src.rglob("*.java"))
    run(["javac", "-encoding", "UTF-8", "-d", str(classes), *map(str, java_files)])

    traces_spec = [
        (
            "basic_ratio_with_units_and_reset",
            [
                {"type": "start"},
                {"type": "input", "target": "value_extreme", "value": "4"},
                {"type": "input", "target": "unit_extreme", "value": "kg"},
                {"type": "input", "target": "value_means_b", "value": "12.5"},
                {"type": "input", "target": "unit_means_b", "value": "EUR"},
                {"type": "input", "target": "value_means_c", "value": "10"},
                {"type": "click", "target": "entry_form_button_calculate"},
                {"type": "click", "target": "entry_form_button_reset"},
            ],
        ),
        (
            "focus_reedit_and_recalculate",
            [
                {"type": "start"},
                {"type": "input", "target": "value_extreme", "value": "3"},
                {"type": "input", "target": "value_means_b", "value": "10"},
                {"type": "input", "target": "value_means_c", "value": "1"},
                {"type": "click", "target": "entry_form_button_calculate"},
                {"type": "input", "target": "value_means_c", "value": "2"},
                {"type": "click", "target": "entry_form_button_calculate"},
                {"type": "input", "target": "value_extreme", "value": "6"},
                {"type": "click", "target": "entry_form_button_calculate"},
            ],
        ),
        (
            "large_grouping_and_clear_required_field",
            [
                {"type": "start"},
                {"type": "input", "target": "value_extreme", "value": "1000"},
                {"type": "input", "target": "value_means_b", "value": "2500.5"},
                {"type": "input", "target": "value_means_c", "value": "1200"},
                {"type": "click", "target": "entry_form_button_calculate"},
                {"type": "input", "target": "value_means_b", "value": ""},
                {"type": "input", "target": "value_means_b", "value": "500.125"},
                {"type": "click", "target": "entry_form_button_calculate"},
            ],
        ),
        (
            "fractional_precision_zero_and_unit_clear",
            [
                {"type": "start"},
                {"type": "input", "target": "value_extreme", "value": "7"},
                {"type": "input", "target": "value_means_b", "value": "1"},
                {"type": "input", "target": "value_means_c", "value": "0"},
                {"type": "click", "target": "entry_form_button_calculate"},
                {"type": "input", "target": "value_means_c", "value": "0.125"},
                {"type": "input", "target": "value_means_b", "value": "0.5"},
                {"type": "click", "target": "entry_form_button_calculate"},
                {"type": "input", "target": "unit_extreme", "value": "km"},
                {"type": "input", "target": "unit_extreme", "value": ""},
            ],
        ),
        (
            "negative_and_utf8_units",
            [
                {"type": "start"},
                {"type": "input", "target": "value_extreme", "value": "2.5"},
                {"type": "input", "target": "unit_extreme", "value": "升"},
                {"type": "input", "target": "value_means_b", "value": "-15.75"},
                {"type": "input", "target": "unit_means_b", "value": "元"},
                {"type": "input", "target": "value_means_c", "value": "4"},
                {"type": "click", "target": "entry_form_button_calculate"},
                {"type": "click", "target": "entry_form_button_reset"},
            ],
        ),
    ]

    stdin_lines = []
    for _, steps in traces_spec:
        for act in steps:
            if act["type"] == "start":
                stdin_lines.append("START")
            elif act["type"] == "input":
                stdin_lines.append(f"INPUT\t{act['target']}\t{b64(act['value'])}")
            elif act["type"] == "click":
                stdin_lines.append(f"CLICK\t{act['target']}")

    stdout = run(["java", "-cp", str(classes), "OracleDriver"], stdin="\n".join(stdin_lines) + "\n")
    snap_lines = [ln for ln in stdout.splitlines() if ln.startswith("SNAP\t")]
    total_expected = sum(len(s) for _, s in traces_spec)
    if len(snap_lines) != total_expected:
        raise RuntimeError(f"Expected {total_expected} snapshots, got {len(snap_lines)}")

    traces = []
    pos = 0
    for name, actions in traces_spec:
        trace_steps = []
        for act in actions:
            parts = snap_lines[pos].split("\t")[1:]
            pos += 1
            text_map = {}
            enabled_map = {}
            for item in parts:
                k, rest = item.split("=", 1)
                val_b64, en_flag = rest.rsplit(":", 1)
                text_map[k] = base64.b64decode(val_b64.encode("ascii")).decode("utf-8")
                enabled_map[k] = en_flag == "1"
            trace_steps.append({"action": act, "text": text_map, "enabled": enabled_map})
        traces.append({"name": name, "steps": trace_steps})

    oracle = {
        "schema_version": "1.0",
        "case_name": "rule_of_three_101",
        "source_apk_sha256": EXPECTED_APK_SHA256,
        "reference_scope": "APK_JADX_SOURCE_RECOMPILED_JVM_WITH_NARROW_ANDROID_STUBS_LOCALE_US",
        "oracle_origin": "Unmodified Rule of Three v1.0.1 APK JADX-decompiled Java compiled and executed in JDK 21 (Locale.US) against narrow Android UI stubs; never HongQian IR",
        "source_apk": {
            "apk_name": "de.steinpfeffer.rdt_1.apk",
            "package": "de.steinpfeffer.rdt",
            "versionName": "1.0.1",
            "versionCode": 1,
            "sha256": EXPECTED_APK_SHA256,
        },
        "copied_decoded_java_sha256": copied,
        "traces": traces,
    }
    oracle_text = json.dumps(oracle, ensure_ascii=False, indent=2) + "\n"
    oracle_out = out / "ui-oracle.json"
    oracle_out.write_text(oracle_text, encoding="utf-8")
    oracle_sha = digest(oracle_out)

    if args.write_frozen:
        frozen = Path(__file__).resolve().parent / "ui-oracle.json"
        frozen.write_text(oracle_text, encoding="utf-8")

    summary = {
        "oracle_path": str(oracle_out),
        "oracle_sha256": oracle_sha,
        "trace_count": len(traces),
        "snapshot_count": sum(len(t["steps"]) for t in traces),
        "copied_decoded_java_sha256": copied,
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
