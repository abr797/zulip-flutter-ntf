"""Offline behavior checks for independent QA packages and public cache boundary."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest

from sequential_qa import run_suites, copy_public_modules, INITIAL_CHOOSER_BLOCKED, ALL_SUITES, DEFAULT_REQUIREMENTS, DEFAULT_SUITES, UX_SUITES


class SequentialQaTest(unittest.TestCase):
    def test_current_ux_and_impact_regression_are_independent(self):
        self.assertEqual(len(ALL_SUITES),50)
        self.assertIn('ux-personal-sounds-routing', ALL_SUITES)
        self.assertNotIn('ux-personal-sounds-routing', DEFAULT_SUITES)
        self.assertEqual(DEFAULT_SUITES[:4],UX_SUITES)
        self.assertTrue(set(DEFAULT_SUITES)<set(ALL_SUITES))
        self.assertIn('reinstall',DEFAULT_SUITES)
        self.assertIn('cold-fcm',DEFAULT_SUITES)
        self.assertEqual(DEFAULT_REQUIREMENTS,{})
        calls=[]
        with redirect_stdout(io.StringIO()):
            failed=run_suites(DEFAULT_SUITES,lambda n:None,
                              lambda n:calls.append(n) or (1 if n==UX_SUITES[0] else 0),
                              lambda n:None,requirements=DEFAULT_REQUIREMENTS)
        self.assertEqual(calls,list(DEFAULT_SUITES))
        self.assertEqual(failed[UX_SUITES[0]],'FAIL')
        self.assertEqual(sum(v=='PASS' for v in failed.values()),len(DEFAULT_SUITES)-1)

    def test_notification_subcases_independent_and_parent_never_partial_pass(self):
        from sequential_qa import expand_suites, notification_result, NOTIFICATION_CASES
        cases=expand_suites(DEFAULT_SUITES)
        self.assertEqual(len(cases),25)
        self.assertEqual(len(NOTIFICATION_CASES),5)
        self.assertNotIn('ux-notifications',cases)
        self.assertEqual(cases[:5],NOTIFICATION_CASES)
        self.assertEqual(tuple(cases[5:]),DEFAULT_SUITES[1:])
        calls=[]
        with redirect_stdout(io.StringIO()):
            result=run_suites(cases,lambda n:None,
                lambda n:calls.append(n) or (1 if n==NOTIFICATION_CASES[2] else 0),
                lambda n:None)
        self.assertEqual(calls,list(cases))
        self.assertEqual(notification_result(result),'FAIL')
        self.assertTrue(all(result[n]=='PASS' for n in DEFAULT_SUITES[1:]))
        self.assertEqual(notification_result(dict.fromkeys(NOTIFICATION_CASES,'PASS')),'PASS')
        self.assertEqual(notification_result({NOTIFICATION_CASES[0]:'PASS'}),'NOT RUN')
        self.assertEqual(notification_result({NOTIFICATION_CASES[0]:'BLOCKED'}),'BLOCKED')
        self.assertEqual(notification_result({NOTIFICATION_CASES[0]:'FAIL',NOTIFICATION_CASES[1]:'BLOCKED'}),'FAIL')

    def test_duplicate_physical_case_rejected_before_setup(self):
        calls=[]
        with self.assertRaises(ValueError):
            run_suites(['duplicate','duplicate'],calls.append,lambda n:0,lambda n:None)
        self.assertEqual(calls,[])

    def test_failed_suite_does_not_mask_failure_or_skip_independent_suite(self):
        calls=[]
        def setup(name): calls.append(('setup',name))
        def execute(name):
            calls.append(('run',name))
            return 1 if name=='navigation' else 0
        def cleanup(name): calls.append(('cleanup',name))
        with redirect_stdout(io.StringIO()):
            result=run_suites(['navigation','logout'],setup,execute,cleanup)
        self.assertEqual(result,{'navigation':'FAIL','logout':'PASS'})
        self.assertEqual(calls,[('setup','navigation'),('run','navigation'),('cleanup','navigation'),
                                ('setup','logout'),('run','logout'),('cleanup','logout')])

    def test_enrollment_blocked_and_cleanup_failure_stops_unsafe_continuation(self):
        calls=[]
        def execute(name):
            calls.append(name)
            return 3
        def cleanup(name):
            if name=='cold': raise RuntimeError('synthetic cleanup failure')
        with redirect_stdout(io.StringIO()):
            result=run_suites(['cold','logout'],lambda n:None,execute,cleanup)
        self.assertEqual(result,{'cold':'BLOCKED','logout':'NOT RUN'})
        self.assertEqual(calls,['cold'])

    def test_common_initial_chooser_failure_blocks_rest_without_reinstall(self):
        calls=[]
        with redirect_stdout(io.StringIO()):
            result=run_suites(['positive-channel','cold-fcm','catalog-absent'],
                              lambda n:calls.append(('setup',n)),
                              lambda n:INITIAL_CHOOSER_BLOCKED,
                              lambda n:calls.append(('cleanup',n)))
        self.assertEqual(result,{'positive-channel':'BLOCKED','cold-fcm':'BLOCKED','catalog-absent':'BLOCKED'})
        self.assertEqual(calls,[('setup','positive-channel'),('cleanup','positive-channel')])

    def test_predecessor_chooser_is_independent_of_candidate_chooser(self):
        calls=[]
        with redirect_stdout(io.StringIO()):
            result=run_suites(['positive-channel','reinstall','positive-dm'],
                              lambda n:calls.append(n),
                              lambda n:0 if n=='reinstall' else INITIAL_CHOOSER_BLOCKED,
                              lambda n:None)
        self.assertEqual(result,{'positive-channel':'BLOCKED','reinstall':'PASS','positive-dm':'BLOCKED'})
        self.assertEqual(calls,['positive-channel','reinstall'])

    def test_setup_failure_can_continue_after_confirmed_cleanup(self):
        def setup(name):
            if name=='cold': raise RuntimeError('synthetic setup failure')
        with redirect_stdout(io.StringIO()):
            result=run_suites(['cold','logout'],setup,lambda n:0,lambda n:None)
        self.assertEqual(result,{'cold':'BLOCKED','logout':'PASS'})

    def test_budget_not_run_without_hiding_failure(self):
        calls=[]
        def execute(name):
            calls.append(name)
            return 1
        with redirect_stdout(io.StringIO()):
            result=run_suites(['navigation','cold'],lambda n:None,execute,lambda n:None,
                              lambda name:not calls)
        self.assertEqual(result,{'navigation':'FAIL','cold':'NOT RUN'})
        self.assertEqual(calls,['navigation'])

    def test_dependent_followups_run_on_same_runner_only_after_both_positive_gates(self):
        calls=[]
        def execute(name):
            calls.append(name)
            return 3 if name=='dm' else 0
        with redirect_stdout(io.StringIO()):
            result=run_suites(['channel','dm','dedup','group'],lambda n:None,execute,lambda n:None,
                              requirements={'group':('channel','dm')})
        self.assertEqual(result,{'channel':'PASS','dm':'BLOCKED','dedup':'PASS','group':'NOT RUN'})
        self.assertEqual(calls,['channel','dm','dedup'])
        calls.clear()
        with redirect_stdout(io.StringIO()):
            result=run_suites(['channel','dm','group'],lambda n:None,lambda n:calls.append(n) or 0,lambda n:None,
                              requirements={'group':('channel','dm')})
        self.assertEqual(result,{'channel':'PASS','dm':'PASS','group':'PASS'})
        self.assertEqual(calls,['channel','dm','group'])

    def test_public_cache_only_modules_and_metadata_no_locks_or_secrets(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/'source'; dst=root/'target'
            for rel in ['files-2.1/org.example/lib/1/hash/lib.jar','metadata-2.107/descriptors/bin',
                        'metadata-2.107/module.lock','gc.properties','gradle.properties','init.d/unsafe','other/ignored']:
                path=src/rel; path.parent.mkdir(parents=True,exist_ok=True); path.write_text('synthetic sentinel')
            (src/'files-2.1'/'external').symlink_to(root/'outside')
            copy_public_modules(src,dst)
            files={str(p.relative_to(dst)) for p in dst.rglob('*') if p.is_file()}
            self.assertEqual(files,{'files-2.1/org.example/lib/1/hash/lib.jar','metadata-2.107/descriptors/bin'})
            self.assertFalse((dst/'files-2.1'/'external').exists())


if __name__=='__main__': unittest.main()
