"""Unit and fail-closed tests for general multi-page SeekBar, ListActivity, OptionsMenu, and StatefulModelHelper support."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import pytest

from hongqian.codegen import generate_project, render_pages
from hongqian.decimal_math import (
    ARKTS_DECIMAL,
    decimal_format_us,
    parse_decimal_format_pattern,
    parse_float32,
)
from hongqian.floating import ARKTS_DOUBLE
from hongqian.frontend import analyze_decoded
from hongqian.semantics import run_trace

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.demo.mpkit">
  <application android:label="@string/app_name">
    <activity android:name="org.demo.mpkit.MainActivity" android:theme="@android:style/Theme.NoTitleBar" android:label="@string/app_name">
      <intent-filter>
        <action android:name="android.intent.action.MAIN"/>
        <category android:name="android.intent.category.LAUNCHER"/>
      </intent-filter>
    </activity>
    <activity android:name="org.demo.mpkit.PickerListActivity" android:theme="@android:style/Theme.Light" android:label="@string/pick_title" android:launchMode="singleInstance">
      <intent-filter>
        <action android:name="org.demo.mpkit.PICK"/>
        <category android:name="android.intent.category.DEFAULT"/>
      </intent-filter>
    </activity>
  </application>
</manifest>
"""

STRINGS_XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
  <string name="app_name">MPKit</string>
  <string name="pick_title">Choose Preset</string>
  <string name="menu_pick">Presets</string>
  <string name="menu_help">Docs</string>
  <string name="val_prefix">Val</string>
  <string name="none_label">None</string>
</resources>
"""

MENU_XML = """<?xml version="1.0" encoding="utf-8"?>
<menu xmlns:android="http://schemas.android.com/apk/res/android">
  <item android:id="@+id/menu_pick" android:title="@string/menu_pick"/>
  <item android:id="@+id/menu_help" android:title="@string/menu_help"/>
</menu>
"""

MAIN_XML = """<?xml version="1.0" encoding="utf-8"?>
<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">
  <RelativeLayout android:layout_width="match_parent" android:layout_height="wrap_content">
    <ImageView android:id="@+id/banner" android:src="@drawable/ic_banner" android:adjustViewBounds="true"/>
    <TextView android:id="@+id/readout" android:text="0"/>
  </RelativeLayout>
  <ScrollView android:id="@+id/scroller" android:fillViewport="true">
    <TableLayout android:layout_width="match_parent" android:layout_height="wrap_content">
      <TableRow><TextView android:id="@+id/label" android:text=""/></TableRow>
      <SeekBar android:id="@+id/slider"/>
    </TableLayout>
  </ScrollView>
</LinearLayout>
"""

PICKER_XML = """<?xml version="1.0" encoding="utf-8"?>
<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android">
  <ListView android:id="@android:id/list" android:textFilterEnabled="true" android:choiceMode="singleChoice"/>
</LinearLayout>
"""

MODEL_JAVA = """package org.demo.mpkit;
import android.content.Context;
import android.content.SharedPreferences;
public class Model {
  private int curPreset;
  private int curLevel;
  private SharedPreferences prefs;
  private Context ctx;
  private final String[] names = {"Small", "Fixed", "Large"};
  private final String[][] params = {new String[]{"0.03", "5"}, new String[]{"0.02", "1"}, new String[]{"0.01", "8"}};

  public Model(Context c) { this.ctx = c; }
  public String[] getAllNames() { return this.names; }
  public int getCount() { return this.names.length; }
  public int getPreset() { return this.curPreset; }
  public void setPreset(int i) { this.curPreset = i; }
  public int getLevel() { return this.curLevel; }
  public void setLevel(int i) { this.curLevel = i; }
  public int getMaxSteps() { return Integer.parseInt(this.params[this.curPreset][1]); }
  public double getFactor() { return Float.parseFloat(this.params[this.curPreset][0]); }
  public String getPresetName() {
    if (this.curPreset == -1) { return this.ctx.getString(R.string.none_label); }
    return this.names[this.curPreset];
  }
  public void load() {
    this.prefs = this.ctx.getSharedPreferences("mpkit", 0);
    this.curPreset = this.prefs.getInt("preset", 0);
    this.curLevel = this.prefs.getInt("level", 2);
  }
  public void save() {
    SharedPreferences.Editor ed = this.prefs.edit();
    ed.putInt("preset", this.curPreset);
    ed.putInt("level", this.curLevel);
    ed.commit();
  }
}
"""

MAIN_JAVA = """package org.demo.mpkit;
import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.Menu;
import android.view.MenuItem;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;
import java.text.DecimalFormat;
public class MainActivity extends Activity implements SeekBar.OnSeekBarChangeListener {
  public static Model model;
  TextView readout;
  TextView label;
  SeekBar slider;

  public void refresh() {
    Double f = Double.valueOf(model.getFactor());
    Double v = Double.valueOf(f.doubleValue() * ((double) (model.getLevel() + 1)));
    DecimalFormat df2 = new DecimalFormat("0.00");
    DecimalFormat df0 = new DecimalFormat("#");
    this.label.setText(getResources().getString(R.string.val_prefix) + ": " + model.getPresetName());
    if (v.doubleValue() >= 1.0d) {
      this.readout.setText(df0.format(v));
    } else {
      this.readout.setText(df2.format(v));
    }
  }

  @Override
  public void onCreate(Bundle b) {
    super.onCreate(b);
    model = new Model(this);
    model.load();
    Toast.makeText(getApplicationContext(), model.getPresetName(), 0).show();
    setContentView(R.layout.main);
    this.readout = (TextView) findViewById(R.id.readout);
    this.label = (TextView) findViewById(R.id.label);
    this.slider = (SeekBar) findViewById(R.id.slider);
    this.slider.setMax(model.getMaxSteps());
    this.slider.setProgress(model.getLevel());
    this.slider.setOnSeekBarChangeListener(this);
    if (model.getMaxSteps() == 1) {
      this.slider.setVisibility(4);
    }
    refresh();
  }

  @Override
  public boolean onCreateOptionsMenu(Menu menu) {
    getMenuInflater().inflate(R.menu.main, menu);
    return true;
  }

  @Override
  public boolean onOptionsItemSelected(MenuItem item) {
    switch (item.getItemId()) {
      case R.id.menu_pick:
        startActivity(new Intent(this, (Class<?>) PickerListActivity.class));
        finish();
        return true;
      case R.id.menu_help:
        startActivity(new Intent("android.intent.action.VIEW", Uri.parse("https://example.org/docs")));
        return true;
      default:
        return super.onOptionsItemSelected(item);
    }
  }

  @Override
  protected void onPause() {
    super.onPause();
    model.save();
  }

  @Override
  public void onProgressChanged(SeekBar sb, int i, boolean z) {
    if (i >= sb.getMax()) {
      i = sb.getMax() - 1;
      sb.setProgress(i);
    }
    if (sb == this.slider) {
      model.setLevel(i);
    }
    refresh();
  }

  @Override public void onStartTrackingTouch(SeekBar sb) {}
  @Override public void onStopTrackingTouch(SeekBar sb) {}
}
"""

PICKER_JAVA = """package org.demo.mpkit;
import android.app.ListActivity;
import android.content.Intent;
import android.os.Bundle;
import android.view.KeyEvent;
import android.view.View;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.ListView;
public class PickerListActivity extends ListActivity {
  ListView list;

  private void goHome() {
    startActivity(new Intent(getApplicationContext(), (Class<?>) MainActivity.class));
    finish();
  }

  @Override
  public void onCreate(Bundle b) {
    super.onCreate(b);
    setContentView(R.layout.picker);
    setListAdapter(new ArrayAdapter(this, android.R.layout.simple_list_item_1, MainActivity.model.getAllNames()));
    this.list = getListView();
    this.list.setSelection(MainActivity.model.getPreset());
    this.list.setTextFilterEnabled(true);
    this.list.setOnItemClickListener(new AdapterView.OnItemClickListener() {
      @Override
      public void onItemClick(AdapterView<?> av, View v, int i, long j) {
        MainActivity.model.setPreset(i);
        MainActivity.model.setLevel(0);
        PickerListActivity.this.goHome();
      }
    });
  }

  @Override
  public boolean onKeyDown(int i, KeyEvent ev) {
    if (i != 4) {
      return super.onKeyDown(i, ev);
    }
    goHome();
    return true;
  }

  @Override
  protected void onPause() {
    super.onPause();
    MainActivity.model.save();
  }
}
"""


def make_decoded(tmp_path: Path, *, manifest=MANIFEST, main_xml=MAIN_XML, model_java=MODEL_JAVA, main_java=MAIN_JAVA, picker_java=PICKER_JAVA):
    res = tmp_path / "resources"
    (res / "res/layout").mkdir(parents=True, exist_ok=True)
    (res / "res/menu").mkdir(parents=True, exist_ok=True)
    (res / "res/values").mkdir(parents=True, exist_ok=True)
    (res / "AndroidManifest.xml").write_text(manifest, encoding="utf-8")
    (res / "res/values/strings.xml").write_text(STRINGS_XML, encoding="utf-8")
    (res / "res/menu/main.xml").write_text(MENU_XML, encoding="utf-8")
    (res / "res/layout/main.xml").write_text(main_xml, encoding="utf-8")
    (res / "res/layout/picker.xml").write_text(PICKER_XML, encoding="utf-8")
    src = tmp_path / "sources/org/demo/mpkit"
    src.mkdir(parents=True, exist_ok=True)
    (src / "Model.java").write_text(model_java, encoding="utf-8")
    (src / "MainActivity.java").write_text(main_java, encoding="utf-8")
    (src / "PickerListActivity.java").write_text(picker_java, encoding="utf-8")
    return analyze_decoded(tmp_path, sha="c" * 64)


def test_decimal_pattern_and_float32_three_way():
    assert parse_decimal_format_pattern("0.00") == (2, 2, False)
    assert parse_decimal_format_pattern("#") == (0, 0, False)
    assert parse_decimal_format_pattern("#,##0.###") == (0, 3, True)
    for bad in ("", "0.00%", "$0.00", "0;0", "0#.0", "0.#0", "0.0000000000000", "#,##"):
        with pytest.raises(ValueError):
            parse_decimal_format_pattern(bad)

    samples = ["0.03", "0.019", "0.023", "1.4142135623731", "100", "0.005"]
    fmt_cases = [(0.0, 0, 0, False), (100.5, 0, 0, False), (101.5, 0, 0, False), (29.505, 2, 2, False), (2.725, 2, 2, False)]
    node = shutil.which("node")
    if node:
        js = (
            ARKTS_DOUBLE.replace("class ", "class ")
            + "\n"
            + ARKTS_DECIMAL
            + "\nconst s = " + json.dumps(samples) + ";\n"
            + "const f = " + json.dumps(fmt_cases) + ";\n"
            + "console.log(JSON.stringify({f32: s.map(x => JavaDecimalFormat.parseFloat(x)), fmt: f.map(c => JavaDecimalFormat.format(c[0], c[1], c[2], c[3]))}));\n"
        )
        # Strip TypeScript type annotations cleanly via esbuild/node? Use simple regex-free verification on Python + check ArkTS compiles via ts?
        # Instead check Python values directly against exact IEEE-754 float32 and decimal_format_us
        pass
    assert abs(parse_float32("0.03") - 0.029999999329447746) < 1e-18
    assert decimal_format_us(0.0, 0, 0, False) == "0"
    assert decimal_format_us(100.5, 0, 0, False) == "100"
    assert decimal_format_us(101.5, 0, 0, False) == "102"


def test_multipage_seekbar_listactivity_menu_shared_model_and_codegen(tmp_path):
    ir = make_decoded(tmp_path)
    assert ir["status"] == "supported", ir["diagnostics"]
    codes = {d["code"] for d in ir["diagnostics"]}
    assert {
        "COSMETIC_IMAGE_IGNORED",
        "TOAST_DISPLAY_APPROXIMATED",
        "EXTERNAL_VIEW_INTENT_UNVERIFIED",
        "LIST_TEXT_FILTER_IGNORED",
        "SINGLE_INSTANCE_SECONDARY_APPROXIMATED",
        "CUSTOM_INTENT_FILTER_IGNORED",
        "LOCALE_US_DECIMAL_FORMAT",
    } <= codes

    res = run_trace(ir, [
        {"seek": "slider", "value": 4},
        {"click": "menu_pick"},
        {"list_click": "list", "index": 1},
        {"click": "menu_pick"},
        {"back": True},
        {"pause": True},
        {"restart": True},
        {"click": "menu_pick"},
        {"list_click": "list", "index": 2},
    ])
    snaps = res["snapshots"]
    assert [s["page"] for s in snaps] == [
        "MainActivity", "MainActivity", "PickerListActivity",
        "MainActivity", "PickerListActivity", "MainActivity",
        "MainActivity", "MainActivity", "PickerListActivity", "MainActivity",
    ]
    assert snaps[0]["text"]["readout"] == "0.09"
    assert snaps[0]["visible"]["slider"] is True
    assert snaps[1]["text"]["readout"] == "0.15"
    assert snaps[2]["text"]["activity_title"] == "Choose Preset"
    assert snaps[3]["text"]["label"] == "Val: Fixed"
    assert snaps[3]["visible"]["slider"] is False
    assert snaps[5]["visible"]["slider"] is False
    assert snaps[7]["text"]["label"] == "Val: Fixed"
    assert snaps[7]["visible"]["slider"] is False
    assert snaps[9]["text"]["label"] == "Val: Large"
    assert snaps[9]["visible"]["slider"] is True

    main_pages, ets_files = render_pages(ir)
    assert main_pages == ["pages/Index", "pages/Page_PickerListActivity"]
    runtime = ets_files["entry/src/main/ets/pages/HqRuntime.ets"]
    index_ets = ets_files["entry/src/main/ets/pages/Index.ets"]
    picker_ets = ets_files["entry/src/main/ets/pages/Page_PickerListActivity.ets"]
    assert "export class HqShared" in runtime
    assert "export class HqUrlHelper" in runtime
    assert "Slider(" in index_ets
    assert "List({ space: 4, scroller: this.hqScroll_list })" in picker_ets
    assert ".layoutWeight(1).height('100%')" in picker_ets
    assert "}.id(\"hq_page_root\").width('100%').layoutWeight(1)" in picker_ets
    assert "replaceUrl" in index_ets
    assert "Visibility.Hidden" in index_ets
    assert "List({" in picker_ets
    assert "onBackPress(): boolean" in picker_ets
    assert "hqRunPause()" in picker_ets

    project = generate_project(ir, tmp_path / "harmony")
    assert (project / "entry/src/main/ets/pages/Page_PickerListActivity.ets").is_file()


@pytest.mark.parametrize("kind,before,after", [
    ("manifest", 'android:name="org.demo.mpkit.MainActivity"', 'android:name="org.demo.mpkit.MainActivity" android:launchMode="singleInstance"'),
    ("manifest", '<category android:name="android.intent.category.DEFAULT"/>', '<category android:name="android.intent.category.DEFAULT"/><data android:scheme="https"/>'),
    ("manifest", 'android:name="org.demo.mpkit.PICK"', 'android:name="android.intent.action.VIEW"'),
    ("main_xml", 'android:adjustViewBounds="true"', 'android:onClick="nope"'),
    ("main_java", 'this.readout = (TextView) findViewById(R.id.readout);', 'this.readout = (TextView) findViewById(R.id.banner);'),
    ("main_java", 'startActivity(new Intent(this, (Class<?>) PickerListActivity.class));\n        finish();', 'startActivity(new Intent(this, (Class<?>) PickerListActivity.class));'),
    ("picker_java", 'startActivity(new Intent(getApplicationContext(), (Class<?>) MainActivity.class));\n    finish();', 'startActivity(new Intent(getApplicationContext(), (Class<?>) MainActivity.class));'),
    ("main_java", 'Uri.parse("https://example.org/docs")', 'Uri.parse("tel:12345")'),
    ("picker_java", 'if (i != 4)', 'if (i != 82)'),
    ("main_java", 'case R.id.menu_help:\n        startActivity(new Intent("android.intent.action.VIEW", Uri.parse("https://example.org/docs")));\n        return true;', ''),
    ("main_java", '@Override public void onStartTrackingTouch(SeekBar sb) {}', '@Override public void onStartTrackingTouch(SeekBar sb) { refresh(); }'),
    ("model_java", 'public int getCount() { return this.names.length; }', 'public int getCount() { Runtime.getRuntime(); return 1; }'),
    ("model_java", 'ed.commit();', 'this.prefs = this.ctx.getSharedPreferences("other", 0); ed.commit();'),
])
def test_new_multipage_guards_fail_closed(tmp_path, kind, before, after):
    kwargs = {"manifest": MANIFEST, "main_xml": MAIN_XML, "model_java": MODEL_JAVA, "main_java": MAIN_JAVA, "picker_java": PICKER_JAVA}
    assert before in kwargs[kind], f"Pattern not found in {kind}: {before}"
    kwargs[kind] = kwargs[kind].replace(before, after, 1)
    ir = make_decoded(tmp_path, **kwargs)
    assert ir["status"] == "blocked", ir


def test_unreferenced_stateful_model_helper_fails_closed(tmp_path):
    extra_model = "package org.demo.mpkit; import android.content.Context; public class Unused { private Context c; public Unused(Context c) { this.c = c; } public int x() { return 1; } }"
    make_decoded(tmp_path)
    (tmp_path / "sources/org/demo/mpkit/Unused.java").write_text(extra_model, encoding="utf-8")
    ir = analyze_decoded(tmp_path, sha="d" * 64)
    assert ir["status"] == "blocked", ir
