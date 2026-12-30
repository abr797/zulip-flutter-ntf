#!/usr/bin/env bash
# Disposable API33 AOSP emulator only. ADB can close the transport when adbd restarts.
set -euo pipefail
serial="$1"
[[ "$serial" == emulator-5560 || "$serial" == emulator-5558 ]]
[[ "$(timeout 15 adb -s "$serial" shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
[[ "$(timeout 15 adb -s "$serial" shell getprop ro.build.version.sdk | tr -d '\r')" == 33 ]]
for attempt in 1 2 3; do
  if ! timeout 30 adb -s "$serial" wait-for-device; then
    echo "ADB root attempt $attempt/3: device transport not ready" >&2
  else
    # A closed response is ambiguous: adbd may already have restarted as root.
    if output=$(timeout 15 adb -s "$serial" root 2>&1); then
      printf '%s\n' "$output"
    else
      printf 'ADB root attempt %s/3: %s\n' "$attempt" "$output" >&2
    fi
    if [[ "$output" == *"cannot run as root in production builds"* ]]; then exit 1; fi
    sleep 2
    if timeout 30 adb -s "$serial" wait-for-device &&
       uid=$(timeout 15 adb -s "$serial" shell id -u) &&
       [[ "${uid//$'\r'/}" == 0 ]]; then
      echo "Disposable ADB transport restored; verified shell UID 0"
      exit 0
    fi
  fi
  if [[ "$attempt" != 3 ]]; then sleep 3; fi
done
echo "Disposable API33 ADB root not verified after three attempts" >&2
exit 1
