package org.hongqian.fixture.unsupported_service;
import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;
import android.widget.EditText;
public class MainActivity extends Activity {
private int count = 7;
private TextView result;
@Override public void onCreate(Bundle state) { super.onCreate(state); setContentView(R.layout.main); result = (TextView)findViewById(R.id.result); result.setText(String.valueOf(count)); }
public void increment(View view) { count = count + 3; result.setText(String.valueOf(count)); }
public void reset(View view) { count = 7; result.setText(String.valueOf(count)); }
}
