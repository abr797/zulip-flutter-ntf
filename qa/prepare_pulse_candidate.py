#!/usr/bin/env python3
"""Scoped native-only diagnostic; no permanent signing or full release gates."""
import json
import os
from pathlib import Path
import re
import shutil
import sys

ROOT=Path(os.environ['QA_EXACT_ROOT']).resolve(strict=True)
QA=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'scripts'))
import android_baseline as baseline
from sequential_qa import copy_public_modules
from warm_dependency import verify_seed

def main():
    fork=baseline.fork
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
    run.mkdir()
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
    # #35 already established Flutter/bridge/JVM/recipient gates. This
    # diagnostic-only branch does not repeat those or sign a release APK.
    print('Native-only diagnostic: full Flutter/JVM/lint/wire, clipboard, signed APK and matrix NOT RUN',flush=True)
    tls=run/'synthetic-tls'
    execute(['bash',QA/'make_tls.sh',tls])
    # Build only the disposable test variant with the exact locked Gradle/JDK.
    gradle=workspace/'tools/gradle'
    def check_gradle():
        version=execute([gradle,'--version'],capture=True)
        fork.require(re.search(r'^Gradle '+re.escape(pin['gradle'])+r'\s*$',version,re.M),'Gradle pin mismatch')
        fork.require(re.search(r'^Launcher JVM:\s+'+str(pin['jdk_major'])+r'(?:\.|\s|$)',version,re.M),'Gradle launcher JDK mismatch')
        fork.require(re.search(r'^Daemon JVM:\s+'+re.escape(str(jdk))+r'(?:\s|$)',version,re.M),'Gradle daemon JDK mismatch')
    execute([flutter,'build','apk','--debug','--config-only'])
    check_gradle()
    # This one exact test-only diagnostic patch is applied after fork verification.
    # Never use this directory to assemble or sign a release candidate.
    patch=QA/'native_foreground_startup.patch'
    execute(['git','apply','--check',patch])
    execute(['git','apply',patch])
    try:
        execute([gradle,':app:assembleDebug',':app:assembleDebugAndroidTest','-Ptarget-platform=android-x64'])
        execute(['bash',QA/'native_device.sh',run,QA,os.environ['QA_BRIDGE_PYTHON'],'33',sdk,'native-preflight'])
    finally:
        execute(['git','apply','--reverse',patch])
        fork.require(not fork.git(workspace,'status','--porcelain','--untracked-files=all'),
                     'Diagnostic changed tracked or unknown source files')
        for directory in (workspace/'build/app/outputs/apk/debug',workspace/'build/app/outputs/apk/androidTest'):
            if directory.exists(): shutil.rmtree(directory)
        (workspace/'build/app/outputs/flutter-apk/app-debug.apk').unlink(missing_ok=True)
    fork.require(not fork.git(workspace,'status','--porcelain','--untracked-files=all'),
                 'Diagnostic changed tracked or unknown source files')
    fork.require(not (workspace/'build/app/outputs/flutter-apk/app-release.apk').exists(),
                 'Unexpected release APK assembly')
    print('Native-only diagnostic complete; no permanent APK or release acceptance',flush=True)

if __name__=='__main__':
    main()
