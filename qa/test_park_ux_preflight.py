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
        self.assertIn('QA_EXPECTED_MAIN: 59b080325ed2b6c6cdfe2df72185d91e0bfd57ae', WORKFLOW)
        self.assertIn('QA_EXPECTED_TREE: 7588542a7f4f4ed732801381e23a394ad17db2ed', WORKFLOW)
        self.assertIn("execute([flutter,'analyze','--no-pub'])", PREPARE)
        self.assertIn("execute([flutter,'test','--no-pub'])", PREPARE)
        self.assertIn("execute([gradle,':app:testDebugUnitTest'])", PREPARE)
        self.assertIn("run_lint([gradle,'-q',':app:lintRelease']", PREPARE)
        self.assertIn('NtfEnrollmentRecordTest', PREPARE)
        self.assertIn('NtfStreamTest', PREPARE)

    def test_failed_preflight_reports_lint_rule_locations_without_signing(self):
        self.assertIn("failure() && steps.preflight.outcome == 'failure'", WORKFLOW)
        self.assertIn("lint-results-release.sarif", WORKFLOW)
        self.assertIn('result.get("level") != "error"', WORKFLOW)
        self.assertLess(WORKFLOW.index("Report all release lint errors"),
                        WORKFLOW.index("One exact permanent-signed release candidate"))

    def test_repeat_scope_requires_byte_identical_candidate_or_fresh_matrix(self):
        digest='4a053a9a120b789b8f97afb1e6d3247d982bd5f6c5370b2d32dd33e5ddc30222'
        self.assertIn(f"if [[ \"$digest\" == '{digest}' ]]; then",WORKFLOW)
        self.assertIn("test \"$(sha256sum \"$apk\" | cut -d' ' -f1)\" = \"$digest\"",WORKFLOW)
        self.assertIn("export QA_SELECTED_SUITES='ux-navigation ux-dm-pins ux-message-actions ux-notifications'",WORKFLOW)
        self.assertIn('export QA_REQUIRE_UX_FIRST=true',WORKFLOW)
        self.assertIn('4 UX suites PASS this run; 17 mandatory regression suites PASS on identical APK in run 26',WORKFLOW)
        self.assertIn('All 21 mandatory suites PASS this run',WORKFLOW)

    def test_verified_monotonic_upgrade_and_identity(self):
        self.assertIn('d835102a96c12d3d6d04473eca9557c1a28c6ea6b78a589225c9d0943874dc5d', WORKFLOW)
        self.assertIn("name='io.github.abr797.pulse' versionCode='275'", WORKFLOW)
        self.assertIn("name='io.github.abr797.pulse' versionCode='276'", SIGN)
        self.assertIn('--build-number=276 --build-name=30.0.276', SIGN)
        self.assertIn('edfccfdde2383cbb28b73bda1359fdcf6a9c055b140f6de9ed08f07ebb9afbe6', SIGN)


if __name__ == '__main__':
    unittest.main()
