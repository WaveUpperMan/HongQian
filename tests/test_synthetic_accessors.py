"""Prove the full helper body before translating a scalar update bridge."""
import pytest

from hongqian.frontend import analyze_decoded
from hongqian.semantics import run_trace


JAVA = '''package org.bridgeprobe;
import android.app.Activity; import android.os.Bundle; import android.view.View;
import android.widget.TextView; import android.widget.Button;
public class MainActivity extends Activity {
 private int count=7; private TextView output;
 static int access$012(MainActivity activity,int amount) {
  int next=activity.count+amount; activity.count=next; return next;
 }
 public void onCreate(Bundle bundle) { super.onCreate(bundle); setContentView(R.layout.main);
  output=(TextView)findViewById(R.id.output); Button button=(Button)findViewById(R.id.go);
  button.setOnClickListener(new View.OnClickListener() { public void onClick(View ignored) {
   MainActivity.access$012(MainActivity.this,3);
   MainActivity.this.output.setText(""+MainActivity.this.count);
  }});
 }
}'''


def decoded(tmp_path, java=JAVA):
    resource = tmp_path / 'resources'
    (resource / 'res/layout').mkdir(parents=True)
    (resource / 'AndroidManifest.xml').write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.bridgeprobe">'
        '<application><activity android:name=".MainActivity"/></application></manifest>', encoding='utf-8')
    (resource / 'res/layout/main.xml').write_text(
        '<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">'
        '<TextView android:id="@+id/output" android:text="Ready"/>'
        '<Button android:id="@+id/go" android:text="Go"/></LinearLayout>', encoding='utf-8')
    source = tmp_path / 'sources/org/bridgeprobe/MainActivity.java'
    source.parent.mkdir(parents=True)
    source.write_text(java, encoding='utf-8')
    return analyze_decoded(tmp_path)


def test_update_bridge_is_inlined_at_call_time(tmp_path):
    ir = decoded(tmp_path)
    assert ir['status'] == 'supported', ir['diagnostics']
    actual = run_trace(ir, [{'click':'go'}, {'click':'go'}])
    assert [x['text']['output'] for x in actual['snapshots']] == ['Ready','10','13']


def test_bridge_proof_is_structural_instead_of_name_specific(tmp_path):
    ir = decoded(tmp_path, JAVA.replace('access$012','adjust').replace('activity','owner').replace('amount','change').replace('next','updated'))
    assert ir['status'] == 'supported', ir['diagnostics']


@pytest.mark.parametrize('operator', ['+','-','*','/','%'])
def test_proven_bridge_keeps_the_actual_int_operator(tmp_path, operator):
    ir = decoded(tmp_path, JAVA.replace('activity.count+amount','activity.count'+operator+'amount'))
    assert ir['status'] == 'supported', ir['diagnostics']
    operation = ir['handlers'][0]['operations'][0]
    assert operation['expr']['operator'] == operator


@pytest.mark.parametrize('before,after', [
    ('static int access$012', 'static synchronized int access$012'),
    ('MainActivity activity,int amount', 'OtherActivity activity,int amount'),
    ('MainActivity activity,int amount', 'MainActivity[] activity,int amount'),
    ('MainActivity activity,int amount', 'MainActivity activity,long amount'),
    ('MainActivity activity,int amount', 'MainActivity activity,int... amount'),
    ('int next=activity.count+amount;', 'int next=activity.count+amount; System.exit(0);'),
    ('int next=activity.count+amount;', 'int next=activity.count+amount++;'),
    ('activity.count=next;', 'activity.count=amount;'),
    ('return next;', 'return amount;'),
    ('return next;', 'return next+1;'),
    ('int next=', 'long next='),
    ('MainActivity.access$012(MainActivity.this,3);', 'MainActivity.access$012(null,3);'),
    ('MainActivity.access$012(MainActivity.this,3);', 'OtherActivity.access$012(MainActivity.this,3);'),
    ('MainActivity.access$012(MainActivity.this,3);', 'MainActivity.access$012(MainActivity.this,3.5);'),
    ('MainActivity.access$012(MainActivity.this,3);', 'MainActivity.this.count=MainActivity.access$012(MainActivity.this,3);'),
    ('MainActivity.access$012(MainActivity.this,3);', ''),
])
def test_unknown_side_effects_types_and_result_use_are_blocked(tmp_path, before, after):
    ir = decoded(tmp_path, JAVA.replace(before, after))
    assert ir['status'] == 'blocked', ir
