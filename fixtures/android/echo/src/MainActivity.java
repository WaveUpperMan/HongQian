package org.hongqian.fixture.echo;
import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;
import android.widget.EditText;
public class MainActivity extends Activity {
private TextView result;
private EditText input;
@Override public void onCreate(Bundle state) { super.onCreate(state); setContentView(R.layout.main); result = (TextView)findViewById(R.id.result); input = (EditText)findViewById(R.id.input); }
public void echo(View view) { result.setText("Hello, " + input.getText().toString()); }
}
