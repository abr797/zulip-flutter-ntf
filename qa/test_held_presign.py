"""Contract models for held pre-sign preparation, not signing/device evidence."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

QA=Path(__file__).resolve().parent
DRAFT=QA/'ntf-ux05-pre-sign.yml'
ACTIVE=QA.parent/'.github/workflows/ntf-ux05-qa.yml'


def command_body(text, name):
    """Fixed workflow step shell boundary, execute/check the real body."""
    section=text.split('      - name: '+name+'\n',1)[1]
    section=section.split('\n      - name:',1)[0]
    body=section.split('        run: |\n',1)[1]
    lines=body.splitlines()
    if any(line and not line.startswith('          ') for line in lines):
        raise AssertionError('Unexpected workflow script indentation')
    return '\n'.join(line[10:] for line in lines)+'\n'


class HeldPreSignTest(unittest.TestCase):
    def draft(self):
        return DRAFT.read_text()

    def test_off_workflow_path_and_actual_unconditional_hold(self):
        text=self.draft()
        self.assertNotIn(str(DRAFT.relative_to(QA.parent)), ACTIVE.read_text().split('run: |',1)[0])
        self.assertNotIn('ntf-ux05-pre-sign.yml', [x.name for x in ACTIVE.parent.glob('*')])
        self.assertIn('permissions:\n  contents: read\n',text)
        self.assertIn('    steps:\n      - name: Hard pre-sign hold\n        shell: bash\n        timeout-minutes: 1\n        run: |\n',text)
        hard=command_body(text,'Hard pre-sign hold')
        with tempfile.TemporaryDirectory() as d:
            result=subprocess.run(['/bin/bash','-c',hard],cwd=d,
                                  env={'PATH':'/nonexistent','QA_SCOPE_READY':'true','QA_PHYSICAL_AUDIO_READY':'true'},
                                  capture_output=True,text=True,timeout=5)
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(result.stdout,'')
            self.assertIn('Pre-sign workflow BLOCKED',result.stderr)
            self.assertEqual(list(Path(d).iterdir()),[])
        for banned in ('secrets.', 'upload-artifact', 'gh release', 'contents: write', 'sign_pulse_candidate.sh', 'pull_request', 'continue-on-error: true\n        shell:'):
            self.assertNotIn(banned,text)

    def test_active_workflow_is_independently_host_only(self):
        text=ACTIVE.read_text()
        self.assertIn("on:\n  push:\n    branches: ['qa/ntf-ux05-20261230']\npermissions:\n  contents: read\n",text)
        self.assertIn("if: github.repository == 'abr797/zulip-flutter-ntf' && github.ref == 'refs/heads/qa/ntf-ux05-20261230'",text)
        self.assertIn('concurrency:\n  group: park-ntf-isolated\n  cancel-in-progress: false',text)
        names=re.findall(r'^      - name: (.+)$',text,re.M)
        self.assertEqual(names,['Exact reviewed QA and fresh actual main KISS/admission',
                                'Held pre-sign/source identity models, receipt and host regressions',
                                'Recheck live main and explicitly record limited evidence'])
        for known in ('uses:', 'secrets.', 'upload-artifact', 'gh release', 'contents: write',
                      'workflow_dispatch:', 'pull_request:', 'sdkmanager', 'avdmanager',
                      'flutter build', ':app:', 'apksigner', 'adb install', 'curl ',
                      'continue-on-error:', 'always()', 'QA_RUN_DIR'):
            self.assertNotIn(known,text)
        middle=command_body(text,names[1])
        self.assertIn('python3 -m unittest -v test_held_presign',middle)
        self.assertIn('validate_registry(actual)',middle)
        self.assertIn("=={'personal-physical-audio'}",middle)
        self.assertIn('raise SystemExit',middle)
        # Exact allowed executable command forms; script paths are syntax checked
        # only. A new provisioning/signing/publishing step requires new review.
        for line in middle.splitlines()[:middle.splitlines().index("python3 - <<'PY'")]:
            if line.startswith('  ') or line.startswith('    '):
                continue  # unittest argument continuations
            self.assertTrue(line.startswith(('set -euo pipefail','cd ', 'python3 -m py_compile ',
                                             'bash -n ', 'python3 -m unittest -v ')),line)
        for name in (names[0],names[2]):
            self.assertIn('timeout -k 2s 60s bash "$RUNNER_TEMP/ntf/qa/check_ntf_ux05_main.sh"',command_body(text,name))

    def test_actual_incomplete_registry_refuses_before_provisioning(self):
        text=self.draft()
        body=command_body(text,'Complete mandatory manifest before provisioning')
        with tempfile.TemporaryDirectory() as d:
            # Read-only invocation of the actual registry boundary; no Android.
            root=Path(d)
            (root/'ntf').symlink_to(QA.parent,target_is_directory=True)
            result=subprocess.run(['/bin/bash','-c',body],cwd=d,env={**os.environ,'RUNNER_TEMP':d},
                                  text=True,capture_output=True,timeout=15)
            from sequential_qa import acceptance_registry
            from stage_b_manifest import REQUIRED_CASES
            actual=acceptance_registry()
            complete=len(actual)==len(set(actual))==len(REQUIRED_CASES) and set(actual)==set(REQUIRED_CASES)
            self.assertEqual(result.returncode==0,complete)
            if set(REQUIRED_CASES)-set(actual):
                self.assertIn('Incomplete mandatory registry',result.stderr)
        self.assertLess(text.index('Complete mandatory manifest before provisioning'),text.index('Provision exact locked SDKs'))

    def test_managed_exact_wire_rejects_nonisolated_or_optimized_parent_before_fixture_read(self):
        import sys
        from candidate_receipt import child_python_flags
        with tempfile.TemporaryDirectory() as d:
            run=Path(d)
            script=[str(QA/'managed_preflight.py'),str(run/'missing.json'),str(run/'tls'),'--exact-pre-sign']
            for flags in (['-B'], ['-O',*child_python_flags(run)]):
                result=subprocess.run([sys.executable,*flags,*script],capture_output=True,text=True,timeout=5)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Managed preflight failed: RuntimeError',result.stderr)
                self.assertEqual(list(run.iterdir()),[])

    def test_all_required_fresh_gates_in_order(self):
        text=self.draft()
        names=('Hard pre-sign hold','Exact accepted source and reviewed QA harness',
               'Complete mandatory manifest before provisioning','Restore only public Gradle dependency cache',
               'Provision exact locked SDKs','Exact bridge test checkout and isolated dependency environment',
               'Verify public predecessor and official reference','Fresh exact Flutter/native gates and synthetic wire',
               'Recheck live main, QA and predecessor')
        positions=[text.index('      - name: '+name) for name in names]
        self.assertEqual(positions,sorted(positions))
        for marker in ('QA_EXPECTED_MAIN: 09ab2a6356d0cef5d48240e3a3634e6a2439d522',
                       'QA_EXPECTED_TREE: 5f1e8a1081077539741e1603c66b27fc77743f4b',
                       '92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1','25fe40cf515d351ab1a03bdba50843450e91238d',
                       'a29b620b741a1f1a5a0e371c87a59d06f4984865','37.0.3-16887417','37.3.10.0',
                       'scripts/fork.py load','scripts/fork.py save','scripts/fork.py verify',
                       'python3 -m unittest discover -s tests -v','test_ntf_ux05_preflight.py',
                       'QA_BRIDGE_ROOT','QA_PREDECESSOR_APK','-X "pycache_prefix=$QA_RUN_DIR/stage-b-unused-pycache"',
                       'prepare_pulse_candidate.py','No permanent signing'):
            self.assertIn(marker,text)
        # Each step has its own cap; reserve hosted job margin and native
        # cleanup before the preflight step can expire.
        job=int(re.search(r'^    timeout-minutes: (\d+)$',text,re.M).group(1))
        limits=[]
        for block in text.split('      - name: ')[1:]:
            step=re.findall(r'^        timeout-minutes: (\d+)$',block,re.M)
            self.assertEqual(len(step),1)
            limits.append(int(step[0]))
        self.assertGreaterEqual(job-sum(limits),20)
        preflight=next(block for block in text.split('      - name: ')[1:]
                       if block.startswith('Fresh exact Flutter/native gates'))
        self.assertGreaterEqual(int(re.search(r'^        timeout-minutes: (\d+)$',preflight,re.M).group(1)),125)
        prepare=(QA/'prepare_pulse_candidate.py').read_text()
        self.assertIn('time.monotonic()-started <= 90*60',prepare)
        self.assertIn("['timeout','-k','240s','25m','bash',QA/'native_device.sh'",prepare)
        self.assertLess(3+90+25+4,125)
        # Only explicitly safe public cache restore/save may continue on error.
        for block in text.split('      - name: ')[1:]:
            if 'continue-on-error: true' in block:
                self.assertIn('uses: actions/cache/',block)
            if '        if:' in block:
                self.assertNotIn('always()',block)
                self.assertNotIn('!cancelled()',block)
        # Parse all actual shell bodies with the system Bash, without executing.
        for name in re.findall(r'^      - name: (.+)$',text,re.M):
            section=text.split('      - name: '+name+'\n',1)[1].split('\n      - name:',1)[0]
            if '        run: |\n' in section:
                result=subprocess.run(['/bin/bash','-n'],input=command_body(text,name),text=True,capture_output=True)
                self.assertEqual(result.returncode,0,result.stderr)


class PublicPredecessorModel(unittest.TestCase):
    def test_exact_release_metadata_refuses_drift_and_duplicate_fields(self):
        import json
        expected={'id':501506237,'tag_name':'pulse-v30.0.275-1','draft':False,'prerelease':False,
                  'assets':[{'id':961021306,'name':'pulse.apk','state':'uploaded','size':82578959,
                             'digest':'sha256:d835102a96c12d3d6d04473eca9557c1a28c6ea6b78a589225c9d0943874dc5d',
                             'browser_download_url':'https://github.com/abr797/zulip-flutter-ntf/releases/download/pulse-v30.0.275-1/pulse.apk'}]}
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/'public.json'
            import sys
            cli=[sys.executable,'-B',str(QA/'check_public_predecessor.py'),str(file)]
            good=json.dumps(expected)
            file.write_text(good)
            self.assertEqual(subprocess.run(cli,capture_output=True,timeout=5).returncode,0)
            bad=[{**expected,'id':501506238},{**expected,'tag_name':'pulse-v30.0.276-1'},
                 {**expected,'draft':True},{**expected,'prerelease':True},{**expected,'assets':[]},
                 {**expected,'assets':expected['assets']*2},
                 {**expected,'assets':[{**expected['assets'][0],'digest':'sha256:'+'1'*64}]},
                 {**expected,'assets':[{**expected['assets'][0],'size':1}]},
                 {**expected,'assets':[{**expected['assets'][0],'browser_download_url':'https://wrong.invalid/file'}]}]
            for value in [*map(json.dumps,bad),good.replace('"draft": false','"draft": true, "draft": false')]:
                file.write_text(value)
                result=subprocess.run(cli,capture_output=True,text=True,timeout=5)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(result.stdout,'')
                self.assertIn('Public predecessor BLOCKED',result.stderr)
                self.assertNotIn('wrong.invalid',result.stderr)


if __name__=='__main__':unittest.main()
