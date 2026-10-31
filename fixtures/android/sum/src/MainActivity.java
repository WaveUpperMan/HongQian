package org.hongqian.fixture.sum;
import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;
import android.widget.EditText;
public class MainActivity extends Activity {
private TextView result;
private EditText left;
private EditText right;
@Override public void onCreate(Bundle state) { super.onCreate(state); setContentView(R.layout.main); result = (TextView)findViewById(R.id.result); left = (EditText)findViewById(R.id.left); right = (EditText)findViewById(R.id.right); }
public void add(View view) { result.setText(String.valueOf(Integer.parseInt(left.getText().toString()) + Integer.parseInt(right.getText().toString()))); }
}
