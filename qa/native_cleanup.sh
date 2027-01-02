# Sourced by the native outer runner. Inventory and process checks are read-only;
# only the direct emulator child started by this Bash may receive signals.
native_foreground_timeouts() {
  # The outer GNU timeout owns the native process group. Default nested
  # GNU timeouts split it, delaying EXIT cleanup beyond the outer kill cap.
  # Export to the disposable ensure_adb_root.sh Bash as well.
  timeout() { command timeout --foreground "$@"; }
  export -f timeout
}

native_private_workspace() {
  local run="$1" path
  [[ -d "$run" && -O "$run" && ! -L "$run" && "$(realpath -e -- "$run")" == "$run" &&
     "$(stat -c '%a' -- "$run")" == 700 ]] || return 1
  [[ "$HOME" == "$run/home" && "$ANDROID_AVD_HOME" == "$HOME/avd" ]] || return 1
  [[ -d "$HOME" ]] || return 1
  for path in "$HOME" "$ANDROID_AVD_HOME"; do
    if [[ -e "$path" || -L "$path" ]]; then
      [[ -d "$path" && -O "$path" && ! -L "$path" && "$(realpath -e -- "$path")" == "$path" ]] || return 1
      # The canonical mode-0700 run protects even an existing 0755 home.
      [[ "$(stat -c '%a' -- "$path")" =~ ^[0-7][0145][0145]$ ]] || return 1
    fi
  done
}

native_local_adb() {
  # Do not let inherited transport settings select a remote adb server.
  [[ ! -v ADB_SERVER_SOCKET && ! -v ANDROID_ADB_SERVER_ADDRESS &&
     ! -v ANDROID_ADB_SERVER_PORT && ! -v ADB_SERVER_PORT ]]
}

native_adb_inventory() (
  set -o pipefail
  native_local_adb || return 1
  LC_ALL=C timeout -k 2s 5 adb devices | sed 's/\r$//'
)

native_empty_adb() {
  local devices
  devices="$(native_adb_inventory)" || return 1
  [[ "$devices" == 'List of devices attached' ]]
}

native_only_adb() {
  local serial="$1" devices
  [[ "$serial" == emulator-5558 || "$serial" == emulator-5560 ]] || return 1
  devices="$(native_adb_inventory)" || return 1
  [[ "$devices" == "List of devices attached"$'\n'"$serial"$'\t'device ]]
}

native_ports_absent() {
  local port="$1" n listeners
  [[ "$port" == 5558 || "$port" == 5560 ]] || return 1
  for n in "$port" "$((port+1))"; do
    listeners="$(LC_ALL=C timeout -k 2s 5 ss -H -ltnp "sport = :$n")" || return 1
    [[ -z "$listeners" ]] || return 1
  done
}

native_bound_adb() {
  local leader="$1" port="$2" serial="emulator-$2" n listeners state recv send address peer owners pid session extra
  [[ "$port" == 5558 || "$port" == 5560 ]] || return 1
  native_only_adb "$serial" || return 1
  native_wait_owned_session "$leader" || return 1
  # The emulator owns both console and adb TCP listeners. A same-name
  # serial from another session is not evidence that our device is ready.
  for n in "$port" "$((port+1))"; do
    listeners="$(LC_ALL=C timeout -k 2s 5 ss -H -ltnp "sport = :$n")" || return 1
    [[ -n "$listeners" ]] || return 1
    while read -r state recv send address peer owners; do
      [[ "$state" == LISTEN && "$recv" =~ ^[0-9]+$ && "$send" =~ ^[0-9]+$ &&
         ( "$address" == "127.0.0.1:$n" || "$address" == "[::1]:$n" ) ]] || return 1
      # Require one visible socket owner; ambiguous/inaccessible owner is
      # a failure, never an assumption based on the serial.
      [[ "$owners" =~ ^users:\(\(\"[^\"]+\",pid=([1-9][0-9]*),fd=[0-9]+\)\)$ ]] || return 1
      pid="${BASH_REMATCH[1]}"
      session="$(LC_ALL=C ps -p "$pid" -o sid=)" || return 1
      read -r session extra <<< "$session"
      [[ "$session" == "$leader" && -z "$extra" ]] || return 1
    done <<< "$listeners"
  done
  native_only_adb "$serial"
}

native_guest_property() (
  set -o pipefail
  LC_ALL=C timeout -k 2s 5 adb -s "$1" shell getprop "$2" | sed 's/\r$//'
)

native_pinned_guest() {
  local leader="$1" port="$2" serial="emulator-$2" locale value key expected pair
  native_bound_adb "$leader" "$port" || return 1
  for pair in 'ro.kernel.qemu=1' 'ro.build.version.sdk=33' 'ro.product.cpu.abi=x86_64' \
              'ro.build.type=userdebug' 'ro.build.id=TE1A.220922.034' 'ro.build.version.incremental=10940250'; do
    key="${pair%%=*}"; expected="${pair#*=}"
    value="$(native_guest_property "$serial" "$key")" || return 1
    [[ "$value" == "$expected" ]] || return 1
  done
  locale="$(native_guest_property "$serial" persist.sys.locale)" || return 1
  if [[ -z "$locale" ]]; then
    locale="$(native_guest_property "$serial" ro.product.locale)" || return 1
  fi
  [[ "$locale" == en-US ]] || return 1
  native_bound_adb "$leader" "$port"
}

native_wait_empty_adb() {
  local attempt
  for ((attempt=0; attempt<15; attempt++)); do
    if native_empty_adb; then return 0; fi
    sleep 1
  done
  return 1
}

native_wait_owned_session() {
  local pid="$1" state parent session extra attempt
  [[ "$pid" =~ ^[1-9][0-9]*$ && "$pid" != 1 ]] || return 1
  # setsid must exec as the actual child/session leader, not detach.
  for ((attempt=0; attempt<20; attempt++)); do
    audio_child_active "$pid" || return 1
    if state="$(LC_ALL=C ps -p "$pid" -o ppid=,sid=)" &&
       read -r parent session extra <<< "$state" &&
       [[ "$parent" == "$$" && "$session" == "$pid" && -z "$extra" ]]; then
      return 0
    fi
    sleep .1
  done
  return 1
}

native_session_absent() {
  local pid="$1" sessions
  [[ "$pid" =~ ^[1-9][0-9]*$ && "$pid" != 1 ]] || return 1
  sessions="$(LC_ALL=C ps -e -o sid=)" || return 1
  # A missing/malformed process inventory is not proof of disappearance.
  awk -v expected="$pid" '
    NF != 1 || $1 !~ /^(0|[1-9][0-9]*)$/ { bad=1 }
    $1 == expected { present=1 }
    END { exit (NR == 0 || bad || present) }
  ' <<< "$sessions"
}

native_stop_emulator() {
  local pid="$1" attempt failed=0
  [[ "$pid" =~ ^[1-9][0-9]*$ && "$pid" != 1 ]] || return 1
  # Use the caller's own jobs table, not a stale numeric PID to signal
  # an unrelated process. No process group or shared daemon is killed.
  if audio_child_active "$pid"; then kill -TERM "$pid" 2>/dev/null || failed=1; fi
  for ((attempt=0; attempt<10; attempt++)); do
    if ! audio_child_active "$pid"; then break; fi
    sleep 1
  done
  if audio_child_active "$pid"; then
    kill -KILL "$pid" 2>/dev/null || true
    failed=1
    for ((attempt=0; attempt<5; attempt++)); do
      if ! audio_child_active "$pid"; then break; fi
      sleep 1
    done
  fi
  if kill -0 "$pid" 2>/dev/null; then
    failed=1
  else
    wait "$pid" 2>/dev/null || true
  fi
  # Independently detect remaining launcher/QEMU-session members, even
  # if the leader is gone. Unknown ownership => fail, never signal it.
  native_session_absent "$pid" || failed=1
  return "$failed"
}

native_remove_avd() {
  local run="$1" avd="$2" directory="$ANDROID_AVD_HOME/$2.avd" ini="$ANDROID_AVD_HOME/$2.ini"
  [[ "$avd" =~ ^ntf-native-33-(signed|native-preflight|routing-diagnostic)$ ]] || return 1
  native_private_workspace "$run" || return 1
  # Remove only these freshly admitted paths, not any path from ini
  # metadata (avdmanager delete can follow it outside the workspace).
  if [[ -e "$directory" || -L "$directory" ]]; then
    [[ -d "$directory" && ! -L "$directory" && -O "$directory" ]] || return 1
  fi
  if [[ -e "$ini" || -L "$ini" ]]; then
    [[ -f "$ini" && ! -L "$ini" && -O "$ini" ]] || return 1
  fi
  rm -rf --one-file-system -- "$directory" "$ini" || return 1
  [[ ! -e "$directory" && ! -L "$directory" && ! -e "$ini" && ! -L "$ini" ]]
}

native_finish_device() {
  local run="$1" pid="$2" session_confirmed="$3" avd="$4" port="$5" failed=0
  if [[ -n "$pid" ]]; then
    native_stop_emulator "$pid" || failed=1
    [[ "$session_confirmed" == true ]] || failed=1
  fi
  native_wait_empty_adb || failed=1
  native_ports_absent "$port" || failed=1
  # Only remove the AVD after proving our emulator and ADB inventory gone.
  if [[ -n "$avd" && "$failed" == 0 ]]; then
    native_remove_avd "$run" "$avd" || failed=1
  fi
  native_empty_adb || failed=1
  native_ports_absent "$port" || failed=1
  if [[ -n "$pid" ]]; then native_session_absent "$pid" || failed=1; fi
  return "$failed"
}
