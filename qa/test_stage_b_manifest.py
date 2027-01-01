"""The mandatory-matrix boundary is fail closed, even after selected-scope PASS."""
import unittest
import subprocess
import sys
from pathlib import Path
from stage_b_manifest import (PARENTS, REQUIRED_CASES, HISTORICAL_UNAFFECTED,
                              validate_registry, summarize, fully_passed)

class StageBManifestTests(unittest.TestCase):
    def test_explicit_matrix_preserves_required_old_and_new_outcomes(self):
        from sequential_qa import DEFAULT_SUITES, NOTIFICATION_CASES, ALL_SUITES
        self.assertEqual(PARENTS['ux-notifications'], NOTIFICATION_CASES)
        self.assertTrue(set(DEFAULT_SUITES) <= set(PARENTS))
        self.assertEqual(set(HISTORICAL_UNAFFECTED), {
            'catalog-absent','catalog-ambiguous','catalog-inactive','catalog-human',
            })
        self.assertTrue(set(ALL_SUITES)-set(HISTORICAL_UNAFFECTED) <= set(PARENTS)|set(REQUIRED_CASES))
        self.assertIn('personal-physical-audio', REQUIRED_CASES)
        self.assertIn('ux-personal-sounds-cap', REQUIRED_CASES)
        self.assertEqual(len(REQUIRED_CASES),len(set(REQUIRED_CASES)))

    def test_unimplemented_or_unknown_registry_blocks_full_stage(self):
        with self.assertRaises(ValueError):
            validate_registry(['ux-personal-sounds-routing'])
        with self.assertRaises(ValueError):
            validate_registry([*REQUIRED_CASES,'unknown'])
        with self.assertRaises(ValueError):
            validate_registry([*REQUIRED_CASES,REQUIRED_CASES[0]])
        validate_registry(REQUIRED_CASES)

    def test_parent_requires_all_children_and_all_parents_required(self):
        cases=[(REQUIRED_CASES[0],'PASS')]
        result=summarize(cases)
        self.assertEqual(result['ux-notifications'],'NOT RUN')
        self.assertFalse(fully_passed(cases))
        full=[(case,'PASS') for case in REQUIRED_CASES]
        self.assertTrue(fully_passed(full))
        i=REQUIRED_CASES.index('ux-notifications-clipboard')
        for status in ('FAIL','BLOCKED','NOT RUN'):
            changed=full.copy(); changed[i]=(changed[i][0],status)
            self.assertEqual(summarize(changed)['ux-notifications'],status)
            self.assertFalse(fully_passed(changed))

    def test_actual_runner_rejects_full_scope_before_accessing_apk(self):
        from sequential_qa import acceptance_registry
        self.assertIn('ux-personal-sounds-lifecycle', acceptance_registry())
        self.assertNotIn('personal-physical-audio', acceptance_registry())
        result=subprocess.run([sys.executable,str(Path(__file__).with_name('sequential_qa.py')),
                               '/nonexistent','/nonexistent','/nonexistent','emulator-5560','--stage-b-full'],
                              capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        self.assertIn('Incomplete mandatory registry',result.stderr)
        self.assertIn('personal-physical-audio',result.stderr)
        self.assertNotIn('FileNotFoundError',result.stderr)

    def test_unknown_duplicate_invalid_or_empty_input_cannot_pass(self):
        x=REQUIRED_CASES[0]
        self.assertFalse(fully_passed([]))
        for bad in ([(x,'PASS'),(x,'PASS')], [('unknown','PASS')], [(x,'SKIP')]):
            with self.assertRaises(ValueError):
                summarize(bad)

if __name__=='__main__': unittest.main()
