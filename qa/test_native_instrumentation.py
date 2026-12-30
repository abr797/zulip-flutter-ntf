from pathlib import Path
import unittest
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

    def test_full_native_gate_keeps_clipboard_preflight_and_recipient(self):
        runner=(Path(__file__).parent/'native_instrumentation.py').read_text()
        self.assertIn("from clipboard_probe import PACKAGE, probe_action",runner)
        self.assertIn("probe=run/'clipboard-probe.apk'",runner)
        self.assertIn("probe_action(adb,'self-test')",runner)
        self.assertIn("adb('uninstall',PACKAGE)",runner)
        self.assertIn("for name in (PACKAGE,APP+'.test',APP)",runner)
        self.assertIn("Native instrumentation 14/14 PASS",runner)
        self.assertLess(runner.index("probe_action(adb,'self-test')"),runner.index("adb('install',debug)"))
        self.assertIn("for cls,methods in CLASSES.items():",runner)
        self.assertIn("adb('install',args.run/'clipboard-probe.apk')",(Path(__file__).parent/'sequential_qa.py').read_text())

    def test_exact_existing_test_count(self):
        self.assertEqual(len(CLASSES),6)
        self.assertEqual(sum(map(len,CLASSES.values())),14)
        self.assertEqual(CLASSES['com.zulip.flutter.ntf.NtfPersonalSoundsTest'],
                         ('explicitSettingsRouteRealMessagesAndPreserveAccountIsolation',))


if __name__=='__main__': unittest.main()
