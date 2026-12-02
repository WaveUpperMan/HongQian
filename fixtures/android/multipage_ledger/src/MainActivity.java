package org.hongqian.fixture.multipageledger;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.view.View;
import android.widget.EditText;
import android.widget.TextView;

/** Self-authored multi-page regression fixture, not an external application or blind test. */
public class MainActivity extends Activity {
    private static final String STORE = "ledger_prefs";
    private static final String KEY_TITLE = "saved_title";
    private static final String KEY_AMOUNT = "saved_amount";
    private static final String KEY_HAS = "has_saved";

    private TextView summary;
    private EditText itemName;
    private EditText itemPrice;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        summary = (TextView) findViewById(R.id.summary);
        itemName = (EditText) findViewById(R.id.item_name);
        itemPrice = (EditText) findViewById(R.id.item_price);
        refreshSummary();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshSummary();
    }

    public void openDetail(View view) {
        try {
            int price = Integer.parseInt(itemPrice.getText().toString());
            String title = itemName.getText().toString();
            Intent intent = new Intent(this, DetailActivity.class);
            intent.putExtra("title", title);
            intent.putExtra("price", price);
            intent.putExtra("vip", price >= 50);
            startActivity(intent);
        } catch (Exception ignored) {
            summary.setText("Invalid price");
        }
    }

    public void resetStore(View view) {
        getSharedPreferences(STORE, MODE_PRIVATE).edit().clear().commit();
        refreshSummary();
    }

    private void refreshSummary() {
        SharedPreferences prefs = getSharedPreferences(STORE, MODE_PRIVATE);
        if (prefs.getBoolean(KEY_HAS, false)) {
            summary.setText(prefs.getString(KEY_TITLE, "") + "=" + prefs.getInt(KEY_AMOUNT, 0));
        } else {
            summary.setText("No record");
        }
    }
}
