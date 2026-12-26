# NTF-01 — HTTPS JSON tracer, evidence and deferred device QA

Historical slice evidence: NTF-03 now owns the production foreground service,
reconnect, cursor and dedup. See [NTF-03](ntf-03-foreground.md) for the current
runtime contract and deferred checks; the original slice evidence below is retained.

Scope: [NTF-01 in the implementation plan](specs/implementation-plan.md#ntf-01--tracer-bullet-прямая-подписка-и-уведомление). The application delta is generated using FORK-01; edit the derived workspace, not `delta/`.

## Implementation choice

Pinned ntfy Android reference: `294b76b6e76b7d8ed249cb9e328670186af7fa27`.
Rather than transplanting the full client/Room/OkHttp service and its reconnect
machinery, the overlay adapts JsonConnection + ApiService.subscribe +
NotificationParser and the priority channels of NotificationService. The one live
HTTPS stream uses platform HttpsURLConnection and the same pinned Gson 2.15.0
as the reference (strict parsing; platform TLS verification, no redirects,
no URL/payload logging). `/{topic}/json?since=none` requests no previous cached
messages; reconnect with a stored cursor and durable dedup belong to NTF-03.
Only message events for the expected topic are presented. Invalid events,
keepalive/open, unknown events, malformed JSON and oversize lines are ignored.
Priority 1/2/3/4/5 maps to Android MIN/LOW/DEFAULT/HIGH/HIGH respectively;
Android has no separate app-controlled MAX importance. No DND bypass.

`NtfReceiver.start(context, baseUrl, topic)` is the Android native activation
seam; it returns a closeable handle, not a connected-state guarantee. In this
slice **only instrumentation starts it** with synthetic data. No production
manual UI, automatic connection, storage, account binding, background service,
click/navigation, new server endpoints or FCM changes. NTF-02/03/04 will add
their own admitted scope. The native notification uses the Zulip app context,
icon and OS permission, not a forged upstream FCM payload. Legacy test
notification has no click intent. `ZulipPlugin` filters this adapter's channel
namespace from the upstream cleanup/FCM model and leaves ordinary entries
unchanged. Apache-2.0 and source attribution are shipped under
`android/app/src/main/assets/ntf/`.

## Focused regression checks

The test `android/app/src/test/java/com/zulip/flutter/ntf/NtfStreamTest.java`
runs on the JVM against a loopback fake HTTPS endpoint. It generates an ephemeral
test certificate, trusts only it within that test process and restores the
default socket factory. It verifies the real request path, streaming before EOF,
title/body/priority, malformed/oversize/keepalive/wrong-topic rejection,
non-replay, redirect/TLS/HTTP rejection and cancellation. No real credentials or
servers. With the pinned Flutter/Android toolchain provisioned, the normal Gradle
focused target is `:app:testDebugUnitTest --tests com.zulip.flutter.ntf.NtfStreamTest`.
Direct javac/JUnit execution is also possible with JDK 17+ and
Gson 2.15.0, JUnit 4.13.2, Hamcrest Core 1.3, using only
`NtfStream.java` and `NtfStreamTest.java`. It needs loopback TCP and a writable
Java temporary directory (for the disposable test keystore).

## PARK-NTF only: native/device acceptance (NOT RUN in NTF-01)

Run after Owner's deferred Android baseline/final package gate, not as an
intermediate build. Use a clean disposable Android device and a synthetic-only
ntfy server/fake with an HTTPS URL whose certificate is trusted by Android.
Do not pass any production URL, topic, credentials or message. No TLS bypass.

1. Reconstruct the exact integrated delta with `scripts/fork.py load` and verify
   the tree. Prepare the Android debug app and instrumentation APK as in the
   pinned QA runbook. Grant ordinary Android notification permission on the test
   installation (API 33+), and ensure notifications are enabled.
2. Run the targeted instrumentation test
   `com.zulip.flutter.ntf.NtfNotificationTest#liveSyntheticMessageIsShownByZulip`
   with runner argument `ntfTestBaseUrl` set to the isolated HTTPS base URL.
   Without this explicit argument the test is skipped, not PASS. For example
   after the APKs are installed, use the actual instrumentation component from
   `adb shell pm list instrumentation`:
   ```sh
   adb shell am instrument -w \
     -e class 'com.zulip.flutter.ntf.NtfNotificationTest#liveSyntheticMessageIsShownByZulip' \
     -e ntfTestBaseUrl "$SYNTHETIC_HTTPS_BASE" \
     "$TEST_INSTRUMENTATION_COMPONENT"
   ```
3. When the synthetic endpoint observes
   `GET /synthetic_ntf_01/json?since=none`, send a live message. For an isolated
   ntfy server:
   ```sh
   curl --fail --silent --show-error \
     -H 'Title: NTF-01 tracer' -H 'Priority: 5' \
     --data 'Synthetic notification' \
     "$SYNTHETIC_HTTPS_BASE/synthetic_ntf_01"
   ```
   The test waits up to 60 seconds and checks the actual app package,
   title/body, priority channel/importance, and no external content intent.
   For a fake JSON endpoint, first send open/keepalive/malformed/nonmatching
   events, then a single message; check that exactly one NTF notification is
   displayed. Repeat under normal denied-permission behavior as part of PARK.
4. Run `com.zulip.flutter.NtfHostIsolationTest#upstreamHostOnlyEnumeratesItsOwnNotificationsAndChannels`
   with notification permission (no network required). The test checks real
   Android notifications/channels remain distinct when enumerated through the
   original Zulip host seam. Verify ordinary Zulip login, messaging, upstream
   notification channel, cleanup and FCM behavior on the isolated realm.
5. Record exact SHA/tree/toolchain/device, commands and exit codes. A skipped
   native test or absence of a built/installed APK is NOT RUN, not PASS.
   NTF-03 must exercise in-flight cancellation/reconnect on an actual Android
   process, including close during connect/blocked read, as well as account-
   scoped notification IDs and dedup. No deployment or release authority.
