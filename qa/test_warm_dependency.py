"""Offline behavior checks for the exact public dependency preflight."""
from contextlib import redirect_stdout
import hashlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

from warm_dependency import warm_dependency, verify_seed, MODULE, ARTIFACT


class WarmDependencyTest(unittest.TestCase):
    def make_seed(self, modules):
        source=modules.parent/'synthetic.jar'
        source.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(source,'w') as archive:
            archive.writestr('synthetic.txt','test fixture, not a released JAR')
        sha1=hashlib.sha1(source.read_bytes()).hexdigest()
        target=modules/'files-2.1'/MODULE/sha1/ARTIFACT
        target.parent.mkdir(parents=True)
        source.rename(target)
        return target

    def test_exact_resolution_is_cached_before_android_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); stage=root/'stage'; warm=root/'warm'
            def resolve(argv, *, cwd, env, **kwargs):
                self.assertIn('warmPinnedDependency', argv)
                self.assertFalse((cwd/'android').exists())
                self.make_seed(Path(env['GRADLE_USER_HOME'])/'caches/modules-2')
                return subprocess.CompletedProcess(argv,0,'synthetic Gradle resolution')
            with redirect_stdout(io.StringIO()):
                warm_dependency(root/'gradle', root/'jdk', warm, stage, restore=False, runner=resolve, sleep=lambda _:None)
            self.assertTrue(verify_seed(stage))
            self.assertFalse((stage/'gradle.properties').exists())

    def test_exhausted_rate_limit_never_publishes_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); calls=[]
            def resolve(argv, **kwargs):
                calls.append(argv)
                return subprocess.CompletedProcess(argv,1,'Could not GET https://repo.maven.apache.org/maven2/example.jar. Received status code 429 from server: Too Many Requests')
            with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                warm_dependency(root/'gradle', root/'jdk', root/'warm', root/'stage', restore=False, runner=resolve, sleep=lambda _:None)
            self.assertEqual(len(calls),3)
            self.assertFalse((root/'stage').exists())

    def test_non_transient_failure_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); calls=[]
            def resolve(argv, **kwargs):
                calls.append(argv)
                return subprocess.CompletedProcess(argv,1,'synthetic actual Gradle project failure')
            with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                warm_dependency(root/'gradle', root/'jdk', root/'warm', root/'stage', restore=False, runner=resolve, sleep=lambda _:None)
            self.assertEqual(len(calls),1)
            self.assertFalse((root/'stage').exists())

    def test_corrupt_cached_jar_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)/'stage'
            jar=self.make_seed(stage)
            jar.write_bytes(b'wrong artifact')
            with self.assertRaises(RuntimeError): verify_seed(stage)

    def test_restored_seed_is_still_resolved_by_gradle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); stage=root/'stage'; self.make_seed(stage); calls=[]
            def resolve(argv, *, env, **kwargs):
                calls.append(argv)
                self.assertTrue(verify_seed(Path(env['GRADLE_USER_HOME'])/'caches/modules-2'))
                return subprocess.CompletedProcess(argv,0,'synthetic Gradle exact cache resolution')
            with redirect_stdout(io.StringIO()):
                warm_dependency(root/'gradle',root/'jdk',root/'warm',stage,restore=True,runner=resolve,sleep=lambda _:None)
            self.assertEqual(len(calls),1)
            self.assertTrue(verify_seed(stage))


if __name__=='__main__': unittest.main()
