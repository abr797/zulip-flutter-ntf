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
adb devices -l
test -z "$(adb devices | awk '$1=="emulator-5556" {print}')"
emulator -avd ntf-qa-only -port 5556 -no-window -no-snapshot -no-boot-anim -no-audio -gpu swiftshader_indirect -memory 2048 -cores 2 -no-metrics > "$run/emulator.log" 2>&1 &
emu_pid=$!
timeout 240 adb -s "$serial" wait-for-device
timeout 240 bash -c 'until [[ "$(adb -s emulator-5556 shell getprop sys.boot_completed | tr -d "\r")" == 1 ]]; do sleep 3; done'
adb -s "$serial" shell getprop ro.build.version.sdk
adb -s "$serial" shell getprop ro.product.cpu.abi
adb -s "$serial" shell input keyevent 82
packages="$(adb -s "$serial" shell pm list packages com.zulipmobile)"
test -z "$packages"
adb -s "$serial" install "$run/zulip/build/app/outputs/flutter-apk/app-debug.apk"
python3 "$qa/synthetic_smoke.py" serve "$QA_FIXTURE_PATH" &
server_pid=$!
adb -s "$serial" reverse tcp:18765 tcp:18765
python3 "$qa/synthetic_smoke.py" smoke "$QA_FIXTURE_PATH"
