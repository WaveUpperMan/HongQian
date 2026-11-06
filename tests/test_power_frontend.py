"""Generic table/interface/helper frontend checks, independent of package names."""
import pytest

from hongqian.frontend import analyze_decoded
from hongqian.semantics import run_trace, widgets


JAVA = '''package org.powerprobe;
import android.app.Activity; import android.os.Bundle; import android.view.View;
import android.widget.Button; import android.widget.EditText; import android.widget.TextView;
public class MainActivity extends Activity implements View.OnClickListener {
 private Button button; private EditText total; private EditText units; private EditText rent;
 private TextView output;
 public void onCreate(Bundle state) { super.onCreate(state); setContentView(R.layout.main);
  button=(Button)findViewById(R.id.go); total=(EditText)findViewById(R.id.total);
  units=(EditText)findViewById(R.id.units); rent=(EditText)findViewById(R.id.rent);
  output=(TextView)findViewById(R.id.output); button.setOnClickListener(this);
 }
 public void onClick(View ignored) { calculate(); }
 private void calculate() {
  try { output.setText("Cost="+((Double.parseDouble(total.getText().toString())-
   Double.parseDouble(rent.getText().toString()))/Double.parseDouble(units.getText().toString()))); }
  catch (Exception problem) { output.setText("Invalid"); }
 }
}'''

LAYOUT = '''<TableLayout xmlns:android="http://schemas.android.com/apk/res/android" android:stretchColumns="1">
 <TableRow><TextView android:text="Total"/><EditText android:id="@+id/total" android:inputType="number" android:text="0"/></TableRow>
 <TableRow><TextView android:text="Units"/><EditText android:id="@+id/units" android:inputType="number" android:text="0"/></TableRow>
 <TableRow><TextView android:text="Rent"/><EditText android:id="@+id/rent" android:inputType="number" android:text="0"/></TableRow>
 <TableRow android:padding="10px"><Button android:id="@+id/go" android:text="Compute"/></TableRow>
 <TableRow><TextView android:id="@+id/output" android:text="Ready"/></TableRow>
</TableLayout>'''


def decoded(tmp_path, java=JAVA, layout=LAYOUT):
    resource = tmp_path / 'resources'
    (resource / 'res/layout').mkdir(parents=True)
    (resource / 'AndroidManifest.xml').write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.powerprobe">'
        '<application><activity android:name=".MainActivity"/></application></manifest>', encoding='utf-8')
    (resource / 'res/layout/main.xml').write_text(layout, encoding='utf-8')
    source = tmp_path / 'sources/org/powerprobe/MainActivity.java'
    source.parent.mkdir(parents=True)
    source.write_text(java, encoding='utf-8')
    return analyze_decoded(tmp_path)


def test_table_interface_helper_numeric_input_and_catch_are_recovered(tmp_path):
    ir = decoded(tmp_path)
    assert ir['status'] == 'supported', ir['diagnostics']
    assert ir['ui']['type'] == 'column'
    assert all(row['type'] == 'row' for row in ir['ui']['children'])
    assert widgets(ir)['total']['input_filter'] == 'digits'
    assert [h['name'] for h in ir['handlers']] == ['onClick']
    actions = [{'input': 'total', 'text': '100'}, {'input': 'units', 'text': '2'},
               {'input': 'rent', 'text': '10'}, {'click': 'go'},
               {'input': 'total', 'text': ''}, {'click': 'go'}]
    result = run_trace(ir, actions)
    assert result['snapshots'][4]['text']['output'] == 'Cost=45.0'
    assert result['snapshots'][-1]['text']['output'] == 'Invalid'


@pytest.mark.parametrize('before,after', [
    ('implements View.OnClickListener', 'implements Runnable'),
    ('button.setOnClickListener(this)', 'button.setOnClickListener(null)'),
    ('public void onClick(View ignored) { calculate(); }', 'public void onClick(View ignored) { ignored.getId(); calculate(); }'),
    ('private void calculate()', 'public void calculate()'),
    ('private void calculate()', 'private synchronized void calculate()'),
    ('private void calculate()', 'private void calculate(int value)'),
    ('calculate(); }', 'calculate(1); }'),
    ('private void calculate() {', 'private void calculate() { calculate();'),
    ('private void calculate() {', 'private void unused(){} private void calculate() {'),
    ('private void calculate() {', 'private void calculate() { double value=1.0;'),
    ('catch (Exception problem)', 'catch (RuntimeException problem)'),
    ('catch (Exception problem)', 'catch (Exception problem)'.replace('Exception problem', 'Exception | Error problem')),
    ('output.setText("Invalid");', 'output.setText(problem.toString());'),
    ('output.setText("Invalid"); }', 'output.setText("Invalid"); } finally {}'),
    ('Double.parseDouble(total.getText().toString())', 'Double.parseDouble("123")'),
    ('import android.app.Activity;', 'import fake.Double; import android.app.Activity;'),
    ('import android.app.Activity;', 'import fake.Exception; import android.app.Activity;'),
])
def test_unmodeled_callback_helper_and_catch_behavior_is_blocked(tmp_path, before, after):
    ir = decoded(tmp_path, java=JAVA.replace(before, after))
    assert ir['status'] == 'blocked', ir


@pytest.mark.parametrize('before,after', [
    ('android:inputType="number"', 'android:inputType="numberDecimal"'),
    ('android:inputType="number"', 'android:inputType="numberSigned"'),
    ('android:inputType="number"', ''),
    ('android:text="0"', 'android:text="1.5"'),
    ('android:stretchColumns="1"', 'android:stretchColumns="@string/columns"'),
    ('<TableRow><TextView android:text="Total"/>', '<TableRow><TextView android:layout_span="2" android:text="Total"/>'),
    ('android:padding="10px"', 'android:onTouch="unknown"'),
])
def test_numeric_and_table_attributes_are_not_silently_discarded(tmp_path, before, after):
    ir = decoded(tmp_path, layout=LAYOUT.replace(before, after))
    assert ir['status'] == 'blocked', ir


def test_helper_rebinding_and_conditional_listener_remain_blocked(tmp_path):
    java = JAVA.replace('button.setOnClickListener(this);', 'if(true) button.setOnClickListener(this);')
    assert decoded(tmp_path, java=java)['status'] == 'blocked'


def test_catch_parameter_shadowing_is_blocked(tmp_path):
    assert decoded(tmp_path, java=JAVA.replace('Exception problem', 'Exception output'))['status'] == 'blocked'
