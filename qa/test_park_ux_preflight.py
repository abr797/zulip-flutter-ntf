"""Static safety gates for the isolated, not-yet-admitted QA runner."""
from pathlib import Path
import re
import unittest

QA = Path(__file__).resolve().parent
WORKFLOW = (QA.parent / '.github/workflows/park-ntf.yml').read_text()
PREPARE = (QA / 'prepare_pulse_candidate.py').read_text()
SIGN = (QA / 'sign_pulse_candidate.sh').read_text()


class ParkUxPreflightTest(unittest.TestCase):
    def test_exact_ref_read_only_and_no_delivery(self):
        self.assertIn("branches: ['qa/park-ntf-20261227']", WORKFLOW)
        self.assertIn("github.ref == 'refs/heads/qa/park-ntf-20261227'", WORKFLOW)
        self.assertEqual(re.findall(r'^  (\w+):\s*$', WORKFLOW.split('jobs:', 1)[1], re.M), ['qa'])
        self.assertIn('contents: read', WORKFLOW)
        for forbidden in ('contents: write', 'gh release', 'upload-artifact',
                          'download-artifact', 'workflow_dispatch'):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_explicit_scope_guard_before_checkout_or_build(self):
        self.assertRegex(WORKFLOW, r"(?m)^      QA_SCOPE_READY: '(?:false|true)'")
        self.assertLess(WORKFLOW.index('test "$QA_SCOPE_READY" = true'),
                        WORKFLOW.index('git clone'))

    def test_source_pinned_and_evidence_fresh(self):
        self.assertIn('QA_EXPECTED_MAIN: 3f4875f732e6b9b68805d74293fd426165e43dd6', WORKFLOW)
        self.assertIn('QA_EXPECTED_TREE: dfe01f36a04113998b6ba1487486be7e5cb3fc21', WORKFLOW)
        self.assertIn("execute([flutter,'analyze','--no-pub'])", PREPARE)
        self.assertIn("execute([flutter,'test','--no-pub'])", PREPARE)
        self.assertIn("execute([gradle,':app:testDebugUnitTest'])", PREPARE)
        self.assertIn("run_lint([gradle,'-q',':app:lintRelease']", PREPARE)
        self.assertIn('NtfEnrollmentRecordTest', PREPARE)
        self.assertIn('NtfStreamTest', PREPARE)

    def test_verified_monotonic_upgrade_and_identity(self):
        self.assertIn('d835102a96c12d3d6d04473eca9557c1a28c6ea6b78a589225c9d0943874dc5d', WORKFLOW)
        self.assertIn("name='io.github.abr797.pulse' versionCode='275'", WORKFLOW)
        self.assertIn("name='io.github.abr797.pulse' versionCode='276'", SIGN)
        self.assertIn('--build-number=276 --build-name=30.0.276', SIGN)
        self.assertIn('edfccfdde2383cbb28b73bda1359fdcf6a9c055b140f6de9ed08f07ebb9afbe6', SIGN)


if __name__ == '__main__':
    unittest.main()
