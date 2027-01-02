#!/usr/bin/env python3
"""Exact pinned source/toolchain/test gates; no release APK or signing secrets."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import xml.etree.ElementTree as ET

ROOT=Path(os.environ['QA_EXACT_ROOT']).resolve(strict=True)
QA=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'scripts'))
import android_baseline as baseline
from baseline_retry import run_lint
from sequential_qa import copy_public_modules
from warm_dependency import verify_seed
from personal_sound_jvm import REQUIRED_PERSONAL_SOUND_TESTS, exact_personal_sound_suite
from candidate_receipt import source_identity_for, child_python_flags, git_identity

def main():
    started=time.monotonic()
    fork=baseline.fork
    diagnostic=os.environ.get('QA_ROUTING_DIAGNOSTIC')=='true'
    fork.require(not diagnostic or os.environ.get('QA_SELECTED_SUITES')=='ux-personal-sounds-routing',
                 'Explicit routing diagnostic scope required')
    lock=fork.read_lock(ROOT)
    pin=lock['toolchain']
    fork.require_clean_pin_and_delta(ROOT)
    fork.reject_hidden_index(ROOT)
    fork.require(not fork.git(ROOT,'status','--porcelain','--untracked-files=all'),
                 'Expected clean pinned main')
    fork.require(fork.git_text(ROOT,'rev-parse','HEAD')==os.environ['QA_EXPECTED_MAIN'],
                 'Exact approved product main required')
    source=Path(os.environ['QA_UPSTREAM']).resolve(strict=True)
    sdk=Path(os.environ['QA_FLUTTER_SDK']).resolve(strict=True)
    jdk=Path(os.environ['JAVA_HOME']).resolve(strict=True)
    android=Path(os.environ['ANDROID_HOME']).resolve(strict=True)
    flutter=baseline.executable(sdk/'bin/flutter')
    fork.reject_filters(sdk)
    fork.reject_hidden_index(sdk)
    fork.require(fork.git_text(sdk,'rev-parse','HEAD')==pin['flutter_commit']
                 and not fork.git(sdk,'status','--porcelain','--untracked-files=all'),
                 'Flutter SDK differs from locked clean commit')
    fork.require((android/'platforms'/f"android-{pin['android_compile_sdk']}"/'android.jar').is_file(),
                 'Missing exact Android compile SDK')
    ndk=android/'ndk'/pin['android_ndk']/'source.properties'
    fork.require(ndk.is_file() and re.search(r'^Pkg.Revision\s*=\s*'+re.escape(pin['android_ndk'])+r'\s*$',ndk.read_text(),re.M),
                 'Missing exact Android NDK')
    run=fork.workspace_path(ROOT,Path(os.environ['QA_RUN_DIR']))
    fork.require(all(not p.is_relative_to(run) for p in (sdk,jdk,android,source)),
                 'SDKs/source must be outside build directory')
    if run.parent==ROOT/'.workspace': fork.work_area(ROOT)
    run.mkdir(mode=0o700)
    bridge_flags=()
    wire_flags=()
    if not diagnostic:
        bridge_python=Path(os.environ['QA_BRIDGE_PYTHON']).absolute()
        source_identity=source_identity_for(run,QA,bridge_python)
        bridge_flags=child_python_flags(run)
        wire_flags=('--exact-pre-sign',)
        print('Actual pinned pre-sign source/QA/upstream/bridge and installed bridge package verified',flush=True)
        from missing_category_probe import require_predecessor
        predecessor=Path(os.environ['QA_PREDECESSOR_APK']).resolve(strict=True)
        fork.require(not predecessor.is_relative_to(run), 'Predecessor input must be outside new run')
        shutil.copyfile(predecessor,run/'pulse-v30.0.275-1.apk')
        require_predecessor(run,android)
    home=run/'home'
    home.mkdir()
    tmp=home/'tmp'; tmp.mkdir()
    workspace=run/'zulip'
    env={k:v for k,v in os.environ.items() if not k.startswith(('GIT_','ORG_GRADLE_PROJECT_','PULSE_KEYSTORE_'))
         or k in {'GIT_SSL_CAINFO','GIT_SSL_CAPATH','GIT_PROXY_SSL_CAINFO'}}
    for name in ('JDK_HOME','STUDIO_JDK','GRADLE_OPTS','JAVA_OPTS','_JAVA_OPTIONS','JAVA_TOOL_OPTIONS','JDK_JAVA_OPTIONS',
                 'ANDROID_SDK_HOME','ANDROID_PREFS_ROOT','ANDROID_AVD_HOME','ANDROID_EMULATOR_HOME','FLUTTER_ROOT',
                 'FLUTTER_TOOL_ARGS','FLUTTER_STORAGE_BASE_URL','PUB_HOSTED_URL','FLUTTER_BUILD_DIR','DART_VM_OPTIONS','DART_FLAGS'):
        env.pop(name,None)
    env.update(HOME=str(home),XDG_CONFIG_HOME=str(home/'.config'),XDG_CACHE_HOME=str(home/'.cache'),
               XDG_DATA_HOME=str(home/'.local/share'),TMPDIR=str(tmp),TMP=str(tmp),TEMP=str(tmp),
               PUB_CACHE=str(home/'pub-cache'),GRADLE_USER_HOME=str(home/'gradle'),JAVA_HOME=str(jdk),
               JAVA_TOOL_OPTIONS=f'-Djava.io.tmpdir="{tmp}" -Duser.home="{home}"',
               ANDROID_HOME=str(android),ANDROID_SDK_ROOT=str(android),ANDROID_USER_HOME=str(home/'.android'),
               PATH=os.pathsep.join(map(str,(sdk/'bin',jdk/'bin',android/'platform-tools',env['PATH']))),
               CI='true',FLUTTER_SUPPRESS_ANALYTICS='true',DART_SUPPRESS_ANALYTICS='true')
    baseline.configure_gradle_proxy(home,env)
    def execute(argv,cwd=workspace,capture=False,extra=None):
        return baseline.run(argv,cwd,env if extra is None else {**env,**extra},capture=capture)
    version=execute([jdk/'bin/javac','-version'],run,capture=True)
    fork.require(re.search(r'\bjavac '+str(pin['jdk_major'])+r'(?:\.|\s|$)',version),'Wrong JDK')
    execute([jdk/'bin/java','--version'],run); execute([android/'platform-tools/adb','version'],run)
    print('locked_toolchain='+json.dumps(pin,sort_keys=True),flush=True)
    # Cheap real SDK compilation before any full Flutter/Gradle gate. Reuse
    # these classes in the later test-only signed native recipient.
    probe_build=run/'clipboard-probe-build'
    probe_build.mkdir()
    execute([jdk/'bin/javac','-source','8','-target','8','-classpath',
             android/'platforms'/f"android-{pin['android_compile_sdk']}"/'android.jar',
             '-d',probe_build,QA/'clipboard-probe/ProbeActivity.java'],run)
    print('Native clipboard recipient public SDK compilation PASS',flush=True)
    fork.load(ROOT,workspace,lock,source)
    fork.require(fork.git_text(workspace,'rev-parse','HEAD^{tree}')==os.environ['QA_EXPECTED_TREE'],
                 'Derived exact product tree mismatch')
    cache=Path(os.environ['QA_PUBLIC_GRADLE_CACHE_DIR'])
    target=Path(env['GRADLE_USER_HOME'])/'caches/modules-2'
    cache_hit=os.environ.get('QA_PUBLIC_GRADLE_CACHE_HIT')=='true'
    if cache_hit:
        verify_seed(cache); copy_public_modules(cache,target)
        fork.require(verify_seed(cache)==verify_seed(target),'Public dependency cache seed integrity')
        print('Reused exact previous public dependency cache: dependencies unchanged',flush=True)
    else:
        seed=Path(os.environ['QA_PUBLIC_GRADLE_SEED_DIR'])
        digest=verify_seed(seed); copy_public_modules(seed,target)
        fork.require(verify_seed(target)==digest,'Independent dependency seed integrity')
        print('Imported actual Gradle-resolved exact dependency seed',flush=True)
    version=json.loads(execute([flutter,'--version','--machine'],capture=True))
    fork.require(version['frameworkRevision']==pin['flutter_commit'],'Flutter executable pin mismatch')
    execute([sdk/'bin/dart','--version'])
    execute([flutter,'config','--jdk-dir',jdk,'--android-sdk',android])
    execute([flutter,'pub','get','--enforce-lockfile'])
    # New product tree: cache is dependency-only, not test evidence.
    if not diagnostic:
        execute([flutter,'analyze','--no-pub'])
        execute([flutter,'test','--no-pub'])
        policy=workspace/'test/qa_universal_policy_test.dart'
        fork.require(not policy.exists(),'QA policy test path collision')
        try:
            shutil.copyfile(QA/'universal_policy_test.dart',policy)
            execute([flutter,'test','--no-pub','test/qa_universal_policy_test.dart'])
        finally:
            policy.unlink(missing_ok=True)
    else:
        print('Routing debug diagnostic only: full Flutter/JVM/lint/native gates NOT RUN in this invocation; Stage A exact source evidence retained separately',flush=True)
    fixture=workspace/'test/qa_managed_fixture_export_test.dart'
    fork.require(not fixture.exists(),'QA test path collision')
    fixture_path=run/'managed-fixture.json'
    try:
        shutil.copyfile(QA/'managed_fixture_export_test.dart',fixture)
        execute([flutter,'test','--no-pub','test/qa_managed_fixture_export_test.dart'],
                extra={'QA_MANAGED_FIXTURE_PATH':str(fixture_path),'QA_PERSONAL_SOUND_FIXTURE':'0'})
        fork.require(fixture_path.is_file(),'Actual Flutter fixture export missing')
        personal_fixture_path=run/'managed-personal-fixture.json'
        execute([flutter,'test','--no-pub','test/qa_managed_fixture_export_test.dart'],
                extra={'QA_MANAGED_FIXTURE_PATH':str(personal_fixture_path),'QA_PERSONAL_SOUND_FIXTURE':'1'})
        fork.require(personal_fixture_path.is_file(),'Actual Flutter personal fixture export missing')
    finally:
        fixture.unlink(missing_ok=True)
    tls=run/'synthetic-tls'
    execute(['bash',QA/'make_tls.sh',tls])
    for args in ([],['--negative-enrollment']):
        execute([os.environ['QA_BRIDGE_PYTHON'],*bridge_flags,QA/'managed_preflight.py',fixture_path,tls,*args,*wire_flags])
    execute([os.environ['QA_BRIDGE_PYTHON'],*bridge_flags,QA/'managed_preflight.py',personal_fixture_path,tls,'--personal-sounds',*wire_flags])
    # Always execute JVM and release lint against this new source tree.
    gradle=workspace/'tools/gradle'
    def check_gradle():
        version=execute([gradle,'--version'],capture=True)
        fork.require(re.search(r'^Gradle '+re.escape(pin['gradle'])+r'\s*$',version,re.M),'Gradle pin mismatch')
        fork.require(re.search(r'^Launcher JVM:\s+'+str(pin['jdk_major'])+r'(?:\.|\s|$)',version,re.M),'Gradle launcher JDK mismatch')
        fork.require(re.search(r'^Daemon JVM:\s+'+re.escape(str(jdk))+r'(?:\s|$)',version,re.M),'Gradle daemon JDK mismatch')
    if diagnostic:
        # A separate debug-only tracer bullet before any use of the permanent
        # signer. Never create a configured release candidate digest here.
        execute([flutter,'build','apk','--debug','--no-pub','--target-platform=android-x64'])
        check_gradle()
        fork.require(not fork.git(workspace,'status','--porcelain','--untracked-files=all'),
                     'Debug diagnostic changed tracked or unknown source files')
        apk=workspace/'build/app/outputs/flutter-apk/app-debug.apk'
        fork.require(apk.is_file() and apk.stat().st_size>0,'Missing debug diagnostic APK')
        fork.require(not (workspace/'build/app/outputs/flutter-apk/app-release.apk').exists(),
                     'Unexpected release APK in diagnostic')
        fork.require(not (run/'configured-apk.sha256').exists(),'Unexpected signed-candidate digest')
        with apk.open('rb') as f:
            digest=hashlib.file_digest(f,'sha256').hexdigest()
        (run/'routing-debug.sha256').write_text(digest+'\n')
        print('Debug routing diagnostic APK SHA-256 '+digest,flush=True)
        return
    execute([flutter,'build','apk','--debug','--config-only'])
    check_gradle()
    execute([gradle,':app:testDebugUnitTest'])
    results=workspace/'build/app/test-results/testDebugUnitTest'
    suites=list(results.glob('TEST-com.zulip.flutter.ntf.*.xml'))
    fork.require({report.stem for report in suites} >= {
        'TEST-com.zulip.flutter.ntf.NtfStreamTest',
        'TEST-com.zulip.flutter.ntf.NtfEnrollmentRecordTest',
        *REQUIRED_PERSONAL_SOUND_TESTS,
    }, 'Expected native JVM test suites missing')
    for report in suites:
        suite=ET.parse(report).getroot()
        fork.require(int(suite.attrib['tests'])>0
                     and all(int(suite.attrib[status])==0 for status in ('failures','errors','skipped')),
                     f'{report.stem} did not execute all JVM tests successfully')
        fork.require(exact_personal_sound_suite(report.stem, suite),
                     f'{report.stem} personal-sound JVM test identity/count mismatch')
        print(f"{report.stem}: {suite.attrib['tests']} JVM tests PASS",flush=True)
    # Separate test variant and disposable serial, no permanent signer.
    execute([gradle,':app:assembleDebug',':app:assembleDebugAndroidTest','-Ptarget-platform=android-x64'])
    # Reserve the outer step for native execution and its EXIT cleanup,
    # rather than start an emulator close to the hosted step deadline.
    fork.require(time.monotonic()-started <= 90*60,
                 'Insufficient native preflight/cleanup reserve')
    execute(['timeout','-k','240s','25m','bash',QA/'native_device.sh',run,QA,os.environ['QA_BRIDGE_PYTHON'],'33',sdk,'native-preflight'])
    for directory in (workspace/'build/app/outputs/apk/debug',workspace/'build/app/outputs/apk/androidTest'):
        shutil.rmtree(directory)
    (workspace/'build/app/outputs/flutter-apk/app-debug.apk').unlink(missing_ok=True)
    # Pinned Flutter regenerates platform tooling only when shouldRunPub is
    # true; --no-pub left the dev-inclusive registrant from pub get in #20.
    # Allow normal release-mode generation (no APK assembly) after the
    # lock-enforced pub get; never edit generated Java or add test plugins.
    execute([flutter,'build','apk','--release','--config-only'])
    fork.require(not fork.git(workspace,'diff','--name-only','HEAD','--','pubspec.yaml','pubspec.lock'),
                 'Release config changed locked dependency inputs')
    registrant=(workspace/'android/app/src/main/java/io/flutter/plugins/GeneratedPluginRegistrant.java').read_text()
    fork.require('flutterEngine.getPlugins().add(' in registrant
                 and 'dev.flutter.plugins.integration_test' not in registrant
                 and 'pl.leancode.patrol' not in registrant,
                 'Generated release plugin registrant retains dev plugins or is empty')
    print('Generated release registrant excludes test-only plugins; lock unchanged',flush=True)
    check_gradle()
    run_lint([gradle,'-q',':app:lintRelease'],workspace,env,retry_delays=(120,240,480))
    if not cache_hit:
        copy_public_modules(target,cache)
        verify_seed(cache)
        (cache.parent/'qa-public-gradle-cache-ready').write_text('release lint/JVM gates PASS\n')
    fork.require(not fork.git(workspace,'status','--porcelain','--untracked-files=all'),
                 'Preflight changed tracked or unknown source files')
    fork.require(not (workspace/'build/app/outputs/flutter-apk/app-release.apk').exists(),
                 'Unexpected premature APK assembly')
    fork.require(not (workspace/'build/app/outputs/flutter-apk/app-debug.apk').exists(),
                 'Unexpected debug APK assembly')
    fork.require(source_identity_for(run,QA,bridge_python)==source_identity
                 and git_identity(workspace)[1]==os.environ['QA_EXPECTED_TREE'],
                 'Exact pre-sign source/QA/upstream/bridge/derived tree changed during fresh gates')
    print('Exact FORK, fresh Flutter, wire, JVM and native instrumentation gates satisfied; release APK assembly NOT RUN',flush=True)

if __name__=='__main__':
    main()
