"""Public CLI tests: real Git trees, no network or private data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/fork.py"


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1")
    return subprocess.check_output(
        ["git", "-C", str(root), "-c", "user.name=Fixture",
         "-c", "user.email=fixture@example.invalid", "-c", f"core.hooksPath={os.devnull}",
         "-c", "core.autocrlf=false", "-c", "core.fileMode=true", "-c", "core.symlinks=true",
         "-c", "core.fsmonitor=false", "-c", f"core.attributesFile={os.devnull}", *args],
        stderr=subprocess.STDOUT, env=env,
    ).decode().strip()


class ForkTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.upstream = self.directory / "upstream"
        self.root = self.directory / "private"
        self.workspace = self.directory / "workspace"
        for root in (self.upstream, self.root):
            root.mkdir()
            git(root, "init", "-q")
        (self.upstream / "change.txt").write_text("original\n")
        (self.upstream / "remove.txt").write_text("remove me\n")
        (self.upstream / "binary.dat").write_bytes(b"\x00\xffold")
        (self.upstream / "run.sh").write_text("#!/bin/sh\n")
        (self.upstream / ".gitignore").write_text("build/\n.env\n")
        git(self.upstream, "add", ".")
        git(self.upstream, "commit", "-qm", "base")
        self.base = git(self.upstream, "rev-parse", "HEAD")
        self.tree = git(self.upstream, "rev-parse", "HEAD^{tree}")
        (self.root / "upstream.lock.json").write_text(json.dumps({
            "url": "https://github.com/zulip/zulip-flutter.git", "tag": "fixture",
            "commit": self.base, "tree": self.tree,
        }) + "\n")
        (self.root / "delta").mkdir()
        (self.root / "delta/manifest.json").write_text(json.dumps({
            "format": 1, "base": self.base, "tree": self.tree,
        }) + "\n")
        (self.root / "delta/upstream.patch").write_bytes(b"")
        (self.root / ".gitignore").write_text(".workspace/\n")
        (self.root / ".gitattributes").write_text("delta/** -text -filter -ident -working-tree-encoding -eol\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "initial private delta")

    def cli(self, command, *args, ok=True):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), command, *map(str, args)],
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def load(self, dest=None):
        self.cli("load", "--source", self.upstream, "--workspace", dest or self.workspace)

    def test_load_exact_baseline(self):
        self.load()
        self.assertEqual(git(self.workspace, "rev-parse", "HEAD^{tree}"), self.tree)
        self.assertEqual(git(self.workspace, "status", "--porcelain"), "")
        self.assertEqual((self.workspace / "binary.dat").read_bytes(), b"\x00\xffold")
        self.assertIn(self.tree, self.cli("verify", "--source", self.upstream))

    def save(self, *args, ok=True):
        return self.cli("save", "--workspace", self.workspace, *args, ok=ok)

    def test_round_trip_committed_staged_unstaged_binary_deletion_modes_overlay(self):
        self.load()
        (self.workspace / "change.txt").write_text("committed edit\n")
        git(self.workspace, "add", "change.txt")
        git(self.workspace, "commit", "-qm", "workspace change")
        (self.workspace / "change.txt").write_text("later unstaged edit\n")
        (self.workspace / "remove.txt").unlink()
        (self.workspace / "binary.dat").write_bytes(b"\x00\xfe\x80new")
        (self.workspace / "run.sh").chmod(0o755)
        (self.workspace / "staged.txt").write_text("staged version\n")
        git(self.workspace, "add", "staged.txt")
        (self.workspace / "staged.txt").write_text("final working version\n")
        (self.workspace / "new dir").mkdir()
        (self.workspace / "new dir/новый.bin").write_bytes(b"\x00\x01\xff")
        (self.workspace / "new dir/новый.bin").chmod(0o755)
        (self.workspace / "relative-link").symlink_to("change.txt")
        (self.workspace / ".env").write_text("synthetic-secret=ignored\n")
        (self.workspace / "build").mkdir()
        (self.workspace / "build/output").write_text("generated")
        status = git(self.workspace, "status", "--porcelain")
        index_before = (self.workspace / ".git/index").read_bytes()
        head = git(self.workspace, "rev-parse", "HEAD")
        self.save("--include", "new dir/новый.bin", "--include", "relative-link")
        self.assertEqual((self.workspace / ".git/index").read_bytes(), index_before)
        self.assertEqual(git(self.workspace, "status", "--porcelain"), status)
        self.assertEqual(git(self.workspace, "rev-parse", "HEAD"), head)

        manifest_before = (self.root / "delta/manifest.json").read_bytes()
        self.assertIn("unchanged", self.save("--include", "new dir/новый.bin",
                                               "--include", "relative-link"))
        self.assertEqual((self.root / "delta/manifest.json").read_bytes(), manifest_before)
        # Independent expected tree: the normal Git staging operation on the
        # fixture, after proving save did not mutate the real index.
        git(self.workspace, "add", "-A")
        expected = git(self.workspace, "write-tree")
        self.assertEqual(json.loads(manifest_before)["tree"], expected)
        self.assertEqual((self.root / "delta/overlay/staged.txt").read_text(),
                         "final working version\n")
        self.assertTrue((self.root / "delta/overlay/relative-link").is_symlink())
        self.assertFalse((self.root / "delta/overlay/change.txt").exists())
        self.assertFalse((self.root / "delta/overlay/.env").exists())

        git(self.root, "add", "delta")
        git(self.root, "commit", "-qm", "save delta")
        # Verify from a clean private checkout: Git must also preserve the
        # overlay bytes/modes, not just the uncommitted source directory.
        private_clone = self.directory / "private-clone"
        git(self.directory, "clone", "-q", str(self.root), str(private_clone))
        self.root = private_clone
        self.assertIn(expected, self.cli("verify", "--source", self.upstream))
        restored = self.directory / "restored"
        self.load(restored)
        self.assertEqual(git(restored, "rev-parse", "HEAD^{tree}"), expected)
        self.assertEqual(git(restored, "status", "--porcelain"), "")
        self.assertFalse((restored / "remove.txt").exists())
        self.assertEqual((restored / "binary.dat").read_bytes(), b"\x00\xfe\x80new")
        self.assertEqual((restored / "relative-link").readlink(), Path("change.txt"))
        self.assertEqual((restored / "new dir/новый.bin").stat().st_mode & 0o777, 0o755)
        self.assertEqual((restored / "run.sh").stat().st_mode & 0o777, 0o755)
        self.assertIn("unchanged", self.cli("save", "--workspace", restored))

    def test_unknown_paths_fail_without_mutation_and_existing_workspace_is_preserved(self):
        self.load()
        (self.workspace / "untracked.txt").write_text("not selected")
        before = (self.root / "delta/manifest.json").read_bytes()
        self.assertIn("Untracked paths", self.save(ok=False))
        self.assertEqual((self.root / "delta/manifest.json").read_bytes(), before)
        self.assertEqual((self.workspace / "untracked.txt").read_text(), "not selected")
        self.cli("load", "--source", self.upstream, "--workspace", self.workspace, ok=False)
        self.assertEqual((self.workspace / "untracked.txt").read_text(), "not selected")

    def test_uncommitted_saved_delta_cannot_be_overwritten(self):
        self.load()
        (self.workspace / "change.txt").write_text("first edit")
        self.save()
        old = (self.root / "delta/upstream.patch").read_bytes()
        (self.workspace / "change.txt").write_text("second edit")
        self.assertIn("uncommitted", self.save(ok=False))
        self.assertEqual((self.root / "delta/upstream.patch").read_bytes(), old)
        self.assertEqual((self.workspace / "change.txt").read_text(), "second edit")
        git(self.root, "add", "delta")
        git(self.root, "commit", "-qm", "first delta")
        self.save()
        self.assertNotEqual((self.root / "delta/upstream.patch").read_bytes(), old)

    def test_staged_secret_or_unsafe_symlink_is_rejected(self):
        self.load()
        (self.workspace / ".env").write_text("synthetic")
        git(self.workspace, "add", "-f", ".env")
        self.assertIn("Secret/generated", self.save(ok=False))
        git(self.workspace, "reset", "--", ".env")
        (self.workspace / "outside").symlink_to("../outside")
        self.assertIn("Symlink escapes", self.save("--include", "outside", ok=False))
        self.assertEqual((self.root / "delta/upstream.patch").read_bytes(), b"")

    def test_verify_rejects_overlay_collision_and_corruption(self):
        overlay = self.root / "delta/overlay"
        overlay.mkdir()
        (overlay / "change.txt").write_text("attempt overwrite")
        self.assertIn("Overlay collision", self.cli("verify", "--source", self.upstream, ok=False))
        (overlay / "change.txt").unlink()
        (overlay / "unexpected.txt").write_text("not part of manifest")
        self.assertIn("does not match delta manifest",
                      self.cli("verify", "--source", self.upstream, ok=False))
        (overlay / "unexpected.txt").unlink()
        (self.root / "delta/unknown").write_text("not silently ignored")
        self.assertIn("Unknown file", self.cli("verify", "--source", self.upstream, ok=False))

    def test_wrong_locked_tree_fails_without_overwriting_existing_data(self):
        lock = self.root / "upstream.lock.json"
        value = json.loads(lock.read_text())
        value["tree"] = "0" * 40
        lock.write_text(json.dumps(value))
        self.assertIn("tree mismatch", self.cli("verify", "--source", self.upstream, ok=False))
        self.assertEqual((self.upstream / "change.txt").read_text(), "original\n")

    def test_patch_type_change_and_overlay_parent_replacement(self):
        self.load()
        (self.workspace / "change.txt").unlink()
        (self.workspace / "change.txt").symlink_to("run.sh")
        (self.workspace / "remove.txt").unlink()
        (self.workspace / "remove.txt").mkdir()
        (self.workspace / "remove.txt/new.txt").write_text("new path")
        self.save("--include", "remove.txt/new.txt")
        git(self.workspace, "add", "-A")
        expected = git(self.workspace, "write-tree")
        restored = self.directory / "restored"
        self.load(restored)
        self.assertEqual(git(restored, "rev-parse", "HEAD^{tree}"), expected)
        self.assertEqual((restored / "change.txt").readlink(), Path("run.sh"))
        self.assertEqual((restored / "remove.txt/new.txt").read_text(), "new path")

    def test_private_ignore_rules_do_not_silently_drop_overlay(self):
        self.load()
        (self.workspace / "own").mkdir()
        (self.workspace / "own/.gitignore").write_text("*.txt\n")
        (self.workspace / "own/explicit.txt").write_text("explicitly staged")
        git(self.workspace, "add", "own/.gitignore")
        git(self.workspace, "add", "-f", "own/explicit.txt")
        self.assertIn("ignored by private Git", self.save(ok=False))
        self.assertEqual((self.root / "delta/upstream.patch").read_bytes(), b"")
        self.assertEqual((self.workspace / "own/explicit.txt").read_text(), "explicitly staged")

    def test_hint_to_review_overlay_attributes_without_corrupting_bytes(self):
        self.load()
        (self.workspace / "nested").mkdir()
        (self.workspace / "nested/.gitattributes").write_text("*.txt text\n")
        self.assertIn("Nested overlay .gitattributes",
                      self.save("--include", "nested/.gitattributes", ok=False))
        self.assertEqual((self.root / "delta/upstream.patch").read_bytes(), b"")

    def test_chained_symlink_cannot_escape_through_parent_traversal(self):
        self.load()
        (self.workspace / "a/b").mkdir(parents=True)
        (self.workspace / "c").mkdir()
        (self.workspace / "c/keep").write_text("safe")
        (self.workspace / "a/b/up").symlink_to("../../c")
        (self.workspace / "escape").symlink_to("a/b/up/../../outside")
        self.save("--include", "a/b/up", "--include", "c/keep",
                  "--include", "escape", ok=False)
        self.assertEqual((self.root / "delta/upstream.patch").read_bytes(), b"")

    def test_private_assume_unchanged_or_skip_worktree_cannot_hide_delta(self):
        self.load()
        (self.workspace / "change.txt").write_text("change")
        for flag, unset in (("--assume-unchanged", "--no-assume-unchanged"),
                            ("--skip-worktree", "--no-skip-worktree")):
            git(self.root, "update-index", flag, "delta/manifest.json")
            self.assertIn("assume-unchanged", self.save(ok=False))
            self.assertEqual((self.root / "delta/upstream.patch").read_bytes(), b"")
            git(self.root, "update-index", unset, "delta/manifest.json")

    def test_application_artifacts_are_rejected_even_when_explicit_or_staged(self):
        self.load()
        (self.workspace / "release.apk").write_bytes(b"synthetic")
        self.assertIn("Secret/generated", self.save("--include", "release.apk", ok=False))
        (self.workspace / "release.apk").unlink()
        (self.workspace / "release.aab").write_bytes(b"synthetic")
        git(self.workspace, "add", "release.aab")
        self.assertIn("Secret/generated", self.save(ok=False))

    def test_effective_worktree_filter_config_is_rejected(self):
        self.load()
        git(self.workspace, "config", "extensions.worktreeConfig", "true")
        git(self.workspace, "config", "--worktree", "filter.test.clean", "false")
        (self.workspace / "change.txt").write_text("change")
        self.assertIn("External Git filters", self.save(ok=False))

    def test_symlink_with_missing_intermediate_directory_is_rejected(self):
        self.load()
        (self.workspace / "dangling").symlink_to("missing/../run.sh")
        self.assertIn("missing/non-directory", self.save("--include", "dangling", ok=False))

    def test_safe_chained_relative_symlink_round_trip(self):
        self.load()
        (self.workspace / "nested").mkdir()
        (self.workspace / "nested/link").symlink_to("../run.sh")
        (self.workspace / "ordinary").symlink_to("nested/link")
        self.save("--include", "nested/link", "--include", "ordinary")
        restored = self.directory / "restored"
        self.load(restored)
        self.assertEqual((restored / "ordinary").read_text(), "#!/bin/sh\n")


if __name__ == "__main__":
    unittest.main()
