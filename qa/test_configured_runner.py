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

    def test_managed_only_skips_instrumentation_but_checks_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd=Path(tmp)/'zulip';cwd.mkdir()
            apk=cwd/'build/app/outputs/flutter-apk/app-debug.apk'
            apk.parent.mkdir(parents=True)
            apk.write_bytes(b'synthetic exact app sentinel')
            import hashlib
            digest=hashlib.sha256(apk.read_bytes()).hexdigest()
            with redirect_stdout(io.StringIO()), patch.object(runner,'apk_digest',digest), patch.object(runner,'run_original') as run:
                runner.run_configured(['gradle','-q',':app:lintDebug'],cwd,{'QA_MANAGED_ONLY':'1'})
                run.assert_not_called()
                apk.write_bytes(b'changed test sentinel')
                with self.assertRaises(runner.baseline.fork.ForkError):
                    runner.run_configured(['gradle','-q',':app:lintDebug'],cwd,{'QA_MANAGED_ONLY':'1'})

    def test_public_cache_ready_after_lint_and_jvm_even_if_app_build_fails(self):
        for fail_gate in ('lint','jvm','app'):
            with self.subTest(fail_gate=fail_gate), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp); cwd=root/'zulip'; cwd.mkdir()
                gradle=root/'isolated-gradle'
                module=gradle/'caches/modules-2/files-2.1/org.example/lib/1/hash/lib.jar'
                module.parent.mkdir(parents=True); module.write_text('synthetic public module')
                stage=root/'qa-public-gradle-modules'
                env={'QA_PUBLIC_GRADLE_CACHE_DIR':str(stage),'QA_PUBLIC_GRADLE_CACHE_HIT':'false',
                     'GRADLE_USER_HOME':str(gradle)}
                def lint(*args,**kwargs):
                    if fail_gate=='lint': raise RuntimeError('synthetic lint failure')
                def original(argv,*args,**kwargs):
                    if ':app:testDebugUnitTest' in argv and fail_gate!='jvm': return ''
                    raise runner.baseline.fork.ForkError('synthetic failing gate')
                with redirect_stdout(io.StringIO()), patch.object(runner,'run_lint',lint), \
                     patch.object(runner,'run_original',original), patch.object(runner,'cache_seeded',False), \
                     patch.object(runner,'build_count',0):
                    with self.assertRaises(runner.baseline.fork.ForkError):
                        runner.run_configured(['flutter','build','apk','--debug'],cwd,env)
                self.assertEqual((root/'qa-public-gradle-cache-ready').is_file(),fail_gate=='app')
                self.assertEqual((stage/'files-2.1/org.example/lib/1/hash/lib.jar').is_file(),fail_gate=='app')

    def test_cache_restore_failure_falls_back_to_actual_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            env={'QA_PUBLIC_GRADLE_CACHE_DIR':str(root/'stage'),'QA_PUBLIC_GRADLE_CACHE_HIT':'true',
                 'GRADLE_USER_HOME':str(root/'gradle')}
            with redirect_stdout(io.StringIO()), patch.object(runner,'copy_public_modules',side_effect=OSError('synthetic cache failure')), \
                 patch.object(runner,'run_original',return_value='actual gate') as run, patch.object(runner,'cache_seeded',False):
                self.assertEqual(runner.run_configured(['javac','-version'],root,env),'actual gate')
                run.assert_called_once()

    def test_preflight_seed_imported_before_first_command(self):
        import hashlib
        import zipfile
        from warm_dependency import MODULE, ARTIFACT, verify_seed
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); seed=root/'seed'
            jar=root/'fixture.jar'
            with zipfile.ZipFile(jar,'w') as archive: archive.writestr('test.txt','synthetic')
            sha1=hashlib.sha1(jar.read_bytes()).hexdigest()
            target=seed/'files-2.1'/MODULE/sha1/ARTIFACT
            target.parent.mkdir(parents=True); jar.rename(target)
            env={'QA_PUBLIC_GRADLE_CACHE_DIR':str(root/'full'),'QA_PUBLIC_GRADLE_CACHE_HIT':'false',
                 'QA_PUBLIC_GRADLE_SEED_DIR':str(seed),'GRADLE_USER_HOME':str(root/'gradle')}
            def real_gate(*args,**kwargs):
                self.assertEqual(verify_seed(Path(env['GRADLE_USER_HOME'])/'caches/modules-2'),verify_seed(seed))
                return 'actual gate'
            with redirect_stdout(io.StringIO()), patch.object(runner,'run_original',side_effect=real_gate), patch.object(runner,'cache_seeded',False):
                self.assertEqual(runner.run_configured(['javac','-version'],root,env),'actual gate')

    def test_missing_preflight_seed_stops_before_actual_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            env={'QA_PUBLIC_GRADLE_CACHE_DIR':str(root/'full'),'QA_PUBLIC_GRADLE_CACHE_HIT':'false',
                 'QA_PUBLIC_GRADLE_SEED_DIR':str(root/'missing'),'GRADLE_USER_HOME':str(root/'gradle')}
            with redirect_stdout(io.StringIO()), patch.object(runner,'run_original') as run, patch.object(runner,'cache_seeded',False):
                with self.assertRaises(runner.baseline.fork.ForkError):
                    runner.run_configured(['javac','-version'],root,env)
                run.assert_not_called()

    def test_reuse_only_identical_source(self):
        argv=['tools/check','--all','--no-pub','analyze','test']
        with redirect_stdout(io.StringIO()), patch.object(runner,'run_original') as run:
            with patch.object(runner.baseline.fork,'git_text',return_value='bdeb78a89fa2e5091e7794d448d2e76d4b0884ea'):
                runner.run_configured(argv,Path('.'),{'QA_REUSE_RUN5_FLUTTER':'1'})
            run.assert_not_called()
            with patch.object(runner.baseline.fork,'git_text',return_value='other'):
                with self.assertRaises(runner.baseline.fork.ForkError):
                    runner.run_configured(argv,Path('.'),{'QA_REUSE_RUN5_FLUTTER':'1'})
            run.assert_not_called()


if __name__=='__main__': unittest.main()
