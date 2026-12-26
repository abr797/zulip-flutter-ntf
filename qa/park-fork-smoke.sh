#!/usr/bin/env bash
set -euo pipefail
run="$1"
flutter="$2"
qa="$3"
export HOME="$run/home"
export XDG_CONFIG_HOME="$HOME/.config" XDG_CACHE_HOME="$HOME/.cache" XDG_DATA_HOME="$HOME/.local/share"
export TMPDIR="$HOME/tmp" PUB_CACHE="$HOME/pub-cache" GRADLE_USER_HOME="$HOME/gradle"
export ANDROID_USER_HOME="$HOME/.android"
export ANDROID_AVD_HOME="$HOME/avd"
export PATH="$flutter/bin:$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
export CI=true FLUTTER_SUPPRESS_ANALYTICS=true DART_SUPPRESS_ANALYTICS=true
export QA_FIXTURE_PATH="$run/synthetic-fixture.json"
serial=emulator-5556
fixture="$run/zulip/test/qa_fixture_export_test.dart"
emu_pid=''
server_pid=''
cleanup() {
  status=$?
  if [[ -n "$emu_pid" ]]; then
    adb -s "$serial" reverse --remove tcp:18765 >/dev/null 2>&1 || true
    adb -s "$serial" emu kill >/dev/null 2>&1 || true
    kill "$emu_pid" 2>/dev/null || true
  fi
  if [[ -n "$server_pid" ]]; then kill "$server_pid" 2>/dev/null || true; fi
  if [[ -f "$fixture" ]] && cmp -s "$fixture" "$qa/fixture_export_test.dart"; then rm -- "$fixture"; fi
  echo "Disposable device smoke exit=$status"
  exit "$status"
}
trap cleanup EXIT
test ! -e "$fixture"
cp "$qa/fixture_export_test.dart" "$fixture"
(cd "$run/zulip" && flutter test --no-pub test/qa_fixture_export_test.dart)
test -s "$QA_FIXTURE_PATH"
rm -- "$fixture"
test -z "$(git -C "$run/zulip" status --porcelain --untracked-files=all)"
test -e /dev/kvm
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  sudo setfacl -m "u:$(id -un):rw" /dev/kvm
fi
test -r /dev/kvm && test -w /dev/kvm
mkdir -p "$ANDROID_AVD_HOME"
echo no | avdmanager create avd --name ntf-qa-only --package 'system-images;android-35;default;x86_64' --device pixel_2
# An ordinary hardware keyboard keeps the actual form visible without Back.
# Only this freshly created disposable AVD is configured.
config="$ANDROID_AVD_HOME/ntf-qa-only.avd/config.ini"
test -f "$config"
sed -i '/^hw.keyboard=/d' "$config"
printf '\nhw.keyboard=yes\n' >> "$config"
grep -Fx 'hw.keyboard=yes' "$config"
adb devices -l
test -z "$(adb devices | awk '$1=="emulator-5556" {print}')"
emulator -avd ntf-qa-only -port 5556 -no-window -no-snapshot -no-boot-anim -no-audio -gpu swiftshader_indirect -memory 2048 -cores 2 -no-metrics > "$run/emulator.log" 2>&1 &
emu_pid=$!
timeout 240 adb -s "$serial" wait-for-device
timeout 240 bash -c 'until [[ "$(adb -s emulator-5556 shell getprop sys.boot_completed | tr -d "\r")" == 1 ]]; do sleep 3; done'
adb -s "$serial" shell getprop ro.build.version.sdk
adb -s "$serial" shell getprop ro.product.cpu.abi
# Only this freshly created disposable emulator is configured.
adb -s "$serial" shell svc power stayon true
adb -s "$serial" shell settings put system screen_off_timeout 600000
adb -s "$serial" shell input keyevent KEYCODE_WAKEUP
adb -s "$serial" shell wm dismiss-keyguard
adb -s "$serial" shell settings put secure show_ime_with_hard_keyboard 0
test "$(adb -s "$serial" shell settings get secure show_ime_with_hard_keyboard | tr -d '\r')" = 0
echo "Hardware keyboard input configured; no IME Back during login"
adb -s "$serial" shell settings put global window_animation_scale 0
adb -s "$serial" shell settings put global transition_animation_scale 0
adb -s "$serial" shell settings put global animator_duration_scale 0
echo "Disposable screen awake; keyguard dismissed"
packages="$(adb -s "$serial" shell pm list packages com.zulipmobile)"
test -z "$packages"
adb -s "$serial" install "$run/zulip/build/app/outputs/flutter-apk/app-debug.apk"
# Upstream requests notification permission before account login. Baseline
# smoke does not test this permission; grant only this one, not install -g.
# PARK-NTF separately exercises grant/deny through the real permission flow.
adb -s "$serial" shell pm grant com.zulipmobile android.permission.POST_NOTIFICATIONS
echo "Baseline-only POST_NOTIFICATIONS grant on disposable device"
python3 "$qa/synthetic_smoke.py" serve "$QA_FIXTURE_PATH" &
server_pid=$!
adb -s "$serial" reverse tcp:18765 tcp:18765
timeout 15 bash -c 'until curl --noproxy "*" -fsS http://127.0.0.1:18765/api/v1/server_settings >/dev/null 2>&1; do sleep 1; done'
echo "Synthetic realm listening on loopback"
python3 "$qa/synthetic_smoke.py" smoke "$QA_FIXTURE_PATH"
