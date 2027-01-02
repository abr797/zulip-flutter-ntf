"""Host behavior models for native outer cleanup; never use a real ADB device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

QA = Path(__file__).resolve().parent
ADB = r"""#!/bin/bash
if [[ "$#" == 5 && "$1" == -s && "$2" == emulator-5560 && "$3" == shell && "$4" == getprop ]]; then
  case "$5" in
    ro.kernel.qemu) echo 1 ;;
    ro.build.version.sdk) echo 33 ;;
    ro.product.cpu.abi) echo x86_64 ;;
    ro.build.type) echo userdebug ;;
    ro.build.id) echo TE1A.220922.034 ;;
    ro.build.version.incremental) echo "${GUEST_BUILD:-10940250}" ;;
    persist.sys.locale) printf '%s\n' "${GUEST_LOCALE-en-US}" ;;
    ro.product.locale) echo en-US ;;
    *) exit 99 ;;
  esac
  exit 0
fi
[[ "$#" == 1 && "$1" == devices ]] || exit 99
case "$ADB_MODEL" in
  empty) printf 'List of devices attached\r\n\r\n' ;;
  sole5558) printf 'List of devices attached\nemulator-5558\tdevice\n' ;;
  sole5560) printf 'List of devices attached\nemulator-5560\tdevice\n' ;;
  dual) printf 'List of devices attached\nemulator-5560\tdevice\nforeign\tdevice\n' ;;
  foreign) printf 'List of devices attached\nforeign\tdevice\n' ;;
  offline) printf 'List of devices attached\nemulator-5560\toffline\n' ;;
  malformed) printf 'not an inventory\n' ;;
  missing) : ;;
  failed) printf 'List of devices attached\n'; exit 1 ;;
  *) exit 99 ;;
esac
"""


SS = r"""#!/bin/bash
set -eu
[[ "$#" == 3 && "$1" == -H && "$2" == -ltnp && "$3" =~ ^sport\ =\ :([0-9]+)$ ]]
port="${BASH_REMATCH[1]}"
case "${SS_MODEL:-absent}" in
  absent) exit 0 ;;
  failed) exit 1 ;;
  no-owner) printf 'LISTEN 0 1 127.0.0.1:%s 0.0.0.0:*\n' "$port" ;;
  wildcard) printf 'LISTEN 0 1 0.0.0.0:%s 0.0.0.0:* users:(("model",pid=%s,fd=3))\n' "$port" "$SS_PID" ;;
  owned) printf 'LISTEN 0 1 127.0.0.1:%s 0.0.0.0:* users:(("model",pid=%s,fd=3))\n' "$port" "$SS_PID" ;;
  *) exit 99 ;;
esac
"""

CREATE_AVD = r"""
name=ntf-native-33-native-preflight
mkdir -p "$ANDROID_AVD_HOME/$name.avd"
printf 'path=%s\n' "$ANDROID_AVD_HOME/$name.avd" > "$ANDROID_AVD_HOME/$name.ini"
"""


class NativeCleanupTest(unittest.TestCase):
    def shell(self, script, *, adb='empty', args=()):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            stub = directory/'adb'
            stub.write_text(ADB)
            stub.chmod(0o700)
            ss = directory/'ss'
            ss.write_text(SS)
            ss.chmod(0o700)
            home = directory/'home'
            home.mkdir(mode=0o700)
            env = dict(os.environ, PATH=str(directory)+':'+os.defpath,
                       ADB_MODEL=adb, HOME=str(home), ANDROID_AVD_HOME=str(home/'avd'))
            result = subprocess.run(
                ['bash', '-eu', '-o', 'pipefail', '-c',
                 'source "$1/private_audio_child.sh"; source "$1/native_cleanup.sh"; shift; '+script,
                 '_', str(QA), *map(str,args)], cwd=directory, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
            return result

    def test_outer_timeout_preserves_actual_owned_child_cleanup_with_nested_bash(self):
        # Actual GNU timeout/Bash signal delivery with a harmless setsid sleep,
        # not ADB, qemu or a modeled successful native device.
        script=r"""
source "$1/private_audio_child.sh"
source "$1/native_cleanup.sh"
native_foreground_timeouts
setsid sleep 20 &
pid=$!
cleanup() {
  trap - EXIT
  native_stop_emulator "$pid" && native_session_absent "$pid" || exit 99
  echo 'owned child absent after nested timeout signal'
}
trap cleanup EXIT
trap 'exit 3' TERM INT
native_wait_owned_session "$pid"
bash -c 'timeout 5 sleep 4'
"""
        result=subprocess.run(['timeout','-k','3s','1s','bash','-eu','-c',script,'_',str(QA)],
                              capture_output=True,text=True,timeout=8)
        self.assertEqual(result.returncode,124,result.stderr+result.stdout)
        self.assertIn('owned child absent after nested timeout signal',result.stdout)

    def test_exact_empty_inventory_only(self):
        for model in ('empty','foreign','offline','malformed','missing','failed'):
            with self.subTest(model=model):
                result=self.shell('native_empty_adb',adb=model)
                self.assertEqual(result.returncode==0,model=='empty',result.stderr)

    def test_exact_single_expected_device_after_boot(self):
        for model in ('sole5558','sole5560','dual','foreign','offline','empty','malformed','failed'):
            with self.subTest(model=model):
                result=self.shell('native_only_adb emulator-5560',adb=model)
                self.assertEqual(result.returncode==0,model=='sole5560',result.stderr)
        self.assertEqual(self.shell('native_only_adb emulator-5558',adb='sole5558').returncode,0)

    def test_avd_cleanup_confined_no_follow_of_ini_metadata_or_nested_alias(self):
        result=self.shell(CREATE_AVD+r"""
mkdir outside
touch outside/keep
printf 'path=%s\n' "$PWD/outside" > "$ANDROID_AVD_HOME/$name.ini"
ln -s "$PWD/outside" "$ANDROID_AVD_HOME/$name.avd/alias"
native_finish_device "$PWD" '' false "$name" 5560
[[ ! -e "$ANDROID_AVD_HOME/$name.ini" && ! -e "$ANDROID_AVD_HOME/$name.avd" && -f outside/keep ]]
""")
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_avd_alias_or_unsafe_parent_rejected(self):
        for model in ('ini-alias','avd-alias','avd-parent','home-parent','nonprivate'):
            with self.subTest(model=model):
                result=self.shell(CREATE_AVD+r"""
case "$1" in
  ini-alias) mv "$ANDROID_AVD_HOME/$name.ini" backup; ln -s "$PWD/backup" "$ANDROID_AVD_HOME/$name.ini" ;;
  avd-alias) mv "$ANDROID_AVD_HOME/$name.avd" backup; ln -s "$PWD/backup" "$ANDROID_AVD_HOME/$name.avd" ;;
  avd-parent) mv "$ANDROID_AVD_HOME" backup; ln -s "$PWD/backup" "$ANDROID_AVD_HOME" ;;
  home-parent) mv "$HOME" backup; ln -s "$PWD/backup" "$HOME" ;;
  nonprivate) chmod 755 "$PWD" ;;
esac
if native_remove_avd "$PWD" "$name"; then exit 90; fi
[[ -d "$ANDROID_AVD_HOME/$name.avd" ]]
""",args=(model,))
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_cleanup_refuses_avd_removal_when_adb_or_session_or_ports_unverified(self):
        result=self.shell(CREATE_AVD+r"""
sleep() { :; }
if native_finish_device "$PWD" '' false "$name" 5560; then exit 90; fi
[[ -d "$ANDROID_AVD_HOME/$name.avd" ]]
""",adb='foreign')
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        result=self.shell(CREATE_AVD+r"""
setsid sleep 100 & pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true' EXIT
native_wait_owned_session "$pid"
if native_finish_device "$PWD" "$pid" false "$name" 5560; then exit 90; fi
[[ -d "$ANDROID_AVD_HOME/$name.avd" ]]
""")
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        result=self.shell(CREATE_AVD+r"""
export SS_MODEL=failed
if native_finish_device "$PWD" '' false "$name" 5560; then exit 90; fi
[[ -d "$ANDROID_AVD_HOME/$name.avd" ]]
""")
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_listener_inventory_must_name_actual_owned_session(self):
        result=self.shell(r"""
setsid sleep 100 & pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true' EXIT
native_wait_owned_session "$pid"
export SS_MODEL=owned SS_PID="$pid"
native_bound_adb "$pid" 5560
for model in absent failed wildcard no-owner; do
  export SS_MODEL="$model"
  if native_bound_adb "$pid" 5560; then exit 90; fi
done
# Same visible serial and valid listener syntax, but foreign session.
export SS_MODEL=owned SS_PID="$$"
if native_bound_adb "$pid" 5560; then exit 91; fi
native_stop_emulator "$pid"
""",adb='sole5560')
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_actual_owned_session_pinned_guest_properties_and_effective_locale(self):
        result=self.shell(r"""
setsid sleep 100 & pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true' EXIT
native_wait_owned_session "$pid"
export SS_MODEL=owned SS_PID="$pid"
native_pinned_guest "$pid" 5560
export GUEST_LOCALE=''
native_pinned_guest "$pid" 5560
# A nonempty persisted locale takes precedence over the product locale.
export GUEST_LOCALE=ru-RU
if native_pinned_guest "$pid" 5560; then exit 90; fi
export GUEST_LOCALE=en-US GUEST_BUILD=other
if native_pinned_guest "$pid" 5560; then exit 91; fi
native_stop_emulator "$pid"
""",adb='sole5560')
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_nonlocal_adb_override_refused_even_on_empty_inventory(self):
        for var in ('ADB_SERVER_SOCKET','ANDROID_ADB_SERVER_ADDRESS','ANDROID_ADB_SERVER_PORT','ADB_SERVER_PORT'):
            result=self.shell('export "$1=fictional"; if native_empty_adb; then exit 90; fi',args=(var,))
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_real_private_child_session_and_empty_inventory(self):
        result=self.shell(r'''
setsid sleep 100 & pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true' EXIT
native_wait_owned_session "$pid"
if native_session_absent "$pid"; then exit 90; fi
native_stop_emulator "$pid"
if kill -0 "$pid" 2>/dev/null; then exit 91; fi
native_session_absent "$pid"
native_empty_adb
''')
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_session_inventory_cannot_hide_remaining_members_or_errors(self):
        for model in ('absent','remaining','empty','malformed','failed'):
            with self.subTest(model=model):
                result=self.shell(r"""
ps() {
  case "$1 $2 $3" in '-e -o sid=') ;; *) exit 99;; esac
  case "$PS_MODEL" in
    absent) printf '    0\n    1\n' ;;
    remaining) printf '    1\n 1234\n' ;;
    empty) : ;;
    malformed) printf 'invalid\n' ;;
    failed) printf '    1\n'; return 1 ;;
  esac
}
PS_MODEL="$1"
if native_session_absent 1234; then
  [[ "$PS_MODEL" == absent ]]
else
  [[ "$PS_MODEL" != absent ]]
fi
""",args=(model,))
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_stopped_child_is_not_treated_as_gone(self):
        result=self.shell(r'''
setsid sleep 100 & pid=$!
trap 'kill -KILL "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true' EXIT
native_wait_owned_session "$pid"
kill -STOP "$pid"
if native_session_absent "$pid"; then exit 90; fi
audio_child_active "$pid"
kill -CONT "$pid"
native_stop_emulator "$pid"
''')
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)

    def test_native_full_mode_refuses_even_before_external_commands(self):
        with tempfile.TemporaryDirectory() as root:
            result=subprocess.run(['/bin/bash',str(QA/'native_device.sh'),root,'missing','missing','33','missing','stage-b-full'],
                                  env={'PATH':'/nonexistent'},capture_output=True,text=True,timeout=5)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Full native Stage B BLOCKED',result.stderr)
            self.assertEqual(list(Path(root).iterdir()),[])


if __name__=='__main__':
    unittest.main()
