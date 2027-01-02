"""Verify the NTF-UX-05 preflight admission and specific mandatory suites."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET
from personal_sound_jvm import REQUIRED_PERSONAL_SOUND_TESTS, exact_personal_sound_suite
from native_instrumentation import CLASSES

QA = Path(__file__).parent
WORKFLOW = (QA / 'ntf-ux05-pre-sign.yml').read_text()
PREPARE = (QA / 'prepare_pulse_candidate.py').read_text()
GATE = (QA / 'check_ntf_ux05_main.sh').read_text()

class NtfUx05PreflightTest(unittest.TestCase):
    def test_isolated_preflight_no_signing_or_publish(self):
        self.assertIn('workflow_dispatch:', WORKFLOW)
        self.assertIn('Hard pre-sign hold', WORKFLOW)
        self.assertIn("github.ref == 'refs/heads/qa/ntf-ux05-20261230'", WORKFLOW)
        self.assertIn('contents: read', WORKFLOW)
        self.assertIn('QA_EXPECTED_MAIN: 09ab2a6356d0cef5d48240e3a3634e6a2439d522', WORKFLOW)
        self.assertIn('QA_EXPECTED_TREE: 5f1e8a1081077539741e1603c66b27fc77743f4b', WORKFLOW)
        self.assertIn("row[0]!='DONE'", GATE)
        self.assertIn("rows['NTF-UX-05']", GATE)
        for forbidden in ('secrets.', 'upload-artifact', 'gh release', 'contents: write', 'sign_pulse_candidate.sh'):
            self.assertNotIn(forbidden, WORKFLOW)
        self.assertIn('Signed candidate, full SystemUI/device sound and DND, restart/upgrade: NOT RUN', WORKFLOW)
        self.assertIn('scripts/fork.py load', WORKFLOW)
        self.assertIn('scripts/fork.py save', WORKFLOW)
        self.assertIn('scripts/fork.py verify', WORKFLOW)

    def test_personal_sound_suites_are_required(self):
        self.assertEqual(set(REQUIRED_PERSONAL_SOUND_TESTS), {
            'TEST-com.zulip.flutter.ntf.NtfChannelClickTest',
            'TEST-com.zulip.flutter.ntf.NtfSoundRulesTest',
        })
        self.assertIn('exact_personal_sound_suite(report.stem, suite)', PREPARE)
        self.assertIn('explicitSettingsRouteRealMessagesAndPreserveAccountIsolation',
                      CLASSES['com.zulip.flutter.ntf.NtfPersonalSoundsTest'])
        self.assertIn("execute([flutter,'test','--no-pub'])", PREPARE)

    def test_jvm_report_must_include_exact_new_test_identities(self):
        for stem, expected in REQUIRED_PERSONAL_SOUND_TESTS.items():
            cls = stem.removeprefix('TEST-')
            def report(names, *, klass=cls, tests=None, skipped='0'):
                root = ET.Element('testsuite', tests=str(len(names) if tests is None else tests),
                                  skipped=skipped, failures='0', errors='0')
                for name in names:
                    ET.SubElement(root, 'testcase', name=name, classname=klass)
                return root
            self.assertTrue(exact_personal_sound_suite(stem, report(expected)))
            self.assertFalse(exact_personal_sound_suite(stem, report(expected[:-1])))
            self.assertFalse(exact_personal_sound_suite(stem, report(expected[:-1]+expected[:1])))
            self.assertFalse(exact_personal_sound_suite(stem, report(expected, klass='wrong.Class')))
            self.assertFalse(exact_personal_sound_suite(stem, report(expected, tests=1)))
            self.assertFalse(exact_personal_sound_suite(stem, report(expected, skipped='1')))

if __name__ == '__main__': unittest.main()
