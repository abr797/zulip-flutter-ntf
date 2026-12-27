import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from scripts.roadmap_gate import ROADMAP, MARKER, cycle, docs_only, parse, rows_at


def roadmap(admission="YES", evidence="approved", dev="DONE"):
    return ("## Активная очередь исполнения\n"
            "| ID | Работа | Dev | Зависимости | Контракт | Решение / evidence | KISS_READY |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
            f"| T-01 | Work | {dev} | — | spec | {evidence} | {admission} |\n")


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write(ROADMAP, roadmap())
        self.commit("initialize")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD").strip()

    def test_docs_do_not_count_tests_and_patches_do(self):
        self.write("docs/note.md", "documentation")
        self.commit("docs")
        self.write("tests/test_x.py", "# regression")
        self.commit("test")
        self.write("patches/x.patch", "delta")
        self.commit("delta")
        self.assertEqual(cycle(self.root)[2:], (2, []))
        self.assertFalse(docs_only(["overlay/lib/readme.md"]))

    def test_marker_on_done_and_subject_only_reset(self):
        self.write("tools/a.py", "# source")
        self.commit("implementation")
        self.write(ROADMAP, roadmap(MARKER, "KISS STOP: complexity"))
        self.commit("stop")
        self.write("docs/note.md", "no marker transition")
        self.commit("KISS REVIEW COMPLETE: T-01")
        self.assertEqual(cycle(self.root)[2:], (1, ["T-01"]))

    def test_valid_review_resets_and_source_review_does_not(self):
        self.write("tools/a.py", "a = 1")
        self.commit("implementation")
        self.write(ROADMAP, roadmap(MARKER, "KISS STOP: complexity"))
        self.commit("stop")
        self.write(ROADMAP, roadmap("YES", "KISS REVIEW: simpler plan"))
        self.write("tools/a.py", "a = 2")
        self.commit("KISS REVIEW COMPLETE: T-01")
        with self.assertRaisesRegex(ValueError, "Unreviewed marker removal"):
            cycle(self.root)

    def test_docs_only_review_restores_admission(self):
        self.write("tools/a.py", "a = 1")
        self.commit("implementation")
        self.write(ROADMAP, roadmap(MARKER, "KISS STOP: complexity"))
        self.commit("stop")
        self.write(ROADMAP, roadmap("YES", "KISS REVIEW: complete"))
        review_sha = self.commit("KISS REVIEW COMPLETE: T-01")
        self.assertEqual(cycle(self.root)[1:], (review_sha, 0, []))

    def test_invalid_marker(self):
        with self.assertRaises(ValueError):
            parse(roadmap(MARKER, "missing evidence"))

    def test_only_exact_historical_rel01_delimiter_is_normalized(self):
        malformed = roadmap(evidence="authority. | OWNER 2026-12-27 corrected release outcome:")
        with patch("scripts.roadmap_gate.git", return_value=malformed):
            historic = "c2934f406bb4586db82ebe0667b5e3e4804e9c3b"
            self.assertEqual(rows_at(self.root, historic)["T-01"][2], "YES")
            with self.assertRaisesRegex(ValueError, "Malformed roadmap row"):
                rows_at(self.root, "a" * 40)
        with patch("scripts.roadmap_gate.git", return_value=roadmap()):
            with self.assertRaisesRegex(ValueError, "Unexpected historical"):
                rows_at(self.root, historic)

    def test_limit_counts_across_tasks(self):
        for i in range(25):
            self.write("tools/a.py", f"value = {i}\n")
            self.commit(f"task {i}")
        self.assertEqual(cycle(self.root)[2], 25)


if __name__ == "__main__":
    unittest.main()
