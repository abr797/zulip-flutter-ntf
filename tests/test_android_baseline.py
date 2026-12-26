"""Orchestration tests with local synthetic SDKs, never claim Android execution."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fork import git

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/android_baseline.py"


def write_executable(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
    path.chmod(0o755)


class BaselineTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.private = self.directory / "private"
        self.upstream = self.directory / "upstream"
        self.flutter = self.directory / "flutter"
        self.java = self.directory / "jdk"
        self.android = self.directory / "sdk"
        for path in (self.private, self.upstream, self.flutter):
            path.mkdir()
            git(path, "init", "-q")
        write_executable(self.upstream / "tools/check", 'if [ "${NTF_TEST_FAIL_CHECK:-}" = yes ]; then exit 23; fi; test "$*" = "--all --no-pub analyze test"')
        write_executable(self.upstream / "tools/gradle", '''
case "$*" in
  --version) printf 'Gradle 9.5.0\\nLauncher JVM: 17.0.21\\nDaemon JVM: %s\\n' "$JAVA_HOME" ;;
  "-q :app:lintDebug") if [ "${NTF_TEST_FAIL_LINT:-}" = yes ]; then exit 25; fi ;;
  *) exit 99 ;;
esac
''')
        (self.upstream / ".gitignore").write_text("build/\n")
        git(self.upstream, "add", ".")
        git(self.upstream, "commit", "-qm", "upstream fixture")
        commit = git(self.upstream, "rev-parse", "HEAD")
        tree = git(self.upstream, "rev-parse", "HEAD^{tree}")
        (self.flutter / "framework").write_text("fixture")
        (self.flutter / ".gitignore").write_text("bin/\n")
        git(self.flutter, "add", ".")
        git(self.flutter, "commit", "-qm", "sdk fixture")
        framework = git(self.flutter, "rev-parse", "HEAD")
        write_executable(self.flutter / "bin/flutter", '''
test -z "${ORG_GRADLE_PROJECT_signed:-}"
test -z "${ANDROID_SDK_HOME:-}"
test "$ANDROID_USER_HOME" = "$HOME/.android"
test "$HOME" = "$(dirname "$PWD")/home"
case "$*" in
  "--version --machine")
    echo bootstrap-diagnostic >&2
    printf '%s\\n' 'FRAMEWORK_JSON' ;;
  "config --jdk-dir "*' --android-sdk '*) ;;
  "pub get --enforce-lockfile") ;;
  "build apk --debug --config-only --no-pub") ;;
  "build apk --debug --no-pub")
    if [ "${NTF_TEST_FAIL_BUILD:-}" = yes ]; then exit 24; fi
    mkdir -p build/app/outputs/flutter-apk
    printf synthetic-apk > build/app/outputs/flutter-apk/app-debug.apk ;;
  *) exit 99 ;;
esac
'''.replace("FRAMEWORK_JSON", json.dumps({"frameworkRevision": framework})))
        write_executable(self.flutter / "bin/dart", "echo Dart fixture")
        write_executable(self.java / "bin/javac", "echo javac 17.0.21")
        write_executable(self.java / "bin/java", "echo java 17.0.21")
        write_executable(self.android / "platform-tools/adb", 'test "$*" = version; echo ADB-fixture')
        platform = self.android / "platforms/android-36"
        platform.mkdir(parents=True)
        (platform / "android.jar").write_bytes(b"fixture")
        ndk = self.android / "ndk/28.2.13676358"
        ndk.mkdir(parents=True)
        (ndk / "source.properties").write_text("Pkg.Revision = 28.2.13676358\n")
        (self.private / "upstream.lock.json").write_text(json.dumps({
            "url": "https://github.com/zulip/zulip-flutter.git", "tag": "fixture",
            "commit": commit, "tree": tree, "toolchain": {
                "flutter_commit": framework, "jdk_major": 17, "android_compile_sdk": 36,
                "android_ndk": "28.2.13676358", "gradle": "9.5.0",
            },
        }))
        delta = self.private / "delta"
        delta.mkdir()
        (delta / "upstream.patch").write_bytes(b"")
        (delta / "manifest.json").write_text(json.dumps({"format": 1, "base": commit, "tree": tree}))
        (self.private / ".gitignore").write_text(".workspace/\n")
        git(self.private, "add", ".")
        git(self.private, "commit", "-qm", "private fixture")
        self.run_dir = self.private / ".workspace/run"

    def cli(self, extra_env=None):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.private),
            "--run-dir", str(self.run_dir), "--source", str(self.upstream),
            "--flutter-sdk", str(self.flutter), "--java-home", str(self.java),
            "--android-sdk", str(self.android)], text=True, capture_output=True,
            env={**os.environ, "ORG_GRADLE_PROJECT_signed": "fixture-must-not-leak",
                 "ANDROID_USER_HOME": "/unsafe-pref", "ANDROID_SDK_HOME": "/unsafe-sdk-home",
                 **(extra_env or {})})

    def test_build_only_after_exact_pin_and_isolated_source(self):
        original = git(self.private, "rev-parse", "HEAD")
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(hashlib.sha256(b"synthetic-apk").hexdigest(), result.stdout)
        self.assertIn("device install/login/navigation NOT RUN", result.stdout)
        self.assertEqual(git(self.private, "rev-parse", "HEAD"), original)
        self.assertEqual(git(self.private, "status", "--porcelain"), "")
        second = self.cli()
        self.assertNotEqual(second.returncode, 0)
        self.assertTrue((self.run_dir / "zulip/build/app/outputs/flutter-apk/app-debug.apk").exists())

    def test_wrong_flutter_pin_rejected_before_creating_build_directory(self):
        (self.flutter / "framework").write_text("different")
        git(self.flutter, "add", ".")
        git(self.flutter, "commit", "-qm", "wrong Flutter")
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Flutter SDK must be the exact", result.stderr)
        self.assertFalse(self.run_dir.exists())

    def test_wrong_jdk_cannot_produce_apk(self):
        write_executable(self.flutter / "bin/dart", "echo Dart fixture")
        write_executable(self.java / "bin/javac", "echo javac 21.0.1")
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("JDK major differs", result.stderr)
        self.assertFalse((self.run_dir / "zulip").exists())

    def test_upstream_check_failure_stops_before_apk(self):
        result = self.cli({"NTF_TEST_FAIL_CHECK": "yes"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("check exit=23", result.stderr)
        self.assertNotIn("Build checks PASS", result.stdout)
        self.assertFalse((self.run_dir / "zulip/build/app/outputs/flutter-apk/app-debug.apk").exists())

    def test_hidden_flutter_index_cannot_hide_source_change(self):
        git(self.flutter, "update-index", "--assume-unchanged", "framework")
        (self.flutter / "framework").write_text("hidden modification")
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("assume-unchanged", result.stderr)
        self.assertFalse(self.run_dir.exists())

    def test_build_and_lint_failures_never_report_pass(self):
        for name, message in (("NTF_TEST_FAIL_BUILD", "flutter exit=24"),
                              ("NTF_TEST_FAIL_LINT", "gradle exit=25")):
            with self.subTest(stage=name):
                self.run_dir = self.private / ".workspace" / name
                result = self.cli({name: "yes"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Build checks PASS", result.stdout)

    def test_proxy_settings_are_local_and_do_not_appear_in_output(self):
        result = self.cli({"HTTP_PROXY": "http://proxy.fixture.invalid:3128",
                           "http_proxy": "http://proxy.fixture.invalid:3128",
                           "HTTPS_PROXY": "http://secure-proxy.fixture.invalid:3129",
                           "https_proxy": "http://secure-proxy.fixture.invalid:3129"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        properties = (self.run_dir / "home/gradle/gradle.properties").read_text()
        self.assertIn("systemProp.http.proxyHost=proxy.fixture.invalid", properties)
        self.assertIn("systemProp.https.proxyPort=3129", properties)
        self.assertNotIn("secure-proxy.fixture.invalid", result.stdout + result.stderr)

    def test_proxy_credentials_are_not_copied_or_logged(self):
        result = self.cli({"HTTPS_PROXY": "http://synthetic-user:synthetic-secret@proxy.fixture.invalid:3129",
                           "https_proxy": "http://synthetic-user:synthetic-secret@proxy.fixture.invalid:3129"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("do not put credentials", result.stderr)
        self.assertNotIn("synthetic-secret", result.stdout + result.stderr)
        self.assertFalse((self.run_dir / "home/gradle/gradle.properties").exists())

    def test_conflicting_proxy_aliases_rejected_without_leaking_value(self):
        result = self.cli({"HTTPS_PROXY": "http://proxy.fixture.invalid:3129",
                           "https_proxy": "http://synthetic-user:synthetic-secret@proxy.fixture.invalid:3129"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Conflicting HTTP(S) proxy aliases", result.stderr)
        self.assertNotIn("synthetic-secret", result.stdout + result.stderr)
