# NTF-04 — account-scoped notification tap

## Contract and design

Uses the optional `click` field carried by ntfy Android's pinned
[NotificationParser](https://github.com/binwiederhier/ntfy-android/blob/294b76b6e76b7d8ed249cb9e328670186af7fa27/app/src/main/java/io/heckel/ntfy/msg/NotificationParser.kt)
(see NTF-NOTICE/Apache-2.0) and the existing narrow-link contract from
[ntfy4zulip c05e585ce24b0ec2f16fa0b130aeedad1dfe4ee8](https://github.com/abr797/ntfy4zulip/commit/c05e585ce24b0ec2f16fa0b130aeedad1dfe4ee8),
tree `26ddac0112e5dbbbba9622c94643594a78311f38`.

- The HTTPS stream retains optional, bounded string click metadata only for
  messages belonging to its trusted subscription. No-click/test/invalid
  metadata does not suppress delivery. Notification priority, title, preview,
  channel namespace, cursor/dedup and enrollment behavior are unchanged.
- `NtfTap` creates an explicit, immutable, one-shot Android PendingIntent to
  the existing MainActivity. Identity is subscription account lifetime and
  ntfy event ID; neither the private click nor topic is in the Android data
  URI. The exported Activity is not a trusted caller: the extra is AES-GCM
  authenticated ciphertext with account/event/purpose-specific AAD, using the
  existing non-exportable enrollment key (no new key or stored tap table).
  Missing key, tamper, malformed envelope or logout fails closed. Native
  validates canonical URI, consumes the extra and passes only authenticated
  click to the existing buffered Pigeon notification tap event. Never dispatch
  arbitrary HTTPS Intent or browser. Keystore/sealing failure leaves a normal
  notification without action.
- Dart resolves the exact managed account scope from the active store, excludes
  accounts undergoing removal and verifies expected HTTPS origin. It parses
  exact channel ID + dot-escaped UTF-8 topic (including empty), complete sorted
  DM membership and positive near message ID into existing Zulip Narrow and
  NotificationOpenPayload. Slug is not used to resolve channel by name. Invalid
  envelope/link/account shows the existing notification-opening error, not
  external navigation. Reuse upstream navigator readiness, home account
  switching, conversation route and same-conversation refresh. A valid but
  unavailable anchor follows existing get-messages nearest/empty chat behavior;
  if a numeric-anchor topic/DM request fails for a managed account, display
  the existing localized network-request explanation instead of the loading
  spinner. This defensive fallback also covers manual numeric-anchor navigation
  on managed accounts, with other accounts unchanged. API URL debug diagnostics
  for the configured realm are redacted; raw click is never logged.
- No second navigator or native/Flutter custom user interface, no new
  dependency, message persistence, manifest permission, bridge or production
  change. Upstream patches are restricted to MainActivity/listener integration,
  notification open, API debug redaction and initial fetch error UI/model;
  existing NTF adapter/test code remains overlay. Keystore decryption on the
  tap path is synchronous; cold-start latency/availability require device QA.

## Source evidence (2026-12-26)

Private main parent `1b37eadbf365b4632c172293dd363550a4de43c8`
(Owner admission; prior NTF-03 derived tree
`1cbc0cbb0bc7fcdf9f5abb7cf82e560780a6f0e1`).
Pinned upstream `92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1`,
verified final derived tree `ddd5dcc8b8c7a195ce866a5d041f343065bf0b24`.

- JVM loopback TLS `NtfStreamTest`: ECJ 3.42.0 Java 17 source/target on
  OpenJDK 21, Gson 2.15.0, JUnit 4.13.2; 15 PASS, exit 0. New parser
  regression initially failed compilation (no click field), then passed; invalid,
  absent, too-long and correct click metadata covered along with NTF-03 replay.
- Direct Java source and JVM/instrumentation test compile against Android API36
  r02 stubs (Android platform classes, JRE standard classes), pinned Flutter
  embedding, Gson, AndroidX monitor and JUnit: exit 0. Generated R IDs and
  MainActivity class stubbed for this Java-only check; Kotlin integration and
  real Android Keystore/PendingIntent execution NOT RUN. No Gradle/APK build.
- Flutter exact `a29b620b741a1f1a5a0e371c87a59d06f4984865`
  (3.50.0-1.0.pre-219), Dart 3.15.0-71.0.dev:
  `flutter pub get --offline --enforce-lockfile`: PASS, exit 0;
  lockfile hosted package SHA256 and exact Git dependency verified.
  `flutter analyze --no-pub`: no issues, exit 0.
  `flutter test --no-pub --reporter expanded
  --dart-define=NTF_ZULIP_ORIGIN=https://zulip.example.invalid
  --dart-define=NTF_BOT_USER_ID=77
  --dart-define=NTF_PUBLIC_URL=https://ntfy.example.invalid
  test/ntf test/notifications/open_test.dart test/model/push_device_test.dart
  test/notifications/receive_test.dart test/notifications/android_display_test.dart
  test/model/message_list_test.dart test/api/core_test.dart
  test/widgets/message_list_test.dart`: exit 0, 557 PASS/1 existing upstream
  skip; 6 new NTF tap tests include parser, stale scope/foreign origin,
  cold-start different account, model request failure and actual warm tap
  error view. Earlier SDK bootstrap lacked trusted proxy CA and a shallow
  version-tag history, and first test native-asset hook failed TLS; recovered
  with configured CA, exact SDK history/tag, verified offline package cache,
  SQLite 3.6.0 artifact SHA256 from its package hook, no TLS bypass.
- `python3 -m unittest discover -s tests -v`: 37 PASS, exit 0.
  `git diff --cached --check` in derived workspace PASS; private diff check
  excluding generated nested unified patch PASS (context space in nested patch
  is intentional). `fork.py save --workspace ABS` and
  `fork.py verify --source ABS` PASS: reconstructed tree equals staged tree.
- Independent Spec and Standards reviewers: initial spoofing, unsafe failure
  fallback, malformed path/logging, test conventions and logout-time async
  dereference fixed; both re-reviews PASS (static). No device runtime claim.
  Actual Android build/lint, Kotlin/Gradle tests, device/Keystore and synthetic
  bridge→ntfy→app E2E NOT RUN per Owner, PARK-FORK then PARK-NTF. No CI,
  production, bridge deployment, signing or release.

## PARK-NTF acceptance (after FLT-01/PARK-FORK)

Use disposable synthetic accounts only, exact integrated SHA and pinned bridge
contract. Execute the NTF-01/02/03 runbooks as well.

1. Run `NtfTapTest` on API 26+ and representative current API with notification
   permission. Confirm immutable distinct account/event PendingIntents,
   authenticated ciphertext per account/event, consuming once, malformed,
   plaintext/tampered/cross-account envelope and key deletion fail closed.
   No click test notification still posts, without a content intent.
2. With two enrolled same-realm accounts and a nonmanaged account, publish
   synthetic bridge channel/topic (Unicode and empty), 1:1 and group DM
   notifications. Tap in foreground, background/locked screen (after unlocking)
   and cold process start; assert correct account, chat and message near
   requested ID. Confirm successive taps to same chat refresh existing route.
   For ordinary nonmanaged accounts exercise stock Zulip push/open unchanged.
3. Exercise no-click, malformed/off-origin, invalid IDs, deleted/inaccessible
   message, network error and logout/relogin (including tap during logout,
   after key removal and stale account lifetime). Expect available chat or
   ordinary explanation/non-actionable notification, no incorrect account or
   browser. Inspect logs/intent data for no click URL, topic, credentials or
   preview disclosure; measure cold-start and foreground response.
4. Execute full integration synthetic Zulip -> bridge -> ntfy -> native
   notification -> Zulip. Validate priority, dedup, OS permission and
   foreground service behavior, ordinary Zulip smoke and updateability.
   No production, signing, release or third-party ntfy app required.
