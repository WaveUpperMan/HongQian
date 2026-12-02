package org.hongqian.fixture.storagenote;

import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.view.View;
import android.widget.EditText;
import android.widget.TextView;

/** Self-authored local-storage regression fixture, not an external application or blind test. */
public class MainActivity extends Activity {
    private static final String STORE = "hq_notes_store";
    private static final String KEY_NOTE = "note";
    private static final String KEY_SAVES = "saves";
    private static final String KEY_FLAG = "has_note";

    private int saves = 0;
    private boolean hasNote = false;
    private String currentNote = "";
    private TextView status;
    private EditText note;
    private SharedPreferences store;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        status = (TextView) findViewById(R.id.status);
        note = (EditText) findViewById(R.id.note);
        store = getSharedPreferences(STORE, MODE_PRIVATE);
        currentNote = store.getString(KEY_NOTE, "");
        saves = store.getInt(KEY_SAVES, 0);
        hasNote = getPreferences(MODE_PRIVATE).getBoolean(KEY_FLAG, false);
        note.setText(currentNote);
        refreshStatus();
    }

    public void onSave(View view) {
        currentNote = note.getText().toString();
        saves++;
        hasNote = true;
        SharedPreferences.Editor editor = store.edit();
        editor.putString(KEY_NOTE, currentNote);
        editor.putInt(KEY_SAVES, saves);
        editor.apply();
        getPreferences(MODE_PRIVATE).edit().putBoolean(KEY_FLAG, true).commit();
        refreshStatus();
    }

    public void onClear(View view) {
        currentNote = "";
        saves = 0;
        hasNote = false;
        SharedPreferences.Editor editor = store.edit();
        editor.remove(KEY_NOTE);
        editor.putInt(KEY_SAVES, 0);
        editor.commit();
        getPreferences(MODE_PRIVATE).edit().clear().apply();
        note.setText("");
        refreshStatus();
    }

    private void refreshStatus() {
        if (hasNote) {
            status.setText("Saved #" + saves + ": " + currentNote);
        } else {
            status.setText("Empty");
        }
    }
}
