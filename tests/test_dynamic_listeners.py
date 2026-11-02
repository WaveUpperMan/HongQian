"""Bounded listener translation checks; no device execution is claimed here."""
import pytest

from hongqian.frontend import analyze_decoded
from hongqian.semantics import run_trace, widgets


JAVA = '''package org.dynamic;
import android.app.Activity; import android.os.Bundle; import android.view.View;
import android.widget.TextView; import android.widget.EditText; import android.widget.Button;
public class MainActivity extends Activity {
 private int count=7;
 private TextView report;
 public void onCreate(Bundle bundle) { super.onCreate(bundle); setContentView(R.layout.main);
  report=(TextView)findViewById(R.id.report);
  final EditText input=(EditText)findViewById(R.id.input);
  Button button=(Button)findViewById(R.id.go);
  button.setOnClickListener(new View.OnClickListener() {
   @Override public void onClick(View clicked) {
    MainActivity.this.count += Integer.parseInt(input.getText().toString());
    MainActivity.this.report.setText("Count="+MainActivity.this.count);
   }
  });
 }
}'''


def decode(tmp_path, java=JAVA, onclick=""):
    res = tmp_path / 'resources'
    (res / 'res/layout').mkdir(parents=True)
    (res / 'AndroidManifest.xml').write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.dynamic">'
        '<application><activity android:name=".MainActivity"/></application></manifest>', encoding='utf-8')
    (res / 'res/layout/main.xml').write_text(
        '<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">'
        '<TextView android:id="@+id/report" android:text="Ready"/>'
        '<EditText android:id="@+id/input" android:text="0"/>'
        f'<Button android:id="@+id/go" android:text="Go" {onclick}/></LinearLayout>', encoding='utf-8')
    source = tmp_path / 'sources/org/dynamic/MainActivity.java'
    source.parent.mkdir(parents=True)
    source.write_text(java, encoding='utf-8')
    return analyze_decoded(tmp_path)


def test_local_widgets_and_outer_activity_fields_keep_click_timing(tmp_path):
    ir = decode(tmp_path)
    assert ir['status'] == 'supported', ir['diagnostics']
    assert len(ir['handlers']) == 1
    assert widgets(ir)['go']['on_click'] == ir['handlers'][0]['name']
    trace = run_trace(ir, [{'input': 'input', 'text': '2'}, {'click': 'go'}, {'click': 'go'}])
    assert [s['text']['report'] for s in trace['snapshots']] == ['Ready', 'Ready', 'Count=9', 'Count=11']
    assert trace['snapshots'][-1]['state']['count'] == 11


@pytest.mark.parametrize('listener,extra_import', [
    ('android.view.View.OnClickListener', ''),
    ('OnClickListener', 'import android.view.View.OnClickListener;'),
])
def test_listener_type_must_resolve_to_android_view(tmp_path, listener, extra_import):
    java = JAVA.replace('new View.OnClickListener()', 'new '+listener+'()').replace('public class MainActivity', extra_import+' public class MainActivity')
    assert decode(tmp_path, java)['status'] == 'supported'


def test_inline_button_receiver_uses_same_listener_translation(tmp_path):
    java = JAVA.replace('Button button=(Button)findViewById(R.id.go);', '').replace('button.setOnClickListener', '((Button)findViewById(R.id.go)).setOnClickListener')
    ir = decode(tmp_path, java)
    assert ir['status'] == 'supported', ir['diagnostics']


def test_startup_local_cannot_leak_into_xml_handler(tmp_path):
    java = JAVA.replace('button.setOnClickListener(new View.OnClickListener() {\n   @Override public void onClick(View clicked) {\n    MainActivity.this.count += Integer.parseInt(input.getText().toString());\n    MainActivity.this.report.setText("Count="+MainActivity.this.count);\n   }\n  });', '')
    java = java[:-1] + 'public void run(View v){report.setText(input.getText().toString());}}'
    assert decode(tmp_path, java, 'android:onClick="run"')['status'] == 'blocked'


@pytest.mark.parametrize('before,after', [
    ('new View.OnClickListener()', 'new Object()'),
    ('new View.OnClickListener()', 'new View.OnClickListener(123)'),
    ('new View.OnClickListener()', 'new View.OnClickListener<String>()'),
    ('import android.view.View;', 'import fake.View;'),
    ('public void onClick(View clicked)', 'public synchronized void onClick(View clicked)'),
    ('public void onClick(View clicked)', 'public void onClick(View[] clicked)'),
    ('public void onClick(View clicked)', 'public void onClick(View... clicked)'),
    ('public void onClick(View clicked)', 'public void onClick(View count)'),
    ('public void onClick(View clicked)', 'public void onClick(View input)'),
    ('public void onClick(View clicked)', 'public void onClick(View clicked) throws Exception'),
    ('@Override public void onClick', 'int hidden=9; @Override public void onClick'),
    ('@Override public void onClick', 'public void extra(){} @Override public void onClick'),
    ('@Override public void onClick', '{ count=9; } @Override public void onClick'),
    ('MainActivity.this.count +=', 'clicked.count +='),
    ('MainActivity.this.count +=', 'this.count +='),
    ('MainActivity.this.count +=', 'OtherActivity.this.count +='),
    ('MainActivity.this.report.setText', 'this.report.setText'),
    ('input.getText().toString()', 'MainActivity.this.input.getText().toString()'),
    ('MainActivity.this.report.setText', 'System.exit'),
    ('Button button=(Button)findViewById(R.id.go);', 'Button button=(Button)findViewById(R.id.go); button=(Button)findViewById(R.id.go);'),
    ('final EditText input=', 'final EditText count='),
    ('final EditText input=', 'final EditText report='),
    ('final EditText input=', 'final EditText bundle='),
    ('report=(TextView)findViewById(R.id.report);', 'report=(TextView)findViewById(R.id.report); report=(TextView)findViewById(R.id.report);'),
    ('MainActivity.this.count += Integer.parseInt(input.getText().toString());', 'TextView local=(TextView)findViewById(R.id.report);'),
    ('MainActivity.this.count += Integer.parseInt(input.getText().toString());', 'button.setOnClickListener(null);'),
    ('  button.setOnClickListener', '  if(count>0) button.setOnClickListener'),
    ('  button.setOnClickListener', '  { Button extra=(Button)findViewById(R.id.go); } button.setOnClickListener'),
    ('  button.setOnClickListener', '  button.setOnClickListener(null); button.setOnClickListener'),
])
def test_unknown_listener_and_capture_behavior_is_blocked(tmp_path, before, after):
    ir = decode(tmp_path, JAVA.replace(before, after))
    assert ir['status'] == 'blocked', ir


def test_xml_and_dynamic_listener_conflict_is_blocked(tmp_path):
    assert decode(tmp_path, onclick='android:onClick="run"')['status'] == 'blocked'


def test_multiple_registrations_and_names_do_not_replace_handlers(tmp_path):
    first = 'button.setOnClickListener(new View.OnClickListener(){public void onClick(View v){count++;}});'
    java = JAVA.replace('  button.setOnClickListener', first+'\n  button.setOnClickListener')
    assert decode(tmp_path, java)['status'] == 'blocked'


def test_startup_local_binding_used_for_initial_text(tmp_path):
    java = JAVA.replace('  button.setOnClickListener', '  input.setText("3");\n  button.setOnClickListener')
    ir = decode(tmp_path, java)
    assert ir['status'] == 'supported', ir['diagnostics']
    assert run_trace(ir, [{'click': 'go'}])['snapshots'][-1]['text']['report'] == 'Count=10'
