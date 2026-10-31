package org.hongqian.fixture.counter_variant;
import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;
import android.widget.EditText;
public class MainActivity extends Activity {
private int count = 12;
private TextView result;
@Override public void onCreate(Bundle state) { super.onCreate(state); setContentView(R.layout.main); result = (TextView)findViewById(R.id.result); result.setText(String.valueOf(count)); }
public void increment(View view) { count = count + -2; result.setText(String.valueOf(count)); }
public void reset(View view) { count = 12; result.setText(String.valueOf(count)); }
}
