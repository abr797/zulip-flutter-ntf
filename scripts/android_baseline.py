#!/usr/bin/env python3
"""Build a debug APK from a fresh, exact FORK workspace. No device or release actions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

import fork


def executable(path):
    fork.require(path.is_file() and os.access(path, os.X_OK), f"Missing executable: {path.name}")
    return path


def run(argv, cwd, env, capture=False):
    print("+ " + " ".join(str(a) for a in argv), flush=True)
    result = subprocess.run(list(map(str, argv)), cwd=cwd, env=env, text=True,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None)
    if capture:
        print(result.stderr, end="", file=sys.stderr, flush=True)
        print(result.stdout, end="", flush=True)
    print(f"exit={result.returncode}", flush=True)
    fork.require(result.returncode == 0, f"{Path(argv[0]).name} exit={result.returncode}")
    return result.stdout


def configure_gradle_proxy(home, env):
    # Gradle's JVM does not automatically use the standard HTTP(S)_PROXY env.
    # Support the usual unauthenticated CONNECT proxy in the isolated cache.
    properties = []
    for scheme in ("http", "https"):
        names = (scheme.upper() + "_PROXY", scheme + "_proxy")
        values = {env[name] for name in names if env.get(name)}
        fork.require(len(values) <= 1, "Conflicting HTTP(S) proxy aliases")
        if not values:
            continue
        value = values.pop()
        try:
            proxy = urlsplit(value)
            port = proxy.port or 80
        except ValueError:
            raise fork.ForkError("Invalid HTTP(S) proxy URL") from None
        fork.require(proxy.scheme == "http" and proxy.username is None
                     and proxy.password is None and proxy.hostname is not None
                     and re.fullmatch(r"[a-zA-Z0-9._:-]+", proxy.hostname)
                     and proxy.path in ("", "/") and not proxy.query and not proxy.fragment,
                     "Use a trusted unauthenticated HTTP proxy; do not put credentials in the runner")
        for name in names:
            env[name] = value
        properties.extend((f"systemProp.{scheme}.proxyHost={proxy.hostname}",
                           f"systemProp.{scheme}.proxyPort={port}"))
    for name in ("ALL_PROXY", "all_proxy"):
        env.pop(name, None)
    if properties:
        gradle = home / "gradle"
        gradle.mkdir()
        (gradle / "gradle.properties").write_text("\n".join(properties) + "\n")


def build(args):
    root = args.root.resolve(strict=True)
    lock = fork.read_lock(root)
    fork.require_clean_pin_and_delta(root)
    fork.reject_hidden_index(root)
    fork.require(not fork.git(root, "status", "--porcelain", "--untracked-files=all"),
                 "Use a clean committed private checkout")
    pin = lock["toolchain"]
    sdk = args.flutter_sdk.resolve(strict=True)
    jdk = args.java_home.resolve(strict=True)
    android = args.android_sdk.resolve(strict=True)
    flutter = executable(sdk / "bin/flutter")
    dart = executable(sdk / "bin/dart")
    java = executable(jdk / "bin/java")
    javac = executable(jdk / "bin/javac")
    adb = executable(android / "platform-tools/adb")
    fork.reject_filters(sdk)
    fork.reject_hidden_index(sdk)
    fork.require(fork.git_text(sdk, "rev-parse", "HEAD") == pin["flutter_commit"]
                 and not fork.git(sdk, "status", "--porcelain", "--untracked-files=all"),
                 "Flutter SDK must be the exact, clean locked Git commit")
    fork.require((android / "platforms" / f"android-{pin['android_compile_sdk']}" /
                  "android.jar").is_file(), "Missing locked Android compile SDK")
    ndk = android / "ndk" / pin["android_ndk"] / "source.properties"
    fork.require(ndk.is_file() and re.search(r"^Pkg.Revision\s*=\s*" +
                 re.escape(pin["android_ndk"]) + r"\s*$", ndk.read_text(), re.M),
                 "Missing locked Android NDK")

    run_dir = fork.workspace_path(root, args.run_dir)
    fork.require(all(not p.is_relative_to(run_dir) for p in (sdk, jdk, android)),
                 "SDKs must be outside the fresh build directory")
    if run_dir.parent == root / ".workspace":
        fork.work_area(root)
    run_dir.mkdir()
    home = run_dir / "home"
    home.mkdir()
    temp = home / "tmp"
    temp.mkdir()
    workspace = run_dir / "zulip"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")
           or k in {"GIT_SSL_CAINFO", "GIT_SSL_CAPATH", "GIT_PROXY_SSL_CAINFO"}}
    # Avoid personal Flutter configuration, Gradle init scripts and debug keys.
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
               TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp),
               PUB_CACHE=str(home / "pub-cache"), GRADLE_USER_HOME=str(home / "gradle"),
               JAVA_HOME=str(jdk), ANDROID_HOME=str(android), ANDROID_SDK_ROOT=str(android),
               ANDROID_USER_HOME=str(home / ".android"),
               PATH=os.pathsep.join(map(str, (sdk / "bin", jdk / "bin",
                                             android / "platform-tools", env["PATH"]))),
               CI="true", FLUTTER_SUPPRESS_ANALYTICS="true", DART_SUPPRESS_ANALYTICS="true")
    # These can override the locked JDK or inject system-wide Gradle options.
    for name in list(env):
        if name.startswith("ORG_GRADLE_PROJECT_") or name in {
            "JDK_HOME", "STUDIO_JDK", "GRADLE_OPTS", "JAVA_OPTS", "_JAVA_OPTIONS",
            "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "ANDROID_SDK_HOME",
            "ANDROID_PREFS_ROOT", "ANDROID_AVD_HOME", "ANDROID_EMULATOR_HOME",
            "FLUTTER_ROOT", "FLUTTER_TOOL_ARGS", "FLUTTER_STORAGE_BASE_URL", "PUB_HOSTED_URL",
            "FLUTTER_BUILD_DIR", "DART_VM_OPTIONS", "DART_FLAGS",
        }:
            env.pop(name)
    env["JAVA_TOOL_OPTIONS"] = f'-Djava.io.tmpdir="{temp}" -Duser.home="{home}"'
    configure_gradle_proxy(home, env)
    version = run([javac, "-version"], run_dir, env, capture=True)
    fork.require(re.search(r"\bjavac " + str(pin["jdk_major"]) + r"(?:\.|\s|$)", version),
                 "JDK major differs from lock")
    java_version = run([java, "--version"], run_dir, env, capture=True)
    fork.require(re.search(r"\b(?:openjdk|java) " + str(pin["jdk_major"]) +
                           r"(?:\.|\s|$)", java_version),
                 "Java runtime major differs from lock")
    run([adb, "version"], run_dir, env)
    print("locked_toolchain=" + json.dumps(pin, sort_keys=True), flush=True)
    print("installed_build_tools=" + ",".join(sorted(p.name for p in (android / "build-tools").glob("*") if p.is_dir())), flush=True)

    print("private_commit=" + fork.git_text(root, "rev-parse", "HEAD"), flush=True)
    fork.load(root, workspace, lock, args.source)
    version = json.loads(run([flutter, "--version", "--machine"], workspace, env, capture=True))
    fork.require(version["frameworkRevision"] == pin["flutter_commit"],
                 "Flutter executable revision differs from lock")
    run([dart, "--version"], workspace, env)
    run([flutter, "config", "--jdk-dir", jdk, "--android-sdk", android], workspace, env)
    run([flutter, "pub", "get", "--enforce-lockfile"], workspace, env)
    run([workspace / "tools/check", "--all", "--no-pub", "analyze", "test"], workspace, env)
    run([flutter, "build", "apk", "--debug", "--config-only", "--no-pub"], workspace, env)
    gradle = workspace / "tools/gradle"
    version = run([gradle, "--version"], workspace, env, capture=True)
    fork.require(re.search(r"^Gradle " + re.escape(pin["gradle"]) + r"\s*$", version, re.M),
                 "Gradle version differs from lock")
    fork.require(re.search(r"^Launcher JVM:\s+" + str(pin["jdk_major"]) +
                           r"(?:\.|\s|$)", version, re.M),
                 "Gradle launcher JDK differs from lock")
    fork.require(re.search(r"^Daemon JVM:\s+" + re.escape(str(jdk)) + r"(?:\s|$)", version, re.M),
                 "Gradle daemon JDK differs from selected JDK")
    run([flutter, "build", "apk", "--debug", "--no-pub"], workspace, env)
    run([gradle, "-q", ":app:lintDebug"], workspace, env)
    fork.require(not fork.git(workspace, "status", "--porcelain", "--untracked-files=all"),
                 "Build changed tracked or unknown source files; inspect the retained workspace")
    apk = workspace / "build/app/outputs/flutter-apk/app-debug.apk"
    fork.require(apk.is_file() and apk.stat().st_size > 0, "Debug APK was not created")
    with apk.open("rb") as f:
        digest = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    print(f"debug_apk={apk}\nsha256={digest.hexdigest()}\n"
          "Build checks PASS; device install/login/navigation NOT RUN by this command.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--run-dir", type=Path, required=True, help="New isolated directory")
    parser.add_argument("--source", type=Path, help="Trusted local upstream Git mirror")
    parser.add_argument("--flutter-sdk", type=Path, required=True)
    parser.add_argument("--java-home", type=Path, required=True)
    parser.add_argument("--android-sdk", type=Path, required=True)
    args = parser.parse_args()
    try:
        build(args)
    except (fork.ForkError, OSError, ValueError, KeyError) as error:
        print(f"BASELINE: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
