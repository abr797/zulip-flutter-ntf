#!/usr/bin/env bash
# Independent private PipeWire server/monitor, native preview capability only.
set -euo pipefail
umask 077
: "${RUNNER_TEMP:?}" "${DBUS_SESSION_BUS_ADDRESS:?Private dbus-run-session required}"
[[ "${CI:-}" == true && "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" == refs/heads/qa/ntf-ux05-20261230 ]]
[[ "$#" == 0 ]]
qa="$(cd "$(dirname "$0")" && pwd)"
for cmd in pipewire wireplumber pipewire-pulse pw-cli pactl parec; do command -v "$cmd" >/dev/null; done
# Disallow even enumerating actual host hardware. No host service or kernel changes.
if [[ -d /dev/snd && -n "$(find /dev/snd -type c -print -quit)" ]]; then
  echo '[PIPEWIRE] BLOCKED: existing host sound devices; untouched'
  exit 1
fi
root="$(mktemp -d "$RUNNER_TEMP/ntf-pw.XXXXXX")"
chmod 700 "$root"
export QA_AUDIO_ROOT="$root" XDG_RUNTIME_DIR="$root" PIPEWIRE_RUNTIME_DIR="$root" PULSE_RUNTIME_PATH="$root"
export PIPEWIRE_REMOTE=pipewire-0 PULSE_SERVER="unix:$root/native" PULSE_SINK=ntf_qa_audio QEMU_AUDIO_DRV=pa
export HOME="$root/home" XDG_CONFIG_HOME="$root/home/.config" XDG_DATA_HOME="$root/home/.local/share" XDG_CACHE_HOME="$root/home/.cache" XDG_STATE_HOME="$root/home/.local/state"
export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$root/no-system-bus"
unset PIPEWIRE_CONFIG_DIR PIPEWIRE_CONFIG_PREFIX PIPEWIRE_CONFIG_NAME WIREPLUMBER_CONFIG_DIR WIREPLUMBER_STATE_DIR
export PULSE_COOKIE="$root/cookie" PULSE_CLIENTCONFIG="$root/client.conf"
export LC_ALL=C QA_AUDIO_PREVIEW_REPEAT=1
core_pid=''; wp_pid=''; pulse_pid=''
source "$qa/private_audio_child.sh"
cleanup() {
  local status=$? pid gone
  trap - EXIT
  # Only running children from this invocation; never shared daemon control.
  for pid in "$pulse_pid" "$wp_pid" "$core_pid"; do
    [[ -n "$pid" ]] || continue
    if audio_child_active "$pid"; then kill "$pid" 2>/dev/null || status=1; fi
    for _ in $(seq 1 10); do
      if ! audio_child_active "$pid"; then break; fi
      sleep 1
    done
    if audio_child_active "$pid"; then
      kill -KILL "$pid" 2>/dev/null || true
      status=1
      for _ in $(seq 1 5); do
        if ! audio_child_active "$pid"; then break; fi
        sleep 1
      done
    fi
    if ! kill -0 "$pid" 2>/dev/null; then wait "$pid" 2>/dev/null || true; else status=1; fi
  done
  # Fixed aggregate flags only; no raw logs, paths, session or client data.
  python3 - "$root" <<'PYLOG' || status=1
from pathlib import Path
import sys
root=Path(sys.argv[1])
for name in ('core','wireplumber','pulse'):
    file=root/(name+'.log')
    if file.is_file():
        value=file.read_text(errors='replace').lower()
        stats={k:value.count(k) for k in ('permission denied','connection refused','address already in use','failed to connect','failed to load','no such file')}
        print('[PIPEWIRE] private daemon diagnostic',name,stats)
PYLOG
  rm -rf -- "$root" || status=1
  gone=false
  if [[ ! -e "$root" ]]; then gone=true; else status=1; fi
  echo "[PIPEWIRE] private cleanup root_absent=$gone exit=$status"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 3' TERM INT
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$XDG_STATE_HOME"
# Local private socket is protected by mode-0700 directory, NOT a claim of
# PulseAudio cookie authentication. Keep expected libpulse client env shape.
head -c 256 /dev/urandom > "$PULSE_COOKIE"
printf 'autospawn = no\n' > "$PULSE_CLIENTCONFIG"
pipewire > "$root/core.log" 2>&1 & core_pid=$!
deadline=$((SECONDS+30))
while (( SECONDS < deadline )); do
  kill -0 "$core_pid" 2>/dev/null || { echo '[PIPEWIRE] core exited'; exit 1; }
  if [[ -S "$root/pipewire-0" ]] && timeout -k 2s 3 pw-cli info 0 >/dev/null 2>&1; then break; fi
  sleep .5
done
[[ -S "$root/pipewire-0" ]]
timeout -k 2s 5 pw-cli info 0 >/dev/null 2>&1
echo '[PIPEWIRE] private core ready'
wireplumber > "$root/wireplumber.log" 2>&1 & wp_pid=$!
pipewire-pulse > "$root/pulse.log" 2>&1 & pulse_pid=$!
deadline=$((SECONDS+30))
while (( SECONDS < deadline )); do
  kill -0 "$wp_pid" 2>/dev/null && kill -0 "$pulse_pid" 2>/dev/null || { echo '[PIPEWIRE] session manager or Pulse server exited'; exit 1; }
  if [[ -S "$root/native" ]] && timeout -k 2s 3 pactl info >/dev/null 2>&1; then break; fi
  sleep .5
done
python3 "$qa/private_pipewire.py" "$root" "$core_pid" "$pulse_pid" "$wp_pid" server
# Only this verified private server receives these requests.
module="$(timeout -k 2s 5 pactl load-module module-null-sink sink_name=ntf_qa_audio format=s16le rate=48000 channels=2)"
[[ "$module" =~ ^[0-9]+$ ]]
timeout -k 2s 5 pactl set-default-sink ntf_qa_audio
timeout -k 2s 5 pactl set-default-source ntf_qa_audio.monitor
[[ "$(timeout -k 2s 5 pactl get-default-sink)" == ntf_qa_audio && "$(timeout -k 2s 5 pactl get-default-source)" == ntf_qa_audio.monitor ]]
# A temporary auto-null sink may disappear when the explicit sink is ready.
# Do not unload or modify any other object; demand exactly one output/monitor.
ready=false
deadline=$((SECONDS+30))
while (( SECONDS < deadline )); do
  if timeout -k 2s 10 python3 "$qa/private_pipewire.py" "$root" "$core_pid" "$pulse_pid" "$wp_pid" topology; then ready=true; break; fi
  sleep 1
done
[[ "$ready" == true ]]
echo '[PIPEWIRE] private exact sink/monitor ready; playback still NOT RUN'
# Separate bounded process group: TERM gives the child cleanup time; KILL
# stops any remaining process in that group. Outer step reserves time after it.
status=0
timeout -k 180s 1200s bash "$qa/audio_backend_device.sh" || status=$?
echo "[PIPEWIRE] child native preview exit=$status"
# Independent post-child evidence; do not treat lack of a serial on a malformed
# adb response, empty output, or missing cleanup receipt as a successful cleanup.
export PATH="$ANDROID_HOME/platform-tools:$PATH"
cleanup_ok=false
if [[ -f "$root/backend-cleanup" && ! -L "$root/backend-cleanup" && -O "$root/backend-cleanup" &&
      "$(cat "$root/backend-cleanup")" == CLEAN ]] &&
   devices="$(timeout -k 2s 5 adb devices)" &&
   [[ "${devices//$'\r'/}" == "List of devices attached" ]]; then cleanup_ok=true; fi
echo "[PIPEWIRE] independent child cleanup receipt and empty adb inventory=$cleanup_ok"
[[ "$cleanup_ok" == true ]] || status=1
timeout -k 2s 10 python3 "$qa/private_pipewire.py" "$root" "$core_pid" "$pulse_pid" "$wp_pid" topology || status=1
# Retain a failed native preview or cleanup outcome.
exit "$status"
