import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import foreground_timing_diagnostic as timing


class ForegroundTimingDiagnosticTest(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        self.path=self.root/timing.TEST_PATH
        self.path.parent.mkdir(parents=True)
        self.original=b'long deadline = SystemClock.elapsedRealtime() + 10_000;\nassertTrue(flag);'
        self.path.write_bytes(self.original)

    def test_exact_replacement_and_restore(self):
        with patch.object(timing,'ORIGINAL_BLOB',timing.git_blob(self.original)):
            with timing.foreground_timing_diagnostic(self.root):
                self.assertEqual(self.path.read_bytes(), self.original.replace(timing.ORIGINAL_WAIT,timing.DIAGNOSTIC_WAIT))
        self.assertEqual(self.path.read_bytes(),self.original)

    def test_restore_when_assembly_fails(self):
        with patch.object(timing,'ORIGINAL_BLOB',timing.git_blob(self.original)):
            with self.assertRaisesRegex(ValueError,'assembly failure'):
                with timing.foreground_timing_diagnostic(self.root):
                    raise ValueError('assembly failure')
        self.assertEqual(self.path.read_bytes(),self.original)

    def test_reject_changed_blob(self):
        with self.assertRaisesRegex(RuntimeError,'Unexpected original'):
            with timing.foreground_timing_diagnostic(self.root):
                self.fail('unexpected diagnostic')
        self.assertEqual(self.path.read_bytes(),self.original)


if __name__ == '__main__': unittest.main()
