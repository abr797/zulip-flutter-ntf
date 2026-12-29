# PARK-NTF-UNI / REL-01 — non-runnable preparation (2026-12-28)

This staging branch is deliberately **not an execution or release candidate**. No trigger change, no device run, no publication. The existing park-ntf.yml/configured_runner still target the historical fixed debug QA and must not be executed against these scripts.

- Exact product/main: cbda49c87a7b4a637ecd56d63bfa5eec466a7081 (docs-only signing/publication approval); derived tree 2da91b5b75f99fe2adfc6dd69fb158708885f494; bridge c05e585ce24b0ec2f16fa0b130aeedad1dfe4ee8. Prior #18 20/20 is historical fixed-config evidence only.
- Two synthetic HTTPS realms on separate ports, Generic bot IDs 77/88, distinct ntfy URL paths; actual pinned bridge fixture. Existing SystemUI/cleanup cases adapted to pulse application ID and signed release APK, additional catalog cases with authenticated directory and events, actual attempted-POST counter, event acknowledgement. Local 64/64 existing targeted Python harness tests, Python compilation and shell syntax/diff-check PASS. New wire fixture export/preflights and actual device cases NOT RUN; independent spec/engineering review identified residual ordinary FCM and signed-build gaps, no acceptance claimed.
- sign_pulse_candidate.sh is an unexecuted helper proposal: exact tree, upstream release signing flag, expected public signer, package/ABI/version/minSDK/nondebuggable, digest and archive secret/fixture canary test; secret material is temporary and no APK publication. It must be invoked only after verified pinned toolchain/Flutter/FORK/lint/JVM preflight. Review and test helper before using secrets.
- Required next: authorize GitHub CLI (existing connector cannot write Actions Secrets); set PULSE_KEYSTORE_B64 and PULSE_KEYSTORE_PASSWORD with secure stdin, verify only names, never expose values. Private owner backup created; use same key, never regenerate.
- Complete and independently review exact signed-release workflow (remove old fixed defines, preserve dependency-cache preflight, exact toolchain, no competing run, release lint/JVM and actual tests before one signed assembly, all device gates, final fingerprint/digest/clean source). Add dynamic legacy/E2EE FCM routing and registration tests, catalog ordinary fallback proof, revocation of pre-existing notice and encrypted record checks, co-installation/upgrade compatibility. Use all required suites; adjust device budget for new scope. Live FCM must be accurately reported as NOT RUN if no nonproduction means.
- Never release automatically from this prep branch. After all mandatory observed PASS and exact candidate evidence, release only the verified pulse.apk via public GitHub Releases. No production changes, no interim/debug/failing APK or secret artifacts.

- Remaining review note: add valid cross-realm click on receiving account 101 using account 102 URL/anchor, in addition to old same-realm negative participant test. Current wire fixture always returns complete history; do not claim device history-pagination coverage.

## 2026-12-28 — reviewed release runner successor

GitHub Secrets initialized by authorized owner CLI, values not read back or logged; recovery key unchanged. Exact accepted product main 676b4f6c8e0b397bf009fcd9d2e63ba1eb71a09b (same product derived tree). This successor replaces the old fixed-config workflow: actual project/FORK/Flutter (including legacy/E2EE dynamic FCM policy tests), real Flutter-exported two-realm bridge wire, release lint/JVM gates before one signed APK, historical public dependency cache reused because the dependency graph is unchanged. No production service/Google Play. Actual cold background Firebase receiver probe uses a synthetic data broadcast on the isolated already-rooted emulator, with actual new process, fresh receiver/background service evidence and ordinary positive controls; it is **not live external Firebase delivery**. Signed release suite covers all prior mandatory taps/recovery plus catalog rejection/replacement/cached outage, valid cross-realm negative click, actual co-install/shared login link chooser and same-signer reinstall retention. Official upstream v30.0.275 APK downloaded as trusted public GitHub release asset, size 82253173, SHA256 7690bf1bfdb11cb31a7680c23e3bc2fae971ac9606dd149ed0d40ecc49b2b8af, embedded v2 signing cert SHA256 504d35e9b9694d5e4331e01baca58505b6d2fc9826f98db33345fbb2c25457c6; runner verifies digest, cryptographic signature, package, version and ABI before installing; never launches official app or uses a real account. Publication isolated into a separate write-token job, only after ALL actual mandatory gates and exact digest pass. No prior pulse release exists for cross-version migration; live external FCM/SSO and Owner phone smoke remain NOT RUN.

Current local evidence: 38/38 project + 64/64 existing QA harness tests PASS, Python/shell/YAML/diff checks. Actual new Flutter policy, wire, Android and signing gates await hosted runner. The prep branch previously preserved above has no active workflow; successor is to be fast-forwarded to the existing isolated QA branch only after independent review and no active run. No claim of release candidate PASS.


## 2026-12-28 — #19 failure / #20 exact successor

#19 full Flutter 3912 PASS, 5 FAIL, 14 SKIP; signing, release lint/JVM and Android NOT RUN. Test-only correction on main `f20eda602a9798b3abc3439834bf2cc7192f2eca`, derived `d8a1f0de166e802f54072caef9a785ee0a5abd8b`: native suspension order, fake lifetime reset, complete Android redaction and original iOS detail. Independently reviewed Spec and Standards static PASS. No runtime source, signing, bridge, toolchain or dependency graph change. Local 38 project and 64 QA harness tests PASS, exact round-trip. Repin all candidate and release target gates only; no altered test exclusions, requirements, publication or signer. #20 must execute the full gates with same public caches; prior Flutter/Android acceptance not assumed.

## 2026-12-28 — #20 release configuration failure / #21 correction

Exact #20 (52306895534) Flutter analyze PASS, 3918 tests PASS / 14 SKIP (zero FAIL), four actual dynamic legacy/E2EE policy tests PASS; managed wire and public cache restored. Release lint failed before APK at Java compilation because generated registrant still references test-only IntegrationTestPlugin and PatrolPlugin. Pinned Flutter a29b620b741a1f1a5a0e371c87a59d06f4984865 `flutter_command.dart:1194-1199,1257-1265` only regenerates platform tooling when shouldRunPub; `flutter_plugins.dart:1482-1499` removes development-only plugins in release mode. Drop `--no-pub` only on release `--config-only` (not assembly), retain lock-enforced pub get, require unchanged dependency inputs and actual generated registrant with no two dev plugins before Gradle. No hand editing Java or test dependencies. Exact product pin, bridge, source and SDK unchanged; reuse #20 full Flutter/policy evidence explicitly and check unchanged fixture/policy source against #20 QA commit; regenerate actual fixture/TLS/wire for this fresh device runner. Release lint/JVM, one signed candidate, mandatory 29 device suites and digest/publication gates all unchanged and still required. Historical evidence is not a new local Flutter PASS. No intermediate APK or signing credential change.

## 2026-12-28 — #21 release lint PASS / #22 JVM target correction

Run #21 (52309161996) actual filtered release registrant/unchanged lock and `:app:lintRelease` exit 0. `:app:testReleaseUnitTest` task not found; no JVM assertion executed. The existing pinned app Gradle JVM target `:app:testDebugUnitTest` actually executed in #18 (52148098184, job 161252400800); both current Java test suites are under common `android/app/src/test` (15 NtfStreamTest and 1 NtfEnrollmentRecordTest tests, no release-specific source set). Run normal debug config-only then entire actual unfiltered JVM task, require both XML reports and exactly 15+1 executed with zero skips/errors/failures. No debug APK. Regenerate actual filtered release config and lock check, rerun release lint because generated mode switched in same runner before one signed release APK. Exact product main/tree/toolchain/bridge and historical #20 Flutter evidence unchanged; no signer change, no gate bypass or competition. No claim of actual new JVM/Android PASS until runner executes.


## Run #23 targeted initial account chooser diagnosis

#22 (52310847671) installed the exact signed release APK, lint and 16/16 JVM PASS. 0/29 Android PASS, 7 FAIL, 22 BLOCKED. Actual UI showed the pinned menu realm header as android.widget.ImageView with QA Managed label, not the previously expected android.view.View. Both synthetic realms have this display name. Select only a unique exact app header with valid nonnegative bounds, accept both observed accessibility classes, and require a real chooser after tapping. The first existing positive-channel suite exercises initial two-account enrollment; if the shared initial chooser transition is blocked, remaining suites are BLOCKED without repetitive reinstall. Any independent case failure after that transition still permits subsequent suites on the same APK. No scenario or acceptance removed.

Exact product main, derived tree, Flutter SDK, bridge, release-signing helper and test fixture/policy inputs unchanged. Reuse actual #22 native lint/JVM results on restored verified public cache; regenerate release configuration, validate lock/registrant and Gradle/JDK pins, freshly export/check wire fixture. A cache miss repeats native gates before storing dependency cache. No debug APK. Full 29 actual Android PASS still required for public delivery; NOT RUN until actual workflow evidence.


## Run #24 residual diagnostics before final same-candidate confirmation

Actual #23 (52326302362, job 161833613960) signed build and 21/29 device cases PASS; eight FAIL. The shared chooser, all positive navigation, cold process/activity/FCM, dedup, logout/relogin, recovery, permission, locked, audit, four catalog rejection cases, catalog outage and reinstall passed. Six actionable negative failures used the older single body tap with no scoped click/auto-cancel evidence; reuse the #23 proven stable row + group expansion + exact key interaction + actual expected UI, preserving post-tap negative anchor/no-read and safe foreground assertions. The no-cache case demanded an event cursor before any event was delivered (pinned NtfDelivery correctly starts with a server timestamp); deliberately deliver a seed event then disconnect, drop an uncached event, verify actual reconnect with that exact synthetic seed cursor, then receive the fresh sentinel. The catalog replacement reached stream revocation and removed old notice, but encrypted-file observation could mistake exec-out cat error output for ciphertext. Independently test file presence using clean adb shell exit, read via non-PTY shell with remote status and stderr, confirm changed enrollment ciphertext and absent checkpoint including AtomicFile artifacts; safe boolean diagnostics only. Product defect not confirmed until device evidence. No product/source or signer change.

Eight previous failures run first with fresh installs on one signed candidate, continuing independent diagnostics. The other 21 #23 PASS are not blindly repeated if any targeted check fails; their current candidate statuses are NOT RUN, historical evidence retained. All eight PASS unlock final confirmation of 21 on the same exact new APK digest because #23's failed disposable candidate was not retained. All 29 actual current-candidate PASS still required for upload/publication; no release bypass. Exact source/toolchain/test evidence and public cache reuse unchanged.

## PRODUCT-02 / PARK-UX-02 — 2026-12-29 (draft, NOT RUN)

This preparation is deliberately isolated from the historical live QA ref.
**Do not push the live QA ref** until independent QA scope review and Owner
approval. The workflow fails before checkout/build while `QA_SCOPE_READY=false`.
No APK, Action, upload, publication or production access was performed.

- Approved source main: `3f4875f732e6b9b68805d74293fd426165e43dd6`;
  exact derived tree `dfe01f36a04113998b6ba1487486be7e5cb3fc21`.
- Pin upstream/toolchain, retain audited public dependency-cache keys; run fresh
  Flutter analysis/full tests/legacy policy, native JVM tests and release lint
  on the new tree irrespective of cache hit. Bridge tests run fresh at pinned
  `25fe40cf515d351ab1a03bdba50843450e91238d`. Historical run #24 is evidence
  for the published predecessor, not the new candidate.
- Candidate versionCode 276 / versionName 30.0.276 is a proposed QA-only build
  setting. Preserve application ID, permanent signer, minimum Android version.
  Verify published 275 APK hash/signer, enroll both isolated accounts on it,
  perform real same-signer 275→276 install without clearing data, verify retained
  subscriptions and official-app coexistence. Observe actual SystemUI title and
  connected → waiting → connected over controlled synthetic HTTPS stream loss.
  These device assertions are not yet executed.
- Remove artifact upload and automatic release entirely. Candidate digest is
  evidence only; runner storage is ephemeral. A later release needs separately
  admitted exact-passing candidate retention or fresh build and re-test.
- Existing PRODUCT-01 device cases remain available; choose impact-based
  regression scope before admission. Missing explicit PRODUCT-02 Android
  cases: title-only search incl. body negative; DM/group and topic pins,
  forward send/cancel, personal message pins and persistence/account isolation;
  status route, local test notification, sanitized clipboard diagnostics,
  blocked permission/categories and OS sound settings. Native instrumentation,
  physical sound/DND, SSO/external FCM and Owner phone remain NOT RUN.
  Do not claim full PARK or release readiness from this draft.

## PRODUCT-02 execution scope — 2026-12-29 (awaiting exact-run evidence)

The Owner's continuation authorizes this PARK only, not publication. One signed
candidate, same verified digest for all device cases. Against reviewed source
`3f4875f732e6b9b68805d74293fd426165e43dd6` / tree
`dfe01f36a04113998b6ba1487486be7e5cb3fc21`; later main is docs only.
Full Flutter model/widget tests, native JVM/lint and exact synthetic TLS
preflight are mandatory fresh gates; no build if they fail. Android-only host
UIAutomator checks do not modify app source or create a second app APK.

| Outcome | New signed-device seam | Fresh full Flutter regression complements |
|---|---|---|
| SEARCH-02 | Channel + topic name, real routing, body-only negative | Cache races, case/Unicode/empty, all incomplete/failure/retry/access cases |
| NAV-03 | 1:1/group pin, restart, other realm, logout/relogin, unpin | Canonical identity, ordering, write failures and coordinated cleanup |
| NAV-04 | Topic pin via actual Topics page, restart and removal | Delete/rename/move, denied access, durable stale references |
| MSG-01 | Cancel, actual explicit Send to DM and topic, refused raw GET, server verifies exact synthetic account/recipient | Permission revalidation, private/group content, draft and queue cases |
| MSG-03 | Pin, restart, other realm, unpin | 0/1/10/11, header/list/anchors, deleted or inaccessible content, account cleanup |
| NTF-UX-01 | Actual selected-account disconnect/resume, Android permission, same notification row/title/service state on upgrade | Worker state and route lifetime |
| NTF-UX-02 | Actual OS priority-3 test notification, no bridge publish, permission denied, blocked category and restart | Unique IDs, no tap route, permission/category propagation |
| NTF-UX-03 | On-screen allowlisted report + user copy/paste into local search | Full sanitizer, secret canaries, route/clipboard lifetime |
| NTF-UX-04 | Actual Android settings for default priority, change category and verify after restart | All five category IDs and no reset, fallback and native JVM |

Mandatory current scope: 4 new UX cases + 17 changed-boundary old regressions
(`DEFAULT_SUITES` in sequential_qa.py), including real upgrade, normal
channel/DM/group/Unicode/empty, cold process/activity, logout/recovery/permission,
dedup/audit/cold FCM and wrong-account/deleted/inaccessible navigation.
The other 12 historical #24 cases are NOT RUN on this candidate by default:
payload absent/wrong/malformed/cross-realm parser, locked background, no-cache
enrollment and six bot-catalog lifecycle cases. Their production implementation
was unchanged by PRODUCT-02; prior #24 evidence stays scoped to old APK and
fresh source/bridge regressions cover unchanged contracts; they remain runnable
if new evidence indicates a regression. No synthetic evidence is a substitute
for external FCM/SSO, native instrumented test APK, physical sound/DND or Owner
phone checks; all remain NOT RUN absent actual execution. Runtime status is
not inferred from implemented scripts. A budget interruption is NOT RUN and
fails the current mandatory scope. No APK upload/release.

Independent review corrections: observe exact account-scoped channel vs topic
API narrows and numeric pinned-message anchor; distinguish message bubble from
pin preview; actual 101 logout with all three pin types and 102 isolation;
exact quoted Markdown/source/destination validated by the TLS fixture and
acknowledged through actual synthetic message events (not fabricated success).
Complete report schema/clipboard comparison and all synthetic audit canaries;
actual priority-3 and priority-2 records before/after category block, correct
channel importance/restart, explicit OS permission denial and no local notice.
Case-specific runtime budgets reserve 300 seconds for setup/cleanup; a case
that cannot start remains NOT RUN. The finite hosted job budget cannot
guarantee all cases finish; no acceptance if they do not.

The old trigger is still isolated until execution admission; the source tree
has not changed. The host checks assert user-visible behavior and exact local
wire; full current Flutter tests cover edge-case permutations not repeated
through slow Android UI (in particular 10/11 message caps and inaccessible
references). No extra debug or instrumentation APK is assembled; native
instrumentation is NOT RUN, JVM/lint and actual OS synthetic UI boundaries
are separate evidence.


## Repeat synthetic QA after run #25 — 2026-12-29

Owner admitted remediation and repeat QA, no release. #25 failed release lint
(3 errors, first SyntheticAccessor in NtfDelivery.java:234). The corrected source
is `59b080325ed2b6c6cdfe2df72185d91e0bfd57ae` / derived tree
`7588542a7f4f4ed732801381e23a394ad17db2ed`, not the original pin.
The prior exact reviewed device matrix, caches, signing identity, version
275→276 and non-publication restrictions are unchanged. Fresh gate failures
report rule IDs and file/line from the SARIF when available, never upload it.
No APK/signing/device execution unless all mandatory fresh gates pass.

## Repeat after run #26 UX locator failures (2026-12-29)

Exact source/derived tree remain `59b080325ed2b6c6cdfe2df72185d91e0bfd57ae` /
`7588542a7f4f4ed732801381e23a394ad17db2ed`. Run #26 completed all fresh
gates and permanent signing; SHA-256 `4a053a9a120b789b8f97afb1e6d3247d982bd5f6c5370b2d32dd33e5ddc30222`.
Seventeen mandatory regression cases (including reinstall/real upgrade) PASS;
four UX suites failed at the same Channels search edit-field observation.
The exact Flutter widget semantics probe shows selected Channels tab,
home-page-title/content IDs and one text field with name label, empty value;
pinned Android engine uses setText(value) and setHintText(label/hint), which
UIAutomator may omit. This explains the symptom, but actual Android cause
still needs the retest. Use a scoped unique in-panel enabled non-password
EditText, not broad label guessing. Preserve all goal assertions. On failure,
only structural counts/flags are logged, no raw UI text/dumps.

The next exact signed candidate is separately integrity-checked; if its digest
equals run #26, execute the four failed UX suites only and retain the seventeen
prior PASS on identical bytes. Otherwise require all 21 cases on the new
candidate and defer the 17 regression cases unless all four UX checks pass.
No change to the app source, signer, application ID, release gates, caches,
or upload/publication. No APK reuse from inaccessible runner storage.

## Repeat after run #27 search result and clipboard QA failures

Run #27 passed the exact preflight, fresh gates and permanent signing on the
same source/tree; APK SHA-256 `5010fc9347828e8a51e60d5235571a27e9d0133357f2ae9d930f82b65f977596`
differed from #26. Four UX suites reached steps beyond the corrected search
field locator but failed (channel result, topic result twice, complete pasted
report). The 17 regressions were deferred, all 12 historical cases NOT RUN.
No publication; reuse #26 evidence only on its exact digest as before.

Pinned Flutter widget probes demonstrate that the search query and actionable
result both expose the same name; topic result merges topic and channel labels.
The old exact-text query is ambiguous on the equivalent Android XML fixture.
Observe focus and actual query value, then tap only a unique enabled clickable
non-editable result inside the identified panel, with the exact parent channel
for topic rows; keep authenticated route and content checks.
The probe also shows that the dedicated paste key does not paste, whereas the
ordinary text-selection Paste button does; the single-line field removes LF.
Verify the entire LF-removed copied report exactly against the allowlisted
on-screen value and canaries; clear the local field and observe it empty.
No direct clipboard reads, no private text/logs, no source changes or reduced
acceptance criteria. Actual Android retest is mandatory.

## Repeat after run #28 viewport, pin header and OS category observations

Run #28 (52583080694) passed all fresh gates, 4002 Flutter tests (14 skipped)
and permanent signing on the same source/tree. Its SHA-256
`bf016eece06067aae30320e1480547a6fe3d7dc9421d0f0205c11400d629edf8`
differs from #26. DM and group pin suite PASS; three UX suites FAIL at:
the rendered channel body after the authenticated channel narrow; the pin
header tooltip after pinning the actual message; and the Android default
category title after tapping the pulse priority row. Notification connection,
local test, real priority 3/2 delivery and full copied diagnostic report
passed before the latter stop. 17 mandatory regressions deferred, 12 historical
cases NOT RUN, no publication.

Two exact-source Flutter probes pass: the account-specific channel marker
is initially outside the visible viewport and becomes visible on ordinary
scroll; the pin header exposes preview plus count as its actionable semantic
label, with the longer title separately in a tooltip. Use at most three
ordinary scrolls of the unique confirmed feed and still require the same
body; require a unique enabled actionable preview with count 1, tap it and
observe the actual pin sheet title and the existing navigation/action outcomes.
The Android category failure's cause is not yet confirmed on device; verify
the actual resumed activity resolved for the OS category-settings action,
reject ambiguous or wrong-priority screens, tap only the unique label-associated
master switch after validating checked/enabled state. Require exactly priority
3 to become blocked and every other category to remain unchanged, using only
unique live pulse-owned OS preference records (lazy absent categories distinct
from unknown/ambiguous; reject malformed and duplicate records). Retain the real blocked-default/low-delivery
and permission/restart checks. On failed observations log only structural
counts, flags and fixed known labels, not raw dumps or arbitrary text.

Keep the exact #26 digest rule rather than introducing a third reuse path:
the next candidate may differ, and generic observation diagnostics changed
for all UX cases. No product code, workflow, signing, source pin, or release
changes. Android retest is mandatory; #28 is not PARK acceptance.

## Repeat after run #29 incorrect channel posting fixture and transient copy confirmation

Run #29 (52591012293) passed all fresh gates, Flutter 4002 PASS/14 SKIP and
permanent signing on the unchanged exact source/tree. Signed candidate SHA-256
`c1c442f70838002fddd53bd882988ed50ef3ddb845329cf244597f43dd47a16e` differs
from #26. SEARCH-02/NAV-04 navigation and NAV-03 DM pins PASS. Message actions
observed the pin header, restart/isolation, numeric anchor, cancellation and
explicit authenticated DM forwarding/event acknowledgement; FAIL selecting
qa-channel. Notifications observed selected-account disconnect/reconnect,
actual local test and real priority 3/2 delivery, live scoped channel states
and a valid on-screen report; FAIL waiting for "Report copied". The remaining
17 mandatory cases deferred, 12 historical NOT RUN, no final all-gates digest
step or publication. OS category setting selection was not reached this run.

Confirmed fixture defect: the exported channel had a nameless posting group
containing the unrelated default eg.selfUser, not synthetic accounts 101/102.
The actual pinned Flutter forwarding list correctly filters channels the
selected user cannot post to. Added exporter assertions against the parsed
stream and subscription permissions: RED reproduced wrong member; GREEN with
the two explicit synthetic members. Actual pinned widget probe using original
and corrected exported snapshots confirms old target hidden, corrected target
visible with actionable label `qa-channel\n1`, tap selects channel 42. Do not
bypass the product permission check or alter production access. Keep the exact
channel selection, assert the specific topic dialog, explicit composer/send
and authenticated wire/acknowledgement outcomes.

Pinned diagnostics widget probe: the real Copy report action shows "Report
copied", then after six seconds the transient Snackbar disappears while the
report and captured complete clipboard value remain unchanged. Mandatory
Android evidence is an actual user tap on the unique enabled copy button
with an allowlisted report, refreshed valid full report and actual normal
Paste toolbar result equal to its entire LF-removed projection; the transient
feedback is observational only, any visible explicit error fails. Preserve
redaction canaries, clear the local search field, no direct clipboard APIs,
untrusted values or new logging. Each workflow launches a fresh disposable
emulator; no earlier case copies a diagnostics report. Test fixtures cover
missing transient feedback, fresh report vs stale/truncated paste, explicit
error and absent/ambiguous disabled copy action. No change to product code.
Actual Android retest is mandatory; the exact reason for the missing snackbar
on #29 remains unconfirmed on the device.

Because the shared synthetic fixture changed, #26's prior regression evidence
cannot substitute for the complete current fixture matrix even if the APK
digest matches. Require all 21 cases fresh, four UX first and 17 deferred
unless all four PASS, retaining exact APK integrity/signature enforcement.
The scope, public dependency caches, source/tree pins, signing, no-upload
and release restrictions remain unchanged. No new APK build by Developer.

## Repeat after run #30 foreground observation

Run #30 (52599306940) passed fresh dependencies/tooling, lint, Flutter
4002 PASS/14 SKIP, build, permanent signing and predecessor/co-install gates.
Candidate SHA-256 `fc47fe4b696c6943d97a860a9bc92e7c8936abb0b1acc99567be1800efc4d959`.
All three navigation/DM/message-actions UX cases PASS (including actual
DM and topic forwarding, refusal, pin anchor/restart and isolation).
Notification UX FAIL only at the category screen observation after actual
disconnect/reconnect, local test, real p3/p2 and full copied/pasted report
passed. Structural log: resolved_active=false, category_name_visible=true,
wrong_category=false, switches=1, ambiguous=false, ready=true. No toggle
was attempted; category block/restart/permission and 17 subsequent
mandatory cases NOT RUN, 12 historical NOT RUN, no all-gates digest/publication.

The set of resumed task records does not identify which input window is
focused. The exact device reason for the mismatch is not proved.
Replace set equality with the unique actual WindowManager mCurrentFocus
component, normalized against the same resolved OS category action
(Android 13 Settings manifest declares ChannelPanelActivity, separate
from AppNotificationSettingsActivity). No guessed component aliases or
fallback to arbitrary Settings windows. Require the existing category
identity/control constraints, exact p3-only importance transition and
preserved app notification permission; use the actual focused window
also for returning from Settings. Regressions simulate the recorded
selector failure with correct focus and mixed resumed records, and reject
wrong, unknown or conflicting focus, wrong category and invalid controls.
No raw window dump logged. Device evidence is still required.

Because the fixture/QA selector changed and signed bytes may differ,
retain the complete fresh 21-case matrix (four UX first, then 17),
permanent signer, exact source pins, and no-publication restrictions.
Product source and workflow unchanged.

## Repeat after run #31: prove the category outcome, not the component alias

Run #31 (52608696344), job 162793000455: fresh gates, Flutter 4002
PASS/14 SKIP, release lint, build/permanent signer and predecessor/co-install
preconditions PASS. Signed candidate SHA-256
`01f8b3ab671a39d6f5e94efd996a6795f4052822f726b9ce2de4360a9ce1fbf9`.
Navigation, DM pins, and message actions PASS again (real DM/topic forward,
refusal and pin/restart/unpin). Notifications reached actual local test,
selected-account disconnect/reconnect, real p3/p2 and complete report projection pasted in local search, then
failed on the component equality: resolved_focused=false, focus_known=true,
focused_settings=true, category_name_visible=true, wrong_category=false,
switches=1, ambiguous=false, ready=true. Three PASS, one FAIL, 17 deferred
and 12 historical NOT RUN. No switch tapped; category block/restart/denial
and final digest step NOT RUN. No release.

Root of this observed QA failure: component equality is false despite
focused Android Settings, exact visible category name and the unique
label-associated control. The precise platform component mismatch is
not captured. Remove the unrelated package-manager component comparison
rather than guess another Activity alias. Require known unique Settings
input focus, exact default category name or its exact category-qualified
master label (unlabeled generic master alone fails), no other priority
labels, and the same unique enabled checked label-associated master.
Category identity is finally established by the actual user tap causing
exactly the p3-only importance transition and retaining global permission;
app-wide or wrong-priority changes cannot pass. The isolated action,
scoped live OS-state parser, permission check, actual blocked default
delivery, priority-2 delivery, restart and permission denial remain
mandatory. New offline regression exercises real selector with correct
category under another component, rejects titleless generic master,
wrong/mixed categories, invalid focus, disabled/ambiguous controls; tests
the actual action seam with simulated OS state changes, including unchanged,
wrong/multiple categories and global permission denial. No raw dumps; failed state transition logs only the five safe
priority values before/after (or no observed state).
Device behavior after the toggle is still unverified.

Avoid spending another 14 minutes repeating the three already-proved UX
cases if the remaining notification UX still fails: on admitted repeat
only, run it first, defer all other 20 until it passes; then the remaining
three UX and 17 regressions (latter gated by all four UX). All 21 still
must pass on the same freshly signed candidate; never reuse #31 evidence
as a PASS for different bytes. Default non-gated execution remains
independent. Exact source/tree, signing, public dependency caches and
no-upload/no-publication controls unchanged.

## Repeat after run #32: isolated settled permission denial

Run #32 (52617763025), job 162824177118: fresh gates incl. Flutter 4002
PASS/14 SKIP, lint, permanent signer/build and verified predecessor/co-install
preconditions PASS. Signed SHA-256
`790067c0bc94103283d43aa910a31a3d5a89a8bbfbcb9bc716dd8308e05cb522`.
Notifications first confirmed actual selected-account connection recovery,
local test, real p3/p2 and full report paste; then **actual user-selected
default category blocked, all other message category states and app
permission preserved**. Actual blocked p3/test, surviving p2 delivery,
category persistence after restart and blocked-test UI passed (execution
reached the separate app permission check). Finally real pm revoke verified
granted=false, am start and Inbox observation timed out, UI diagnostic had
zero app/Settings/SystemUI nodes. Exact device cause (permission prompt,
launch/task race or UIAutomator idle/root failure) unconfirmed; no conclusion
of product or runner defect from zero nodes alone. 0 PASS / 1 FAIL / 20
deferred NOT RUN, 12 historical NOT RUN, final digest step skipped, no
publication. Earlier successes are historical, not new exact candidate PASS.

Pinned upstream `lib/notifications/receive.dart` calls requestPermission
at each process start, and revocation may terminate the process. For this
isolated UX check, simulate an already-settled repeated Android denial
(USER_SET/USER_FIXED, as documented by Android runtime permissions
inspection) using pm revoke plus permission flags, confirm actual false
grant and both flags before and after the same proven force-stop/start
path, and again after real UI interaction. This exercises the requested
denied-state UI, not the first user-facing request dialog. Require actual
Inbox, settings denial label, actionable Test notification, exact refusal
feedback, no new test ID, and still-denied OS state. Restore original
user flags and verify regrant in finally. The existing actual initial
grant dialog and separate baseline ordinary revoke/regrant delivery
suite remain unchanged. No source changes and no production or real
phone permission changes. RED on no Inbox in the synthetic restart fixture;
GREEN, negative missing flags/grant, regrant during launch/test, missing
Inbox/feedback and unexpected test notice. Failure-only UI diagnostics
now include safe UI dump status and focused-app/controller booleans
if zero nodes, plus safe am-start status/activity flags after restart
failure; permission mismatch logs only grant/USER_SET/USER_FIXED booleans.

The sole unresolved notifications UX remains first. If it passes, run the
remaining three UX and seventeen changed-boundary regressions; all 21 fresh
on the same newly signed candidate remain mandatory. No altered workflow,
source/tree pins, signer, public dependency caches or release controls;
actual denied-state Android outcome still requires retest.
