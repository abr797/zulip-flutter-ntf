"""Exact locked derived lint diagnostics, stopping before any APK build."""
import base64
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(os.environ['QA_EXACT_ROOT']).resolve(strict=True)
sys.path.insert(0, str(ROOT / 'scripts'))
import android_baseline as baseline
from baseline_retry import run_lint

DEFINES = ('NTF_ZULIP_ORIGIN=https://127.0.0.1:18765','NTF_BOT_USER_ID=77',
           'NTF_PUBLIC_URL=https://127.0.0.1:18766')
GRADLE_DEFINES = '-Pdart-defines=' + ','.join(base64.b64encode(x.encode()).decode() for x in DEFINES)
original = baseline.run

class Finished(Exception):
    pass

def diagnostic(argv, cwd, env, capture=False):
    if list(argv[1:]) == ['--all','--no-pub','analyze','test']:
        print('Flutter analyze/test already executed in actual run #3; not repeated for lint diagnosis',flush=True)
        return ''
    if Path(argv[0]).name == 'flutter' and list(argv[1:3]) == ['build','apk']:
        if '--config-only' not in argv:
            print('Skipping actual APK assembly by design',flush=True)
            return ''
        argv = [*argv,*('--dart-define='+x for x in DEFINES)]
    if list(argv[1:]) == ['-q',':app:lintDebug']:
        result=0
        try:
            run_lint([*argv,GRADLE_DEFINES],cwd,env)
        except RuntimeError:
            result=1
        report=Path(cwd)/'build/app/reports/lint-results-debug.xml'
        if not report.is_file():
            raise RuntimeError('Full lint XML report missing; inspect environment failure')
        issues=ET.parse(report).getroot().findall('issue')
        for issue in issues:
            where=issue.find('location')
            file=where.get('file','') if where is not None else ''
            if str(cwd)+'/' in file: file=file.split(str(cwd)+'/',1)[1]
            line=where.get('line','?') if where is not None else '?'
            print(f"LINT {issue.get('severity')} {issue.get('id')} {file}:{line} {issue.get('message')}",flush=True)
        print(f'Complete lint diagnostic: {len(issues)} issues, lint exit={result}',flush=True)
        baseline.fork.require(not list(Path(cwd).glob('build/app/outputs/**/*.apk')),'Unexpected APK produced')
        baseline.fork.require(not baseline.fork.git(cwd,'status','--porcelain','--untracked-files=all'),'Source changed during lint diagnosis')
        raise Finished(result)
    return original(argv,cwd,env,capture=capture)

baseline.run=diagnostic
sys.argv[1:1]=['--root',str(ROOT)]
try:
    sys.exit(baseline.main())
except Finished as done:
    sys.exit(done.args[0])
