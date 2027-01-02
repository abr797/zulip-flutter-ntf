#!/usr/bin/env bash
# Disposable hosted runner only. Runs exact prebuilt APKs, never builds or deploys.
set -euo pipefail
umask 077
mode="${6:-signed}"
if [[ "$mode" == stage-b-full ]]; then
  echo 'Full native Stage B BLOCKED: controlled actual audio path and full outer acceptance not ready' >&2
  exit 1
fi
[[ "$mode" == signed || "$mode" == native-preflight || "$mode" == routing-diagnostic ]]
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
port=5560
if [[ "$mode" == native-preflight ]]; then port=5558; fi
serial="emulator-$port"
app=io.github.abr797.pulse
source "$qa/private_audio_child.sh"
source "$qa/native_cleanup.sh"
native_foreground_timeouts
native_private_workspace "$run"
native_local_adb
fixture="$run/zulip/test/qa_managed_fixture_export_test.dart"
[[ ! -e "$fixture" && ! -L "$fixture" ]]
native_empty_adb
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

# Require the canonical empty inventory before KVM/AVD changes. Never
# attach to or send device commands to any pre-existing device.
native_empty_adb
certdir="$run/synthetic-tls"
mkdir -p "$certdir" "$ANDROID_AVD_HOME"
native_private_workspace "$run"
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then sudo setfacl -m "u:$(id -un):rw" /dev/kvm; fi
test -r /dev/kvm && test -w /dev/kvm
emu_pid=''
session_confirmed=false
avd=''
export QA_MANAGED_FIXTURE_PATH="$run/managed-fixture.json"
cleanup() {
  local status=$? cleanup_status=0
  trap - EXIT
  # The disposable emulator's disappearance also removes its reverse
  # mappings. Do not send cleanup commands over a possibly stale serial.
  native_finish_device "$run" "$emu_pid" "$session_confirmed" "$avd" "$port" || cleanup_status=1
  echo "Native QA API $api $mode original_exit=$status cleanup_exit=$cleanup_status"
  if [[ "$status" == 0 && "$cleanup_status" != 0 ]]; then status=1; fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 3' TERM INT
adbq() { adb -s "$serial" "$@"; }
boot() {
  timeout 240 adb -s "$serial" wait-for-device
  native_bound_adb "$emu_pid" "$port"
  timeout 240 bash -c 'until [[ "$(adb -s "$1" shell getprop sys.boot_completed | tr -d "\r")" == 1 ]]; do sleep 3; done' _ "$serial"
  native_pinned_guest "$emu_pid" "$port"
  echo 'Actual pinned disposable API33 stock guest identity and effective locale verified'
}

avd_name="ntf-native-$api-$mode"
for path in "$ANDROID_AVD_HOME/$avd_name.avd" "$ANDROID_AVD_HOME/$avd_name.ini"; do
  [[ ! -e "$path" && ! -L "$path" ]]
done
avd="$avd_name"
echo no | avdmanager create avd --name "$avd" --package "system-images;android-$api;default;x86_64" --device pixel_2
config="$ANDROID_AVD_HOME/$avd.avd/config.ini"
test -f "$config"
sed -i '/^hw.keyboard=/d' "$config"
printf '\nhw.keyboard=yes\n' >> "$config"
args=()
if [[ "$api" == 33 ]]; then args+=(-writable-system); fi
native_empty_adb
native_ports_absent "$port"
setsid emulator -avd "$avd" -port "$port" -no-window -no-snapshot -no-boot-anim -no-audio -gpu swiftshader_indirect -memory 2048 -cores 2 -no-metrics "${args[@]}" > "$run/emulator-native-$api.log" 2>&1 &
emu_pid=$!
native_wait_owned_session "$emu_pid"
session_confirmed=true
boot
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
  native_pinned_guest "$emu_pid" "$port"
  python3 -E -s -B -X "pycache_prefix=$run/stage-b-unused-pycache" "$qa/native_instrumentation.py" "$run" "$qa" "$bridge_python" "$serial"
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
native_pinned_guest "$emu_pid" "$port"
python3 "$qa/sequential_qa.py" "$run" "$qa" "$bridge_python" "$serial" --budget-seconds "$((9300-SECONDS))" "${mode_args[@]}" "${suite_args[@]}"
