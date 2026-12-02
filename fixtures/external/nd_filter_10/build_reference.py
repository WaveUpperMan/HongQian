"""Independent host oracle from unmodified ND Filter v1.0 APK JADX source, never IR.

Compiles the freshly decompiled Activity, static calculator, and R.java in JDK 21
against narrow Android API stubs including an in-process persistent SharedPreferences
store that survives Activity destruction/recreation (RESTART) and resets on START.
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

EXPECTED_APK_SHA256 = "741416710eef221e7ebfb07064ee876a810730eb71815bf7070ad106893a6bd0"
ANDROID = "{http://schemas.android.com/apk/res/android}"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decoded", required=True, help="Fresh JADX --no-debug-info output from org.kaziprst.android.ndfilter_1.apk")
    parser.add_argument("--out", required=True, help="New evidence directory; use an ASCII path on D: locally")
    parser.add_argument("--write-frozen", action="store_true", help="Write ui-oracle.json next to this script (only for initial freeze)")
    args = parser.parse_args()

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    work = out / "work"
    decode = Path(args.decoded).resolve()
    pkg_dir = decode / "sources/org/kaziprst/android/ndfilter"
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
        "android/os/Bundle.java": (
            "package android.os;\n"
            "import java.util.*;\n"
            "public class Bundle {\n"
            "  private final Map<String, Integer> ints = new LinkedHashMap<>();\n"
            "  public void putInt(String k, int v) { ints.put(k, v); }\n"
            "  public int getInt(String k) { return ints.getOrDefault(k, 0); }\n"
            "  public int getInt(String k, int d) { return ints.getOrDefault(k, d); }\n"
            "}\n"
        ),
        "android/content/SharedPreferences.java": (
            "package android.content;\n"
            "import java.util.*;\n"
            "public interface SharedPreferences {\n"
            "  int getInt(String key, int defValue);\n"
            "  String getString(String key, String defValue);\n"
            "  boolean getBoolean(String key, boolean defValue);\n"
            "  Editor edit();\n"
            "  interface Editor {\n"
            "    Editor putInt(String key, int value);\n"
            "    Editor putString(String key, String value);\n"
            "    Editor putBoolean(String key, boolean value);\n"
            "    Editor remove(String key);\n"
            "    Editor clear();\n"
            "    boolean commit();\n"
            "    void apply();\n"
            "  }\n"
            "}\n"
        ),
        "android/content/res/Resources.java": (
            "package android.content.res;\n"
            "import java.util.*;\n"
            "public class Resources {\n"
            "  public final Map<Integer, String> strings = new LinkedHashMap<>();\n"
            "  public final Map<Integer, String[]> arrays = new LinkedHashMap<>();\n"
            "  public String getString(int id) { String s = strings.get(id); if (s == null) throw new IllegalArgumentException(\"unknown string \" + id); return s; }\n"
            "  public String[] getStringArray(int id) { String[] a = arrays.get(id); if (a == null) throw new IllegalArgumentException(\"unknown array \" + id); return a.clone(); }\n"
            "}\n"
        ),
        "android/content/Context.java": (
            "package android.content;\n"
            "import android.content.res.Resources;\n"
            "import java.util.*;\n"
            "public class Context {\n"
            "  public static final int MODE_PRIVATE = 0;\n"
            "  public static final Resources GLOBAL_RESOURCES = new Resources();\n"
            "  public static final Map<String, Map<String, Object>> DISK_PREFS = new LinkedHashMap<>();\n"
            "  public Context getApplicationContext() { return this; }\n"
            "  public Resources getResources() { return GLOBAL_RESOURCES; }\n"
            "  public String getString(int id) { return GLOBAL_RESOURCES.getString(id); }\n"
            "  public SharedPreferences getSharedPreferences(final String name, int mode) {\n"
            "    if (mode != 0) throw new IllegalArgumentException(\"unsupported mode\");\n"
            "    return new SharedPreferences() {\n"
            "      private Map<String, Object> store() { return DISK_PREFS.computeIfAbsent(name, k -> new LinkedHashMap<>()); }\n"
            "      public int getInt(String k, int d) { Object v = store().get(k); return v instanceof Integer ? (Integer) v : d; }\n"
            "      public String getString(String k, String d) { Object v = store().get(k); return v instanceof String ? (String) v : d; }\n"
            "      public boolean getBoolean(String k, boolean d) { Object v = store().get(k); return v instanceof Boolean ? (Boolean) v : d; }\n"
            "      public Editor edit() {\n"
            "        final Map<String, Object> staged = new LinkedHashMap<>();\n"
            "        final Set<String> removed = new LinkedHashSet<>();\n"
            "        final boolean[] cleared = new boolean[]{false};\n"
            "        return new Editor() {\n"
            "          public Editor putInt(String k, int v) { removed.remove(k); staged.put(k, v); return this; }\n"
            "          public Editor putString(String k, String v) { removed.remove(k); staged.put(k, v); return this; }\n"
            "          public Editor putBoolean(String k, boolean v) { removed.remove(k); staged.put(k, v); return this; }\n"
            "          public Editor remove(String k) { staged.remove(k); removed.add(k); return this; }\n"
            "          public Editor clear() { staged.clear(); removed.clear(); cleared[0] = true; return this; }\n"
            "          public boolean commit() { Map<String, Object> s = store(); if (cleared[0]) s.clear(); for (String r : removed) s.remove(r); s.putAll(staged); return true; }\n"
            "          public void apply() { commit(); }\n"
            "        };\n"
            "      }\n"
            "    };\n"
            "  }\n"
            "}\n"
        ),
        "android/view/View.java": "package android.view; public class View {}\n",
        "android/widget/TextView.java": (
            "package android.widget;\n"
            "public class TextView extends android.view.View {\n"
            "  private CharSequence text = \"\";\n"
            "  public void setText(CharSequence s) { text = s; }\n"
            "  public CharSequence getText() { return text; }\n"
            "}\n"
        ),
        "android/widget/NumberPicker.java": (
            "package android.widget;\n"
            "public class NumberPicker extends android.view.View {\n"
            "  public interface OnValueChangeListener { void onValueChange(NumberPicker picker, int oldVal, int newVal); }\n"
            "  private int minValue = 0;\n"
            "  private int maxValue = 0;\n"
            "  private int value = 0;\n"
            "  private String[] displayedValues;\n"
            "  private OnValueChangeListener listener;\n"
            "  public void setMinValue(int v) { minValue = v; if (value < minValue) value = minValue; }\n"
            "  public void setMaxValue(int v) { maxValue = v; if (value > maxValue) value = maxValue; }\n"
            "  public void setDisplayedValues(String[] v) { displayedValues = v == null ? null : v.clone(); }\n"
            "  public void setValue(int v) { if (v < minValue) v = minValue; if (v > maxValue) v = maxValue; value = v; }\n"
            "  public int getValue() { return value; }\n"
            "  public void setOnValueChangedListener(OnValueChangeListener l) { listener = l; }\n"
            "  public void userSelect(int newVal) {\n"
            "    if (newVal < minValue || newVal > maxValue) throw new IllegalArgumentException(\"picker out of range: \" + newVal);\n"
            "    int oldVal = value;\n"
            "    value = newVal;\n"
            "    if (listener != null && oldVal != newVal) listener.onValueChange(this, oldVal, newVal);\n"
            "  }\n"
            "  public String displayedText() {\n"
            "    if (displayedValues != null) return displayedValues[value - minValue];\n"
            "    return Integer.toString(value);\n"
            "  }\n"
            "}\n"
        ),
        "android/app/Activity.java": (
            "package android.app;\n"
            "import android.content.Context;\n"
            "import android.os.Bundle;\n"
            "import android.view.View;\n"
            "import java.util.*;\n"
            "public class Activity extends Context {\n"
            "  public final Map<Integer, View> views = new LinkedHashMap<>();\n"
            "  protected void onCreate(Bundle savedInstanceState) {}\n"
            "  protected void onPause() {}\n"
            "  public void onSaveInstanceState(Bundle outState) {}\n"
            "  public void setContentView(int id) {}\n"
            "  public View findViewById(int id) {\n"
            "    View v = views.get(id);\n"
            "    if (v == null) throw new IllegalArgumentException(\"unknown view \" + id);\n"
            "    return v;\n"
            "  }\n"
            "}\n"
        ),
    }

    for rel, text in stubs.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    for name in ("ShutterSpeedActivity.java", "ShutterSpeedCalculator.java", "R.java"):
        p = src / "org/kaziprst/android/ndfilter" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pkg_dir / name, p)

    # Parse default strings and arrays from decoded resources (default English values/)
    def unescape(raw: str) -> str:
        escapes = {'"': '"', "'": "'", "\\": "\\", "n": "\n", "t": "\t", "r": "\r", "?": "?", "@": "@"}
        out_chars, idx = [], 0
        while idx < len(raw):
            if raw[idx] == "\\" and idx + 1 < len(raw) and raw[idx + 1] in escapes:
                out_chars.append(escapes[raw[idx + 1]])
                idx += 2
            else:
                out_chars.append(raw[idx])
                idx += 1
        return "".join(out_chars)

    strings = {
        e.attrib["name"]: unescape("".join(e.itertext()))
        for e in ET.parse(res_dir / "res/values/strings.xml").getroot()
        if e.tag == "string"
    }
    arrays = {
        e.attrib["name"]: [unescape("".join(item.itertext())) for item in e.findall("item")]
        for e in ET.parse(res_dir / "res/values/arrays.xml").getroot()
        if e.tag in ("array", "string-array")
    }
    # Parse resource IDs from public.xml
    public_ids = {}
    for e in ET.parse(res_dir / "res/values/public.xml").getroot():
        if "id" in e.attrib:
            public_ids[(e.attrib["type"], e.attrib["name"])] = int(e.attrib["id"], 16)

    # Extract layout controls
    layout_root = ET.parse(res_dir / "res/layout/activity_shutter_speed.xml").getroot()
    controls = []
    for child in layout_root:
        ident = child.get(ANDROID + "id", "").rsplit("/", 1)[-1]
        text = child.get(ANDROID + "text", "")
        if text.startswith("@string/"):
            text = strings[text.split("/", 1)[1]]
        controls.append({
            "id": ident,
            "android_type": child.tag,
            "resource_id": public_ids[("id", ident)],
            "text": text,
        })

    # Build Oracle.java setup lines
    res_setup = []
    for name, val in strings.items():
        res_setup.append(f'android.content.Context.GLOBAL_RESOURCES.strings.put({public_ids[("string", name)]}, decode("{b64(val)}"));')
    for name, items in arrays.items():
        arr_expr = ", ".join(f'decode("{b64(item)}")' for item in items)
        res_setup.append(f'android.content.Context.GLOBAL_RESOURCES.arrays.put({public_ids[("array", name)]}, new String[]{{{arr_expr}}});')

    view_setup = []
    for c in controls:
        if c["android_type"] == "TextView":
            view_setup.append(f'addText("{c["id"]}", {c["resource_id"]}, "{b64(c["text"])}");')
        elif c["android_type"] == "NumberPicker":
            view_setup.append(f'addPicker("{c["id"]}", {c["resource_id"]});')
        else:
            raise ValueError(f"Unexpected widget type {c['android_type']}")

    oracle_java = (
        "import java.io.*;\n"
        "import java.nio.charset.StandardCharsets;\n"
        "import java.util.*;\n"
        "import java.lang.reflect.*;\n"
        "public class Oracle {\n"
        "  static org.kaziprst.android.ndfilter.ShutterSpeedActivity activity;\n"
        "  static LinkedHashMap<String, android.view.View> controls;\n"
        "  static String decode(String s) { return new String(Base64.getDecoder().decode(s), StandardCharsets.UTF_8); }\n"
        "  static String encode(String s) { return Base64.getEncoder().encodeToString(s.getBytes(StandardCharsets.UTF_8)); }\n"
        "  static void addText(String name, int id, String textB64) {\n"
        "    android.widget.TextView v = new android.widget.TextView();\n"
        "    v.setText(decode(textB64));\n"
        "    activity.views.put(id, v);\n"
        "    controls.put(name, v);\n"
        "  }\n"
        "  static void addPicker(String name, int id) {\n"
        "    android.widget.NumberPicker v = new android.widget.NumberPicker();\n"
        "    activity.views.put(id, v);\n"
        "    controls.put(name, v);\n"
        "  }\n"
        "  static void launch(boolean clearPrefs) throws Exception {\n"
        "    if (clearPrefs) android.content.Context.DISK_PREFS.clear();\n"
        "    activity = new org.kaziprst.android.ndfilter.ShutterSpeedActivity();\n"
        "    controls = new LinkedHashMap<>();\n"
        "    VIEW_SETUP\n"
        "    Method m = org.kaziprst.android.ndfilter.ShutterSpeedActivity.class.getDeclaredMethod(\"onCreate\", android.os.Bundle.class);\n"
        "    m.setAccessible(true);\n"
        "    m.invoke(activity, new Object[]{null});\n"
        "  }\n"
        "  static void pauseApp() throws Exception {\n"
        "    Method m = org.kaziprst.android.ndfilter.ShutterSpeedActivity.class.getDeclaredMethod(\"onPause\");\n"
        "    m.setAccessible(true);\n"
        "    m.invoke(activity);\n"
        "  }\n"
        "  static void snapshot() {\n"
        "    StringJoiner sj = new StringJoiner(\"\\t\", \"HQ:\", \"\");\n"
        "    for (android.view.View v : controls.values()) {\n"
        "      String txt = (v instanceof android.widget.NumberPicker)\n"
        "        ? ((android.widget.NumberPicker) v).displayedText()\n"
        "        : ((android.widget.TextView) v).getText().toString();\n"
        "      sj.add(encode(txt));\n"
        "    }\n"
        "    System.out.println(sj.toString());\n"
        "  }\n"
        "  public static void main(String[] args) throws Exception {\n"
        "    Locale.setDefault(Locale.US);\n"
        "    RES_SETUP\n"
        "    if (args.length == 1 && args[0].equals(\"--grid\")) {\n"
        "      int nShutter = android.content.Context.GLOBAL_RESOURCES.arrays.get(" + str(public_ids[("array", "shutter_speeds")]) + ").length;\n"
        "      int nNd = android.content.Context.GLOBAL_RESOURCES.arrays.get(" + str(public_ids[("array", "nd_values")]) + ").length;\n"
        "      android.content.Context ctx = new android.content.Context();\n"
        "      for (int i = 0; i < nShutter; i++) {\n"
        "        for (int j = 0; j < nNd; j++) {\n"
        "          String res = org.kaziprst.android.ndfilter.ShutterSpeedCalculator.calculateShutterSpeed(ctx, i, j);\n"
        "          System.out.println(\"GRID:\" + i + \"\\t\" + j + \"\\t\" + encode(res));\n"
        "        }\n"
        "      }\n"
        "      return;\n"
        "    }\n"
        "    BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));\n"
        "    String line;\n"
        "    while ((line = in.readLine()) != null) {\n"
        "      if (line.isEmpty()) continue;\n"
        "      String[] p = line.split(\"\\t\", -1);\n"
        "      if (p[0].equals(\"START\")) launch(true);\n"
        "      else if (p[0].equals(\"RESTART\")) launch(false);\n"
        "      else if (p[0].equals(\"PAUSE\")) pauseApp();\n"
        "      else if (p[0].equals(\"SELECT\")) ((android.widget.NumberPicker) controls.get(p[1])).userSelect(Integer.parseInt(p[2]));\n"
        "      else throw new IllegalArgumentException(\"unknown action: \" + p[0]);\n"
        "      snapshot();\n"
        "    }\n"
        "  }\n"
        "}\n"
    ).replace("RES_SETUP", "\n    ".join(res_setup)).replace("VIEW_SETUP", "\n    ".join(view_setup))

    (src / "Oracle.java").write_text(oracle_java, encoding="utf-8")
    run(["javac", "-encoding", "UTF-8", "-source", "8", "-target", "8", "-d", classes, *sorted(src.rglob("*.java"))])

    # 1. Full 825-pair calculation grid
    grid_stdout = run(["java", "-Duser.language=en", "-Duser.country=US", "-cp", classes, "Oracle", "--grid"])
    grid = []
    for line in grid_stdout.splitlines():
        if line.startswith("GRID:"):
            i_str, j_str, val_b64 = line[5:].split("\t")
            grid.append({"shutter_index": int(i_str), "nd_index": int(j_str), "text": base64.b64decode(val_b64).decode("utf-8")})
    assert len(grid) == 55 * 15, f"Expected 825 grid points, got {len(grid)}"

    # Check if any pair hits exact hours (h without min)
    exact_hour_pairs = [g for g in grid if "h" in g["text"] and "min" not in g["text"]]

    # 2. Focused persistence + calculation traces (cover all 5 branches + save/restart/unsaved-kill/overwrite/reset-to-zero)
    trace_specs = [
        ("cold_start_pause_restart_fraction", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": 3},
            {"type": "select", "target": "nd_value", "value": 2},
            {"type": "pause"},
            {"type": "restart"},
        ]),
        ("unsaved_change_lost_then_saved_decimal_overwrite", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": 2},
            {"type": "select", "target": "nd_value", "value": 1},
            {"type": "pause"},
            {"type": "restart"},
            {"type": "select", "target": "shutter_value", "value": 5},
            {"type": "select", "target": "nd_value", "value": 3},
            {"type": "restart"},
            {"type": "select", "target": "shutter_value", "value": 1},
            {"type": "select", "target": "nd_value", "value": 14},
            {"type": "pause"},
            {"type": "restart"},
        ]),
        ("one_second_and_decimal_seconds_restart", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": 0},
            {"type": "select", "target": "nd_value", "value": 13},
            {"type": "pause"},
            {"type": "restart"},
            {"type": "select", "target": "nd_value", "value": 14},
            {"type": "pause"},
            {"type": "restart"},
        ]),
        ("whole_seconds_and_exact_minutes_restart", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": 53},
            {"type": "pause"},
            {"type": "restart"},
            {"type": "select", "target": "shutter_value", "value": 54},
            {"type": "pause"},
            {"type": "restart"},
        ]),
        ("minutes_with_seconds_restart", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": 53},
            {"type": "select", "target": "nd_value", "value": 1},
            {"type": "pause"},
            {"type": "restart"},
        ]),
        ("hours_and_minutes_restart", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": 54},
            {"type": "select", "target": "nd_value", "value": 14},
            {"type": "pause"},
            {"type": "restart"},
            {"type": "select", "target": "shutter_value", "value": 51},
            {"type": "select", "target": "nd_value", "value": 11},
            {"type": "pause"},
            {"type": "restart"},
        ]),
        ("reset_persisted_back_to_zero_restart", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": 52},
            {"type": "select", "target": "nd_value", "value": 13},
            {"type": "pause"},
            {"type": "restart"},
            {"type": "select", "target": "shutter_value", "value": 0},
            {"type": "select", "target": "nd_value", "value": 0},
            {"type": "pause"},
            {"type": "restart"},
        ]),
    ]
    if exact_hour_pairs:
        p0 = exact_hour_pairs[0]
        trace_specs.append(("exact_hours_restart", [
            {"type": "start"},
            {"type": "select", "target": "shutter_value", "value": p0["shutter_index"]},
            {"type": "select", "target": "nd_value", "value": p0["nd_index"]},
            {"type": "pause"},
            {"type": "restart"},
        ]))

    lines = []
    for _, actions in trace_specs:
        for a in actions:
            t = a["type"]
            if t == "start":
                lines.append("START")
            elif t == "restart":
                lines.append("RESTART")
            elif t == "pause":
                lines.append("PAUSE")
            elif t == "select":
                lines.append(f"SELECT\t{a['target']}\t{a['value']}")
            else:
                raise ValueError(f"Unknown action {a}")

    stdin = "\n".join(lines) + "\n"
    (out / "reference-input.tsv").write_text(stdin, encoding="utf-8")
    stdout = run(["java", "-Duser.language=en", "-Duser.country=US", "-cp", classes, "Oracle"], stdin=stdin)
    snapshots = [line[3:].split("\t") for line in stdout.splitlines() if line.startswith("HQ:")]
    assert len(snapshots) == len(lines), f"Snapshot count mismatch: {len(snapshots)} != {len(lines)}"

    traces = []
    pos = 0
    for name, actions in trace_specs:
        steps = []
        for a in actions:
            vals = snapshots[pos]
            pos += 1
            assert len(vals) == len(controls)
            observed = {c["id"]: base64.b64decode(v).decode("utf-8") for c, v in zip(controls, vals)}
            steps.append({"action": a, "text": observed})
        traces.append({"name": name, "steps": steps})

    ui_oracle = {
        "schema_version": "1.0",
        "case_name": "nd_filter_10",
        "source_apk_sha256": EXPECTED_APK_SHA256,
        "reference_scope": "APK_JADX_SOURCE_RECOMPILED_JVM_WITH_NARROW_ANDROID_STUBS_LOCALE_US",
        "traces": traces,
    }
    full_oracle = {
        "source_apk_sha256": EXPECTED_APK_SHA256,
        "reference": "APK_JADX_SOURCE_RECOMPILED_JVM_WITH_NARROW_ANDROID_STUBS_LOCALE_US",
        "not_original_jvm_class": True,
        "scope": "HOST_ONLY; JDK 21 Locale.US; not Android device execution; no converter IR used",
        "activity_java_sha256": digest(pkg_dir / "ShutterSpeedActivity.java"),
        "calculator_java_sha256": digest(pkg_dir / "ShutterSpeedCalculator.java"),
        "controls": controls,
        "exact_hour_pairs": exact_hour_pairs,
        "grid_count": len(grid),
        "grid": grid,
        "ui_traces": len(traces),
        "ui_snapshots": len(snapshots),
        "traces": traces,
        "javac_sources": {str(p.relative_to(src)): digest(p) for p in sorted(src.rglob("*.java"))},
    }
    (out / "oracle.json").write_text(json.dumps(full_oracle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "ui-oracle.json").write_text(json.dumps(ui_oracle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    frozen_path = Path(__file__).parent / "ui-oracle.json"
    if args.write_frozen:
        if frozen_path.exists():
            raise FileExistsError("Frozen ui-oracle.json already exists; refusing overwrite")
        frozen_path.write_text(json.dumps(ui_oracle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif frozen_path.exists():
        frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
        assert ui_oracle["traces"] == frozen["traces"], "Fresh JVM reference differs from frozen ui-oracle.json"

    summary = {
        "passed": True,
        "ui_traces": len(traces),
        "ui_snapshots": len(snapshots),
        "grid_count": len(grid),
        "exact_hour_pairs_count": len(exact_hour_pairs),
        "ui_oracle_sha256": digest(out / "ui-oracle.json"),
        "oracle_sha256": digest(out / "oracle.json"),
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
