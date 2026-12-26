#!/usr/bin/env python3
"""Retry only the exact lint command after an explicit Maven HTTP 429."""
import os
from pathlib import Path
import subprocess
import sys
import time


def run_lint(argv, cwd, env, *, runner=subprocess.run, sleep=time.sleep):
    for attempt in range(3):
        print(f"+ {' '.join(map(str, argv))} (lint attempt {attempt+1}/3)", flush=True)
        result = runner(list(map(str, argv)), cwd=cwd, env=env, text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(result.stdout, end='', flush=True)
        print(f"exit={result.returncode}", flush=True)
        if result.returncode == 0:
            return result.stdout
        if ('Received status code 429 from server: Too Many Requests' not in result.stdout
            or 'https://repo.maven.apache.org/maven2/' not in result.stdout
            or attempt == 2):
            raise RuntimeError(f'Exact lint failed exit={result.returncode}')
        print('Transient Maven rate limit; retry lint only, no APK rebuild', flush=True)
        sleep(30 * (attempt+1))


def main():
    root = Path(os.environ['QA_EXACT_ROOT']).resolve(strict=True)
    sys.path.insert(0, str(root / 'scripts'))
    import android_baseline
    original = android_baseline.run

    def run(argv, cwd, env, capture=False):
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
