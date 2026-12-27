#!/usr/bin/env python3
"""Resolve the repeatedly rate-limited exact public JAR before Android setup.

Use the exact upstream-pinned Gradle distribution and its normal Maven Central
resolver/cache. No replacement repository, dependency substitution, fabricated
metadata, APK or production access.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import zipfile

from sequential_qa import copy_public_modules

MODULE = Path('org.robolectric/nativeruntime-dist-compat/1.0.16')
ARTIFACT = 'nativeruntime-dist-compat-1.0.16.jar'
BUILD = """repositories { mavenCentral() }
configurations {
    warm {
        canBeConsumed = false
        canBeResolved = true
        transitive = false
    }
}
dependencies { warm('org.robolectric:nativeruntime-dist-compat:1.0.16') }
tasks.register('warmPinnedDependency') {
    doLast {
        def jar = configurations.warm.singleFile
        if (jar.name != 'nativeruntime-dist-compat-1.0.16.jar' || jar.length() == 0) {
            throw new GradleException('Exact public dependency JAR not resolved')
        }
        println('Exact public dependency resolved by Gradle')
    }
}
"""


def verify_seed(modules):
    """Require one actual Gradle file-store JAR with its content-addressed SHA1."""
    paths=list((modules/'files-2.1'/MODULE).glob('*/'+ARTIFACT))
    if len(paths)!=1:
        raise RuntimeError('Exact public dependency missing or ambiguous in Gradle file store')
    jar=paths[0]
    if jar.is_symlink() or any(p.is_symlink() for p in jar.parents if p==modules or modules in p.parents):
        raise RuntimeError('Unexpected symlink in public dependency cache')
    with jar.open('rb') as stream:
        sha1=hashlib.file_digest(stream,'sha1').hexdigest()
    if sha1!=jar.parent.name or not zipfile.is_zipfile(jar):
        raise RuntimeError('Exact public dependency integrity not verified')
    with jar.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def warm_dependency(gradle_executable, java_home, warm, stage, *, restore=False,
                    runner=subprocess.run, sleep=time.sleep):
    # All state stays in a new disposable runner directory.
    warm=warm.resolve()
    stage=stage.absolute()
    if stage.is_symlink() or warm==stage or warm in stage.parents or stage in warm.parents:
        raise RuntimeError('Invalid isolated dependency staging path')
    warm.mkdir(parents=True,exist_ok=False)
    home=warm/'home'
    home.mkdir()
    temp=home/'tmp'
    temp.mkdir()
    gradle=home/'gradle'
    modules=gradle/'caches/modules-2'
    project=warm/'project'
    project.mkdir()
    (project/'settings.gradle').write_text("rootProject.name = 'qa-public-dependency-warm'\n")
    (project/'build.gradle').write_text(BUILD)
    if restore:
        try:
            verify_seed(stage)
            copy_public_modules(stage,modules)
            verify_seed(modules)
            print('QA independent seed cache restored; Gradle resolution still required',flush=True)
        except (OSError,RuntimeError):
            shutil.rmtree(modules,ignore_errors=True)
            print('QA seed cache unavailable or invalid; resolve from pinned Maven Central',flush=True)
    env={'HOME':str(home),'GRADLE_USER_HOME':str(gradle),'JAVA_HOME':str(java_home),
         'JAVA_TOOL_OPTIONS':f'-Djava.io.tmpdir="{temp}" -Duser.home="{home}"',
         'PATH':str(java_home/'bin')+os.pathsep+os.environ.get('PATH',''), 'CI':'true'}
    argv=[str(gradle_executable),'--no-daemon','--console=plain','--project-dir',str(project),'warmPinnedDependency']
    for attempt, delay in enumerate((60,120,0),1):
        print(f'QA actual Gradle dependency resolution attempt {attempt}/3',flush=True)
        result=runner(argv,cwd=project,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
        print(result.stdout,end='',flush=True)
        print(f'exit={result.returncode}',flush=True)
        if result.returncode==0:
            digest=verify_seed(modules)
            # Save the normal Gradle module cache, not the entire Gradle home.
            if stage.exists():
                shutil.rmtree(stage)
            copy_public_modules(modules,stage)
            if verify_seed(stage)!=digest:
                raise RuntimeError('Public dependency seed copy failed integrity check')
            print('QA actual pinned Gradle dependency seed SHA256='+digest,flush=True)
            return
        transient=('https://repo.maven.apache.org/maven2/' in result.stdout and
                   re.search(r'Received status code (?:429|5[0-9]{2}) from server:',result.stdout))
        if not transient or not delay:
            raise RuntimeError('Exact dependency preflight failed; Android setup/build NOT RUN')
        print('QA transient Maven error, bounded wait before dependency-only retry',flush=True)
        sleep(delay)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gradle_executable',type=Path)
    parser.add_argument('java_home',type=Path)
    parser.add_argument('warm',type=Path)
    parser.add_argument('stage',type=Path)
    parser.add_argument('--restore',action='store_true')
    args=parser.parse_args()
    try:
        warm_dependency(args.gradle_executable.resolve(strict=True),args.java_home.resolve(strict=True),
                        args.warm,args.stage,restore=args.restore)
    except (OSError,RuntimeError,subprocess.SubprocessError) as error:
        print(f'INFRA BLOCKED: pinned dependency preflight: {type(error).__name__}; no Android build',flush=True)
        return 2
    return 0


if __name__=='__main__': sys.exit(main())
