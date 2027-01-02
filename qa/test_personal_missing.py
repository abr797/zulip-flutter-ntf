"""Host fault-seam contracts only. Actual device results require Android."""
import hashlib
import unittest
from unittest.mock import patch

from personal_sound_missing import deleted_only, fault_result, fault_args

OWNER='a'*64
PEER='b'*64
TARGET='ntf-message-personal-'+OWNER+'-'+hashlib.sha256((OWNER+':42').encode()).hexdigest()
OTHER='ntf-message-personal-'+PEER+'-'+hashlib.sha256((PEER+':42').encode()).hexdigest()

def row(category,*,deleted=False,time=-1,sound='content://media/internal/audio/media/9'):
    return (sound,3,'false',f"NotificationChannel{{mId='{category}', mName=QA, mSound={sound}, mImportance=3, mBypassDnd=false, mUserLockedFields=20, mDeleted={str(deleted).lower()}, mDeletedTimeMs={time}}}")

class MissingTest(unittest.TestCase):
    def test_exact_target_tombstone_or_absent_and_unchanged_peer(self):
        before={TARGET:row(TARGET),OTHER:row(OTHER),'ntf-message-3':row('ntf-message-3')}
        for after in ({**before,TARGET:row(TARGET,deleted=True,time=1234)},
                      {k:v for k,v in before.items() if k!=TARGET}):
            self.assertTrue(deleted_only(before,after,TARGET))
        variants=[before,{**before,TARGET:row(TARGET,deleted=True,time=-1)},
            {**before,TARGET:row(TARGET,deleted=True,time=1,sound='null')},
            {**before,TARGET:row(TARGET,deleted=True,time=1),OTHER:row(OTHER,sound='null')},
            {**before,TARGET:row(TARGET,deleted=True,time=1),'unexpected':row('unexpected')},
            {**before,TARGET:row(TARGET,deleted=True,time=1),'ntf-message-3':row('ntf-message-3',deleted=True,time=2)},
            {**before,TARGET:row(OTHER,deleted=True,time=1)}]
        for after in variants:self.assertFalse(deleted_only(before,after,TARGET))
        for field in ('mId','mDeleted','mDeletedTimeMs','mSound','mImportance','mBypassDnd'):
            def duplicate(record):return (*record[:3],record[3][:-1]+', '+field+'=}')
            bad_before={**before,TARGET:duplicate(before[TARGET])}
            bad_after={**before,TARGET:duplicate(row(TARGET,deleted=True,time=1234))}
            self.assertFalse(deleted_only(bad_before,bad_after,TARGET))

    def test_scoped_command_not_arbitrary_id_and_strict_result(self):
        self.assertEqual(fault_args(OWNER,TARGET),['-e','mode','personal','-e','owner',OWNER,'-e','category',TARGET])
        for owner,target in ((OWNER,OTHER),(OWNER,'ntf-message-2'),(PEER,TARGET),('bad',TARGET),
                             (OWNER,TARGET+';unexpected')):
            with self.assertRaises(ValueError):fault_args(owner,target)
        good='INSTRUMENTATION_RESULT: qa_fault=personal\nINSTRUMENTATION_RESULT: qa_uid=10123\nINSTRUMENTATION_CODE: -1\n'
        self.assertTrue(fault_result(good,'personal',10123))
        for bad in (good.replace('10123','10124'),good.replace('personal','seed-probe'),
                    good.replace('-1','0'),good+'INSTRUMENTATION_CODE: -1\n',
                    good+'INSTRUMENTATION_RESULT: stream=FAIL\n',
                    good.replace('qa_fault=personal','qa_fault=personal\nINSTRUMENTATION_RESULT: qa_fault=personal'),
                    good+'INSTRUMENTATION_FAILED: unexpected\n'):
            self.assertFalse(fault_result(bad,'personal',10123))

    def test_registered_device_case_dispatches_missing_handler(self):
        from personal_sound_routing import MISSING_SUITE, personal_case_checks
        from sequential_qa import acceptance_registry, fixture_name_for
        self.assertIn(MISSING_SUITE,acceptance_registry())
        self.assertEqual(fixture_name_for(MISSING_SUITE),'managed-personal-fixture.json')
        ux,wait,observe=object(),object(),object()
        with patch('personal_sound_missing.missing_case') as handler:
            personal_case_checks(ux,wait,observe)[MISSING_SUITE]()
            handler.assert_called_once_with(ux,wait)

    def test_root_scope_and_exact_uid_receipt_before_actual_call(self):
        from personal_sound_missing import APP, RUNNER, PROBE_PACKAGE, run_fault
        props={'ro.kernel.qemu':'1','ro.build.version.sdk':'33','ro.product.cpu.abi':'x86_64',
               'ro.debuggable':'1','ro.build.type':'userdebug'}
        result='INSTRUMENTATION_RESULT: qa_fault=personal\nINSTRUMENTATION_RESULT: qa_uid=10123\nINSTRUMENTATION_CODE: -1'
        def device(override=None):
            calls=[]
            rows={('shell','getprop',k):v for k,v in props.items()}
            rows.update({('shell','id','-u'):'0',('shell','pm','list','instrumentation'):
                         f'instrumentation:{RUNNER} (target={APP})',
                         ('shell','pm','list','packages','-U','--user','0',APP):f'package:{APP} uid:10123',
                         ('shell','am','instrument','-w','-r','--user','0',*fault_args(OWNER,TARGET),RUNNER):result})
            rows.update(override or {})
            def adb(*args):calls.append(args);return rows[args]
            return adb,calls
        adb,calls=device()
        with patch('builtins.print'):
            run_fault(adb,'personal',owner=OWNER,category=TARGET)
        self.assertEqual(calls[-1],('shell','am','instrument','-w','-r','--user','0',*fault_args(OWNER,TARGET),RUNNER))
        for bad in ({('shell','id','-u'):'2000'}, {('shell','getprop','ro.kernel.qemu'):'0'},
                    {('shell','getprop','ro.build.type'):'user'}, {('shell','getprop','ro.build.version.sdk'):'34'},
                    {('shell','pm','list','instrumentation'):f'instrumentation:{RUNNER} (target=other)'},
                    {('shell','pm','list','packages','-U','--user','0',APP):f'package:{APP} uid:10123\npackage:{APP} uid:10124'}):
            adb,calls=device(bad)
            with self.assertRaises(RuntimeError):run_fault(adb,'personal',owner=OWNER,category=TARGET)
            self.assertFalse(any(c[:3]==('shell','am','instrument') for c in calls))

    def test_evidence_requires_same_helper_and_independent_signer(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import json
        from missing_category_probe import (EVIDENCE, PROBE_FILE, PREDECESSOR, SIGNER, probe_evidence, sha)
        with TemporaryDirectory() as d:
            run=Path(d);apk=run/PROBE_FILE;apk.write_bytes(b'host-test bytes, not an APK')
            evidence=run/EVIDENCE
            good={'result':'PASS','helper_sha256':sha(apk),'helper_signer':'a'*64,'predecessor_sha256':PREDECESSOR}
            with self.assertRaises(RuntimeError):probe_evidence(run)
            for bad in ({**good,'result':'NOT RUN'},{**good,'helper_signer':SIGNER},
                        {**good,'helper_sha256':'b'*64},{**good,'predecessor_sha256':'c'*64},
                        {**good,'helper_signer':None},{**good,'unknown':'unexpected'},[]):
                evidence.write_text(json.dumps(bad))
                with self.assertRaises(RuntimeError):probe_evidence(run)
            evidence.write_text(json.dumps(good)[:-1]+',"result":"PASS"}')
            with self.assertRaises(RuntimeError):probe_evidence(run)
            evidence.write_text(json.dumps(good));self.assertEqual(probe_evidence(run),sha(apk))
            apk.write_bytes(b'different host-test bytes')
            with self.assertRaises(RuntimeError):probe_evidence(run)
