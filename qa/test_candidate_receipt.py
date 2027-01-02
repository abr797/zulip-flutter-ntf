"""Host models for the same-candidate result boundary, not device evidence."""
import hashlib
import json
import os
import subprocess
import sys
import venv
import tempfile
import unittest
from pathlib import Path
from candidate_receipt import write_receipt, require_receipt
from stage_b_manifest import REQUIRED_CASES

IDENTITY={'candidate_sha256':'a'*64,'source_sha':'b'*40,'derived_tree':'c'*40,
          'qa_sha':'d'*40,'bridge_sha':'e'*40,'upstream_sha':'f'*40,'run_id':'123','run_attempt':'1','job':'qa'}
FULL=[(c,'PASS') for c in REQUIRED_CASES]


class CandidateReceiptModels(unittest.TestCase):
    def test_exact_complete_receipt_pass_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'stage-b-result.json'
            write_receipt(p,IDENTITY,FULL)
            require_receipt(p,IDENTITY)
            with self.assertRaises(FileExistsError):write_receipt(p,IDENTITY,FULL)

    def test_reject_failure_unknown_missing_duplicate_and_different_identity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'stage-b-result.json'
            for rows in (FULL[:-1],FULL+[(FULL[0][0],'PASS')],FULL+[('unexpected','PASS')],
                         [(FULL[0][0],'FAIL'),*FULL[1:]],[(FULL[0][0],'BLOCKED'),*FULL[1:]],
                         [(FULL[0][0],'NOT RUN'),*FULL[1:]]):
                with self.subTest(rows=len(rows),first=rows[0]):
                    p.unlink(missing_ok=True)
                    try:write_receipt(p,IDENTITY,rows)
                    except (ValueError,RuntimeError):continue
                    with self.assertRaises((ValueError,RuntimeError)):require_receipt(p,IDENTITY)
            p.unlink(missing_ok=True)
            write_receipt(p,IDENTITY,FULL)
            for key,other in (('candidate_sha256','f'*64),('qa_sha','f'*40),('source_sha','f'*40),('bridge_sha','f'*40),('upstream_sha','e'*40),('run_id','124'),('run_attempt','2'),('job','other')):
                with self.assertRaises(RuntimeError):require_receipt(p,{**IDENTITY,key:other})
            value=json.loads(p.read_text());value['cases'].append(value['cases'][0]);p.write_text(json.dumps(value))
            with self.assertRaises((ValueError,RuntimeError)):require_receipt(p,IDENTITY)

    def test_reject_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'stage-b-result.json'
            write_receipt(p,IDENTITY,FULL)
            p.write_text(p.read_text().replace('"schema":1','"schema":1,"schema":1'))
            with self.assertRaises((ValueError,RuntimeError)):require_receipt(p,IDENTITY)

    def test_receipt_rejects_nonprivate_symlink_oversized_and_parent_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'stage-b-result.json'
            write_receipt(p,IDENTITY,FULL)
            p.chmod(0o644)
            with self.assertRaises((ValueError,RuntimeError)):require_receipt(p,IDENTITY)
            p.chmod(0o600)
            q=Path(d)/'linked.json'
            q.symlink_to(p)
            with self.assertRaises((OSError,ValueError,RuntimeError)):require_receipt(q,IDENTITY)
            q.unlink()
            q.hardlink_to(p)
            with self.assertRaises((OSError,ValueError,RuntimeError)):require_receipt(p,IDENTITY)
            q.unlink()
            q.mkdir()
            with self.assertRaises((OSError,ValueError,RuntimeError)):require_receipt(q,IDENTITY)
            orig=p.read_text()
            p.write_text(orig+' '*65536)
            with self.assertRaises((ValueError,RuntimeError)):require_receipt(p,IDENTITY)
            value=json.loads(orig)
            value['parents']['personal-audio']='FAIL'
            p.write_text(json.dumps(value))
            with self.assertRaises((ValueError,RuntimeError)):require_receipt(p,IDENTITY)
            value=json.loads(orig)
            value['cases'][0],value['cases'][1]=value['cases'][1],value['cases'][0]
            p.write_text(json.dumps(value))
            with self.assertRaises((ValueError,RuntimeError)):require_receipt(p,IDENTITY)

    def test_exact_installed_bridge_package_diff_rejected(self):
        from candidate_receipt import require_bridge_package
        with tempfile.TemporaryDirectory() as d:
            bridge=Path(d)/'bridge';root=bridge/'ntfy4zulip';installed=Path(d)/'installed'
            root.mkdir(parents=True);installed.mkdir()
            for name in ('__init__.py','bot.py'):
                (root/name).write_text('pass\n')
                (installed/name).write_text('pass\n')
            def git(*args):
                return subprocess.check_output(['git','-C',str(bridge),*args],stderr=subprocess.DEVNULL)
            git('init','-q');git('add','.')
            git('-c','user.name=Model','-c','user.email=model@example.invalid','commit','-qm','fictional bridge model')
            require_bridge_package(bridge,installed)
            (installed/'bot.py').write_text('raise RuntimeError()\n')
            with self.assertRaises(RuntimeError):require_bridge_package(bridge,installed)
            (installed/'bot.py').write_text('pass\n')
            (installed/'surprise.py').write_text('pass\n')
            with self.assertRaises(RuntimeError):require_bridge_package(bridge,installed)


    def test_receipt_requires_private_workspace_and_rejects_missing_parent(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            root.chmod(0o755)
            with self.assertRaises(RuntimeError):write_receipt(root/'receipt.json',IDENTITY,FULL)
            root.chmod(0o700)
            p=root/'receipt.json'
            write_receipt(p,IDENTITY,FULL)
            root.chmod(0o755)
            with self.assertRaises(RuntimeError):require_receipt(p,IDENTITY)

    def test_candidate_digest_reads_actual_bytes_and_refuses_aliases(self):
        from candidate_receipt import apk_digest
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=root/'candidate.apk'
            # Bytes model only, deliberately not an installable APK.
            p.write_bytes(b'fictional candidate bytes')
            expected=hashlib.sha256(b'fictional candidate bytes').hexdigest()
            self.assertEqual(apk_digest(p),expected)
            p.write_bytes(b'other candidate bytes')
            self.assertNotEqual(apk_digest(p),expected)
            link=root/'linked.apk';link.symlink_to(p)
            with self.assertRaises((OSError,RuntimeError)):apk_digest(link)
            link.unlink();link.hardlink_to(p)
            with self.assertRaises(RuntimeError):apk_digest(p)
            link.unlink();p.unlink();p.mkdir()
            with self.assertRaises((OSError,RuntimeError)):apk_digest(p)

    def test_actual_git_identity_rejects_dirty_hidden_and_nested_checkout(self):
        from candidate_receipt import git_identity
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.DEVNULL).decode().strip()
            git('init','-q')
            f=root/'tracked.py';f.write_text('pass\n')
            git('add','tracked.py')
            git('-c','user.name=Model','-c','user.email=model@example.invalid','commit','-qm','fictional model')
            self.assertEqual(git_identity(root),(git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}')))
            git('update-index','--assume-unchanged','tracked.py')
            with self.assertRaises(RuntimeError):git_identity(root)
            git('update-index','--no-assume-unchanged','tracked.py')
            git('update-index','--skip-worktree','tracked.py')
            with self.assertRaises(RuntimeError):git_identity(root)
            git('update-index','--no-skip-worktree','tracked.py')
            f.write_text('changed = True\n')
            with self.assertRaises(RuntimeError):git_identity(root)
            git('restore','tracked.py')
            extra=root/'extra';extra.mkdir()
            with self.assertRaises(RuntimeError):git_identity(extra)

    def test_exact_git_context_refuses_even_same_tree_replace_ref(self):
        from candidate_receipt import git_identity
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.DEVNULL).decode().strip()
            git('init','-q')
            (root/'source.py').write_text('pass\n')
            git('add','.')
            git('-c','user.name=Model','-c','user.email=model@example.invalid','commit','-qm','fictional model')
            original=git('rev-parse','HEAD')
            git('-c','user.name=Model','-c','user.email=model@example.invalid','commit','--allow-empty','-qm','replace model')
            replacement=git('rev-parse','HEAD')
            git('reset','--hard',original)
            git('replace',original,replacement)
            with self.assertRaises(RuntimeError):git_identity(root)
            git('replace','-d',original)
            self.assertEqual(git_identity(root)[0],original)

    def test_actual_venv_import_resolution_matches_package_and_refuses_shadow(self):
        from candidate_receipt import observe_bridge
        with tempfile.TemporaryDirectory() as d:
            run=Path(d)
            bridge=run/'bridge';source=bridge/'ntfy4zulip';source.mkdir(parents=True)
            qa=run/'qa';qa.mkdir()
            # Actual disposable Python venv; fictional package, not real ntfy4zulip.
            env=run/'venv'
            venv.EnvBuilder(with_pip=False).create(env)
            python=env/'bin/python'
            site=Path(subprocess.check_output([str(python),'-I','-c',
                "import sysconfig; print(sysconfig.get_path('purelib'))"],text=True).strip())
            installed=site/'ntfy4zulip';installed.mkdir()
            for package in (source,installed):
                (package/'__init__.py').write_text('pass\n')
                (package/'bot.py').write_text('pass\n')
            def git(*args):
                return subprocess.check_output(['git','-C',str(bridge),*args],stderr=subprocess.DEVNULL).decode().strip()
            (bridge/'.gitignore').write_text('build/\n')
            git('init','-q');git('add','.')
            git('-c','user.name=Model','-c','user.email=model@example.invalid','commit','-qm','fictional bridge model')
            observe_bridge(run,qa,python,bridge)
            # Ignored source code is not part of the pinned tracked package,
            # even if an identical extra module is installed into the venv.
            for package in (source,installed):
                (package/'build').mkdir()
                (package/'build'/'surprise.py').write_text('pass\n')
            self.assertEqual(git('status','--porcelain','--untracked-files=all'),'')
            with self.assertRaises(RuntimeError):observe_bridge(run,qa,python,bridge)
            for package in (source,installed):
                (package/'build'/'surprise.py').unlink()
                (package/'build').rmdir()
            (installed/'bot.py').write_text('raise RuntimeError()\n')
            with self.assertRaises(RuntimeError):observe_bridge(run,qa,python,bridge)
            (installed/'bot.py').write_text('pass\n')
            shadow=qa/'ntfy4zulip';shadow.mkdir();(shadow/'__init__.py').write_text('pass\n')
            with self.assertRaises(RuntimeError):observe_bridge(run,qa,python,bridge)
            (shadow/'__init__.py').unlink();shadow.rmdir()
            (run/'stage-b-unused-pycache').mkdir()
            with self.assertRaises(RuntimeError):observe_bridge(run,qa,python,bridge)

    def test_complete_mode_cli_stops_with_real_incomplete_registry_before_any_install(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            qa=Path(__file__).parent
            result=subprocess.run([sys.executable,'-B',str(qa/'sequential_qa.py'),str(root),
                                   str(qa),'/nonexistent/bridge/python','emulator-5560','--stage-b-full'],
                                  capture_output=True,text=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Incomplete mandatory registry; missing=personal-physical-audio',result.stderr)
            self.assertFalse((root/'stage-b-result.json').exists())
            self.assertEqual(list(root.iterdir()),[])

    def test_complete_nonpassing_case_receipt_preserves_observed_fail_and_not_run(self):
        from sequential_qa import run_suites
        from contextlib import redirect_stdout
        import io
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'stage-b-result.json'
            def execute(name):
                return 1 if name==REQUIRED_CASES[0] else 0
            def cleanup(name):
                if name==REQUIRED_CASES[1]:
                    raise RuntimeError('fictional cleanup failure')
            with redirect_stdout(io.StringIO()):
                rows=run_suites(REQUIRED_CASES,lambda n:None,execute,cleanup)
            write_receipt(p,IDENTITY,rows.items())
            observed=json.loads(p.read_text())
            self.assertEqual(observed['cases'][0],[REQUIRED_CASES[0],'FAIL'])
            self.assertEqual(observed['cases'][1],[REQUIRED_CASES[1],'BLOCKED'])
            self.assertEqual(observed['cases'][2],[REQUIRED_CASES[2],'NOT RUN'])
            self.assertEqual(observed['parents']['ux-notifications'],'FAIL')
            with self.assertRaises(RuntimeError):require_receipt(p,IDENTITY)

    def test_real_child_interpreter_flags_and_cache_prefix(self):
        from candidate_receipt import child_python_flags
        with tempfile.TemporaryDirectory() as d:
            run=Path(d)
            script="import pathlib,sys; sys.path.insert(0,sys.argv[1]); from candidate_receipt import require_isolated_python; require_isolated_python(pathlib.Path(sys.argv[2]))"
            call=[sys.executable,*child_python_flags(run),'-c',script,str(Path(__file__).parent),str(run)]
            self.assertEqual(subprocess.run(call,capture_output=True,timeout=10).returncode,0)
            self.assertFalse((run/'stage-b-unused-pycache').exists())
            bad=[sys.executable,'-B','-c',script,str(Path(__file__).parent),str(run)]
            self.assertNotEqual(subprocess.run(bad,capture_output=True,timeout=10).returncode,0)
            optimized=call.copy();optimized.insert(1,'-O')
            self.assertNotEqual(subprocess.run(optimized,capture_output=True,timeout=10).returncode,0)


    def test_exact_actions_workspace_context_rejects_another_private_run(self):
        from candidate_receipt import require_run_context
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);run=root/'run';run.mkdir(mode=0o700)
            other=root/'other';other.mkdir(mode=0o700)
            qa=Path(__file__).resolve().parent
            python=root/'venv/bin/python'
            env={'QA_RUN_DIR':str(run),'QA_BRIDGE_PYTHON':str(python),'GITHUB_ACTIONS':'true','CI':'true',
                 'GITHUB_REPOSITORY':'abr797/zulip-flutter-ntf','GITHUB_REF':'refs/heads/qa/ntf-ux05-20261230'}
            with patch.dict(os.environ,env,clear=True):
                require_run_context(run,qa,python)
                with self.assertRaises(RuntimeError):require_run_context(other,qa,python)
                with self.assertRaises(RuntimeError):require_run_context(run,qa,root/'wrong/python')
                os.environ['GITHUB_ACTIONS']='false'
                with self.assertRaises(RuntimeError):require_run_context(run,qa,python)

    def test_identity_for_actual_git_venv_file_context_model(self):
        import shutil
        from candidate_receipt import child_python_flags
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);run=root/'run';run.mkdir(mode=0o700)
            source=root/'exact';upstream=root/'upstream';bridge=root/'bridge'
            derived=run/'zulip';qa_root=root/'qa-root';qa=qa_root/'qa'
            for folder in (source,upstream,bridge,derived,qa):
                folder.mkdir(parents=True)
            for folder in (source,upstream,derived):
                (folder/'model.txt').write_text('fictional source '+folder.name+'\n')
            (derived/'.gitignore').write_text('build/\n')
            package=bridge/'ntfy4zulip';package.mkdir();(package/'__init__.py').write_text('pass\n')
            for name in ('candidate_receipt.py','stage_b_manifest.py'):
                shutil.copyfile(Path(__file__).parent/name,qa/name)
            def commit(folder):
                def git(*args):
                    return subprocess.check_output(['git','-C',str(folder),*args],stderr=subprocess.DEVNULL).decode().strip()
                git('init','-q');git('add','.')
                git('-c','user.name=Model','-c','user.email=model@example.invalid','commit','-qm','fictional model')
                return git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}')
            source_sha,_=commit(source);upstream_sha,_=commit(upstream);bridge_sha,_=commit(bridge)
            _,tree=commit(derived);qa_sha,_=commit(qa_root)
            apk=derived/'build/app/outputs/flutter-apk/app-release.apk';apk.parent.mkdir(parents=True)
            apk.write_bytes(b'fictional candidate identity model')
            digest=hashlib.sha256(apk.read_bytes()).hexdigest()
            virtual=root/'venv';venv.EnvBuilder(with_pip=False).create(virtual);bridge_python=virtual/'bin/python'
            site=Path(subprocess.check_output([str(bridge_python),'-I','-c',
                "import sysconfig; print(sysconfig.get_path('purelib'))"],text=True).strip())
            shutil.copytree(package,site/'ntfy4zulip')
            env=dict(os.environ, QA_RUN_DIR=str(run),QA_BRIDGE_PYTHON=str(bridge_python),
                     GITHUB_ACTIONS='true',CI='true',GITHUB_REPOSITORY='abr797/zulip-flutter-ntf',
                     GITHUB_REF='refs/heads/qa/ntf-ux05-20261230',QA_EXACT_ROOT=str(source),
                     QA_BRIDGE_ROOT=str(bridge),QA_UPSTREAM=str(upstream),QA_EXPECTED_MAIN=source_sha,
                     QA_EXPECTED_TREE=tree,GITHUB_SHA=qa_sha,GITHUB_RUN_ID='123',GITHUB_RUN_ATTEMPT='1',GITHUB_JOB='qa')
            # Only replace literal production pins within this isolated model
            # process. It cannot access/prove the approved real SHA or signed APK.
            script=("import json,pathlib,sys; sys.path.insert(0,sys.argv[1]); "
                    "import candidate_receipt as c; c.BRIDGE=sys.argv[4]; c.UPSTREAM=sys.argv[5]; "
                    "print(json.dumps(c.identity_for(pathlib.Path(sys.argv[2]),pathlib.Path(sys.argv[1]),"
                    "pathlib.Path(sys.argv[3]),sys.argv[6])))")
            cmd=[sys.executable,*child_python_flags(run),'-c',script,str(qa),str(run),str(bridge_python),bridge_sha,upstream_sha,digest]
            # Pre-sign must bind the actual pinned checkouts and installed
            # bridge without any APK or derived candidate required.
            pre_script=script[:script.index('print(json.dumps')]+(
                "print(json.dumps(c.source_identity_for(pathlib.Path(sys.argv[2]),"
                "pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[3]))))")
            pre_cmd=[sys.executable,*child_python_flags(run),'-c',pre_script,str(qa),str(run),str(bridge_python),bridge_sha,upstream_sha]
            derived.rename(root/'saved-derived')
            source_identity=json.loads(subprocess.check_output(pre_cmd,env=env,timeout=20))
            self.assertEqual(source_identity,{'source_sha':source_sha,'qa_sha':qa_sha,'bridge_sha':bridge_sha,'upstream_sha':upstream_sha})
            # Actual installed code mismatch must stop before any Android gate.
            (site/'ntfy4zulip/__init__.py').write_text('raise RuntimeError()\n')
            self.assertNotEqual(subprocess.run(pre_cmd,env=env,capture_output=True,timeout=20).returncode,0)
            (site/'ntfy4zulip/__init__.py').write_text('pass\n')
            (root/'saved-derived').rename(derived)
            value=json.loads(subprocess.check_output(cmd,env=env,timeout=20))
            self.assertEqual(value,{'candidate_sha256':digest,'source_sha':source_sha,'derived_tree':tree,
                                    'qa_sha':qa_sha,'bridge_sha':bridge_sha,'upstream_sha':upstream_sha,
                                    'run_id':'123','run_attempt':'1','job':'qa'})
            for key,wrong in (('QA_EXPECTED_MAIN','a'*40),('QA_EXPECTED_TREE','b'*40),('GITHUB_SHA','c'*40)):
                with self.subTest(key=key):
                    self.assertNotEqual(subprocess.run(cmd,env={**env,key:wrong},capture_output=True,timeout=20).returncode,0)
            for offset in (-3,-2):
                wrong=cmd.copy();wrong[offset]='e'*40
                self.assertNotEqual(subprocess.run(wrong,env=env,capture_output=True,timeout=20).returncode,0)
            apk.write_bytes(b'different fictional candidate')
            self.assertNotEqual(subprocess.run(cmd,env=env,capture_output=True,timeout=20).returncode,0)
