#!/usr/bin/env bash
# Disposable hosted runner only. Runs exact prebuilt APKs, never builds or deploys.
set -euo pipefail
run="$1"
qa="$2"
bridge_python="$3"
api="$4"
flutter="$5"
[[ "$api" == 33 ]]
export HOME="$run/home"
export XDG_CONFIG_HOME="$HOME/.config" XDG_CACHE_HOME="$HOME/.cache" XDG_DATA_HOME="$HOME/.local/share"
export TMPDIR="$HOME/tmp" PUB_CACHE="$HOME/pub-cache" GRADLE_USER_HOME="$HOME/gradle"
export CI=true FLUTTER_SUPPRESS_ANALYTICS=true DART_SUPPRESS_ANALYTICS=true
export ANDROID_USER_HOME="$HOME/.android" ANDROID_AVD_HOME="$HOME/avd"
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
mode="${6:-signed}"
[[ "$mode" == signed || "$mode" == native-preflight || "$mode" == routing-diagnostic ]]
port=5560
if [[ "$mode" == native-preflight ]]; then port=5558; fi
serial="emulator-$port"
app=io.github.abr797.pulse
apk="$run/zulip/build/app/outputs/flutter-apk/app-release.apk"
if [[ "$mode" == routing-diagnostic ]]; then
  [[ "${QA_ROUTING_DIAGNOSTIC:-}" == true && "${QA_SELECTED_SUITES:-}" == ux-personal-sounds-routing ]]
  apk="$run/zulip/build/app/outputs/flutter-apk/app-debug.apk"
  test -s "$apk"
  test ! -e "$run/configured-apk.sha256"
  test "$(sha256sum "$apk" | cut -d' ' -f1)" = "$(cat "$run/routing-debug.sha256")"
  "$ANDROID_HOME/build-tools/36.0.0/apksigner" verify --print-certs "$apk" > "$run/routing-debug-apksigner.txt"
  test "$(grep -c '^Signer #[0-9]* certificate SHA-256 digest:' "$run/routing-debug-apksigner.txt")" = 1
  grep -Eq '^Signer #1 certificate DN: .*CN=Android Debug(,|$)' "$run/routing-debug-apksigner.txt"
  "$ANDROID_HOME/build-tools/36.0.0/aapt" dump badging "$apk" > "$run/routing-debug-badging.txt"
  grep -q "^package: name='io.github.abr797.pulse'" "$run/routing-debug-badging.txt"
  grep -q '^application-debuggable' "$run/routing-debug-badging.txt"
  grep -q "^native-code:.*'x86_64'" "$run/routing-debug-badging.txt"
  echo 'Verified debug-only APK for routing diagnosis; not signed acceptance'
fi
if [[ "$mode" == signed ]]; then
[[ "${QA_ROUTING_DIAGNOSTIC:-}" != true && ! -e "$run/routing-debug.sha256" ]]
[[ -s "$apk" ]]
# The exact candidate is verified before any installation. This repeats
# only integrity, not assembly, and refuses a debug or substitute APK.
test "$(sha256sum "$apk" | cut -d' ' -f1)" = "$(cat "$run/configured-apk.sha256")"
"$ANDROID_HOME/build-tools/36.0.0/apksigner" verify --print-certs "$apk" > "$run/device-apksigner.txt"
grep -Fxq 'Signer #1 certificate SHA-256 digest: edfccfdde2383cbb28b73bda1359fdcf6a9c055b140f6de9ed08f07ebb9afbe6' "$run/device-apksigner.txt"
fi

certdir="$run/synthetic-tls"
mkdir -p "$certdir" "$ANDROID_AVD_HOME"
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then sudo setfacl -m "u:$(id -un):rw" /dev/kvm; fi
test -r /dev/kvm && test -w /dev/kvm
adb devices -l
[[ -z "$(adb devices | awk -v s="$serial" '$1==s {print}')" ]]
emu_pid=''
fixture="$run/zulip/test/qa_managed_fixture_export_test.dart"
export QA_MANAGED_FIXTURE_PATH="$run/managed-fixture.json"
cleanup() {
  status=$?
  if [[ -f "$fixture" ]] && cmp -s "$fixture" "$qa/managed_fixture_export_test.dart"; then rm -- "$fixture"; fi
  if [[ -n "$emu_pid" ]]; then
    adb -s "$serial" reverse --remove tcp:18766 >/dev/null 2>&1 || true
    adb -s "$serial" reverse --remove tcp:18768 >/dev/null 2>&1 || true
    adb -s "$serial" reverse --remove tcp:18765 >/dev/null 2>&1 || true
    timeout 10 adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$emu_pid" 2>/dev/null || true
    for _ in $(seq 1 10); do
      if ! kill -0 "$emu_pid" 2>/dev/null; then break; fi
      sleep 1
    done
    if kill -0 "$emu_pid" 2>/dev/null; then kill -KILL "$emu_pid" 2>/dev/null || true; fi
    wait "$emu_pid" 2>/dev/null || true
    gone=false
    for _ in $(seq 1 45); do
      if ! devices="$(timeout 5 adb devices)"; then break; fi
      if ! awk -v s="$serial" '$1==s {found=1} END {exit !found}' <<< "$devices"; then gone=true; break; fi
      sleep 1
    done
    if [[ "$gone" != true ]]; then
      echo "Disposable emulator serial disappearance not confirmed" >&2
      status=1
    fi
  fi
  if [[ "$mode" == native-preflight && -n "${avd:-}" ]]; then
    avdmanager delete avd --name "$avd" >/dev/null || status=1
  fi
  echo "Native QA API $api $mode exit=$status"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 3' TERM INT
adbq() { adb -s "$serial" "$@"; }
boot() {
  timeout 240 adb -s "$serial" wait-for-device
  timeout 240 bash -c 'until [[ "$(adb -s "$1" shell getprop sys.boot_completed | tr -d "\r")" == 1 ]]; do sleep 3; done' _ "$serial"
}

avd="ntf-native-$api-$mode"
echo no | avdmanager create avd --name "$avd" --package "system-images;android-$api;default;x86_64" --device pixel_2
config="$ANDROID_AVD_HOME/$avd.avd/config.ini"
test -f "$config"
sed -i '/^hw.keyboard=/d' "$config"
printf '\nhw.keyboard=yes\n' >> "$config"
args=()
if [[ "$api" == 33 ]]; then args+=(-writable-system); fi
emulator -avd "$avd" -port "$port" -no-window -no-snapshot -no-boot-anim -no-audio -gpu swiftshader_indirect -memory 2048 -cores 2 -no-metrics "${args[@]}" > "$run/emulator-native-$api.log" 2>&1 &
emu_pid=$!
boot
adbq shell getprop ro.build.version.sdk
adbq shell getprop ro.product.cpu.abi
if [[ "$api" == 33 ]]; then
  # Only a synthetic disposable system image gets the ephemeral CA. No TLS bypass.
  test -s "$certdir/ca.pem" && test -s "$certdir/server.pem" && test -s "$certdir/server.key"
  openssl verify -CAfile "$certdir/ca.pem" -verify_ip 127.0.0.1 "$certdir/server.pem"
  hash="$(openssl x509 -subject_hash_old -noout -in "$certdir/ca.pem")"
  [[ "$hash" =~ ^[0-9a-f]{8}$ ]]
  bash "$qa/ensure_adb_root.sh" "$serial"; boot
  adbq disable-verity
  adbq reboot; boot
  bash "$qa/ensure_adb_root.sh" "$serial"; boot
  adbq remount
  target="/system/etc/security/cacerts/$hash.0"
  adbq shell test ! -e "$target"
  adbq push "$certdir/ca.pem" "$target"
  adbq shell chmod 644 "$target"
  adbq shell restorecon "$target"
  adbq reboot; boot
  # Reboot can reset adbd root. Establish the existing disposable root scope
  # before installing either reverse mapping or starting any app case.
  [[ "$(adbq shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
  [[ "$(adbq shell getprop ro.build.version.sdk | tr -d '\r')" == 33 ]]
  bash "$qa/ensure_adb_root.sh" "$serial"; boot
  adbq shell test -r "$target"
  adbq reverse tcp:18766 tcp:18766
fi
adbq shell svc power stayon true
adbq shell input keyevent KEYCODE_WAKEUP
adbq shell wm dismiss-keyguard
adbq shell settings put secure show_ime_with_hard_keyboard 0
[[ -z "$(adbq shell pm list packages "$app")" ]]
# The ntfy transport must be inside Custom Zulip, not a separately installed client.
[[ -z "$(adbq shell pm list packages | grep -Ei '^package:.*ntfy' || true)" ]]
echo "No standalone ntfy application installed"
if [[ "$mode" == native-preflight ]]; then
  python3 "$qa/native_instrumentation.py" "$run" "$qa" "$bridge_python" "$serial"
  exit 0
fi
# Official public tagged upstream binary; no official app login or launch.
official="$run/official-zulip-v30.0.275.apk"
test -s "$official"
printf '%s  %s\n' 7690bf1bfdb11cb31a7680c23e3bc2fae971ac9606dd149ed0d40ecc49b2b8af "$official" | sha256sum -c -
"$ANDROID_HOME/build-tools/36.0.0/apksigner" verify --print-certs "$official" > "$run/official-apksigner.txt"
grep -Fxq 'Signer #1 certificate SHA-256 digest: 504d35e9b9694d5e4331e01baca58505b6d2fc9826f98db33345fbb2c25457c6' "$run/official-apksigner.txt"
test "$(grep -c '^Signer #[0-9]* certificate SHA-256 digest:' "$run/official-apksigner.txt")" = 1
"$ANDROID_HOME/build-tools/36.0.0/aapt" dump badging "$official" > "$run/official-badging.txt"
grep -q "^package: name='com.zulipmobile' versionCode='275' versionName='30.0.275'" "$run/official-badging.txt"
grep -q "^native-code:.*'x86_64'" "$run/official-badging.txt"
sha256sum "$official"
adbq install "$official"
adbq shell pm path com.zulipmobile | grep -q '^package:'
echo 'Official upstream APK installed without launching it'

# Exactly one verified app APK is reused. Each QA package gets a fresh
# install and independent synthetic server state on this isolated emulator.
test ! -e "$fixture"
test -s "$QA_MANAGED_FIXTURE_PATH"
echo "Using managed raw API fixture checked before exact APK build"
test -z "$(git -C "$run/zulip" status --porcelain --untracked-files=all)"
adbq reverse tcp:18765 tcp:18765
adbq reverse tcp:18768 tcp:18768
suite_args=()
if [[ -n "${QA_SELECTED_SUITES:-}" ]]; then
  read -r -a selected <<< "$QA_SELECTED_SUITES"
  suite_args=(--suites "${selected[@]}")
fi
mode_args=()
if [[ "$mode" == routing-diagnostic ]]; then mode_args=(--routing-diagnostic); fi
python3 "$qa/sequential_qa.py" "$run" "$qa" "$bridge_python" "$serial" --budget-seconds "$((9300-SECONDS))" "${mode_args[@]}" "${suite_args[@]}"
