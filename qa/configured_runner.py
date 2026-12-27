#!/usr/bin/env python3
"""QA-only adapter for the exact project build runner; no app source edits."""
import base64
import hashlib
import os
from pathlib import Path
import sys
import shutil
import xml.etree.ElementTree as ET

ROOT = Path(os.environ['QA_EXACT_ROOT']).resolve(strict=True)
sys.path.insert(0, str(ROOT / 'scripts'))
import android_baseline as baseline
from baseline_retry import run_lint
from foreground_timing_diagnostic import foreground_timing_diagnostic
from sequential_qa import copy_public_modules
from warm_dependency import verify_seed

RUNTIME_DEFINES = (
    '--dart-define=NTF_ZULIP_ORIGIN=https://127.0.0.1:18765',
    '--dart-define=NTF_BOT_USER_ID=77',
    '--dart-define=NTF_PUBLIC_URL=https://127.0.0.1:18766',
)
TEST_DEFINES = (
    '--dart-define=NTF_ZULIP_ORIGIN=https://zulip.example.invalid',
    '--dart-define=NTF_BOT_USER_ID=77',
    '--dart-define=NTF_PUBLIC_URL=https://ntfy.example.invalid',
)
run_original = baseline.run
build_count = 0
apk_digest = None
cache_seeded = False
GRADLE_DEFINES = "-Pdart-defines=" + ",".join(
    base64.b64encode(flag.removeprefix("--dart-define=").encode()).decode()
    for flag in RUNTIME_DEFINES
)


def run_configured(argv, cwd, env, capture=False):
    global build_count, apk_digest, cache_seeded
    cache_dir = env.get('QA_PUBLIC_GRADLE_CACHE_DIR')
    if cache_dir and not cache_seeded:
        cache_seeded = True
        if env.get('QA_PUBLIC_GRADLE_CACHE_HIT') == 'true':
            target=Path(env['GRADLE_USER_HOME'])/'caches/modules-2'
            try:
                copy_public_modules(Path(cache_dir),target)
                print('QA public Gradle dependency cache restored into isolated HOME',flush=True)
            except OSError:
                # The destination is only the newly-created isolated
                # dependency cache. Never retain a partial failed restore.
                shutil.rmtree(target,ignore_errors=True)
                print('QA public dependency cache restore unavailable; use normal pinned downloads',flush=True)
        elif env.get('QA_PUBLIC_GRADLE_SEED_DIR'):
            # Independent Gradle preflight already resolved the exact repeatedly
            # throttled dependency. Import its normal cache before any native
            # build work; no unverified fallback to the expensive old path.
            seed=Path(env['QA_PUBLIC_GRADLE_SEED_DIR'])
            target=Path(env['GRADLE_USER_HOME'])/'caches/modules-2'
            try:
                digest=verify_seed(seed)
                copy_public_modules(seed,target)
                if verify_seed(target)!=digest:
                    raise RuntimeError('Exact dependency seed digest mismatch')
                print('QA warmed public Gradle dependency seed imported: SHA256='+digest,flush=True)
            except (OSError,RuntimeError) as error:
                raise baseline.fork.ForkError('INFRA BLOCKED: verified dependency seed import failed') from error
    if list(argv[1:]) == ['--all', '--no-pub', 'analyze', 'test'] and env.get('QA_REUSE_RUN5_FLUTTER') == '1':
        baseline.fork.require(baseline.fork.git_text(ROOT, 'rev-parse', 'HEAD') == 'bdeb78a89fa2e5091e7794d448d2e76d4b0884ea',
                              'Run 5 Flutter evidence applies only to the verified test-only successor')
        print('Flutter analyze/full/configured checks NOT RUN in this API33-only retry; app/Flutter source unchanged from PASS in run 52098203250.', flush=True)
        return None
    if Path(argv[0]).name == 'flutter' and list(argv[1:3]) == ['build', 'apk']:
        if '--config-only' not in argv:
            build_count += 1
            baseline.fork.require(build_count == 1, 'Expected exactly one app build')
            gradle = Path(cwd) / 'tools/gradle'
            # Refuse to assemble a new app when known native gates fail.
            # Lint runs after --config-only, not after the APK assembly.
            try:
                run_lint([gradle, '-q', ':app:lintDebug', GRADLE_DEFINES], cwd, env, retry_delays=(120, 240, 480))
            except RuntimeError as error:
                report = Path(cwd) / 'build/app/reports/lint-results-debug.xml'
                if report.is_file():
                    for issue in ET.parse(report).getroot().findall('issue'):
                        location=issue.find('location')
                        print(f"LINT {issue.get('id')} line={location.get('line','?') if location is not None else '?'} {issue.get('message')}",flush=True)
                raise baseline.fork.ForkError(str(error)) from error
            run_original([gradle, GRADLE_DEFINES, ':app:testDebugUnitTest'], cwd, env)
            # Save only after successful native dependency gates; this is
            # independent of subsequent APK assembly or Android smoke.
            if cache_dir and env.get('QA_PUBLIC_GRADLE_CACHE_HIT') != 'true':
                stage=Path(cache_dir)
                try:
                    copy_public_modules(Path(env['GRADLE_USER_HOME'])/'caches/modules-2',stage)
                    if (stage/'files-2.1').is_dir():
                        (stage.parent/'qa-public-gradle-cache-ready').write_text('lint/JVM gates PASS\n')
                        print('QA public dependency cache ready before app assembly',flush=True)
                except OSError:
                    print('QA public dependency cache save unavailable; no cache readiness marker',flush=True)
        argv = [*argv, *RUNTIME_DEFINES]
    if list(argv[1:]) == ['-q', ':app:lintDebug']:
        # Lint and JVM unit tests have already passed earlier on this tree.
        if env.get('QA_MANAGED_ONLY') == '1':
            print('Native instrumentation APK assembly not repeated: managed-only actual follow-up',flush=True)
            result = None
        elif env.get('QA_FOREGROUND_TIMING_DIAGNOSTIC') == '1':
            with foreground_timing_diagnostic(cwd):
                result = run_original([argv[0], GRADLE_DEFINES, ':app:assembleDebugAndroidTest'], cwd, env)
        else:
            result = run_original([argv[0], GRADLE_DEFINES, ':app:assembleDebugAndroidTest'], cwd, env)
    else:
        result = run_original(argv, cwd, env, capture=capture)
    if list(argv[1:]) == ['pub', 'get', '--enforce-lockfile']:
        qa = Path(__file__).resolve().parent
        temp_test = cwd / 'test/qa_fixture_export_test.dart'
        fixture_path = cwd.parent / 'synthetic-fixture.json'
        baseline.fork.require(not temp_test.exists() and not fixture_path.exists(), 'Expected fresh synthetic fixture paths')
        shutil.copyfile(qa / 'fixture_export_test.dart', temp_test)
        try:
            run_original([argv[0], 'test', '--no-pub', 'test/qa_fixture_export_test.dart'], cwd,
                         {**env, 'QA_FIXTURE_PATH': str(fixture_path)})
            run_original([sys.executable, qa / 'test_fixture_wire.py', fixture_path], cwd, env)
        finally:
            temp_test.unlink()
        managed_test = cwd / 'test/qa_managed_fixture_export_test.dart'
        managed_path = cwd.parent / 'managed-fixture.json'
        baseline.fork.require(not managed_test.exists() and not managed_path.exists(), 'Expected fresh managed fixture paths')
        shutil.copyfile(qa / 'managed_fixture_export_test.dart', managed_test)
        try:
            run_original([argv[0], 'test', '--no-pub', 'test/qa_managed_fixture_export_test.dart'], cwd,
                         {**env, 'QA_MANAGED_FIXTURE_PATH': str(managed_path)})
            baseline.fork.require(managed_path.is_file(), 'Managed fixture export missing')
        finally:
            managed_test.unlink()
        tls_dir = cwd.parent / 'synthetic-tls'
        run_original(['bash', qa / 'make_tls.sh', tls_dir], cwd, env)
        run_original([os.environ['QA_BRIDGE_PYTHON'], qa / 'managed_preflight.py', managed_path, tls_dir], cwd, env)
        run_original([os.environ['QA_BRIDGE_PYTHON'], qa / 'managed_preflight.py', managed_path, tls_dir, '--negative-enrollment'], cwd, env)
    if Path(argv[0]).name == 'flutter' and list(argv[1:3]) == ['build', 'apk'] and '--config-only' not in argv:
        apk = cwd / 'build/app/outputs/flutter-apk/app-debug.apk'
        with apk.open('rb') as stream:
            apk_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        (cwd.parent / 'configured-apk.sha256').write_text(apk_digest + '\n')
        print('Configured APK SHA256 before native tests=' + apk_digest, flush=True)
    if list(argv[1:]) == ['--all', '--no-pub', 'analyze', 'test']:
        flutter = Path(env['PATH'].split(os.pathsep)[0]) / 'flutter'
        run_original([flutter, 'test', '--no-pub', *TEST_DEFINES, 'test/ntf',
                      'test/model/push_device_test.dart', 'test/notifications/receive_test.dart',
                      'test/notifications/android_display_test.dart'], cwd, env)
    if list(argv[1:]) == ['-q', ':app:lintDebug']:
        apk = cwd / 'build/app/outputs/flutter-apk/app-debug.apk'
        with apk.open('rb') as stream:
            after = hashlib.file_digest(stream, 'sha256').hexdigest()
        baseline.fork.require(apk_digest is not None and after == apk_digest,
                              'Configured APK changed during native test preparation')
    return result


if __name__ == '__main__':
    baseline.run = run_configured
    sys.argv[1:1] = ['--root', str(ROOT)]
    result = baseline.main()
    if result == 0 and build_count != 1:
        raise SystemExit('Configured app build not observed')
    sys.exit(result)
