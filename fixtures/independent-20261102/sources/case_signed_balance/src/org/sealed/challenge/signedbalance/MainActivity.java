package org.sealed.challenge.signedbalance;
import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;

public class MainActivity extends Activity {
    private int balance = -43;
    private int salt = 17;

    @Override public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.main);
        ((TextView) findViewById(R.id.readout)).setText("Q=" + balance + "; R=" + salt);
    }

    public void foldBalance(View view) {
        balance = (balance * 5 + salt) / 3;
        if (balance < -40) {
            salt = salt % 6 - 9;
        } else {
            salt = salt + 11;
        }
        ((TextView) findViewById(R.id.readout)).setText("Q=" + balance + "; R=" + salt);
    }

    public void invertBalance(View view) {
        balance = 19 - balance;
        if (salt <= 0) {
            salt = salt * -3;
        } else {
            salt = salt - 23;
        }
        ((TextView) findViewById(R.id.readout)).setText("Q=" + balance + "; R=" + salt);
    }
}
