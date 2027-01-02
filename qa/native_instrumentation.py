#!/usr/bin/env python3
"""Existing exact-source native instrumentation and isolated clipboard preflight."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from clipboard_probe import PACKAGE, probe_action

APP='io.github.abr797.pulse'
CLASSES={
    'com.zulip.flutter.ntf.NtfPersonalSoundsTest': (
        'explicitSettingsRouteRealMessagesAndPreserveAccountIsolation',),
    'com.zulip.flutter.ntf.NtfForegroundTest': (
        'foregroundNoticeTitleUsesPulseBrandInEnglishAndRussian','foregroundNoticeAndLastAccountRemoval'),
    'com.zulip.flutter.ntf.NtfNotificationTest': ('liveSyntheticMessageIsShownByZulip',),
    'com.zulip.flutter.ntf.NtfSecureStoreTest': (
        'statusSnapshotIsSanitizedAndDoesNotActivateStoredEnrollment',
        'diagnosticsIsReadOnlyAndContainsOnlySafeFields',
        'soundSettingsUseOnlyRealMessageCategoriesAndSafeFallback',
        'explicitLocalTestUsesMessageChannelWithoutReplacingRealNotifications',
        'recordsAreEncryptedPersistentAndIsolated',
        'encryptedDeliveryCheckpointDoesNotOverwriteEnrollment',
        'sameEventIdAndLogoutRemainAccountScoped'),
    'com.zulip.flutter.ntf.NtfTapTest': (
        'authenticateTapAndRejectForgedMalformedAndLoggedOutIntents',
        'pendingIntentIsDistinctByAccountAndAbsentForTestPush'),
    'com.zulip.flutter.NtfHostIsolationTest': ('upstreamHostOnlyEnumeratesItsOwnNotificationsAndChannels',),
}


def safe_native_status(output,cls,methods):
    """Report only fixed class/method IDs, numeric status, exception class and source line."""
    records=re.split(r'(?m)^INSTRUMENTATION_STATUS_CODE: ',output)
    result=[]
    file=cls.rsplit('.',1)[1]
    for preceding,following in zip(records,records[1:]):
        code=following.splitlines()[0].strip()
        if not re.fullmatch(r'-?\d{1,3}',code): continue
        tests=re.findall(r'(?m)^INSTRUMENTATION_STATUS: test=(.+)$',preceding)
        classes=re.findall(r'(?m)^INSTRUMENTATION_STATUS: class=(.+)$',preceding)
        method=tests[0].strip() if classes==[cls] and len(tests)==1 and tests[0].strip() in methods else 'unknown'
        error=re.search(r'(?m)^INSTRUMENTATION_STATUS: stack=((?:java\.lang\.(?:AssertionError|IllegalStateException|SecurityException|RuntimeException)|org\.junit\.ComparisonFailure|android\.content\.ActivityNotFoundException|java\.util\.concurrent\.TimeoutException))(?=[:\s])',preceding)
        lines=tuple(sorted({int(v) for v in re.findall(r'(?m)^\s*at '+re.escape(cls)+r'\.\w+\('+re.escape(file)+r'\.(?:java|kt):(\d+)\)',preceding)}))
        result.append((method,int(code),error[1] if error else 'unknown',lines))
    return result


def executed_tests(output, cls, expected):
    # Raw output may contain Android data. Emit only known method names after
    # status codes, test count, class and successful instrumentation exit agree.
    records=re.split(r'(?m)^INSTRUMENTATION_STATUS_CODE: ',output)
    successes=[]
    starts=[]
    for preceding,following in zip(records,records[1:]):
        code=following.splitlines()[0].strip()
        if code not in ('1','0'): raise RuntimeError('Instrumentation failure or skip')
        if code in ('0','1'):
            classes=re.findall(r'(?m)^INSTRUMENTATION_STATUS: class=(.+)$',preceding)
            tests=re.findall(r'(?m)^INSTRUMENTATION_STATUS: test=(.+)$',preceding)
            if classes!=[cls] or len(tests)!=1: raise RuntimeError('Native test identity unavailable')
            (successes if code=='0' else starts).append(tests[0].strip())
    if not re.search(r'(?m)^OK \('+str(len(expected))+r' tests?\)\s*$',output):
        raise RuntimeError('Native instrumentation success count missing')
    if sorted(successes)!=sorted(expected) or sorted(starts)!=sorted(expected) or not re.search(r'(?m)^INSTRUMENTATION_CODE: -1\s*$',output):
        raise RuntimeError('Native instrumentation execution incomplete')
    return successes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path)
    parser.add_argument('qa',type=Path)
    parser.add_argument('bridge_python',type=Path)
    parser.add_argument('serial',choices=['emulator-5558'])
    args=parser.parse_args()
    run,qa=args.run,args.qa
    from candidate_receipt import require_isolated_python, child_python_flags
    require_isolated_python(run)
    python_flags=child_python_flags(run)
    def adb(*argv,timeout=60):
        return subprocess.check_output(['adb','-s',args.serial,*map(str,argv)],text=True,
                                       stderr=subprocess.STDOUT,timeout=timeout)
    if adb('shell','getprop','ro.kernel.qemu').strip()!='1' or adb('shell','getprop','ro.build.version.sdk').strip()!='33':
        raise RuntimeError('Not disposable native instrumentation API33 emulator')
    sdk=Path(os.environ['ANDROID_HOME'])
    bt=sdk/'build-tools/36.0.0'
    aj=sdk/'platforms/android-36/android.jar'
    debug=run/'zulip/build/app/outputs/apk/debug/app-debug.apk'
    test=run/'zulip/build/app/outputs/apk/androidTest/debug/app-debug-androidTest.apk'
    def command(*argv):
        subprocess.run(list(map(str,argv)),check=True,timeout=120)
    def package(apk):
        data=subprocess.check_output([bt/'aapt','dump','badging',apk],text=True)
        return re.search(r"(?m)^package: name='([^']+)'",data)[1]
    if package(debug)!=APP or package(test)!=APP+'.test': raise RuntimeError('Unexpected native APK identity')
    from missing_category_probe import build_probe, diagnose_predecessor, require_predecessor
    require_predecessor(run,sdk)
    fault_apk,fault_cert=build_probe(run,qa,sdk,Path(os.environ['JAVA_HOME']),debug,
                                    Path(os.environ['HOME'])/'.android/debug.keystore')
    probe=run/'clipboard-probe.apk'
    build=run/'clipboard-probe-build'
    source=qa/'clipboard-probe'
    if not (build/'io/github/abr797/pulse/qa/clipboard/ProbeActivity.class').is_file():
        raise RuntimeError('Early exact SDK recipient compilation missing')
    command(bt/'d8','--lib',aj,'--min-api','33','--output',build,
            *build.rglob('*.class'))
    unsigned=build/'unsigned.apk'
    aligned=build/'aligned.apk'
    command(bt/'aapt2','link','-I',aj,'--manifest',source/'AndroidManifest.xml','-o',unsigned)
    command('zip','-q','-j',unsigned,build/'classes.dex')
    command(bt/'zipalign','-f','4',unsigned,aligned)
    command(bt/'apksigner','sign','--ks',Path(os.environ['HOME'])/'.android/debug.keystore',
            '--ks-key-alias','androiddebugkey','--ks-pass','pass:android','--key-pass','pass:android',
            '--out',probe,aligned)
    command(bt/'apksigner','verify',probe)
    if package(probe)!=PACKAGE: raise RuntimeError('Unexpected clipboard recipient package')
    if 'uses-permission:' in subprocess.check_output([bt/'aapt','dump','badging',probe],text=True):
        raise RuntimeError('Clipboard recipient unexpectedly requests permissions')
    tls=run/'synthetic-tls'
    log=run/'native-instrumentation-fixture.log'
    with log.open('w') as stream:
        server=subprocess.Popen([sys.executable,*python_flags,str(qa/'native_ntfy.py'),str(tls/'server.pem'),str(tls/'server.key')],stdout=stream,stderr=subprocess.STDOUT)
        try:
            for _ in range(30):
                if server.poll() is not None: raise RuntimeError('Native TLS fixture exited')
                if 'Synthetic TLS endpoint ready' in log.read_text(): break
                time.sleep(1)
            else: raise RuntimeError('Native TLS fixture not ready')
            adb('install',probe)
            probe_action(adb,'self-test')
            adb('uninstall',PACKAGE)
            print('Native standard Copy/Paste multiline literal and cleanup PASS',flush=True)
            adb('install',debug)
            adb('install','-t',test)
            entries=adb('shell','pm','list','instrumentation').splitlines()
            runners=[x.split()[0].removeprefix('instrumentation:') for x in entries
                     if x.endswith('(target='+APP+')') and x.startswith('instrumentation:'+APP+'.test/')]
            if len(runners)!=1: raise RuntimeError('Unique exact-source native test runner unavailable')
            failed=[]
            for cls,methods in CLASSES.items():
                if adb('shell','pm','clear',APP).strip()!='Success': raise RuntimeError('Native test app reset failed')
                adb('shell','pm','grant',APP,'android.permission.POST_NOTIFICATIONS')
                print('Native diagnostic BEGIN '+cls,flush=True)
                argv=['shell','am','instrument','-w','-r','-e','class',cls,
                      '-e','clearPackageData','false','-e','ntfTestBaseUrl','https://127.0.0.1:18766',runners[0]]
                output=''
                try:
                    if cls.endswith('.NtfNotificationTest'):
                        # Historical real tracer waits for the live TLS stream
                        # before publishing, not a pre-seeded simulated message.
                        process=subprocess.Popen(['adb','-s',args.serial,*argv],text=True,
                                                 stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
                        try:
                            for _ in range(45):
                                if process.poll() is not None:
                                    output,_=process.communicate(timeout=10)
                                    raise RuntimeError('Native tracer exited before live stream')
                                if 'Observed synthetic HTTPS stream: synthetic_ntf_01' in log.read_text(): break
                                time.sleep(1)
                            else: raise RuntimeError('Native tracer live stream not observed')
                            command(args.bridge_python,*python_flags,qa/'native_publish.py',tls/'ca.pem')
                            output,_=process.communicate(timeout=180)
                            if process.returncode: raise RuntimeError('Native tracer process failed')
                        finally:
                            if process.poll() is None:
                                process.kill()
                                output,_=process.communicate(timeout=10)
                    else:
                        output=adb(*argv,timeout=300)
                    for method in executed_tests(output,cls,methods):
                        print(f'Native instrumentation PASS {cls}#{method}',flush=True)
                except (RuntimeError, subprocess.SubprocessError) as error:
                    failed.append(cls)
                    if isinstance(error,subprocess.CalledProcessError) and isinstance(error.output,str):
                        output=error.output
                    status='BLOCKED' if isinstance(error,subprocess.SubprocessError) else 'FAIL'
                    print('Native diagnostic class '+status+' '+cls+' / '+type(error).__name__,flush=True)
                    for method,code,kind,lines in safe_native_status(output,cls,methods):
                        print(f'Native diagnostic {cls}#{method} status={code} exception={kind} source_lines={lines}',flush=True)
                finally:
                    output=''
            if failed: raise RuntimeError('Native diagnostic confirmed non-PASS classes: '+', '.join(failed))
            print('Native instrumentation 14/14 PASS',flush=True)
        finally:
            try:
                for name in (PACKAGE,APP+'.test',APP):
                    if 'package:'+name in adb('shell','pm','list','packages',name).splitlines():
                        adb('uninstall',name)
                    if 'package:'+name in adb('shell','pm','list','packages',name).splitlines():
                        raise RuntimeError('Native preflight package cleanup not confirmed')
            finally:
                server.terminate()
                try: server.wait(timeout=10)
                except subprocess.TimeoutExpired: server.kill(); server.wait(timeout=10)
    diagnose_predecessor(run,sdk,adb,fault_apk,fault_cert)


if __name__=='__main__':
    main()
