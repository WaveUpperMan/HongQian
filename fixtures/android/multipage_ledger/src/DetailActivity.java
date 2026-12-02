package org.hongqian.fixture.multipageledger;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;

/** Self-authored second Activity for multi-page explicit Intent + SharedPreferences regression. */
public class DetailActivity extends Activity {
    private static final String STORE = "ledger_prefs";
    private static final String KEY_TITLE = "saved_title";
    private static final String KEY_AMOUNT = "saved_amount";
    private static final String KEY_HAS = "has_saved";

    private String title = "";
    private int amount = 0;
    private boolean vip = false;
    private TextView detailTitle;
    private TextView detailAmount;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.detail);
        detailTitle = (TextView) findViewById(R.id.detail_title);
        detailAmount = (TextView) findViewById(R.id.detail_amount);
        Intent intent = getIntent();
        title = intent.getStringExtra("title");
        amount = intent.getIntExtra("price", 0);
        vip = intent.getBooleanExtra("vip", false);
        detailTitle.setText("Item: " + title);
        refreshAmount();
    }

    public void addTen(View view) {
        amount += 10;
        refreshAmount();
    }

    public void confirmSave(View view) {
        SharedPreferences.Editor editor = getSharedPreferences(STORE, MODE_PRIVATE).edit();
        editor.putString(KEY_TITLE, title);
        editor.putInt(KEY_AMOUNT, amount);
        editor.putBoolean(KEY_HAS, true);
        editor.commit();
        finish();
    }

    public void cancelBack(View view) {
        finish();
    }

    private void refreshAmount() {
        if (vip) {
            detailAmount.setText("Amount=" + amount + " (VIP)");
        } else {
            detailAmount.setText("Amount=" + amount);
        }
    }
}
