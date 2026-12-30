import unittest
from pathlib import Path
from native_instrumentation import executed_tests, CLASSES, safe_native_status


class NativeInstrumentationTest(unittest.TestCase):
    def test_exact_status_not_just_success_exit(self):
        cls='Fixture'
        def record(method,code):
            return f'INSTRUMENTATION_STATUS: class={cls}\nINSTRUMENTATION_STATUS: test={method}\nINSTRUMENTATION_STATUS_CODE: {code}\n'
        accepted=record('one',1)+record('one',0)+record('two',1)+record('two',0)+'OK (2 tests)\nINSTRUMENTATION_CODE: -1\n'
        self.assertEqual(executed_tests(accepted,cls,('one','two')),['one','two'])
        for bad in (accepted.replace('CODE: 0','CODE: -3',1),accepted.replace('test=two','test=one'),
                    accepted.replace('class=Fixture','class=Wrong'),accepted.replace('CODE: -1','CODE: 0'),
                    record('one',1)+record('one',0)+'INSTRUMENTATION_CODE: -1\n'):
            with self.assertRaises(RuntimeError): executed_tests(bad,cls,('one','two'))

    def test_failure_diagnostic_is_allowlisted_and_has_no_raw_message(self):
        cls='com.zulip.flutter.ntf.NtfForegroundTest'
        method='foregroundNoticeAndLastAccountRemoval'
        raw=f"INSTRUMENTATION_STATUS: class={cls}\nINSTRUMENTATION_STATUS: test={method}\nINSTRUMENTATION_STATUS: stack=java.lang.AssertionError: SECRET fixture text\n    at {cls}.{method}(NtfForegroundTest.java:92)\nINSTRUMENTATION_STATUS_CODE: -2\n"
        self.assertEqual(safe_native_status(raw,cls,CLASSES[cls]),[(method,-2,'java.lang.AssertionError',(92,))])
        self.assertNotIn('SECRET',repr(safe_native_status(raw,cls,CLASSES[cls])))
        self.assertEqual(safe_native_status(raw.replace(method,'unknown_secret'),cls,CLASSES[cls])[0][0],'unknown')

    def test_diagnostic_branch_never_signs_or_repeats_full_gates(self):
        qa=Path(__file__).parent
        workflow=(qa.parent/'.github/workflows/park-ntf.yml').read_text()
        prepare=(qa/'prepare_pulse_candidate.py').read_text()
        self.assertIn("branches: ['qa/park-ntf-20261227']",workflow)
        self.assertIn('contents: read',workflow)
        self.assertIn("QA_DIAGNOSTIC_ONLY: 'true'",workflow)
        for forbidden in ('PULSE_KEYSTORE_B64','PULSE_KEYSTORE_PASSWORD','sign_pulse_candidate.sh',
                          'upload-artifact','gh release','steps.android','QA_SELECTED_SUITES'):
            self.assertNotIn(forbidden,workflow)
        for forbidden in ("[flutter,'analyze'", "[flutter,'test'", ':app:lintRelease', ':app:testDebugUnitTest', 'managed_preflight.py'):
            self.assertNotIn(forbidden,prepare)
        self.assertIn("':app:assembleDebugAndroidTest'",prepare)

    def test_foreground_startup_hypothesis_only(self):
        qa=Path(__file__).parent
        prepare=(qa/'prepare_pulse_candidate.py').read_text()
        runner=(qa/'native_instrumentation.py').read_text()
        patch=(qa/'native_foreground_startup.patch').read_text()
        path='android/app/src/androidTest/java/com/zulip/flutter/ntf/NtfForegroundTest.java'
        self.assertEqual([x for x in patch.splitlines() if x.startswith(('--- ','+++ '))],
                         ['--- a/'+path,'+++ b/'+path])
        self.assertIn("waitForStartupPrune(enrollment, delivery, orphan)",patch)
        self.assertIn("NtfSubscriberService.hasLiveReceiver(first)",patch)
        self.assertIn("NtfSubscriberService.hasLiveReceiver(second)",patch)
        self.assertIn("'native_foreground_startup.patch'",prepare)
        self.assertIn("'apply','--reverse'",prepare)
        self.assertIn("Foreground startup diagnostic 2/2 PASS; other 11 NOT RUN",runner)
        self.assertNotIn("Native instrumentation 13/13 PASS",runner)

    def test_exact_existing_test_count(self):
        self.assertEqual(len(CLASSES),5)
        self.assertEqual(sum(map(len,CLASSES.values())),13)


if __name__=='__main__': unittest.main()
