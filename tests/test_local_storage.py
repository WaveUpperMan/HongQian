"""Host-only unit, guard, and cross-runtime checks for local storage, pickers, and pure static helpers.

None of these tests establish HarmonyOS emulator or physical device execution.
"""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import pytest

from hongqian.codegen import generate_project, render_page, store_pref_name
from hongqian.floating import ARKTS_DOUBLE, double_to_int32, double_to_int64, format_fixed
from hongqian.frontend import analyze_decoded
from hongqian.semantics import BehaviorError, Unsupported, run_trace, validate_ir, widgets


BASE_STORAGE_JAVA = '''package org.storageprobe;
import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.view.View;
import android.widget.EditText;
import android.widget.TextView;
public class MainActivity extends Activity {
  private static final String STORE = "My Prefs";
  private static final String KEY_COUNT = "count";
  private static final String KEY_NOTE = "note";
  private int count = 0;
  private String note = "";
  private TextView status;
  private EditText input;
  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    setContentView(R.layout.main);
    status = (TextView) findViewById(R.id.status);
    input = (EditText) findViewById(R.id.input);
    SharedPreferences prefs = getSharedPreferences(STORE, MODE_PRIVATE);
    count = prefs.getInt(KEY_COUNT, 0);
    note = prefs.getString(KEY_NOTE, "init");
    input.setText(note);
    status.setText(count + ":" + note);
  }
  public void saveNow(View v) {
    count++;
    note = input.getText().toString();
    SharedPreferences.Editor ed = getSharedPreferences(STORE, 0).edit();
    ed.putInt(KEY_COUNT, count);
    ed.putString(KEY_NOTE, note);
    ed.apply();
    status.setText(count + ":" + note);
  }
  public void clearNow(View v) {
    count = 0;
    note = "";
    getSharedPreferences(STORE, 0).edit().clear().commit();
    input.setText("");
    status.setText("0:");
  }
}'''

BASE_STORAGE_LAYOUT = '''<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">
  <TextView android:id="@+id/status" android:text=""/>
  <EditText android:id="@+id/input" android:text=""/>
  <Button android:id="@+id/save" android:text="Save" android:onClick="saveNow"/>
  <Button android:id="@+id/clear" android:text="Clear" android:onClick="clearNow"/>
</LinearLayout>'''


def make_decoded(tmp_path, java=BASE_STORAGE_JAVA, layout=BASE_STORAGE_LAYOUT, extra_sources=None, arrays_xml=None):
    res = tmp_path / "resources"
    (res / "res/layout").mkdir(parents=True, exist_ok=True)
    (res / "res/values").mkdir(parents=True, exist_ok=True)
    (res / "AndroidManifest.xml").write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.storageprobe">'
        '<application><activity android:name=".MainActivity"/></application></manifest>',
        encoding="utf-8",
    )
    (res / "res/layout/main.xml").write_text(layout, encoding="utf-8")
    if arrays_xml is not None:
        (res / "res/values/arrays.xml").write_text(arrays_xml, encoding="utf-8")
    src = tmp_path / "sources/org/storageprobe/MainActivity.java"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(java, encoding="utf-8")
    for name, body in (extra_sources or {}).items():
        (src.parent / name).write_text(body, encoding="utf-8")
    return analyze_decoded(tmp_path, sha="a" * 64)


def test_shared_preferences_save_restart_and_clear_semantics(tmp_path):
    ir = make_decoded(tmp_path)
    assert ir["status"] == "supported", ir["diagnostics"]
    assert ir["storage"] == [{"store": "My Prefs", "kind": "preferences"}]
    trace = run_trace(ir, [
        {"input": "input", "text": "鸿蒙存储"},
        {"click": "save"},
        {"restart": True},
        {"input": "input", "text": "unsaved"},
        {"restart": True},
        {"click": "clear"},
        {"restart": True},
    ])
    texts = [s["text"]["status"] for s in trace["snapshots"]]
    assert texts == [
        "0:init",
        "0:init",
        "1:鸿蒙存储",
        "1:鸿蒙存储",
        "1:鸿蒙存储",
        "1:鸿蒙存储",
        "0:",
        "0:init",
    ]
    assert trace["snapshots"][3]["text"]["input"] == "鸿蒙存储"
    assert trace["snapshots"][5]["text"]["input"] == "鸿蒙存储"
    page = render_page(ir)
    assert "import { preferences } from '@kit.ArkData';" in page
    assert store_pref_name("My Prefs") in page
    assert "flushSync()" in page
    proj = generate_project(ir, tmp_path / "harmony")
    assert "hqContext" in (proj / "entry/src/main/ets/entryability/EntryAbility.ets").read_text(encoding="utf-8")


def test_on_pause_and_saved_instance_state_and_picker_and_helper(tmp_path):
    arrays_xml = (
        '<resources>'
        '<string name="unit">ms</string>'
        '<array name="items"><item>A</item><item>B</item><item>C\\"</item><item>D</item></array>'
        '</resources>'
    )
    layout = (
        '<RelativeLayout xmlns:android="http://schemas.android.com/apk/res/android" android:padding="8dp">'
        '<NumberPicker android:id="@+id/pick" android:layout_alignParentTop="true"/>'
        '<TextView android:id="@+id/out" android:text="init" android:layout_below="@+id/pick"/>'
        '</RelativeLayout>'
    )
    helper = '''package org.storageprobe;
import android.content.Context;
public class Calc {
  private static final double[] VALS = {1.0, 2.5, 10.25, 120.0};
  public static String fmt(Context ctx, int idx) {
    double v = VALS[idx];
    StringBuilder sb = new StringBuilder();
    sb.append(v == (double)((long)v) ? Long.toString((long)v) : String.format("%.1f", Double.valueOf(v)))
      .append(ctx.getString(R.string.unit));
    return sb.toString();
  }
}'''
    build_config = '''package org.storageprobe;
public final class BuildConfig {
  public static final boolean DEBUG = false;
  public static final int VERSION_CODE = 1;
}'''
    java = '''package org.storageprobe;
import android.app.Activity;
import android.content.SharedPreferences;
import android.content.res.Resources;
import android.os.Bundle;
import android.widget.NumberPicker;
import android.widget.TextView;
public class MainActivity extends Activity {
  private static final String P = "Prefs";
  private static final String K = "idx";
  private int idx = 0;
  private TextView out;
  public void refresh() {
    this.out.setText(Calc.fmt(getApplicationContext(), this.idx));
  }
  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    setContentView(R.layout.main);
    this.out = (TextView) findViewById(R.id.out);
    Resources res = getResources();
    if (b != null) {
      this.idx = b.getInt(K);
    } else {
      SharedPreferences sp = getSharedPreferences(P, 0);
      this.idx = sp.getInt(K, 0);
    }
    String[] arr = res.getStringArray(R.array.items);
    NumberPicker np = (NumberPicker) findViewById(R.id.pick);
    np.setMinValue(0);
    np.setMaxValue(arr.length - 1);
    np.setDisplayedValues(arr);
    np.setValue(this.idx);
    np.setOnValueChangedListener(new NumberPicker.OnValueChangeListener() {
      @Override public void onValueChange(NumberPicker p, int oldV, int newV) {
        MainActivity.this.idx = newV;
        MainActivity.this.refresh();
      }
    });
    refresh();
  }
  @Override protected void onPause() {
    super.onPause();
    SharedPreferences.Editor ed = getSharedPreferences(P, 0).edit();
    ed.putInt(K, this.idx);
    ed.commit();
  }
  @Override public void onSaveInstanceState(Bundle b) {
    super.onSaveInstanceState(b);
    b.putInt(K, this.idx);
  }
}'''
    ir = make_decoded(tmp_path, java=java, layout=layout, extra_sources={"Calc.java": helper, "BuildConfig.java": build_config}, arrays_xml=arrays_xml)
    assert ir["status"] == "supported", ir["diagnostics"]
    codes = {d["code"] for d in ir["diagnostics"]}
    assert "INSTANCE_STATE_COLD_START_ONLY" in codes
    assert "LOCALE_US_DECIMAL_FORMAT" in codes
    assert widgets(ir)["pick"]["labels"] == ["A", "B", 'C"', "D"]

    trace = run_trace(ir, [
        {"select": "pick", "value": 2},
        {"pause": True},
        {"restart": True},
        {"select": "pick", "value": 1},
        {"restart": True},
        {"select": "pick", "value": 3},
        {"pause": True},
        {"restart": True},
    ])
    assert [(s["text"]["pick"], s["text"]["out"]) for s in trace["snapshots"]] == [
        ("A", "1ms"),
        ('C"', "10.3ms"),
        ('C"', "10.3ms"),
        ('C"', "10.3ms"),
        ("B", "2.5ms"),
        ('C"', "10.3ms"),
        ("D", "120ms"),
        ("D", "120ms"),
        ("D", "120ms"),
    ]
    # Also verify saved_state branch in host interpreter when Bundle is present
    restored = run_trace(ir, [], saved_state={"idx": ("int", 1)})
    assert restored["snapshots"][0]["text"]["pick"] == "B"
    assert restored["snapshots"][0]["text"]["out"] == "2.5ms"


@pytest.mark.parametrize("before,after", [
    ("ed.apply();", ""),
    ("getSharedPreferences(STORE, MODE_PRIVATE)", "getSharedPreferences(STORE, 1)"),
    ("getSharedPreferences(STORE, MODE_PRIVATE)", "getSharedPreferences(note, 0)"),
    ('prefs.getString(KEY_NOTE, "init")', "prefs.getString(KEY_NOTE, null)"),
    ('prefs.getInt(KEY_COUNT, 0)', 'prefs.getFloat(KEY_COUNT, 0)'),
    ('ed.putInt(KEY_COUNT, count);', 'ed.putFloat(KEY_COUNT, count);'),
    ('ed.apply();', 'if (count > 0) { ed.apply(); }'),
    ('getSharedPreferences(STORE, 0).edit().clear().commit();', 'getSharedPreferences(STORE, 0).edit().clear();'),
    ('private static final String STORE = "My Prefs";', 'private static String STORE = "My Prefs";'),
    ('private static final String STORE = "My Prefs";', 'private static final String STORE = "../bad";'),
])
def test_unsupported_shared_preferences_patterns_fail_closed(tmp_path, before, after):
    ir = make_decoded(tmp_path, java=BASE_STORAGE_JAVA.replace(before, after))
    assert ir["status"] == "blocked", ir


def test_bad_build_config_and_unreferenced_helper_are_blocked(tmp_path):
    bad_bc = "package org.storageprobe; public final class BuildConfig { public static void evil() {} }"
    assert make_decoded(tmp_path, extra_sources={"BuildConfig.java": bad_bc})["status"] == "blocked"
    unused_helper = "package org.storageprobe; public class Unused { public static int f() { return 1; } }"
    assert make_decoded(tmp_path, extra_sources={"Unused.java": unused_helper})["status"] == "blocked"
    rec_helper = "package org.storageprobe; public class Rec { public static int f(int x) { return f(x); } }"
    java_calling_rec = BASE_STORAGE_JAVA.replace("count++;", "count = Rec.f(count);")
    assert make_decoded(tmp_path, java=java_calling_rec, extra_sources={"Rec.java": rec_helper})["status"] == "blocked"


def test_missing_super_on_pause_is_blocked(tmp_path):
    java = BASE_STORAGE_JAVA[:-1] + "@Override protected void onPause() { count = 1; } }"
    assert make_decoded(tmp_path, java=java)["status"] == "blocked"


def test_format_fixed_and_narrowing_casts_match_jdk21_and_emitted_node(tmp_path):
    vals = [
        0.0, -0.0, 0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95,
        1.024, 1.05, 1.15, 1.25, 1.28, 1.35, 2.05, 2.25, 2.5, 12.8, 59.95, 99.999,
        -0.05, -0.15, -1.25, -59.95, 1e6, -1e6, 2147483647.0, -2147483648.0,
        2147483648.9, -2147483649.9, 1e20, -1e20, float("nan"), float("inf"), float("-inf"),
    ]
    java_src = tmp_path / "Probe.java"
    java_src.write_text(
        "import java.io.*; import java.util.Locale;\n"
        "public class Probe {\n"
        "  public static void main(String[] args) throws Exception {\n"
        "    Locale.setDefault(Locale.US);\n"
        "    BufferedReader r = new BufferedReader(new InputStreamReader(System.in));\n"
        "    String line;\n"
        "    while ((line = r.readLine()) != null) {\n"
        "      if (line.isEmpty()) continue;\n"
        "      double d = Double.longBitsToDouble(Long.parseUnsignedLong(line, 16));\n"
        "      System.out.println(String.format(Locale.US, \"%.0f\", d) + \"|\" + String.format(Locale.US, \"%.1f\", d) + \"|\" + String.format(Locale.US, \"%.3f\", d) + \"|\" + ((int) d) + \"|\" + ((long) d));\n"
        "    }\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    js_core = re.sub(r":\s*(?:number|string|boolean|void)(?:\[\])?", "", ARKTS_DOUBLE)
    node_src = tmp_path / "probe.js"
    node_src.write_text(
        js_core + "\n"
        "function toInt64(value) {\n"
        "  if (Number.isNaN(value)) return 0n;\n"
        "  if (value >= 9223372036854775808.0) return 9223372036854775807n;\n"
        "  if (value <= -9223372036854775808.0) return -9223372036854775808n;\n"
        "  return BigInt(Math.trunc(value));\n"
        "}\n"
        "const fs = require('fs');\n"
        "const lines = fs.readFileSync(0, 'utf8').split(/\\r?\\n/).filter(Boolean);\n"
        "const buf = new ArrayBuffer(8); const view = new DataView(buf);\n"
        "for (const hex of lines) {\n"
        "  view.setBigUint64(0, BigInt('0x' + hex));\n"
        "  const d = view.getFloat64(0);\n"
        "  console.log([JavaDouble.formatFixed(d, 0), JavaDouble.formatFixed(d, 1), JavaDouble.formatFixed(d, 3), JavaDouble.toInt32(d), toInt64(d).toString()].join('|'));\n"
        "}\n",
        encoding="utf-8",
    )
    import struct
    hex_lines = [f"{struct.unpack('>Q', struct.pack('>d', v))[0]:016x}" for v in vals]
    stdin = "\n".join(hex_lines) + "\n"
    jdk = subprocess.run(["java", str(java_src)], input=stdin, capture_output=True, text=True, check=True, timeout=60)
    node = subprocess.run(["node", str(node_src)], input=stdin, capture_output=True, text=True, check=True, timeout=60)
    py_lines = [f"{format_fixed(v, 0)}|{format_fixed(v, 1)}|{format_fixed(v, 3)}|{double_to_int32(v)}|{double_to_int64(v)}" for v in vals]
    assert jdk.stdout.splitlines() == py_lines
    assert node.stdout.splitlines() == py_lines


def test_case_verifier_accepts_select_pause_and_restart_actions(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/verify_apk_case.py"
    spec = importlib.util.spec_from_file_location("apk_case_validation_storage", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    ir = {
        "schema_version": "0.1", "status": "supported", "source": {"sha256": "c" * 64},
        "storage": [{"store": "S", "kind": "preferences"}],
        "ui": {"type": "column", "id": "root", "children": [
            {"type": "picker", "id": "p", "min": 0, "max": 3, "initial": 0, "labels": ["L0", "L1", "L2", "L3"], "on_change": "changed"},
            {"type": "text", "id": "out", "text": "0"},
        ]},
        "state": [{"name": "v", "type": "int", "initial": 0}],
        "on_start": [
            {"op": "assign", "target": "v", "expr": {"kind": "pref_get", "store": "S", "key": {"kind": "literal", "value": "k"}, "value_type": "int", "default": {"kind": "literal", "value": 0}}},
            {"op": "set_picker", "target": "p", "expr": {"kind": "state", "name": "v"}},
            {"op": "set_text", "target": "out", "expr": {"kind": "to_string", "expr": {"kind": "state", "name": "v"}}},
        ],
        "on_pause": [
            {"op": "pref_commit", "store": "S", "edits": [{"action": "put", "key": {"kind": "literal", "value": "k"}, "value_type": "int", "value": {"kind": "state", "name": "v"}}]},
        ],
        "handlers": [{"name": "changed", "param": "nv", "param_type": "int", "operations": [
            {"op": "assign", "target": "v", "expr": {"kind": "local", "name": "nv"}},
            {"op": "set_text", "target": "out", "expr": {"kind": "to_string", "expr": {"kind": "state", "name": "v"}}},
        ]}],
        "diagnostics": [],
    }
    oracle = {
        "schema_version": "1.0", "case_name": "picker_storage_unit", "source_apk_sha256": "c" * 64,
        "traces": [{"name": "t1", "steps": [
            {"action": {"type": "start"}, "text": {"p": "L0", "out": "0"}},
            {"action": {"type": "select", "target": "p", "value": 2}, "text": {"p": "L2", "out": "2"}},
            {"action": {"type": "pause"}, "text": {"p": "L2", "out": "2"}},
            {"action": {"type": "restart"}, "text": {"p": "L2", "out": "2"}},
        ]}],
    }
    mod.validate_oracle(oracle, ir, "c" * 64)
    res = mod.compare_host(ir, oracle, tmp_path)
    assert res["passed"] and res["snapshots_checked"] == 4
    # Out-of-range picker select fails oracle validation
    oracle["traces"][0]["steps"][1]["action"]["value"] = 99
    with pytest.raises(ValueError):
        mod.validate_oracle(oracle, ir, "c" * 64)
