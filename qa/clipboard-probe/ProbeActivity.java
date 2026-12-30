package io.github.abr797.pulse.qa.clipboard;

import android.app.Activity;
import android.content.ClipboardManager;
import android.os.Bundle;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/** Disposable QA recipient. No permissions, persistence, network, or raw output. */
public final class ProbeActivity extends Activity {
    private static final String SENTINEL = "QA stale clipboard\nsecond line";
    private EditText field;
    private TextView result;
    private boolean ran;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE,
                             WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        field = new EditText(this);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE
            | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        field.setSingleLine(false);
        field.setSaveEnabled(false);
        field.setImportantForAutofill(EditText.IMPORTANT_FOR_AUTOFILL_NO);
        field.setShowSoftInputOnFocus(false);
        field.setMinLines(3);
        layout.addView(field);
        result = new TextView(this);
        result.setText("QA CLIPBOARD WAITING");
        layout.addView(result);
        setContentView(layout);
        field.requestFocus();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && !ran) {
            ran = true;
            field.post(this::perform);
        }
    }

    private boolean focused() {
        return hasWindowFocus() && field.requestFocus() && field.isFocused();
    }

    private void copySentinel() {
        if (!focused()) throw new IllegalStateException();
        field.setText(SENTINEL);
        field.selectAll();
        if (!field.performContextMenuAction(android.R.id.copy)) throw new IllegalStateException();
        field.setText("");
    }

    private String paste() {
        if (!focused() || field.length() != 0
            || !field.performContextMenuAction(android.R.id.paste)) throw new IllegalStateException();
        String value = field.getText().toString();
        field.setText("");
        if (value.isEmpty()) throw new IllegalStateException();
        return value;
    }

    private void clearClip() {
        if (!focused()) throw new IllegalStateException();
        ClipboardManager manager = getSystemService(ClipboardManager.class);
        manager.clearPrimaryClip();
        if (manager.hasPrimaryClip()) throw new IllegalStateException();
    }

    private void perform() {
        try {
            String mode = getIntent().getStringExtra("mode");
            if ("self-test".equals(mode) || "seed".equals(mode)) {
                copySentinel();
                if (!SENTINEL.equals(paste())) throw new IllegalStateException();
                if ("seed".equals(mode)) {
                    copySentinel();
                    result.setText("QA CLIPBOARD SEEDED");
                } else {
                    clearClip();
                    result.setText("QA CLIPBOARD SELF TEST PASS");
                }
            } else if ("paste".equals(mode)) {
                String value = paste();
                clearClip();
                if (SENTINEL.equals(value)) throw new IllegalStateException();
                byte[] hash = MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8));
                StringBuilder hex = new StringBuilder(64);
                for (byte b : hash) hex.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
                result.setText("QA CLIPBOARD PASTED " + hex);
            } else if ("clear".equals(mode)) {
                field.setText("");
                clearClip();
                result.setText("QA CLIPBOARD CLEARED");
            } else {
                throw new IllegalStateException();
            }
        } catch (Exception error) {
            field.setText("");
            try { clearClip(); } catch (Exception ignored) {}
            result.setText("QA CLIPBOARD FAILED");
        }
    }
}
