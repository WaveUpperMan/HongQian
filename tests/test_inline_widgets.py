"""Decoded-source boundary tests; these are not claims of Android execution."""
from pathlib import Path

import pytest

from hongqian.frontend import analyze_decoded
from hongqian.semantics import run_trace


JAVA = '''package org.probe;
import android.app.Activity; import android.os.Bundle; import android.view.View;
import android.widget.TextView; import android.widget.EditText;
public class MainActivity extends Activity {
 private int count=7;
 public void onCreate(Bundle bundle) { super.onCreate(bundle); setContentView(R.layout.main);
  ((TextView)findViewById(R.id.readout)).setText("V="+count); }
 public void go(View view) { count += 2;
  ((TextView)findViewById(R.id.readout)).setText("V="+count+":"+((EditText)findViewById(R.id.input)).getText().toString()); }
}'''


def decoded(tmp_path, java=JAVA, app_attrs="", activity_attrs=""):
    resources = tmp_path / "resources"
    (resources / "res/layout").mkdir(parents=True)
    (resources / "AndroidManifest.xml").write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.probe">'
        f'<application {app_attrs}><activity android:name=".MainActivity" {activity_attrs}/></application></manifest>', encoding="utf-8")
    (resources / "res/layout/main.xml").write_text(
        '<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">'
        '<TextView android:id="@+id/readout" android:text="pending"/>'
        '<EditText android:id="@+id/input" android:text=""/>'
        '<Button android:id="@+id/go" android:onClick="go" android:text="Go"/></LinearLayout>', encoding="utf-8")
    source = tmp_path / "sources/org/probe/MainActivity.java"
    source.parent.mkdir(parents=True)
    source.write_text(java, encoding="utf-8")
    return analyze_decoded(tmp_path)


def test_inline_lookup_updates_text_and_reads_current_input(tmp_path):
    ir = decoded(tmp_path)
    assert ir["status"] == "supported", ir["diagnostics"]
    result = run_trace(ir, [{"input": "input", "text": "hello"}, {"click": "go"}])
    assert result["snapshots"][0]["text"]["readout"] == "V=7"
    assert result["snapshots"][-1]["text"]["readout"] == "V=9:hello"


@pytest.mark.parametrize("before,after", [
    ("onCreate(Bundle bundle)", "onCreate(Bundle[] bundle)"),
    ("go(View view)", "go(View[] view)"),
    ("go(View view)", "go(View... view)"),
    ("super.onCreate(bundle);", ""),
    ("super.onCreate(bundle);", "super.onCreate(bundle); super.onCreate(bundle);"),
    ("super.onCreate(bundle); setContentView(R.layout.main);", "setContentView(R.layout.main); super.onCreate(bundle);"),
    ("public void onCreate", "void onCreate"),
    ("onCreate(Bundle bundle)", "onCreate(Bundle count)"),
    ("(EditText)findViewById(R.id.input)", "(EditText)findViewById(R.id.readout)"),
    ("R.id.readout", "R.id.readout++"),
])
def test_runtime_contracts_and_invalid_receivers_are_blocked(tmp_path, before, after):
    ir = decoded(tmp_path, JAVA.replace(before, after))
    assert ir["status"] == "blocked", ir


@pytest.mark.parametrize("app_attrs,activity_attrs", [
    ('android:enabled="false"', ""), ("", 'android:enabled="false"'),
    ('android:permission="org.private"', ""), ("", 'android:permission="org.private"'),
    ("", 'android:exported="false"'), ("", 'android:process=":worker"'),
    ("", 'android:launchMode="singleTask"'),
])
def test_manifest_runtime_requirements_are_never_dropped(tmp_path, app_attrs, activity_attrs):
    assert decoded(tmp_path, app_attrs=app_attrs, activity_attrs=activity_attrs)["status"] == "blocked"
