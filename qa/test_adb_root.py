"""Offline regression for bounded ADB root recovery. No real device is touched."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HELPER = Path(__file__).with_name("ensure_adb_root.sh")
ADB = r'''#!/usr/bin/env bash
set -eu
[[ "$1" == -s && "$2" == "$SERIAL" ]]
shift 2
case "$1" in
  wait-for-device) exit 0 ;;
  root)
    n=$(cat "$STATE")
    n=$((n+1)); echo "$n" > "$STATE"
    case "$CASE" in
      closed-root|retry) echo 'adb: unable to connect for root: closed' >&2; exit 1 ;;
      denied) echo 'adbd cannot run as root in production builds'; exit 1 ;;
      denied-zero) echo 'adbd cannot run as root in production builds'; exit 0 ;;
      false-success) echo 'restarting adbd as root'; exit 0 ;;
    esac ;;
  shell)
    if [[ "$2" == getprop ]]; then
      case "$3" in
        ro.kernel.qemu) if [[ "$CASE" == physical ]]; then echo 0; else echo 1; fi ;;
        ro.build.version.sdk) if [[ "$CASE" == wrong-api ]]; then echo 34; else echo 33; fi ;;
        *) exit 99 ;;
      esac
      exit 0
    fi
    [[ "$2" == id && "$3" == -u ]]
    n=$(cat "$STATE")
    if [[ "$CASE" == closed-root || ( "$CASE" == retry && "$n" -ge 2 ) ]]; then
      printf '0\r\n'
    else printf '2000\n'; fi ;;
  *) exit 99 ;;
esac
'''

class AdbRootTest(unittest.TestCase):
    def run_case(self, case, expected, attempts, serial='emulator-5560'):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            for name, body in [('adb',ADB),('sleep','#!/bin/sh\nexit 0\n')]:
                path=p/name
                path.write_text(body); path.chmod(0o755)
            state=p/'state'; state.write_text('0\n')
            env={**os.environ,'PATH':str(p)+os.pathsep+os.environ['PATH'],
                 'STATE':str(state),'CASE':case,'SERIAL':serial}
            result=subprocess.run(['bash',HELPER,serial],env=env,capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,expected,result.stdout+result.stderr)
            self.assertEqual(int(state.read_text()),attempts)
            self.assertEqual('verified shell UID 0' in result.stdout,expected==0)

    def test_closed_but_rooted(self): self.run_case('closed-root',0,1)
    def test_closed_then_retry(self): self.run_case('retry',0,2)
    def test_success_without_root_fails_bounded(self): self.run_case('false-success',1,3)
    def test_production_build_denial_fails_immediately(self): self.run_case('denied',1,1)
    def test_production_denial_with_zero_exit(self): self.run_case('denied-zero',1,1)
    def test_final_reboot_reestablishes_root_before_reverse_or_install(self):
        runner=Path(__file__).with_name('native_device.sh').read_text()
        final_boot=runner.rsplit('adbq reboot; boot',1)[1]
        guard=final_boot.index('getprop ro.kernel.qemu')
        root=final_boot.index('ensure_adb_root.sh')
        first_reverse=final_boot.index('adbq reverse tcp:18766')
        self.assertLess(guard,root)
        self.assertLess(root,first_reverse)

    def test_wrong_device_not_touched(self): self.run_case('closed-root',1,0,'emulator-5554')
    def test_native_preflight_device_is_guarded(self): self.run_case('closed-root',0,1,'emulator-5558')
    def test_no_root_on_non_qemu(self): self.run_case('physical',1,0,'emulator-5558')
    def test_no_root_on_wrong_api(self): self.run_case('wrong-api',1,0,'emulator-5558')

if __name__ == '__main__': unittest.main()
