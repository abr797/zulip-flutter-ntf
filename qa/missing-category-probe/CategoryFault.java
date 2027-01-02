package io.github.abr797.pulse.qa.missing;

import android.app.Activity;
import android.app.Instrumentation;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.os.Build;
import android.os.Bundle;
import android.os.Process;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Locale;

/** Disposable root API33 instrumentation; never shipped in the product. */
public final class CategoryFault extends Instrumentation {
    private static final String APP = "io.github.abr797.pulse";
    private static final String SIGNER = "edfccfdde2383cbb28b73bda1359fdcf6a9c055b140f6de9ed08f07ebb9afbe6";
    private static final String PROBE = "ntf-qa-missing-category-probe";
    private static final String PEER = "ntf-qa-missing-category-peer";
    private Bundle args;

    @Override public void onCreate(Bundle arguments) {
        args = arguments;
        start();
    }

    private static String digest(byte[] raw) throws Exception {
        StringBuilder result = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(raw)) {
            result.append(String.format(Locale.ROOT, "%02x", b & 255));
        }
        return result.toString();
    }

    private static void require(boolean condition) {
        if (!condition) throw new IllegalStateException("QA fault prerequisite");
    }

    private void runFault(String mode) throws Exception {
        Context target = getTargetContext();
        require(Build.VERSION.SDK_INT == 33 && ("userdebug".equals(Build.TYPE) || "eng".equals(Build.TYPE)));
        require(APP.equals(target.getPackageName()));
        require(target.getApplicationInfo().uid == Process.myUid() && Process.myUid() >= 10000);
        require((target.getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) == 0);
        PackageInfo info = target.getPackageManager().getPackageInfo(APP, PackageManager.GET_SIGNING_CERTIFICATES);
        Signature[] signers = info.signingInfo.getApkContentsSigners();
        require(signers.length == 1 && SIGNER.equals(digest(signers[0].toByteArray())));
        NotificationManager manager = target.getSystemService(NotificationManager.class);
        require(manager != null);
        String category;
        if ("personal".equals(mode)) {
            // Fixed fixture: target account's explicit channel-42 rule. No
            // arbitrary package/category selector or ordinary-category write.
            require(args.size() == 3 && args.containsKey("mode") && args.containsKey("owner") && args.containsKey("category"));
            String owner = args.getString("owner");
            require(owner != null && owner.matches("[0-9a-f]{64}"));
            category = "ntf-message-personal-" + owner + "-"
                + digest((owner + ":42").getBytes(StandardCharsets.US_ASCII));
            require(info.getLongVersionCode() == 276 && category.equals(args.getString("category")));
        } else {
            // Diagnostic only on the already-published predecessor; create
            // two inert, isolated probe channels, not product rules or tones.
            require(info.getLongVersionCode() == 275 && args.size() == 1 && args.containsKey("mode"));
            require("seed-probe".equals(mode) || "delete-probe".equals(mode));
            category = PROBE;
            if ("seed-probe".equals(mode)) {
                require(manager.getNotificationChannel(PROBE) == null && manager.getNotificationChannel(PEER) == null);
                manager.createNotificationChannel(new NotificationChannel(PROBE, "QA fault probe", NotificationManager.IMPORTANCE_DEFAULT));
                manager.createNotificationChannel(new NotificationChannel(PEER, "QA fault peer", NotificationManager.IMPORTANCE_DEFAULT));
                require(manager.getNotificationChannel(PROBE) != null && manager.getNotificationChannel(PEER) != null);
                return;
            }
            require(manager.getNotificationChannel(PEER) != null);
        }
        NotificationChannel before = manager.getNotificationChannel(category);
        require(before != null && category.equals(before.getId()) && before.getImportance() == NotificationManager.IMPORTANCE_DEFAULT);
        manager.deleteNotificationChannel(category);
        require(manager.getNotificationChannel(category) == null);
    }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            String mode = args.getString("mode");
            runFault(mode);
            result.putString("qa_fault", mode);
            result.putString("qa_uid", Integer.toString(Process.myUid()));
            finish(Activity.RESULT_OK, result);
        } catch (Exception failure) {
            // Do not surface package metadata, certificate values or platform
            // exceptions in the public CI log.
            result.putString("qa_fault", "FAILED");
            finish(Activity.RESULT_CANCELED, result);
        }
    }
}
