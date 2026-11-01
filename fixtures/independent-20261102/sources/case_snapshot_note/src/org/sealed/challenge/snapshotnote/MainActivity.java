package org.sealed.challenge.snapshotnote;
import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.EditText;
import android.widget.TextView;

public class MainActivity extends Activity {
    private int revision = 2;
    private String memo = "draft";

    @Override public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.main);
        ((TextView) findViewById(R.id.result)).setText("Saved: " + memo);
    }

    public void captureNote(View view) {
        revision = revision + 1;
        if (revision % 2 == 0) {
            memo = "Box(" + ((EditText) findViewById(R.id.message)).getText().toString() + ")";
        } else {
            memo = "Slip[" + ((EditText) findViewById(R.id.message)).getText().toString() + "]";
        }
        ((TextView) findViewById(R.id.result)).setText(memo + " @" + revision);
    }

    public void replayNote(View view) {
        if (revision >= 4) {
            ((TextView) findViewById(R.id.result)).setText("Saved: " + memo);
        } else {
            ((TextView) findViewById(R.id.result)).setText("Early: " + memo);
        }
    }
}
