#!/usr/bin/env bash
# Called only by predecessor_audio_device.sh in a disposable hosted job.
# No fixture, APK download/install, app test, writable-system, or signing.
set -euo pipefail
umask 077
: "${RUNNER_TEMP:?}" "${ANDROID_HOME:?}" "${QA_AUDIO_ROOT:?}"
[[ "${CI:-}" == true && "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" == refs/heads/qa/ntf-ux05-20261230 ]]
[[ "${QEMU_AUDIO_DRV:-}" == pa && "${PULSE_SINK:-}" == ntf_qa_audio && -S "$QA_AUDIO_ROOT/native" ]]
[[ "${DISPLAY:-}" =~ ^:[0-9]+(\.[0-9]+)?$ && -f "${XAUTHORITY:-}" && -O "$XAUTHORITY" ]]
echo '[BACKEND] isolated authenticated Xvfb display configured'
qa="$(cd "$(dirname "$0")" && pwd)"
source "$qa/private_audio_child.sh"
run="$(mktemp -d "$RUNNER_TEMP/ntf-audio-backend.XXXXXX")"
export HOME="$run/home" XDG_CONFIG_HOME="$run/home/.config" XDG_CACHE_HOME="$run/home/.cache" XDG_DATA_HOME="$run/home/.local/share"
export ANDROID_USER_HOME="$HOME/.android" ANDROID_AVD_HOME="$HOME/avd" TMPDIR="$HOME/tmp"
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
if [[ "${QA_AUDIO_PREVIEW_REPEAT:-}" == 1 ]]; then
  # The private wrapper owns the outer timeout process group. Keep nested
  # timeout children in that same group for bounded signal/cleanup fallback.
  timeout() { command timeout --foreground "$@"; }
fi
# Explicit old-QEMU PA options feed its own context construction, not a
# changed backend, new socket, weakened authentication or host injection.
export QEMU_PA_SERVER="$PULSE_SERVER" QEMU_PA_SINK="$PULSE_SINK"
mkdir -p "$ANDROID_AVD_HOME" "$TMPDIR"
port=5560
serial=emulator-$port
avd=ntf-audio-backend-probe
emu_pid=''
created=false
log="$run/emulator.log"
# Output only a bounded audio-related subset on this fresh, non-app environment.
summary() {
  python3 - "$1" "$run" "$QA_AUDIO_ROOT" "$ANDROID_HOME" <<'PY'
import re,sys
from pathlib import Path
path=Path(sys.argv[1])
if path.is_file():
    critical=[]; hints=[]
    for line in path.read_text(errors='replace').splitlines():
        for i,root in enumerate(sys.argv[2:]):line=line.replace(root,f'<isolated-path-{i}>')
        # Never log environment/cookie contents, raw process dumps or commands with sensitive fields.
        if re.search(r'(?i)cookie|password|token|secret|authorization|environment|https?://',line):continue
        if re.search(r'(?i)could not init.+audio driver|failed to initialize PA context|pa_context_|wrong context state|\bReason:|connection refused|access denied|authentication timeout',line):
            if len(critical)<30:critical.append(line[:240])
        elif re.search(r'(?i)audio (?:driver|backend|device)|\baudio(?:dev|out|in|driver)\b|pulse(?:audio|_server)?|\balsa\b|\bsound device\b|shared librar|\baudio:|(?:^|\s)-audio|hw\.audio|\bPA (?:context|server)\b',line):
            if len(hints)<40:hints.append(line[:240])
    for line in critical:print('[BACKEND-ERROR]',line)
    for line in hints:print('[BACKEND-LOG]',line)
    print('[BACKEND-LOG] selected_errors=',len(critical),'selected_hints=',len(hints))
PY
}
cleanup() {
  status=$?
  cleanup_status=0
  trap - EXIT
  if [[ -n "$emu_pid" ]]; then
    timeout -k 2s 10 adb -s "$serial" emu kill >/dev/null 2>&1 || true
    if audio_child_active "$emu_pid"; then kill "$emu_pid" 2>/dev/null || true; fi
    for _ in $(seq 1 10); do kill -0 "$emu_pid" 2>/dev/null || break; sleep 1; done
    if audio_child_active "$emu_pid"; then
      kill -KILL "$emu_pid" 2>/dev/null || true
      cleanup_status=1
      for _ in $(seq 1 5); do kill -0 "$emu_pid" 2>/dev/null || break; sleep 1; done
    fi
    if ! kill -0 "$emu_pid" 2>/dev/null; then wait "$emu_pid" 2>/dev/null || true; else cleanup_status=1; fi
    gone=false
    for _ in $(seq 1 15); do
      if ! devices="$(timeout -k 2s 3 adb devices)"; then break; fi
      # Exact canonical empty inventory, not merely a missing serial or error.
      if [[ "${devices//$'\r'/}" == "List of devices attached" ]]; then gone=true; break; fi
      sleep 1
    done
    if [[ "$gone" != true ]] || kill -0 "$emu_pid" 2>/dev/null; then cleanup_status=1; fi
    echo "[BACKEND] disposable serial absent and canonical empty inventory=$gone"
  fi
  summary "$log" || cleanup_status=1
  if [[ "$created" == true ]]; then
    timeout -k 3s 30 avdmanager delete avd --name "$avd" >/dev/null || cleanup_status=1
    [[ ! -e "$ANDROID_AVD_HOME/$avd.avd" ]] || cleanup_status=1
  fi
  rm -rf -- "$run" || cleanup_status=1
  [[ ! -e "$run" ]] || cleanup_status=1
  if [[ "${QA_AUDIO_PREVIEW_REPEAT:-}" == 1 && "$cleanup_status" == 0 ]]; then
    # Private handoff to independent alternative server wrapper, no artifact.
    printf 'CLEAN\n' > "$QA_AUDIO_ROOT/backend-cleanup" || cleanup_status=1
  fi
  echo "[BACKEND] disposable backend probe original_exit=$status cleanup_exit=$cleanup_status"
  if [[ "$cleanup_status" != 0 ]]; then status=1; fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 3' TERM INT

if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then sudo setfacl -m "u:$(id -un):rw" /dev/kvm; fi
test -r /dev/kvm && test -w /dev/kvm
# Fresh CI runner only; never act on another ADB device.
devices="$(timeout 10 adb devices)"
[[ "${devices//$'\r'/}" == "List of devices attached" ]]
launcher="$ANDROID_HOME/emulator/emulator"
version="$("$launcher" -version 2>&1)"
grep -Fq 'Android emulator version 37.3.10.0 (build_id 16970787)' <<< "$version"
echo '[BACKEND] Android emulator 37.3.10.0 build_id=16970787 matched'
printf '%s  %s\n' 5c48296df39c35bad694a361312e3c9915e47d4061eed475b061c98625599173 "$launcher" | sha256sum -c -
# Exact #21/#22 packaged binary bytes. Inspect dynamic link evidence before launch.
headful="$ANDROID_HOME/emulator/qemu/linux-x86_64/qemu-system-x86_64"
headless="$headful-headless"
printf '%s  %s\n' 3c64d59c1a29010336d777d7f9354ac5a0cae151e4dbd2278ef3173538b1c5b3 "$headful" | sha256sum -c -
printf '%s  %s\n' b7b911bbecea4303624eab82de262550f4d29d389f5f7411de3f586ce0f2f596 "$headless" | sha256sum -c -
for binary in "$headful" "$headless"; do
  needed="$(readelf -d "$binary")"
  if grep -Fq 'Shared library: [libpulse.so.0]' <<< "$needed"; then linked=true; else linked=false; fi
  echo "[BACKEND] $(basename "$binary") NEEDED libpulse.so.0=$linked"
  if [[ "$binary" == "$headful" ]]; then [[ "$linked" == true ]]; else [[ "$linked" == false ]]; fi
done
for qemu in "$ANDROID_HOME/emulator/qemu/linux-x86_64/"qemu-system-x86_64{,-headless}; do
  [[ -x "$qemu" ]] || continue
  echo "[BACKEND] binary=$(basename "$qemu") sha256=$(sha256sum "$qemu" | cut -d' ' -f1)"
  # Query actual packaged binary, no VM startup: both known QEMU help forms.
  for flag in '-audio-help' '-audiodev help'; do
    code=0
    read -r -a flags <<< "$flag"
    timeout -k 3s 10 env LD_LIBRARY_PATH="$ANDROID_HOME/emulator/lib64:$ANDROID_HOME/emulator/lib64/qt/lib" "$qemu" "${flags[@]}" > "$run/qemu-help.log" 2>&1 || code=$?
    echo "[BACKEND] $(basename "$qemu") query=$flag exit=$code"
    summary "$run/qemu-help.log"
    # Recent QEMU prints bare backend names; print only exact expected name tokens.
    grep -Ei '^\s*(none|pa|pulseaudio|alsa|sdl|oss|wav|dbus|jack|pipewire|spice|coreaudio|dsound)\s*$' "$run/qemu-help.log" | head -20 || true
  done
done
code=0
timeout -k 3s 10 "$launcher" -help-audio > "$run/emulator-help.log" 2>&1 || code=$?
echo "[BACKEND] launcher query=-help-audio exit=$code"
summary "$run/emulator-help.log"
# Same PA backend, AVD and authentication; headful binary in isolated Xvfb rather than headless stub.
echo no | avdmanager create avd --name "$avd" --package 'system-images;android-33;default;x86_64' --device pixel_2
created=true
config="$ANDROID_AVD_HOME/$avd.avd/config.ini"
test -f "$config"
sed -i '/^hw.keyboard=/d; /^hw.audioInput=/d; /^hw.audioOutput=/d' "$config"
printf '\nhw.keyboard=yes\nhw.audioInput=no\nhw.audioOutput=yes\n' >> "$config"
grep -Ex 'hw\.audio(Input=no|Output=yes)' "$config"
PULSE_LOG=4 "$launcher" -avd "$avd" -port "$port" -no-snapshot -no-boot-anim -gpu swiftshader_indirect -memory 2048 -cores 2 -no-metrics -verbose > "$log" 2>&1 &
emu_pid=$!
export QA_AUDIO_EMULATOR_PID="$emu_pid"
timeout -k 3s 120 adb -s "$serial" wait-for-device
timeout -k 3s 180 bash -c 'until [[ "$(adb -s "$1" shell getprop sys.boot_completed | tr -d "\r")" == 1 ]]; do sleep 3; done' _ "$serial"
adbq() { adb -s "$serial" "$@"; }
getprop() { adbq shell getprop "$1" | tr -d '\r'; }
[[ "$(getprop ro.kernel.qemu)" == 1 && "$(getprop ro.build.version.sdk)" == 33 && "$(getprop ro.product.cpu.abi)" == x86_64 && "$(getprop ro.build.type)" == userdebug ]]
[[ "$(getprop ro.build.id)" == TE1A.220922.034 && "$(getprop ro.build.version.incremental)" == 10940250 ]]
[[ "$(getprop persist.sys.locale)" == en-US || "$(getprop ro.product.locale)" == en-US ]]
echo '[BACKEND] pinned API33 userdebug/x86_64 TE1A.220922.034/10940250 en-US'
[[ -z "$(adbq shell pm list packages io.github.abr797.pulse)" && -z "$(adbq shell pm list packages com.zulipmobile)" ]]
echo '[BACKEND] no pulse or Zulip installed'
adbq shell svc power stayon true
adbq shell input keyevent KEYCODE_WAKEUP
adbq shell wm dismiss-keyguard
# Runtime generated hardware config (not just requested config).
actual="$ANDROID_AVD_HOME/$avd.avd/hardware-qemu.ini"
if [[ -f "$actual" ]]; then grep -Ei '^hw\.audio(Input|Output)\s*=' "$actual" || true; fi
if [[ "${QA_AUDIO_PREVIEW_REPEAT:-}" == 1 ]]; then
  timeout -k 10s 720 python3 "$qa/audio_backend_probe.py" "$serial" --preview-repeat
else
  timeout -k 10s 360 python3 "$qa/audio_backend_probe.py" "$serial"
fi
