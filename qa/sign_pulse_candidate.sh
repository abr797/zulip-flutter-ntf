#!/usr/bin/env bash
# Release QA candidate only. Called AFTER exact source/toolchain and lint/JVM gates.
# No uploads, cache writes or release operations; no debug fallback.
set +x
set -euo pipefail
# Actual hosted native-repeat controls failed (#28, #31). No environment
# flag, manifest registration or synthetic test can lift this hold.
# Remove only via a separate reviewed change with real output-path evidence
# and all other pre-sign prerequisites; never pass signing secrets meanwhile.
unset PULSE_KEYSTORE_B64 PULSE_KEYSTORE_PASSWORD
echo "Permanent signing BLOCKED: actual audio-output repeatability proof absent" >&2
exit 1
umask 077
qa="$(dirname "$(realpath "$0")")"
export LC_ALL=C
run="$(realpath "$1")"
flutter="$(realpath "$2")/bin/flutter"
workspace="$run/zulip"
apk="$workspace/build/app/outputs/flutter-apk/app-release.apk"
props="$workspace/android/release-keystore.properties"
fingerprint=edfccfdde2383cbb28b73bda1359fdcf6a9c055b140f6de9ed08f07ebb9afbe6
test -x "$flutter"
test -d "$run/home"
# A debug-only diagnostic cannot satisfy the signed-candidate preconditions.
[[ "${QA_ROUTING_DIAGNOSTIC:-}" != true ]]
test ! -e "$run/routing-debug.sha256"
test ! -e "$workspace/build/app/outputs/flutter-apk/app-debug.apk"
test "$(git -C "$workspace" rev-parse HEAD^{tree})" = "${QA_EXPECTED_TREE:?Missing reviewed tree}"
test -z "$(git -C "$workspace" status --porcelain --untracked-files=all)"
test ! -e "$props"
test ! -e "$apk"
# Incomplete mandatory registration (including physical audio) or missing
# actual independent predecessor fault evidence blocks the permanent key.
env -u PULSE_KEYSTORE_B64 -u PULSE_KEYSTORE_PASSWORD PYTHONPATH="$(dirname "$(realpath "$0")")" python3 - "$run" <<'PY_GATE'
import sys
from pathlib import Path
from sequential_qa import acceptance_registry
from stage_b_manifest import validate_registry
from missing_category_probe import probe_evidence, require_predecessor
import os
validate_registry(acceptance_registry())
run=Path(sys.argv[1])
require_predecessor(run,Path(os.environ['ANDROID_HOME']))
probe_evidence(run)
PY_GATE
: "${PULSE_KEYSTORE_B64:?Missing approved signing secret}"
: "${PULSE_KEYSTORE_PASSWORD:?Missing approved signing secret}"
[[ "$PULSE_KEYSTORE_PASSWORD" =~ ^[0-9a-f]{64}$ ]]
secret_dir="$(mktemp -d "$run/.sign.XXXXXXXX")"
cleanup() {
  rm -f -- "$props"
  rm -rf -- "$secret_dir"
}
trap cleanup EXIT
trap 'exit 3' TERM INT
printf '%s' "$PULSE_KEYSTORE_B64" | base64 --decode > "$secret_dir/pulse.p12"
printf '%s' "$PULSE_KEYSTORE_PASSWORD" > "$secret_dir/pass"
unset PULSE_KEYSTORE_B64 PULSE_KEYSTORE_PASSWORD
test -s "$secret_dir/pulse.p12"
actual="$("$JAVA_HOME/bin/keytool" -list -v -storetype PKCS12 -keystore "$secret_dir/pulse.p12" -storepass:file "$secret_dir/pass" -alias pulse | awk '/^[[:space:]]*SHA256:/{gsub(":","",$2); print tolower($2)}')"
[[ "$actual" == "$fingerprint" ]]
printf 'storeFile=%s\nstorePassword=%s\nkeyAlias=pulse\nkeyPassword=%s\n' \
  "$secret_dir/pulse.p12" "$(cat "$secret_dir/pass")" "$(cat "$secret_dir/pass")" > "$props"
export HOME="$run/home" PUB_CACHE="$run/home/pub-cache" GRADLE_USER_HOME="$run/home/gradle"
export XDG_CONFIG_HOME="$HOME/.config" XDG_CACHE_HOME="$HOME/.cache" XDG_DATA_HOME="$HOME/.local/share"
export TMPDIR="$HOME/tmp" TMP="$HOME/tmp" TEMP="$HOME/tmp" ANDROID_USER_HOME="$HOME/.android"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export JAVA_TOOL_OPTIONS="-Djava.io.tmpdir=\"$TMPDIR\" -Duser.home=\"$HOME\""
export PATH="$(dirname "$flutter"):$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"
export CI=true FLUTTER_SUPPRESS_ANALYTICS=true DART_SUPPRESS_ANALYTICS=true
cd "$workspace"
# The upstream flag requires the release key. Never assemble without it.
ORG_GRADLE_PROJECT_signed=true "$flutter" build apk --release --no-pub --build-number=276 --build-name=30.0.276
test -s "$apk"
apksigner="$ANDROID_HOME/build-tools/36.0.0/apksigner"
"$apksigner" verify --verbose --print-certs "$apk" > "$run/apksigner.txt"
grep -Fxq "Signer #1 certificate SHA-256 digest: $fingerprint" "$run/apksigner.txt"
test "$(grep -c '^Signer #[0-9]* certificate SHA-256 digest:' "$run/apksigner.txt")" = 1
"$ANDROID_HOME/build-tools/36.0.0/aapt" dump badging "$apk" > "$run/apk-badging.txt"
grep -q "^package: name='io.github.abr797.pulse' versionCode='276' versionName='30.0.276'" "$run/apk-badging.txt"
grep -Fxq "application-label:'pulse'" "$run/apk-badging.txt"
grep -Fxq "sdkVersion:'26'" "$run/apk-badging.txt"
if grep -q '^application-debuggable' "$run/apk-badging.txt"; then echo 'Debuggable APK rejected'; exit 1; fi
grep -q "^native-code:.*'arm64-v8a'" "$run/apk-badging.txt"
grep -q "^native-code:.*'x86_64'" "$run/apk-badging.txt"
# Partial known-canary scan only; unknown-sensitive/decoded-content and
# approved-origin audit remains a separate mandatory gate. No secret output.
python3 -IB - "$qa" "$apk" "$secret_dir" "$run" "$workspace" "$(dirname "$(dirname "$flutter")")" "$HOME" "${GITHUB_WORKSPACE:?Missing build root}" "${RUNNER_TEMP:?Missing runner root}" > "$run/known-canary.sha256" <<'PY'
import pathlib, sys
sys.path.insert(0, sys.argv[1])
from archive_canary_audit import audit_known_canaries, ArchiveAuditBlocked
apk, secret = map(pathlib.Path, sys.argv[2:4])
try:
    result = audit_known_canaries(apk, (secret/'pulse.p12').read_bytes(),
                                   (secret/'pass').read_text(encoding='ascii'), sys.argv[4:])
except (OSError, UnicodeError, ArchiveAuditBlocked):
    raise SystemExit('APK known-canary scan BLOCKED') from None
print(result['sha256'])
PY
echo 'APK known-canary/ZIP integrity scan only; complete sensitive-content audit NOT RUN'

cleanup
trap - EXIT
test -z "$(git status --porcelain --untracked-files=all)"
sha256sum "$apk" | awk '{print $1}' > "$run/configured-apk.sha256"
cmp -s "$run/known-canary.sha256" "$run/configured-apk.sha256"
cat "$run/configured-apk.sha256"
cat "$run/apksigner.txt"
sed -n '1,15p' "$run/apk-badging.txt"
echo 'Verified release candidate (Android QA NOT RUN by signing helper)'
