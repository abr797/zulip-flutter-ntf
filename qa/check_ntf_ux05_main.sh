#!/usr/bin/env bash
# Read-only current main gate, not a check of the historical product commit alone.
set -euo pipefail
repo="$1"
source="$2"
review=535992cf4ee930fd0c95815703eeb65921994cf6 # KISS REVIEW COMPLETE: PARK-UX-02
git -C "$repo" fetch --no-tags origin main:refs/remotes/origin/main
git -C "$repo" merge-base --is-ancestor "$review" origin/main
git -C "$repo" merge-base --is-ancestor "$source" origin/main
python3 - "$repo" "$source" <<'PY'
import subprocess,sys
repo,source=sys.argv[1:]
def git(*args):
    return subprocess.check_output(['git','-C',repo,*args],text=True)
paths=git('diff','--name-only','-z','--no-renames',source,'origin/main').split('\0')
if any(p and not (p.startswith('docs/') or p.startswith('.agents/skills/') or p in ('README.md','AGENTS.md','GLOSSARY.md')) for p in paths):
    raise SystemExit('Current main changed non-documentation inputs; exact candidate NOT RUN')
# The only code run here is the gate from the exact approved product source.
gate=git('show',source+':scripts/roadmap_gate.py')
namespace={'__name__':'gate'}
exec(compile(gate,'roadmap_gate.py','exec'),namespace)
from pathlib import Path
tip,baseline,count,markers=namespace['cycle'](Path(repo),'origin/main')
rows=namespace['rows_at'](Path(repo),tip)
row=rows['NTF-UX-05']
if rows['PARK-UX-02'][0]!='DONE' or rows['NTF-UX-04'][0]!='DONE':
    raise SystemExit('Admitted NTF-UX-05 dependencies not complete')
if markers or count>=namespace['LIMIT'] or row[0]!='DONE' or row[2]!='YES':
    raise SystemExit('Current main KISS/admission gate BLOCKED')
print(f'Actual main {tip}, KISS baseline {baseline}, {count}/25, NTF-UX-05 source DONE / YES',flush=True)
PY
