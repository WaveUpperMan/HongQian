"""Host-only unit & fail-closed guard tests for reactive forms, focus/text listeners, DecimalFormat, and PureValueHelper."""
import json
import re
import shutil
import subprocess
import pytest

from hongqian.codegen import generate_project, render_page
from hongqian.decimal_math import (
    ARKTS_DECIMAL,
    JavaBigDecimal,
    decimal_format_us,
    decimal_parse_us,
    parse_double_general,
)
from hongqian.floating import ARKTS_DOUBLE, double_string
from hongqian.frontend import analyze_decoded
from hongqian.semantics import BehaviorError, Unsupported, run_trace, validate_ir, widgets


HELPER_JAVA = '''package org.rxform;
import java.math.BigDecimal;
import java.math.MathContext;
public final class RatioCalc {
  private final BigDecimal a;
  private final BigDecimal b;
  private final BigDecimal c;
  public RatioCalc(BigDecimal a, BigDecimal b, BigDecimal c) {
    this.a = a;
    this.b = b;
    this.c = c;
  }
  public BigDecimal compute(MathContext mc) {
    return this.c.multiply(this.b).divide(this.a, mc).stripTrailingZeros();
  }
  public String toString() {
    return new StringBuilder(32).append(getClass().getName()).append(this.a).toString();
  }
}'''

ACTIVITY_JAVA = '''package org.rxform;
import android.app.Activity;
import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Menu;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import java.math.BigDecimal;
import java.math.MathContext;
import java.text.DecimalFormat;
import java.text.ParseException;
import java.util.HashSet;
import java.util.Set;
public final class MainActivity extends Activity {
  private EditText inA;
  private EditText inB;
  private EditText inC;
  private EditText unitA;
  private EditText unitC;
  private EditText outVal;
  private Button btnCalc;
  private Button btnReset;
  private final Set<TextView> dirty = new HashSet();
  private final Set<TextView> required = new HashSet();
  private final DecimalFormat fmt = (DecimalFormat) DecimalFormat.getInstance();

  private final class NumFocusListener implements View.OnFocusChangeListener {
    public NumFocusListener() {}
    private void toFormatted(EditText et) {
      String s = et.getText().toString();
      if (s.isEmpty()) { return; }
      et.setText(MainActivity.this.fmt.format(MainActivity.this.parseNum(s)));
    }
    private void toPlain(EditText et) {
      String s = et.getText().toString();
      if (s.isEmpty()) { return; }
      et.setText(String.valueOf(MainActivity.this.parseNum(s).doubleValue()));
    }
    @Override public void onFocusChange(View v, boolean hasFocus) {
      EditText et = (EditText) v;
      if (hasFocus) { toPlain(et); } else { toFormatted(et); }
    }
  }

  public MainActivity() {
    this.fmt.setMinimumFractionDigits(2);
    this.inA = null;
    this.inB = null;
    this.inC = null;
    this.unitA = null;
    this.unitC = null;
    this.outVal = null;
    this.btnCalc = null;
    this.btnReset = null;
  }

  private <T extends TextView> T findWatched(int id) {
    final T view = (T) findViewById(id);
    view.addTextChangedListener(new TextWatcher() {
      @Override public void beforeTextChanged(CharSequence s, int a, int b, int c) {}
      @Override public void onTextChanged(CharSequence s, int a, int b, int c) {}
      @Override public void afterTextChanged(Editable e) {
        if (e.length() > 0) { MainActivity.this.markDirty(view); } else { MainActivity.this.markClean(view); }
        MainActivity.this.syncMirror(view);
        MainActivity.this.updateButtons();
      }
    });
    return view;
  }

  public void markDirty(TextView tv) { this.dirty.add(tv); }
  public void markClean(TextView tv) { this.dirty.remove(tv); }
  public void syncMirror(TextView tv) {
    if (tv.equals(this.unitA)) { this.unitC.setText(tv.getText()); }
  }
  public void updateButtons() {
    this.btnReset.setEnabled(!this.dirty.isEmpty());
    this.btnCalc.setEnabled(this.dirty.containsAll(this.required));
  }
  public Number parseNum(String s) {
    try { return this.fmt.parse(s); }
    catch (ParseException e) {
      System.err.println(String.format("Bad: %s", s));
      return s.isEmpty() ? Double.valueOf(0.0d) : Double.valueOf(s);
    }
  }
  private BigDecimal toDec(TextView tv) {
    return BigDecimal.valueOf(parseNum(tv.getText().toString()).doubleValue());
  }
  public void doCalc() {
    this.outVal.setText(this.fmt.format(new RatioCalc(toDec(this.inA), toDec(this.inB), toDec(this.inC)).compute(MathContext.DECIMAL64).doubleValue()));
    this.outVal.requestFocus();
  }
  public void doReset() {
    this.inA.setText("");
    this.inB.setText("");
    this.inC.setText("");
    this.unitA.setText("");
    this.outVal.setText("");
  }
  private View.OnClickListener makeCalcClick() {
    return new View.OnClickListener() {
      @Override public void onClick(View v) {
        MainActivity.this.doCalc();
        v.setEnabled(false);
      }
    };
  }
  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    setContentView(R.layout.form);
    NumFocusListener fl = new NumFocusListener();
    this.inA = (EditText) findWatched(R.id.in_a);
    this.inA.setOnFocusChangeListener(fl);
    this.inB = (EditText) findWatched(R.id.in_b);
    this.inB.setOnFocusChangeListener(fl);
    this.inC = (EditText) findWatched(R.id.in_c);
    this.inC.setOnFocusChangeListener(fl);
    this.unitA = (EditText) findWatched(R.id.unit_a);
    this.unitC = (EditText) findViewById(R.id.unit_c);
    this.outVal = (EditText) findViewById(R.id.out_val);
    this.btnCalc = (Button) findViewById(R.id.btn_calc);
    this.btnCalc.setOnClickListener(makeCalcClick());
    this.btnReset = (Button) findViewById(R.id.btn_reset);
    this.btnReset.setOnClickListener(new View.OnClickListener() {
      @Override public void onClick(View v) {
        MainActivity.this.doReset();
        MainActivity.this.inA.requestFocus();
      }
    });
    this.required.add(this.inA);
    this.required.add(this.inB);
    this.required.add(this.inC);
  }
  @Override public boolean onCreateOptionsMenu(Menu m) { return true; }
}'''

LAYOUT_XML = '''<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:orientation="vertical">
  <GridLayout android:rowCount="2" android:columnCount="2">
    <EditText android:id="@+id/in_a" android:layout_row="0" android:layout_column="0" android:inputType="numberDecimal">
      <requestFocus/>
    </EditText>
    <EditText android:id="@+id/unit_a" android:layout_row="0" android:layout_column="1" android:hint="Unit" android:inputType="text"/>
    <EditText android:id="@+id/in_b" android:layout_row="1" android:layout_column="0" android:inputType="numberDecimal"/>
    <Space android:layout_row="1" android:layout_column="1" android:layout_width="10dp" android:layout_height="10dp"/>
  </GridLayout>
  <Space android:layout_width="match_parent" android:layout_height="12dp"/>
  <GridLayout android:rowCount="1" android:columnCount="2">
    <EditText android:id="@+id/in_c" android:layout_row="0" android:layout_column="0" android:inputType="numberDecimal"/>
    <EditText android:id="@+id/unit_c" android:layout_row="0" android:layout_column="1" android:enabled="false" android:inputType="none"/>
  </GridLayout>
  <Button android:id="@+id/btn_calc" android:enabled="false" android:text="Calc"/>
  <EditText android:id="@+id/out_val" android:enabled="true" android:inputType="none"/>
  <Button android:id="@+id/btn_reset" android:enabled="false" android:text="Reset"/>
</LinearLayout>'''


def make_decoded(tmp_path, activity=ACTIVITY_JAVA, helper=HELPER_JAVA, layout=LAYOUT_XML):
    res = tmp_path / "resources"
    (res / "res/layout").mkdir(parents=True)
    (res / "AndroidManifest.xml").write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.rxform">'
        '<application><activity android:name=".MainActivity"/></application></manifest>',
        encoding="utf-8",
    )
    (res / "res/layout/form.xml").write_text(layout, encoding="utf-8")
    src_dir = tmp_path / "sources/org/rxform"
    src_dir.mkdir(parents=True)
    (src_dir / "MainActivity.java").write_text(activity, encoding="utf-8")
    if helper is not None:
        (src_dir / "RatioCalc.java").write_text(helper, encoding="utf-8")
    return analyze_decoded(tmp_path, sha="a" * 64)


def test_reactive_form_end_to_end_host_and_codegen(tmp_path):
    ir = make_decoded(tmp_path)
    assert ir["status"] == "supported", ir["diagnostics"]
    codes = {d["code"] for d in ir["diagnostics"]}
    assert "LOCALE_US_DECIMAL_FORMAT" in codes
    assert "EMPTY_OPTIONS_MENU_IGNORED" in codes
    validate_ir(ir)
    ctrls = widgets(ir)
    assert ctrls["in_a"]["initial_focus"] is True
    assert ctrls["btn_calc"]["enabled"] is False
    assert ctrls["unit_c"]["enabled"] is False

    trace = run_trace(ir, [
        {"input": "in_a", "text": "4"},
        {"input": "unit_a", "text": "kg"},
        {"input": "in_b", "text": "12.5"},
        {"input": "in_c", "text": "10"},
        {"click": "btn_calc"},
        {"click": "btn_reset"},
    ])
    snaps = trace["snapshots"]
    assert snaps[0]["enabled"]["btn_calc"] is False
    assert snaps[0]["enabled"]["btn_reset"] is False
    assert snaps[1]["enabled"]["btn_reset"] is True
    assert snaps[2]["text"]["in_a"] == "4.00"
    assert snaps[2]["text"]["unit_c"] == "kg"
    assert snaps[4]["enabled"]["btn_calc"] is True
    assert snaps[5]["text"]["in_c"] == "10.00"
    assert snaps[5]["text"]["out_val"] == "31.25"
    assert snaps[5]["enabled"]["btn_calc"] is False
    assert snaps[6]["text"]["unit_c"] == ""
    assert snaps[6]["enabled"]["btn_reset"] is False

    ets = render_page(ir)
    assert "class JavaBigDecimal" in ets
    assert "class JavaDecimalFormat" in ets
    assert "hqSetFocus(" in ets
    assert "hqSetText_in_a(" in ets
    proj = generate_project(ir, tmp_path / "harmony")
    assert (proj / "entry/src/main/ets/pages/Index.ets").is_file()


def test_decimal_math_matches_node_and_jdk(tmp_path):
    vals = [0.0, -0.0, 4.0, 12.5, 1000.0, 1.0005, 1.0015, 0.0005, 0.0015, -15.75, 3.3333333333333335]
    triples = [(4.0, 12.5, 10.0), (3.0, 10.0, 1.0), (7.0, 0.5, 0.125), (1000.0, 2500.5, 1200.0)]
    py_fmt = [decimal_format_us(v, 2, 3, True) for v in vals]
    py_rdt = [
        double_string(
            JavaBigDecimal.from_double(c).mul(JavaBigDecimal.from_double(b)).div(JavaBigDecimal.from_double(a), 16).strip_trailing_zeros().to_double()
        )
        for a, b, c in triples
    ]
    assert decimal_parse_us("1,234.50", True) == 1234.5
    assert parse_double_general(" +5.25 ") == 5.25
    with pytest.raises(ValueError):
        decimal_parse_us("", True)
    with pytest.raises(ValueError):
        parse_double_general("abc")

    if shutil.which("node"):
        def strip_ts(code):
            code = re.sub(r"^\s*(?:m|s):[^;]+;\s*$", "", code, flags=re.M)
            return re.sub(r":\s*(?:RegExpMatchArray\s*\|\s*null|JavaBigDecimal|ArrayBuffer|DataView|RegExp|(?:bigint|string|number|boolean)\[\]|bigint|number|string|boolean|void)", "", code)
        js = (
            strip_ts(ARKTS_DOUBLE) + "\n" + strip_ts(ARKTS_DECIMAL) + "\n"
            + f"const vals = {json.dumps(vals)}; vals[1] = -0;\n"
            + "console.log(JSON.stringify(vals.map(v => JavaDecimalFormat.format(v, 2, 3, true))));\n"
            + f"const tr = {json.dumps(triples)};\n"
            + "console.log(JSON.stringify(tr.map(t => JavaDouble.text(JavaBigDecimal.toDouble(JavaBigDecimal.strip(JavaBigDecimal.div(JavaBigDecimal.mul(JavaBigDecimal.fromDouble(t[2]), JavaBigDecimal.fromDouble(t[1])), JavaBigDecimal.fromDouble(t[0]), 16)))))));\n"
        )
        (tmp_path / "dec.js").write_text(js, encoding="utf-8")
        lines = subprocess.check_output(["node", str(tmp_path / "dec.js")], text=True).splitlines()
        assert json.loads(lines[0]) == py_fmt
        assert json.loads(lines[1]) == py_rdt


@pytest.mark.parametrize("target,before,after", [
    ("activity", "beforeTextChanged(CharSequence s, int a, int b, int c) {}", "beforeTextChanged(CharSequence s, int a, int b, int c) { MainActivity.this.updateButtons(); }"),
    ("activity", "onCreateOptionsMenu(Menu m) { return true; }", "onCreateOptionsMenu(Menu m) { getMenuInflater().inflate(R.menu.m, m); return true; }"),
    ("activity", "this.fmt.setMinimumFractionDigits(2);", "this.fmt.applyPattern(\"0.00\");"),
    ("activity", "public MainActivity() {", "public MainActivity(int x) {"),
    ("activity", "private final class NumFocusListener implements View.OnFocusChangeListener {", "private final class NumFocusListener implements Runnable {"),
    ("activity", "public NumFocusListener() {}", "int extra = 0; public NumFocusListener() {}"),
    ("activity", "new HashSet()", "null"),
    ("activity", "MathContext.DECIMAL64", "MathContext.DECIMAL128"),
    ("helper", "private final BigDecimal a;", "private BigDecimal a;"),
    ("helper", "public final class RatioCalc {", "public final class RatioCalc extends Object {"),
    ("helper", "public String toString() {", "public BigDecimal unusedHelper() { return this.a; } public String toString() {"),
    ("helper", ".divide(this.a, mc)", ".divide(this.a)"),
    ("layout", '<Space android:layout_width="match_parent" android:layout_height="12dp"/>', '<Space android:onClick="bad" android:layout_width="match_parent" android:layout_height="12dp"/>'),
    ("layout", '<EditText android:id="@+id/in_b" android:layout_row="1" android:layout_column="0" android:inputType="numberDecimal"/>', '<EditText android:id="@+id/in_b" android:layout_row="1" android:layout_column="0" android:inputType="numberDecimal"><requestFocus/></EditText>'),
])
def test_reactive_form_fail_closed_guards(tmp_path, target, before, after):
    act, hlp, lay = ACTIVITY_JAVA, HELPER_JAVA, LAYOUT_XML
    if target == "activity":
        act = act.replace(before, after, 1)
    elif target == "helper":
        hlp = hlp.replace(before, after, 1)
    else:
        lay = lay.replace(before, after, 1)
    ir = make_decoded(tmp_path, activity=act, helper=hlp, layout=lay)
    assert ir["status"] == "blocked", ir
