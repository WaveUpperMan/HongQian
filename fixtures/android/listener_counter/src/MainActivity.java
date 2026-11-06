package org.hongqian.fixture.listenercounter;

import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

/** Self-authored regression fixture, not an external application or blind test. */
public class MainActivity extends Activity {
    private int count = 7;
    private TextView result;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        result = (TextView) findViewById(R.id.result);
        final EditText amount = (EditText) findViewById(R.id.amount);
        Button add = (Button) findViewById(R.id.add);
        Button reset = (Button) findViewById(R.id.reset);
        result.setText("Count=" + count);
        add.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View clicked) {
                MainActivity.this.count += Integer.parseInt(amount.getText().toString());
                MainActivity.this.result.setText("Count=" + MainActivity.this.count + ":" + amount.getText().toString());
            }
        });
        reset.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View clicked) {
                MainActivity.this.count = 7;
                MainActivity.this.result.setText("Count=" + MainActivity.this.count + ":" + amount.getText().toString());
            }
        });
    }
}
