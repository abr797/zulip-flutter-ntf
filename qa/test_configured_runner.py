"""Offline ordering checks: failed lint/JVM gates must not assemble the APK."""
from pathlib import Path
import tempfile
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch
import configured_runner as runner


class ConfiguredOrderTest(unittest.TestCase):
    def run_case(self, fail=None):
        calls=[]
        with tempfile.TemporaryDirectory() as tmp:
            cwd=Path(tmp)/'zulip';cwd.mkdir()
            apk=cwd/'build/app/outputs/flutter-apk/app-debug.apk'
            def lint(*args, **kwargs):
                self.assertEqual(kwargs.get('retry_delays'), (120, 240, 480))
                calls.append('lint')
                if fail=='lint': raise RuntimeError('synthetic lint failure')
            def run(argv, folder, env, capture=False):
                if ':app:testDebugUnitTest' in argv:
                    calls.append('jvm')
                    if fail=='jvm': raise runner.baseline.fork.ForkError('synthetic JVM failure')
                elif ':app:assembleDebugAndroidTest' in argv:
                    calls.append('instrumentation')
                    if fail=='digest': apk.write_bytes(b'changed test sentinel')
                else:
                    calls.append('app');apk.parent.mkdir(parents=True);apk.write_bytes(b'synthetic test sentinel, not an APK')
                return ''
            with redirect_stdout(io.StringIO()), patch.object(runner,'run_lint',lint),patch.object(runner,'run_original',run),patch.object(runner,'build_count',0),patch.object(runner,'apk_digest',None):
                if fail in {'lint','jvm'}:
                    with self.assertRaises(runner.baseline.fork.ForkError):
                        runner.run_configured(['flutter','build','apk','--debug'],cwd,{})
                    self.assertFalse(apk.exists())
                else:
                    runner.run_configured(['flutter','build','apk','--debug'],cwd,{})
                    if fail=='digest':
                        with self.assertRaises(runner.baseline.fork.ForkError):
                            runner.run_configured(['gradle','-q',':app:lintDebug'],cwd,{})
                    else:
                        runner.run_configured(['gradle','-q',':app:lintDebug'],cwd,{})
        return calls

    def test_lint_failure_prevents_apk(self):
        self.assertEqual(self.run_case('lint'),['lint'])

    def test_jvm_failure_prevents_apk(self):
        self.assertEqual(self.run_case('jvm'),['lint','jvm'])

    def test_order_and_digest(self):
        self.assertEqual(self.run_case(),['lint','jvm','app','instrumentation'])
        self.assertEqual(self.run_case('digest'),['lint','jvm','app','instrumentation'])


if __name__=='__main__': unittest.main()
