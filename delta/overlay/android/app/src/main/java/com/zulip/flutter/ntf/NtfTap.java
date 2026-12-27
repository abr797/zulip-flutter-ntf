package com.zulip.flutter.ntf;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import com.zulip.flutter.MainActivity;

/** Reuse the normal Zulip notification tap stream; never launch the click URL. */
public final class NtfTap {
    static final String CLICK_EXTRA = "com.zulip.flutter.ntf.CLICK";

    private NtfTap() {}

    static PendingIntent contentIntent(Context context, String account, String eventId, String click) {
        if (!NtfSecureStore.validKey(account) || !NtfStream.validId(eventId)
            || click == null || click.isEmpty() || click.length() > NtfStream.MAX_CLICK_LENGTH) {
            return null;
        }
        // Intent identity is the account lifetime + event ID (not extras); keep
        // the potentially private Zulip link out of Android's intent data/logs.
        final byte[] sealed;
        try {
            sealed = new NtfSecureStore(context).sealTap(account, eventId, click);
        } catch (Exception ignored) {
            // Preserve notification delivery when a key is gone/unavailable.
            return null;
        }
        Uri data = dataUrl(account, eventId);
        Intent intent = new Intent(Intent.ACTION_VIEW, data, context, MainActivity.class)
            .putExtra(CLICK_EXTRA, sealed)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(context, 0, intent,
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_ONE_SHOT | PendingIntent.FLAG_CANCEL_CURRENT);
    }

    private static Uri dataUrl(String account, String eventId) {
        return new Uri.Builder().scheme("zulip").authority("notification")
            .appendPath("ntf").appendPath(account).appendPath(eventId).build();
    }

    /** Called only by the existing listener for zulip://notification intents. */
    public static boolean owns(@Nullable Uri data) {
        return data != null && !data.getPathSegments().isEmpty()
            && "ntf".equals(data.getPathSegments().get(0));
    }

    /** Convert the extra to the existing Pigeon event's internal data URL. */
    @Nullable public static Uri eventUrl(@NonNull Context context, @NonNull Intent intent) {
        Uri data = intent.getData();
        if (!owns(data) || !"zulip".equals(data.getScheme())
            || !"notification".equals(data.getAuthority())
            || data.getEncodedQuery() != null || data.getEncodedFragment() != null) {
            return null;
        }
        var segments = data.getPathSegments();
        if (segments.size() != 3 || !NtfSecureStore.validKey(segments.get(1))
            || !NtfStream.validId(segments.get(2))) {
            return null;
        }
        Uri canonical = dataUrl(segments.get(1), segments.get(2));
        if (!canonical.equals(data)) return null;
        final String click;
        try {
            byte[] sealed = intent.getByteArrayExtra(CLICK_EXTRA);
            // Consume once, including if configureFlutterEngine is called again.
            intent.removeExtra(CLICK_EXTRA);
            click = new NtfSecureStore(context).openTap(segments.get(1), segments.get(2), sealed);
        } catch (Exception ignored) {
            // Malformed extras on the exported activity are not trusted input.
            return null;
        }
        if (click == null || click.isEmpty() || click.length() > NtfStream.MAX_CLICK_LENGTH) {
            return null;
        }
        return canonical.buildUpon().appendQueryParameter("click", click).build();
    }
}
