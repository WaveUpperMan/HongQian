"""Host-only unit & fail-closed guard tests for bounded multi-page explicit Intent migration."""
import importlib.util
import json
from pathlib import Path
import pytest

from hongqian.codegen import generate_project, render_pages
from hongqian.frontend import analyze_decoded
from hongqian.semantics import BehaviorError, Unsupported, run_trace, validate_ir


MAIN_JAVA = '''package org.mp;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.view.View;
import android.widget.EditText;
import android.widget.TextView;
public class MainActivity extends Activity {
  private TextView out;
  private EditText inp;
  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    setContentView(R.layout.main);
    out = (TextView) findViewById(R.id.out);
    inp = (EditText) findViewById(R.id.inp);
    refresh();
  }
  @Override protected void onResume() {
    super.onResume();
    refresh();
  }
  public void go(View v) {
    Intent intent = new Intent(this, SecondActivity.class);
    intent.putExtra("msg", inp.getText().toString());
    intent.putExtra("num", 7);
    intent.putExtra("flag", true);
    startActivity(intent);
  }
  private void refresh() {
    out.setText(getSharedPreferences("mp", MODE_PRIVATE).getString("saved", "none"));
  }
}'''

SECOND_JAVA = '''package org.mp;
import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;
public class SecondActivity extends Activity {
  private String msg = "";
  private int num = 0;
  private boolean flag = false;
  private TextView detail;
  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    setContentView(R.layout.second);
    detail = (TextView) findViewById(R.id.detail);
    Intent intent = getIntent();
    msg = intent.getStringExtra("msg");
    num = intent.getIntExtra("num", 0);
    flag = intent.getBooleanExtra("flag", false);
    if (flag) {
      detail.setText(msg + ":" + num);
    } else {
      detail.setText(msg);
    }
  }
  public void saveAndBack(View v) {
    getSharedPreferences("mp", MODE_PRIVATE).edit().putString("saved", msg + "#" + num).commit();
    finish();
  }
  public void cancel(View v) {
    finish();
  }
}'''

MAIN_XML = '''<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">
  <TextView android:id="@+id/out" android:text=""/>
  <EditText android:id="@+id/inp" android:text=""/>
  <Button android:id="@+id/go" android:text="Go" android:onClick="go"/>
</LinearLayout>'''

SECOND_XML = '''<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">
  <TextView android:id="@+id/detail" android:text=""/>
  <Button android:id="@+id/save" android:text="Save" android:onClick="saveAndBack"/>
  <Button android:id="@+id/cancel" android:text="Cancel" android:onClick="cancel"/>
</LinearLayout>'''

MANIFEST = '''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.mp">
  <application>
    <activity android:name=".MainActivity" android:exported="true">
      <intent-filter>
        <action android:name="android.intent.action.MAIN"/>
        <category android:name="android.intent.category.LAUNCHER"/>
      </intent-filter>
    </activity>
    <activity android:name=".SecondActivity" android:exported="false"/>
  </application>
</manifest>'''


def make_mp_decoded(tmp_path, main_java=MAIN_JAVA, second_java=SECOND_JAVA, manifest=MANIFEST):
    res = tmp_path / "resources"
    (res / "res/layout").mkdir(parents=True, exist_ok=True)
    (res / "AndroidManifest.xml").write_text(manifest, encoding="utf-8")
    (res / "res/layout/main.xml").write_text(MAIN_XML, encoding="utf-8")
    (res / "res/layout/second.xml").write_text(SECOND_XML, encoding="utf-8")
    src = tmp_path / "sources/org/mp"
    src.mkdir(parents=True, exist_ok=True)
    (src / "MainActivity.java").write_text(main_java, encoding="utf-8")
    if second_java is not None:
        (src / "SecondActivity.java").write_text(second_java, encoding="utf-8")
    return analyze_decoded(tmp_path, sha="b" * 64)


def test_multipage_explicit_intent_extras_finish_resume_and_codegen(tmp_path):
    ir = make_mp_decoded(tmp_path)
    assert ir["status"] == "supported", ir["diagnostics"]
    assert ir["entry_page"] == "MainActivity"
    assert [p["id"] for p in ir["pages"]] == ["MainActivity", "SecondActivity"]
    assert any(d["code"] == "INTENT_STRING_EXTRA_EMPTY_DEFAULT" for d in ir["diagnostics"])

    trace = run_trace(ir, [
        {"input": "inp", "text": "Hi"},
        {"click": "go"},
        {"click": "save"},
        {"restart": True},
        {"input": "inp", "text": "Drop"},
        {"click": "go"},
        {"back": True},
    ])
    pages_seen = [s["page"] for s in trace["snapshots"]]
    assert pages_seen == [
        "MainActivity", "MainActivity", "SecondActivity",
        "MainActivity", "MainActivity", "MainActivity",
        "SecondActivity", "MainActivity",
    ]
    assert trace["snapshots"][0]["text"]["out"] == "none"
    assert trace["snapshots"][2]["text"]["detail"] == "Hi:7"
    assert trace["snapshots"][3]["text"]["out"] == "Hi#7"
    assert trace["snapshots"][4]["text"]["out"] == "Hi#7"
    assert trace["snapshots"][6]["text"]["detail"] == "Drop:7"
    assert trace["snapshots"][7]["text"]["out"] == "Hi#7"

    main_pages, ets_files = render_pages(ir)
    assert main_pages == ["pages/Index", "pages/Page_SecondActivity"]
    assert "entry/src/main/ets/pages/HqRuntime.ets" in ets_files
    assert "entry/src/main/ets/pages/Index.ets" in ets_files
    assert "entry/src/main/ets/pages/Page_SecondActivity.ets" in ets_files
    assert "pushUrl" in ets_files["entry/src/main/ets/pages/Index.ets"]
    assert "onPageShow()" in ets_files["entry/src/main/ets/pages/Index.ets"]
    assert "getRouter().back()" in ets_files["entry/src/main/ets/pages/Page_SecondActivity.ets"]

    project = generate_project(ir, tmp_path / "harmony")
    profile = json.loads((project / "entry/src/main/resources/base/profile/main_pages.json").read_text(encoding="utf-8"))
    assert profile["src"] == ["pages/Index", "pages/Page_SecondActivity"]


@pytest.mark.parametrize("before,after", [
    ('new Intent(this, SecondActivity.class)', 'new Intent("android.intent.action.VIEW")'),
    ('new Intent(this, SecondActivity.class)', 'new Intent(this, UnknownActivity.class)'),
    ('startActivity(intent);', ''),
    ('startActivity(intent);', 'startActivityForResult(intent, 1);'),
    ('intent.putExtra("num", 7);', 'intent.putExtra("num", 7.5);'),
    ('startActivity(intent);', 'if (true) { startActivity(intent); }'),
    ('super.onResume();', ''),
    ('setContentView(R.layout.main);', 'setContentView(R.layout.main); finish();'),
])
def test_unsupported_intent_and_lifecycle_patterns_fail_closed(tmp_path, before, after):
    ir = make_mp_decoded(tmp_path, main_java=MAIN_JAVA.replace(before, after))
    assert ir["status"] == "blocked", ir


def test_multipage_manifest_requires_exactly_one_launcher_activity(tmp_path):
    no_launcher = MANIFEST.replace('<action android:name="android.intent.action.MAIN"/>', '')
    assert make_mp_decoded(tmp_path, manifest=no_launcher)["status"] == "blocked"
    nonexported_entry = MANIFEST.replace('android:name=".MainActivity" android:exported="true"', 'android:name=".MainActivity" android:exported="false"')
    assert make_mp_decoded(tmp_path, manifest=nonexported_entry)["status"] == "blocked"


def test_back_on_root_page_raises_behavior_error(tmp_path):
    ir = make_mp_decoded(tmp_path)
    with pytest.raises(BehaviorError):
        run_trace(ir, [{"back": True}])


def test_case_verifier_validates_multipage_oracle_and_page_mismatch(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/verify_apk_case.py"
    spec = importlib.util.spec_from_file_location("apk_case_validation_mp", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    ir = make_mp_decoded(tmp_path)
    oracle = {
        "schema_version": "1.0", "case_name": "mp_unit", "source_apk_sha256": "b" * 64,
        "traces": [{"name": "nav", "steps": [
            {"action": {"type": "start"}, "page": "MainActivity", "text": {"out": "none", "inp": "", "go": "Go"}},
            {"action": {"type": "input", "target": "inp", "value": "A"}, "page": "MainActivity", "text": {"out": "none", "inp": "A", "go": "Go"}},
            {"action": {"type": "click", "target": "go"}, "page": "SecondActivity", "text": {"detail": "A:7", "save": "Save", "cancel": "Cancel"}},
            {"action": {"type": "back"}, "page": "MainActivity", "text": {"out": "none", "inp": "A", "go": "Go"}},
        ]}],
    }
    mod.validate_oracle(oracle, ir, "b" * 64)
    res = mod.compare_host(ir, oracle, tmp_path)
    assert res["passed"] and res["snapshots_checked"] == 4 and res["all_ir_text_widgets_checked"] is True

    # Wrong expected page fails comparison
    oracle["traces"][0]["steps"][2]["page"] = "MainActivity"
    with pytest.raises(ValueError):
        mod.validate_oracle(oracle, ir, "b" * 64)
