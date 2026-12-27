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
port=5558
if [[ "$api" == 33 ]]; then port=5560; fi
serial="emulator-$port"
app=com.zulipmobile
apk="$run/zulip/build/app/outputs/flutter-apk/app-debug.apk"
mapfile -t test_apks < <(find "$run/zulip/build/app/outputs/apk/androidTest/debug" -maxdepth 1 -name '*.apk' -type f)
[[ -s "$apk" && "${#test_apks[@]}" == 1 ]]
certdir="$run/synthetic-tls"
mkdir -p "$certdir" "$ANDROID_AVD_HOME"
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then sudo setfacl -m "u:$(id -un):rw" /dev/kvm; fi
test -r /dev/kvm && test -w /dev/kvm
adb devices -l
[[ -z "$(adb devices | awk -v s="$serial" '$1==s {print}')" ]]
emu_pid='' server_pid='' tracer_pid=''
fixture="$run/zulip/test/qa_managed_fixture_export_test.dart"
export QA_MANAGED_FIXTURE_PATH="$run/managed-fixture.json"
cleanup() {
  status=$?
  for pid in "$tracer_pid" "$server_pid"; do if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi; done
  if [[ -f "$fixture" ]] && cmp -s "$fixture" "$qa/managed_fixture_export_test.dart"; then rm -- "$fixture"; fi
  if [[ -n "$emu_pid" ]]; then
    adb -s "$serial" reverse --remove tcp:18766 >/dev/null 2>&1 || true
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
  echo "Native QA API $api exit=$status"
  exit "$status"
}
trap cleanup EXIT
adbq() { adb -s "$serial" "$@"; }
boot() {
  timeout 240 adb -s "$serial" wait-for-device
  timeout 240 bash -c 'until [[ "$(adb -s "$1" shell getprop sys.boot_completed | tr -d "\r")" == 1 ]]; do sleep 3; done' _ "$serial"
}

echo no | avdmanager create avd --name "ntf-native-$api" --package "system-images;android-$api;default;x86_64" --device pixel_2
config="$ANDROID_AVD_HOME/ntf-native-$api.avd/config.ini"
test -f "$config"
sed -i '/^hw.keyboard=/d' "$config"
printf '\nhw.keyboard=yes\n' >> "$config"
args=()
if [[ "$api" == 33 ]]; then args+=(-writable-system); fi
emulator -avd "ntf-native-$api" -port "$port" -no-window -no-snapshot -no-boot-anim -no-audio -gpu swiftshader_indirect -memory 2048 -cores 2 -no-metrics "${args[@]}" > "$run/emulator-native-$api.log" 2>&1 &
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
  adbq shell test -r "$target"
  python3 "$qa/native_ntfy.py" "$certdir/server.pem" "$certdir/server.key" > "$run/native-ntfy.log" 2>&1 &
  server_pid=$!
  adbq reverse tcp:18766 tcp:18766
  timeout 15 bash -c 'until grep -Fq "Synthetic TLS endpoint ready" "$1"; do sleep 1; done' _ "$run/native-ntfy.log"
fi
adbq shell svc power stayon true
adbq shell input keyevent KEYCODE_WAKEUP
adbq shell wm dismiss-keyguard
adbq shell settings put secure show_ime_with_hard_keyboard 0
[[ -z "$(adbq shell pm list packages "$app")" ]]
# The ntfy transport must be inside Custom Zulip, not a separately installed client.
[[ -z "$(adbq shell pm list packages | grep -Ei '^package:.*ntfy' || true)" ]]
echo "No standalone ntfy application installed"
# Standard APK installation, only explicit notification permission granted.
adbq install "$apk"
adbq install -t "${test_apks[0]}"
adbq shell pm grant "$app" android.permission.POST_NOTIFICATIONS
mapfile -t components < <(adbq shell pm list instrumentation | tr -d '\r' | sed -n "s/^instrumentation:\([^ ]*\) (target=$app)$/\1/p")
[[ "${#components[@]}" == 1 ]]
component="${components[0]}"
run_tests() {
  local classes="$1" expected="$2" suffix="$3"; shift 3
  local report="$run/instrument-$api-$suffix.txt"
  adbq shell am instrument -w -r -e class "$classes" -e clearPackageData false "$@" "$component" | tr -d '\r' | tee "$report" || return 1
  # adb can exit zero even when tests fail, skip, or crash.
  grep -Eq "^OK \($expected tests?\)" "$report" || return 1
  [[ "$(grep -c '^INSTRUMENTATION_STATUS_CODE: 0$' "$report")" == "$expected" ]] || return 1
  if grep -Eq 'INSTRUMENTATION_STATUS_CODE: -|FAILURES|INSTRUMENTATION_FAILED|Process crashed' "$report"; then return 1; fi
}
# Prior exact API33 secure/tap/isolation (6) and live notification tracer (1)
# passed in run 52100877617. Focus on the outstanding foreground test.
if [[ "$api" == 33 ]]; then
  foreground_result=0
  run_tests 'com.zulip.flutter.ntf.NtfForegroundTest' 1 foreground -e ntfTestBaseUrl https://127.0.0.1:18766 &
  tracer_pid=$!
  while kill -0 "$tracer_pid" 2>/dev/null; do
    python3 "$qa/foreground_probe.py" --serial "$serial"
    sleep 1
  done
  if ! wait "$tracer_pid"; then
    foreground_result=1
    echo "Native foreground test FAIL; continue independent managed E2E, retaining failure"
  fi
  tracer_pid=''
  cat "$run/native-ntfy.log"
  kill "$server_pid"; wait "$server_pid" || true; server_pid=''
  # Same emulator, same APK; clear only the synthetic app data from native QA.
  adbq shell pm clear "$app"
  adbq shell pm revoke "$app" android.permission.POST_NOTIFICATIONS
  adbq shell pm clear-permission-flags "$app" android.permission.POST_NOTIFICATIONS user-set user-fixed
  test ! -e "$fixture"
  test -s "$QA_MANAGED_FIXTURE_PATH"
  echo "Using managed raw API fixture checked before exact APK build"
  test -z "$(git -C "$run/zulip" status --porcelain --untracked-files=all)"
  "$bridge_python" "$qa/managed_server.py" "$QA_MANAGED_FIXTURE_PATH" "$certdir/ca.pem" "$certdir/server.pem" "$certdir/server.key" > "$run/managed-server.log" 2>&1 &
  server_pid=$!
  adbq reverse tcp:18765 tcp:18765
  timeout 30 bash -c 'until grep -Fq "Managed synthetic fixture ready" "$1"; do sleep 1; done' _ "$run/managed-server.log"
  python3 "$qa/managed_smoke.py" "$QA_MANAGED_FIXTURE_PATH" "$qa/synthetic_smoke.py" --serial "$serial"
  cat "$run/managed-server.log"
  [[ "$foreground_result" == 0 ]] || exit 1
fi
