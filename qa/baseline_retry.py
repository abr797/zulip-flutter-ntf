#!/usr/bin/env python3
"""Retry only the exact lint command after an explicit Maven HTTP 429."""
import os
from pathlib import Path
import subprocess
import shutil
import sys
import time


def run_lint(argv, cwd, env, *, runner=subprocess.run, sleep=time.sleep, retry_delays=(30, 60)):
    for attempt in range(len(retry_delays)+1):
        print(f"+ {' '.join(map(str, argv))} (lint attempt {attempt+1}/{len(retry_delays)+1})", flush=True)
        result = runner(list(map(str, argv)), cwd=cwd, env=env, text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(result.stdout, end='', flush=True)
        print(f"exit={result.returncode}", flush=True)
        if result.returncode == 0:
            return result.stdout
        if ('Received status code 429 from server: Too Many Requests' not in result.stdout
            or 'https://repo.maven.apache.org/maven2/' not in result.stdout
            or attempt == len(retry_delays)):
            raise RuntimeError(f'Exact lint failed exit={result.returncode}')
        print('Transient Maven rate limit; retry lint only, no APK rebuild', flush=True)
        sleep(retry_delays[attempt])


def main():
    root = Path(os.environ['QA_EXACT_ROOT']).resolve(strict=True)
    sys.path.insert(0, str(root / 'scripts'))
    import android_baseline
    original = android_baseline.run

    def run(argv, cwd, env, capture=False):
        if list(argv[1:]) == ['pub', 'get', '--enforce-lockfile']:
            result = original(argv, cwd, env, capture=capture)
            # Validate the exact synthetic API response before building an APK.
            qa = Path(__file__).resolve().parent
            temp_test = cwd / 'test/qa_fixture_export_test.dart'
            fixture_path = cwd.parent / 'synthetic-fixture.json'
            android_baseline.fork.require(not temp_test.exists() and not fixture_path.exists(),
                                          'Expected fresh synthetic fixture paths')
            shutil.copyfile(qa / 'fixture_export_test.dart', temp_test)
            try:
                original([argv[0], 'test', '--no-pub', 'test/qa_fixture_export_test.dart'], cwd,
                         {**env, 'QA_FIXTURE_PATH': str(fixture_path)})
                original([sys.executable, qa / 'test_fixture_wire.py', fixture_path], cwd, env)
                print('Exact synthetic raw API fixture preflight PASS before APK build', flush=True)
            finally:
                temp_test.unlink()
            return result
        if list(argv[1:]) != ['-q', ':app:lintDebug']:
            return original(argv, cwd, env, capture=capture)
        try:
            return run_lint(argv, cwd, env)
        except RuntimeError as error:
            raise android_baseline.fork.ForkError(str(error)) from error

    android_baseline.run = run
    sys.argv[1:1] = ['--root', str(root)]
    return android_baseline.main()


if __name__ == '__main__':
    sys.exit(main())
