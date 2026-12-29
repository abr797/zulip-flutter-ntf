#!/usr/bin/env python3
"""Isolated QA packages, one verified signed release APK, no upload or production."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

SUITES = ('positive-channel', 'dedup', 'negative-absent', 'cold-process',
          'positive-dm', 'positive-group', 'positive-unicode', 'positive-empty',
          'cold-activity', 'negative-wrong', 'negative-wrong-account',
          'negative-malformed', 'negative-deleted', 'negative-inaccessible')
ALL_SUITES = (*SUITES, 'logout', 'recovery', 'permission', 'locked', 'no-cache', 'audit',
              'catalog-absent','catalog-ambiguous','catalog-inactive','catalog-human','catalog-replacement',
              'negative-cross-realm', 'reinstall','catalog-outage','cold-fcm')
# Run #17: prove the group/child activation boundary, then finish the
# remaining navigation on the same APK only if both positive gates pass.
DIAGNOSTIC_SUITES = ('positive-channel', 'dedup', 'cold-process', 'positive-dm')
FOLLOWUP_SUITES = ('positive-group', 'positive-unicode', 'positive-empty', 'cold-activity', 'logout')
# #23 already observed the other 21 on the exact approved product tree.
# Diagnose all eight remaining failures first; only when they pass, confirm
# the other 21 on THIS same signed candidate before allowing publication.
REMAINING_23 = ('negative-wrong','negative-wrong-account','negative-malformed',
                'negative-deleted','negative-inaccessible','negative-cross-realm',
                'no-cache','catalog-replacement')
DEFAULT_SUITES = (*REMAINING_23,*(name for name in ALL_SUITES if name not in REMAINING_23))
DEFAULT_REQUIREMENTS = {name:REMAINING_23 for name in ALL_SUITES if name not in REMAINING_23}
APP = 'io.github.abr797.pulse'
INITIAL_CHOOSER_BLOCKED = 4


def copy_public_modules(source, target):
    """Only Gradle's public module artifacts/metadata, never a Gradle HOME."""
    if not source.is_dir() or source.is_symlink():
        return
    for top in source.iterdir():
        if top.is_symlink() or not top.is_dir() or not re.fullmatch(r'files-2\.1|metadata-[0-9.]+',top.name):
            continue
        def copy_dir(src, dst):
            dst.mkdir(parents=True,exist_ok=True)
            for entry in src.iterdir():
                if entry.is_symlink() or entry.name.endswith('.lock') or entry.name=='gc.properties':
                    continue
                if entry.is_dir():
                    copy_dir(entry,dst/entry.name)
                elif entry.is_file():
                    shutil.copy2(entry,dst/entry.name)
        copy_dir(top,target/top.name)


def run_suites(suites, setup, execute, cleanup, can_start=lambda:True, requirements=None):
    results={}
    safe=True
    chooser_blocked=False
    for name in suites:
        status='NOT RUN'
        unmet=[gate for gate in (requirements or {}).get(name,()) if results.get(gate)!='PASS']
        if unmet:
            print(f'QA {name} confirmation deferred until targeted diagnostics PASS: '+', '.join(unmet),flush=True)
        if chooser_blocked:
            status='BLOCKED'
            print(f'QA {name}: common initial account chooser blocked in earlier suite',flush=True)
        elif not unmet and safe and can_start():
            try:
                setup(name)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                status='BLOCKED'
                print(f'QA {name} prerequisite failed: {type(error).__name__}',flush=True)
            else:
                try:
                    code=execute(name)
                    status='PASS' if code==0 else 'BLOCKED' if code in (3,INITIAL_CHOOSER_BLOCKED) else 'FAIL'
                    if code==INITIAL_CHOOSER_BLOCKED:
                        chooser_blocked=True
                    print(f'QA {name} case exit={code}',flush=True)
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    status='BLOCKED'
                    print(f'QA {name} execution interrupted: {type(error).__name__}',flush=True)
            finally:
                try:
                    cleanup(name)
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    # Do not hide an observed FAIL; unsafe state blocks all
                    # later suites even if this suite was otherwise PASS.
                    if status!='FAIL': status='BLOCKED'
                    safe=False
                    print(f'QA {name} cleanup not confirmed: {type(error).__name__}',flush=True)
        results[name]=status
        print(f'QA RESULT {name}: {status}',flush=True)
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path)
    parser.add_argument('qa',type=Path)
    parser.add_argument('bridge_python',type=Path)
    parser.add_argument('serial')
    parser.add_argument('--suites',nargs='+',choices=ALL_SUITES)
    parser.add_argument('--budget-seconds',type=int,default=4800)
    args=parser.parse_args()
    selected=args.suites or DEFAULT_SUITES
    requirements=DEFAULT_REQUIREMENTS if args.suites is None else {}
    if args.serial!='emulator-5560' or len(set(selected))!=len(selected):
        parser.error('expected isolated API33 serial and unique selected suites')
    apk=args.run/'zulip/build/app/outputs/flutter-apk/app-release.apk'
    expected=(args.run/'configured-apk.sha256').read_text().strip()
    fixture=args.run/'managed-fixture.json'
    tls=args.run/'synthetic-tls'
    server=None
    log=None
    deadline=time.monotonic()+max(0,args.budget_seconds)
    interrupted=False

    def stop(signum, frame):
        nonlocal interrupted
        interrupted=True
        raise InterruptedError('QA runner interrupted')

    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)

    def adb(*argv,capture=False):
        result=subprocess.run(['adb','-s',args.serial,*map(str,argv)],check=True,text=True,
                              stdout=subprocess.PIPE if capture else None,timeout=60)
        return result.stdout.strip() if capture else None

    def present():
        return 'package:'+APP in adb('shell','pm','list','packages',APP,capture=True).splitlines()

    def exact_digest():
        with apk.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=expected:
                raise RuntimeError('Exact configured APK integrity failed')

    if adb('shell','getprop','ro.build.version.sdk',capture=True)!='33' or adb('shell','getprop','ro.kernel.qemu',capture=True)!='1':
        raise RuntimeError('Not the expected disposable API33 emulator')
    if present(): raise RuntimeError('Unexpected pre-existing application in fresh emulator')
    exact_digest()

    def setup(name):
        nonlocal server,log
        exact_digest()
        if present(): raise RuntimeError('Previous app state not removed')
        path=args.run/f'managed-server-{name}.log'
        log=path.open('w')
        server=subprocess.Popen([str(args.bridge_python),str(args.qa/'managed_server.py'),str(fixture),
                                 *(str(tls/x) for x in ('ca.pem','server.pem','server.key'))],
                                stdout=log,stderr=subprocess.STDOUT)
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            if server.poll() is not None: raise RuntimeError('Synthetic server exited before ready')
            if 'Managed synthetic fixture ready' in path.read_text(): break
            time.sleep(1)
        else: raise RuntimeError('Synthetic server not ready')
        # Only the upgrade case starts from the actual published predecessor.
        predecessor=args.run/'pulse-v30.0.275-1.apk'
        if name=='reinstall':
            with predecessor.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()!='d835102a96c12d3d6d04473eca9557c1a28c6ea6b78a589225c9d0943874dc5d':
                    raise RuntimeError('Published predecessor digest mismatch')
        adb('install',predecessor if name=='reinstall' else apk)
        if not present(): raise RuntimeError('Exact app installation not observed')
        if 'package:com.zulipmobile' not in adb('shell','pm','list','packages','com.zulipmobile',capture=True).splitlines():
            raise RuntimeError('Official upstream app not co-installed')
        print(f'QA {name}: fresh case-specific APK install and synthetic server ready',flush=True)

    def execute(name):
        return subprocess.run([sys.executable,str(args.qa/'managed_smoke.py'),str(fixture),
                               str(args.qa/'synthetic_smoke.py'),'--serial',args.serial,'--suite',name],
                              timeout=600).returncode

    def cleanup(name):
        nonlocal server,log
        try:
            if present():
                adb('uninstall',APP)
            if present(): raise RuntimeError('Application removal not observed')
            exact_digest()
        finally:
            if server is not None:
                if server.poll() is None:
                    server.terminate()
                    try: server.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        server.kill();server.wait(timeout=10)
                server=None
            if log is not None:
                log.close();log=None

    def can_start():
        # Leave time for the maximum per-suite run, ADB setup, checks and cleanup.
        if interrupted or deadline-time.monotonic()<900:
            print('QA remaining scope not run: controlled device budget/interruption',flush=True)
            return False
        return True

    results=run_suites(selected,setup,execute,cleanup,can_start,requirements)
    print('QA SELECTED SCOPE: '+', '.join(selected),flush=True)
    print('QA SUMMARY '+', '.join(f'{name}={results.get(name,"NOT RUN")}' for name in ALL_SUITES),flush=True)
    if args.suites is not None:
        print('QA selected-scope exit is not full PARK-NTF-UNI acceptance; release requires every required suite and independent gates.',flush=True)
    else:
        print('QA full suite set requested; all actual notification regression statuses must be PASS; PRODUCT-02 UX gates remain separate.',flush=True)
    if args.suites is None and set(results)!=set(ALL_SUITES): return 1
    return 0 if all(status=='PASS' for status in results.values()) else 1


if __name__=='__main__':
    sys.exit(main())
