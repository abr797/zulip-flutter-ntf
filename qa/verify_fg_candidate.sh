#!/usr/bin/env bash
# Exact tested test-only source correction; no production files or APK build.
set -euo pipefail
candidate="$1"; upstream="$2"; qa="$3"; derived="$4"; roundtrip="$5"
cd "$candidate"
test "$(git rev-parse HEAD)" = acb1b0ca4f23903073736c0476a92463c02f2538
test -z "$(git status --porcelain --untracked-files=all)"
python3 scripts/fork.py load --source "$upstream" --workspace "$derived"
PYTHONPATH="$qa" python3 - "$derived" <<'PY'
from pathlib import Path
import sys
import foreground_timing_diagnostic as d
p=Path(sys.argv[1])/d.TEST_PATH; old=p.read_bytes()
assert d.git_blob(old)==d.ORIGINAL_BLOB and old.count(d.ORIGINAL_WAIT)==1
new=old.replace(d.ORIGINAL_WAIT,d.DIAGNOSTIC_WAIT)
assert d.git_blob(new)=='b2906089dafb2a21f6ef62f4db25c06427cd4177'
p.write_bytes(new)
PY
python3 scripts/fork.py save --workspace "$derived"
test "$(git diff --name-only)" = "$(printf '%s\n' 'delta/manifest.json' 'delta/overlay/android/app/src/androidTest/java/com/zulip/flutter/ntf/NtfForegroundTest.java')"
git diff --check
test "$(git hash-object delta/overlay/android/app/src/androidTest/java/com/zulip/flutter/ntf/NtfForegroundTest.java)" = b2906089dafb2a21f6ef62f4db25c06427cd4177
python3 -c 'import json; d=json.load(open("delta/manifest.json")); assert d["tree"]=="cadf186def6f42270bfbe043830bea28b6c55d05"'
python3 scripts/fork.py verify --source "$upstream"
python3 scripts/fork.py load --source "$upstream" --workspace "$roundtrip"
test "$(git -C "$roundtrip" rev-parse HEAD^{tree})" = cadf186def6f42270bfbe043830bea28b6c55d05
git diff --stat
echo "Exact test-only candidate FORK load/save/verify/load round-trip PASS; no APK in this validation"
