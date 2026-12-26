# NTF-03 — Android foreground delivery and reconnect

Contract: [NTF-03](specs/implementation-plan.md#ntf-03--android-foreground-и-устойчивость-delivery).
Owner admitted the next slice after NTF-02. APK, Gradle/lint and Android
device acceptance remain in PARK-NTF after NTF-04, not in this iteration.

## Minimal Android lifecycle

- One non-exported `NtfSubscriberService` for the process, independent of the
  Flutter engine. Only NTF-02's trusted, account-scoped enrollment activates it.
  The foreground notification has its own low-importance `ntf-service` channel
  and app icon/status (connected only when all active streams have accepted
  HTTP 200; otherwise connecting/waiting). It is not a Zulip message
  notification; upstream channel deletion/enumeration excludes it.
- Reuse the `specialUse` foreground type from pinned ntfy Android
  `294b76b6e76b7d8ed249cb9e328670186af7fa27` and the normal Android
  foreground/notification permissions ([Android type requirements](https://developer.android.com/about/versions/14/changes/fgs-types-required),
  [background start restrictions](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start)).
  No secrets or account data in Intent extras, no new Flutter UI, no boot
  receiver, wake lock, periodic worker, FCM, battery-exemption request or
  workaround for Android background-start limits. Activation succeeds only on
  service promotion/receiver start (not on socket connection).
- Existing Flutter startup and resume restore validated accounts without an
  additional enrollment DM. Service stays alive on normal UI detachment and
  when the default network disappears. Last account removal stops the service;
  one account removal cannot affect another. Process-wide serialized native
  host operations prevent a detached engine from racing prune/logout.
  Orphan live accounts are stopped before secure-store enumeration, even when
  storage cleanup fails. A destroyed service cancels promptly and drains
  in-flight checkpoint IO off the Android main thread; a replacement cannot
  race that account's checkpoint, and logout drains before deleting both
  encrypted records and account message notifications.
- START_NOT_STICKY deliberately avoids restarting subscriptions from orphaned
  credentials before Flutter revalidates the account database. Ordinary app
  reopen/start or resume activates again. Android process kill, user Stop,
  force-stop, prolonged Doze/OS network restrictions and denied notification
  permission are not delivery guarantees; the service is not auto-booted.
  Device acceptance must confirm normal background and locked-screen delivery.

## Stream and durable bounded dedup

One HTTPS JSON stream per account, continuing the NTF-01 parser and platform TLS,
no redirects or logs of payload/URL/topic. Adapt the ntfy reference
JsonConnection retry progression (5, 10, 15, 20, 30, 45, 60, capped 120 seconds).
HTTP rejection/short EOF/back-to-back failures use bounded delay, stable streams
reset the delay. Android default-network change cancels the current generation
and wakes the retry wait. HttpsURLConnection cancellation is best effort
(connect timeout 15s, read timeout 90s); no concurrent replacement stream while
a cancelled read is still unwinding and no late delivery from a cancelled
generation. Android-specific blocked-connect/read behaviour remains PARK.

The initial request uses `since=none` (never arbitrary enrollment history).
An accepted stream with valid server HTTP Date establishes a persisted
second-resolution watermark until the first valid event ID; subsequent
requests use the last valid ID. This recovers available ntfy cache even after a
disconnect before the first event; with no valid server Date, there is no
pre-first-event cursor. A Date watermark can overlap the initial connection
second. IDs conform to ntfy's 12 alphanumeric character message-ID contract
(server `eb9d1bc`, model.ValidMessageID/parseSince); time/duration/special
since directives cannot masquerade as an ID. Only the server timestamp or last
validated event ID can enter the since query.

A separate account-scoped Keystore AES-GCM / no-backup AtomicFile checkpoint
stores a subscription-scope digest, the initial watermark and last 128 event
IDs (no previews, message content, URL, token or plaintext cursor). Changing
endpoint/topic starts a fresh scope. An event already in that window is skipped
even if the user dismissed its prior notification, across reconnect or app
restart. Commit checkpoint before display, retry failed persistence without
advancing the event; crash after a durable commit but before the OS post can
miss that notification rather than resurrect a dismissed notification. This
is a bounded best-effort notification transport, not exactly-once messaging:
cache retention/limits, IDs outside the window, storage failures and OS
constraints delimit catch-up. Messages remain in Zulip, not a local queue.
The bridge and click contract are unchanged.

## Checks and QA

Pure JVM loopback TLS test `NtfStreamTest`: original parser/HTTPS tests plus
cache before first event, event cursor and dedup across reconnect/restart,
checkpoint failure before post, network-generation cancellation rejecting a
late event, and nonblocking cancel with a deliberately stalled checkpoint
followed by drained logout. No TLS bypass; ephemeral trusted test certificate.
`NtfAccounts` regression exercises service recovery on app resume using saved
records and checks other-account/logout behavior. Java API36 source compile
checks the new service/host and instrumentation source, not a Gradle build.
Actual evidence on the exact derived tree `1cbc0cbb0bc7fcdf9f5abb7cf82e560780a6f0e1`
from parent private main `65ebc4c4d94f28cd88f9ec275fb68de36c430267`:
- JDK 21.0.13.1 `javac --release 17` / JUnitCore NtfStreamTest: exit 0,
  14 PASS (9 existing + 5 additional reconnect/replay/cancellation regressions).
- Direct Java source compilation with `javac -source 17 -target 17`, official
  API36 r02 android.jar, exact pinned Flutter debug embedding, Gson 2.15.0,
  JUnit and AndroidX monitor: exit 0; generated R IDs only stubbed. Not Gradle,
  not Kotlin compilation, not a runnable APK.
- `python3 -m unittest discover -s tests -v`: exit 0, 37 PASS.
- Exact Flutter `a29b620b741a1f1a5a0e371c87a59d06f4984865`
  (3.50.0-1.0.pre-219), Dart 3.15.0-71.0.dev:
  `flutter pub get --offline --enforce-lockfile`: exit 0, hosted archive
  SHA256 verified against lockfiles; git override resolved exact commit.
  `flutter analyze --no-pub`: exit 0 (no issues).
  `flutter test --no-pub --dart-define=NTF_ZULIP_ORIGIN=https://zulip.example.invalid
  --dart-define=NTF_BOT_USER_ID=77 --dart-define=NTF_PUBLIC_URL=https://ntfy.example.invalid
  test/ntf test/model/push_device_test.dart test/notifications/receive_test.dart
  test/notifications/android_display_test.dart`: exit 0, 79 PASS including
  resume/regression and upstream notification behavior. Initial online pub
  bootstrap timed out and first test native-asset hook failed due to the
  environment TLS trust chain; recovered via exact verified pub cache and
  SQLite 3.6.0 native artifact hash declared by the package, no TLS bypass.
- Independent Standards and Spec reviews: initial concurrency/privacy/cache
  findings repaired, both re-reviews PASS (static); derived diff check PASS.
- FORK load old exact tree, save and independent verify new exact tree PASS.
  Android Gradle/Kotlin compilation, lint, APK and device tests NOT RUN.
  See [roadmap](outcome-first-roadmap.md).

PARK-NTF (disposable device only, final exact integrated SHA):
1. Run existing NTF-01/02 synthetic enrollment and notification tests with
   normal permission. Before enrolling real synthetic accounts, run
   `NtfForegroundTest#foregroundNoticeAndLastAccountRemoval` (runner arg
   `ntfTestBaseUrl` is a synthetic-only TLS-valid endpoint), the
   `NtfSecureStoreTest#encryptedDeliveryCheckpointDoesNotOverwriteEnrollment`
   and extended `NtfHostIsolationTest` (no live service during channel
   isolation test). Check visible app identity, quiet service channel,
   foreground flag, last-account stop, and two-account isolation.
2. Enroll two synthetic accounts and a nonmanaged realm; background app and
   lock screen with default device settings. Publish fresh messages, toggle
   Wi-Fi/mobile/offline, verify status, network recovery and cache IDs
   (including outage before first message); force repeated ID, dismiss then
   replay it, reopen app; verify no duplicate within dedup window.
3. Exercise cancellation during connect, blocked read, and logout while
   receiving; verify no subsequent posts or orphan cursor/secrets. Force storage
   failure, confirm no unsafe post/duplicate and independent account preservation.
   Exercise UI detach/resume and process recreate/User Stop/force-stop; no claim
   of forbidden background start, reopen and restore without DM. Deny/regrant
   notifications and exercise cache expiry; no OS workaround.
4. Full Android build/lint, standard Zulip smoke and final click integration
   in PARK-NTF are required. No APK, production deploy, release/signing,
   bridge changes or new release admission in NTF-03.
