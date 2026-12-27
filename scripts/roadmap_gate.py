#!/usr/bin/env python3
"""Read-only NTF KISS gate. Count actual first-parent integrations."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROADMAP = "docs/outcome-first-roadmap.md"
LIMIT = 25
MARKER = "KISS_REVIEW_REQUIRED"
HEADER = ("ID", "Работа", "Dev", "Зависимости", "Контракт", "Решение / evidence", "KISS_READY")
STATES = {"PLANNED", "IN_PROGRESS", "DONE", "BLOCKED", "DEFERRED"}
ADMISSIONS = {"YES", "—", MARKER}
REVIEW = "KISS REVIEW COMPLETE: "


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True)


def parse(text):
    rows = {}
    active = False
    for line in text.splitlines():
        if line.startswith("## Активная очередь исполнения"):
            active = True
            continue
        if active and line.startswith("## "):
            break
        if not active or not line.startswith("|"):
            continue
        cells = tuple(c.strip() for c in line.strip("|").split("|"))
        if cells == HEADER or all(re.fullmatch(r":?-+:?", c) for c in cells):
            continue
        if len(cells) != len(HEADER):
            raise ValueError("Malformed roadmap row: " + line)
        task, _, dev, _, _, evidence, admission = cells
        if not task or task in rows or dev not in STATES or admission not in ADMISSIONS:
            raise ValueError("Invalid/duplicate roadmap row: " + task)
        if admission == MARKER and "KISS STOP:" not in evidence:
            raise ValueError("Missing STOP evidence: " + task)
        rows[task] = (dev, evidence, admission)
    if not rows:
        raise ValueError("No active roadmap rows")
    return rows


def docs_only(paths):
    # Explicit documentation roots; no broad .md exception in product code.
    return bool(paths) and all(
        p.startswith("docs/") or p.startswith(".agents/skills/")
        or p in {"README.md", "AGENTS.md", "GLOSSARY.md"}
        for p in paths
    )


def changed(root, sha, parent):
    args = ["diff", "--name-only", "-z", "--no-renames", parent, sha] if parent else [
        "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "-z", sha
    ]
    return [p for p in git(root, *args).split("\0") if p]


def rows_at(root, sha):
    text = git(root, "show", f"{sha}:{ROADMAP}")
    # A single immutable historical commit had an extra Markdown delimiter
    # inside REL-01 evidence. Its immediate correction did not rewrite history.
    # Normalize only that exact commit/substring; all other rows remain strict.
    if sha == "c2934f406bb4586db82ebe0667b5e3e4804e9c3b":
        broken = "authority. | OWNER 2026-12-27 corrected release outcome:"
        if text.count(broken) != 1:
            raise ValueError("Unexpected historical REL-01 text")
        text = text.replace(broken, "authority. OWNER 2026-12-27 corrected release outcome:")
    return parse(text)


def valid_review(root, sha, parent, paths, subject):
    if not parent or ROADMAP not in paths or not docs_only(paths) or not subject.startswith(REVIEW):
        return False
    task = subject[len(REVIEW):].strip()
    try:
        before, after = rows_at(root, parent), rows_at(root, sha)
    except (ValueError, subprocess.CalledProcessError):
        return False
    old, new = before.get(task), after.get(task)
    if not old or not new:
        return False
    # Actual marker transition and new evidence, not a subject-only reset.
    return (old[2] == MARKER and new[2] == "YES" and old[0] == new[0]
            and new[1].count("KISS REVIEW:") > old[1].count("KISS REVIEW:")
            and set(before) <= set(after)
            and all(after[k][2] == MARKER for k, v in before.items()
                    if k != task and v[2] == MARKER))


def cycle(root, ref="HEAD"):
    if git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise ValueError("Full first-parent history required")
    tip = git(root, "rev-parse", "--verify", ref + "^{commit}").strip()
    current = rows_at(root, tip)
    history = git(root, "rev-list", "--first-parent", "--reverse", tip).splitlines()
    baseline, count, parent = history[0], 0, None
    previous_rows = None
    for sha in history:
        paths = changed(root, sha, parent)
        subject = git(root, "show", "-s", "--format=%s", sha).strip()
        completed = valid_review(root, sha, parent, paths, subject)
        if ROADMAP in paths:
            next_rows = rows_at(root, sha)
            if previous_rows is not None:
                cleared = {k for k, v in previous_rows.items() if v[2] == MARKER
                           and v[0] != "DEFERRED" and
                           (k not in next_rows or next_rows[k][2] != MARKER
                            or next_rows[k][0] == "DEFERRED")}
                if cleared and (not completed or cleared != {subject[len(REVIEW):].strip()}):
                    raise ValueError(f"Unreviewed marker removal at {sha}: {sorted(cleared)}")
            previous_rows = next_rows
        if completed:
            baseline, count = sha, 0
        elif paths and not docs_only(paths):
            count += 1
        parent = sha
    markers = [k for k, (dev, _, admission) in current.items()
               if admission == MARKER and dev != "DEFERRED"]
    return tip, baseline, count, markers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kiss-cycle", action="store_true", required=True)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    try:
        tip, baseline, count, markers = cycle(args.repo, args.ref)
    except (ValueError, subprocess.CalledProcessError, OSError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 2
    print(f"head={tip} baseline={baseline} implementation_commits={count}/{LIMIT}")
    print("markers=" + (",".join(markers) or "none"))
    if markers or count >= LIMIT:
        print("STOP: REVIEW_ONLY or publish STOP before further source work")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
