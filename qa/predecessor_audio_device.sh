#!/usr/bin/env bash
# This private hosted runner daemon is independent from host/Owner audio.
set -euo pipefail
umask 077
: "${RUNNER_TEMP:?Disposable Actions runner required}"
[[ "${CI:-}" == true && "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" == refs/heads/qa/ntf-ux05-20261230 ]]
for command in pulseaudio pactl parec; do command -v "$command" >/dev/null; done
export QA_AUDIO_ROOT
QA_AUDIO_ROOT="$(mktemp -d "$RUNNER_TEMP/ntf-pa.XXXXXX")"
chmod 700 "$QA_AUDIO_ROOT"
export PULSE_RUNTIME_PATH="$QA_AUDIO_ROOT" PULSE_SERVER="unix:$QA_AUDIO_ROOT/native"
export PULSE_COOKIE="$QA_AUDIO_ROOT/cookie" PULSE_SINK=ntf_qa_audio QEMU_AUDIO_DRV=pa
head -c 256 /dev/urandom > "$PULSE_COOKIE"
pa_pid=''
cleanup() {
  status=$?
  if [[ -n "$pa_pid" ]]; then
    kill "$pa_pid" 2>/dev/null || true
    for _ in $(seq 1 10); do
      kill -0 "$pa_pid" 2>/dev/null || break
      sleep 1
    done
    if kill -0 "$pa_pid" 2>/dev/null; then kill -KILL "$pa_pid" 2>/dev/null || true; status=1; fi
    wait "$pa_pid" 2>/dev/null || true
    if kill -0 "$pa_pid" 2>/dev/null; then status=1; fi
  fi
  rm -rf -- "$QA_AUDIO_ROOT"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 3' TERM INT
# No system/auto-loaded recording or playback modules, no host-sound injection.
# Only this Unix socket and dedicated 48 kHz sink with its monitor.
pulseaudio -n --daemonize=no --exit-idle-time=-1 --log-level=warning \
  --log-target="file:$QA_AUDIO_ROOT/server.log" \
  --load="module-native-protocol-unix socket=$QA_AUDIO_ROOT/native auth-cookie=$PULSE_COOKIE" \
  --load='module-null-sink sink_name=ntf_qa_audio rate=48000 channels=2' &
pa_pid=$!
for _ in $(seq 1 40); do
  kill -0 "$pa_pid" 2>/dev/null || { echo '[AUDIO] Dedicated server exited'; exit 3; }
  if [[ -S "$QA_AUDIO_ROOT/native" ]] && pactl info >/dev/null 2>&1; then break; fi
  sleep .25
done
[[ -S "$QA_AUDIO_ROOT/native" ]]
pactl info >/dev/null
pactl set-default-sink ntf_qa_audio
pactl set-default-source ntf_qa_audio.monitor
[[ "$(pactl get-default-sink)" == ntf_qa_audio && "$(pactl get-default-source)" == ntf_qa_audio.monitor ]]
echo '[AUDIO] Isolated host sink and monitor provisioned, playback still NOT RUN'
bash "$@"
