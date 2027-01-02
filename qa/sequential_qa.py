#!/usr/bin/env python3
"""Isolated QA packages, one verified signed release APK, no upload or production."""
import argparse
import hashlib
from pathlib import Path
from clipboard_probe import PACKAGE as PROBE, probe_action
from personal_sound_routing import SUITE as PERSONAL_ROUTING, PERSONAL_SUITES, COLD_FALLBACK_SUITE, SETTINGS_FAILURE_SUITE, MISSING_SUITE
from stage_b_manifest import HISTORICAL_UNAFFECTED, REQUIRED_CASES, fully_passed, summarize, validate_registry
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
UX_SUITES = ('ux-notifications','ux-navigation','ux-dm-pins','ux-message-actions')
ALL_SUITES = (*SUITES, 'logout', 'recovery', 'permission', 'locked', 'no-cache', 'audit',
              'catalog-absent','catalog-ambiguous','catalog-inactive','catalog-human','catalog-replacement',
              'negative-cross-realm', 'reinstall','catalog-outage','cold-fcm',*UX_SUITES, *PERSONAL_SUITES)
# #24 passed all 29 old cases. Re-run changed routes, lifetime, service and
# Android boundary on the new exact signed candidate; unaffected bot-catalog
# validation remains historical evidence and individually selectable.
DEFAULT_SUITES = (*UX_SUITES, 'reinstall','positive-channel','positive-dm','positive-group',
                  'positive-unicode','positive-empty','cold-process','cold-activity',
                  'logout','recovery','permission','dedup','audit','cold-fcm',
                  'negative-wrong-account','negative-deleted','negative-inaccessible')
DEFAULT_REQUIREMENTS = {}
# Physical execution units for the one logical notification suite. None of
# these results authorizes skipping any of the other 20 logical suites.
NOTIFICATION_CASES = tuple('ux-notifications-'+name for name in
                           ('status','local-test','clipboard','category','denied-permission'))
EXECUTION_SUITES = tuple(n for n in ALL_SUITES if n!='ux-notifications') + NOTIFICATION_CASES


def expand_suites(suites):
    return tuple(case for name in suites for case in
                 (NOTIFICATION_CASES if name=='ux-notifications' else (name,)))


def notification_result(results):
    return summarize((case,status) for case,status in results.items() if case in NOTIFICATION_CASES)['ux-notifications']


def acceptance_registry():
    return tuple(n for n in EXECUTION_SUITES if n not in HISTORICAL_UNAFFECTED)


def fixture_name_for(suite):
    return 'managed-personal-fixture.json' if suite in PERSONAL_SUITES else 'managed-fixture.json'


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


def run_suites(suites, setup, execute, cleanup, can_start=lambda name:True, requirements=None):
    suites=tuple(suites)
    if len(set(suites))!=len(suites):
        raise ValueError('Duplicate physical execution case')
    results={}
    safe=True
    chooser_blocked=set()
    for name in suites:
        status='NOT RUN'
        unmet=[gate for gate in (requirements or {}).get(name,()) if results.get(gate)!='PASS']
        if unmet:
            print(f'QA {name} confirmation deferred until targeted diagnostics PASS: '+', '.join(unmet),flush=True)
        started=time.monotonic()
        chooser_scope='predecessor' if name=='reinstall' else 'candidate'
        if chooser_scope in chooser_blocked:
            status='BLOCKED'
            print(f'QA {name}: common initial account chooser blocked in earlier suite',flush=True)
        elif not unmet and safe and can_start(name):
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
                        chooser_blocked.add(chooser_scope)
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
        print(f'QA RESULT {name}: {status}; elapsed={int(time.monotonic()-started)}s',flush=True)
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path)
    parser.add_argument('qa',type=Path)
    parser.add_argument('bridge_python',type=Path)
    parser.add_argument('serial')
    scope=parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--suites',nargs='+',choices=ALL_SUITES)
    scope.add_argument('--stage-b-full',action='store_true',help='complete mandatory manifest only (fails before install if incomplete)')
    parser.add_argument('--budget-seconds',type=int,default=4800)
    parser.add_argument('--routing-diagnostic',action='store_true',help='debug-only routing observation, never acceptance')
    args=parser.parse_args()
    if args.stage_b_full:
        try: validate_registry(acceptance_registry())
        except ValueError as error: parser.error(str(error))
        if args.routing_diagnostic: parser.error('Debug routing is not acceptance')
        selected=tuple(n for n in ALL_SUITES if n not in HISTORICAL_UNAFFECTED)
        execution=REQUIRED_CASES
    else:
        selected=args.suites
        execution=expand_suites(selected)
    if args.serial!='emulator-5560' or len(set(selected))!=len(selected):
        parser.error('expected isolated API33 serial and unique selected suites')
    if args.routing_diagnostic:
        if selected != [PERSONAL_ROUTING] or (args.run/'configured-apk.sha256').exists():
            parser.error('Debug routing diagnosis only; signed-candidate state forbidden')
        apk=args.run/'zulip/build/app/outputs/flutter-apk/app-debug.apk'
        expected=(args.run/'routing-debug.sha256').read_text().strip()
        print('DEBUG ROUTING DIAGNOSTIC ONLY — signed candidate QA NOT RUN',flush=True)
    else:
        if (args.run/'routing-debug.sha256').exists():
            parser.error('Debug diagnostic state forbidden in signed QA')
        apk=args.run/'zulip/build/app/outputs/flutter-apk/app-release.apk'
        expected=(args.run/'configured-apk.sha256').read_text().strip()
    if not re.fullmatch(r'[0-9a-f]{64}',expected):
        parser.error('Expected exact SHA-256')
    predecessor_digest='d835102a96c12d3d6d04473eca9557c1a28c6ea6b78a589225c9d0943874dc5d'
    personal_fixture=args.run/'managed-personal-fixture.json'
    def fixture_for(name):
        return args.run/fixture_name_for(name)
    if set(PERSONAL_SUITES).intersection(execution) and not personal_fixture.is_file():
        parser.error('actual pinned personal fixture export required')
    from missing_category_probe import PROBE_FILE, PROBE_PACKAGE as FAULT_PACKAGE, probe_evidence, installed_digest as installed_fault_digest
    fault_digest=probe_evidence(args.run) if MISSING_SUITE in execution else None
    tls=args.run/'synthetic-tls'
    server=None
    log=None
    settings_base=None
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

    def installed_digest(*allowed):
        paths=adb('shell','pm','path',APP,capture=True).splitlines()
        if len(paths)!=1 or not paths[0].startswith('package:'):
            raise RuntimeError('Single exact installed app APK not observed')
        if adb('shell','sha256sum',paths[0].removeprefix('package:'),capture=True).split()[0] not in allowed:
            raise RuntimeError('Installed app bytes differ from verified APK')

    def require_normal_dnd():
        if adb('shell','settings','get','global','zen_mode',capture=True)!='0':
            raise RuntimeError('Expected normal isolated device DND state')

    def probe_present():
        return 'package:'+PROBE in adb('shell','pm','list','packages',PROBE,capture=True).splitlines()

    def fault_present():
        return 'package:'+FAULT_PACKAGE in adb('shell','pm','list','packages',FAULT_PACKAGE,capture=True).splitlines()

    def exact_digest():
        if args.stage_b_full:
            from candidate_receipt import apk_digest
            actual = apk_digest(args.run/'zulip/build/app/outputs/flutter-apk/app-release.apk')
        else:
            with apk.open('rb') as f:
                actual = hashlib.file_digest(f,'sha256').hexdigest()
        if actual != expected:
            raise RuntimeError('Exact configured APK integrity failed')

    stage_identity = None
    full_python_flags = ()
    if args.stage_b_full:
        from candidate_receipt import child_python_flags, identity_for
        args.run = args.run.absolute()
        args.qa = args.qa.absolute()
        args.bridge_python = args.bridge_python.absolute()
        receipt = args.run/'stage-b-result.json'
        if receipt.exists() or receipt.is_symlink():
            raise RuntimeError('Unexpected prior Stage B receipt')
        stage_identity = identity_for(args.run, args.qa, args.bridge_python, expected)
        full_python_flags = child_python_flags(args.run)

    if adb('shell','getprop','ro.build.version.sdk',capture=True)!='33' or adb('shell','getprop','ro.kernel.qemu',capture=True)!='1':
        raise RuntimeError('Not the expected disposable API33 emulator')
    if present(): raise RuntimeError('Unexpected pre-existing application in fresh emulator')
    exact_digest()
    require_normal_dnd()

    def setup(name):
        nonlocal server,log,settings_base
        exact_digest()
        require_normal_dnd()
        if present() or probe_present() or fault_present(): raise RuntimeError('Previous app or probe state not removed')
        if name==COLD_FALLBACK_SUITE:
            from personal_sound_recovery import reverse_ports, PORTS
            if reverse_ports(adb('reverse','--list',capture=True))!=PORTS:
                raise RuntimeError('Exact cold-case loopback mappings not established')
        if name==SETTINGS_FAILURE_SUITE:
            from personal_sound_settings_failure import settings_baseline
            settings_base=settings_baseline(lambda *argv:adb(*argv,capture=True))
        path=args.run/f'managed-server-{name}.log'
        log=path.open('w')
        server=subprocess.Popen([str(args.bridge_python),*full_python_flags,str(args.qa/'managed_server.py'),str(fixture_for(name)),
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
                if hashlib.file_digest(f,'sha256').hexdigest()!=predecessor_digest:
                    raise RuntimeError('Published predecessor digest mismatch')
        adb('install',predecessor if name=='reinstall' else apk)
        if not present(): raise RuntimeError('Exact app installation not observed')
        installed_digest(predecessor_digest if name=='reinstall' else expected)
        if name==MISSING_SUITE:
            if probe_evidence(args.run)!=fault_digest:raise RuntimeError('Fault diagnostic digest changed')
            adb('install','-t',args.run/PROBE_FILE)
            installed_fault_digest(lambda *argv:adb(*argv,capture=True),FAULT_PACKAGE,fault_digest)
        if name=='ux-notifications-clipboard':
            adb('install',args.run/'clipboard-probe.apk')
            if not probe_present(): raise RuntimeError('Native test recipient not installed')
        if 'package:com.zulipmobile' not in adb('shell','pm','list','packages','com.zulipmobile',capture=True).splitlines():
            raise RuntimeError('Official upstream app not co-installed')
        print(f'QA {name}: fresh case-specific APK install and synthetic server ready',flush=True)

    def execute(name):
        result=subprocess.run([sys.executable,*full_python_flags,str(args.qa/'managed_smoke.py'),str(fixture_for(name)),
                               str(args.qa/'synthetic_smoke.py'),'--serial',args.serial,'--suite',name],
                              timeout=1200 if name in UX_SUITES or name in ('ux-notifications-category', *PERSONAL_SUITES) else 600)
        if result.returncode==0:
            installed_digest(expected)
            if name==MISSING_SUITE:
                if not fault_present():raise RuntimeError('Fault helper disappeared during successful case')
                installed_fault_digest(lambda *argv:adb(*argv,capture=True),FAULT_PACKAGE,fault_digest)
        return result.returncode

    def cleanup(name):
        nonlocal server,log,settings_base
        try:
            try:
                if fault_present():
                    try:
                        if name!=MISSING_SUITE:raise RuntimeError('Unexpected fault helper outside scoped case')
                        installed_fault_digest(lambda *argv:adb(*argv,capture=True),FAULT_PACKAGE,fault_digest)
                    finally:
                        if present():adb('shell','am','force-stop',APP)
                        adb('uninstall',FAULT_PACKAGE)
                    if fault_present():raise RuntimeError('Fault helper removal not observed')
                if name==MISSING_SUITE and probe_evidence(args.run)!=fault_digest:
                    raise RuntimeError('Fault helper diagnostic digest changed')
                if probe_present():
                    try: probe_action(lambda *a,timeout=30:adb(*a,capture=True),'clear')
                    finally: adb('uninstall',PROBE)
                if probe_present(): raise RuntimeError('Recipient removal not observed')
                adb('shell','rm','-f','/sdcard/ntf-qa.xml')
                if adb('shell','settings','get','global','zen_mode',capture=True)!='0':
                    adb('shell','cmd','notification','set_dnd','off')
                    require_normal_dnd()
                    raise RuntimeError('Case did not restore isolated DND state; stop later cases')
            finally:
                if present():
                    try:
                        if name=='reinstall': installed_digest(expected,predecessor_digest)
                        else: installed_digest(expected)
                    finally: adb('uninstall',APP)
                if present(): raise RuntimeError('Application removal not observed')
                exact_digest()
                if name==COLD_FALLBACK_SUITE:
                    from personal_sound_recovery import restore_zulip
                    # Even a timed-out child cannot leave a later case offline.
                    if not restore_zulip(lambda *argv:adb(*argv,capture=True)):
                        raise RuntimeError('Cold case did not restore mappings; restored but stop later cases')
        finally:
            try:
                if name==SETTINGS_FAILURE_SUITE and settings_base is not None:
                    from personal_sound_settings_failure import restore_settings
                    # Independent parent cleanup even after child timeout or uninstall failure.
                    if not restore_settings(lambda *argv:adb(*argv,capture=True),settings_base):
                        raise RuntimeError('Settings case did not restore original components; restored but stop later cases')
            finally:
                settings_base=None
                if server is not None:
                    if server.poll() is None:
                        server.terminate()
                        try: server.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            server.kill();server.wait(timeout=10)
                    server=None
                if log is not None:
                    log.close();log=None

    def can_start(name):
        # Leave time for the maximum per-suite run, ADB setup, checks and cleanup.
        if interrupted or deadline-time.monotonic()<(1500 if name in UX_SUITES or name in ('ux-notifications-category', *PERSONAL_SUITES) else 900):
            print('QA remaining scope not run: controlled device budget/interruption',flush=True)
            return False
        return True

    cases=run_suites(execution,setup,execute,cleanup,can_start)
    results={name:cases[name] for name in selected if name!='ux-notifications'}
    if 'ux-notifications' in selected:
        results['ux-notifications']=notification_result(cases)
        print('QA RESULT ux-notifications: '+results['ux-notifications'],flush=True)
    if args.routing_diagnostic:
        print('Diagnostic result only; all mandatory signed-candidate suites NOT RUN',flush=True)
    print('QA SELECTED SCOPE: '+', '.join(selected),flush=True)
    print('QA SUMMARY '+', '.join(f'{name}={results.get(name,"NOT RUN")}' for name in ALL_SUITES),flush=True)
    if args.stage_b_full:
        from candidate_receipt import identity_for, require_receipt, write_receipt
        exact_digest()
        if identity_for(args.run, args.qa, args.bridge_python, expected) != stage_identity:
            raise RuntimeError('Stage B identity changed during execution')
        write_receipt(receipt, stage_identity, cases.items())
        parents=summarize(cases.items())
        print('STAGE B COVERAGE '+', '.join(f'{name}={status}' for name,status in parents.items()),flush=True)
        # Coverage is necessary, never sufficient for release.
        if not fully_passed(cases.items()):
            return 1
        require_receipt(receipt, stage_identity)
        print('Complete same-job case receipt verified; independent device cleanup and release gates still required',flush=True)
        return 0
    print('QA selected-scope exit is not full Stage B acceptance; release requires every required case and independent gates.',flush=True)
    return 0 if all(status=='PASS' for status in results.values()) else 1


if __name__=='__main__':
    sys.exit(main())
