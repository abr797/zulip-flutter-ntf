#!/usr/bin/env python3
"""Lossless pinned Git workspace <-> overlay and binary patch. No remote writes."""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tempfile


class ForkError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ForkError(message)


def git(repo, *args, index=None, data=None):
    # Use the repository named by the caller, not an inherited Git worktree,
    # index, external diff, global filters, aliases, hooks or URL rewrites.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") or k in {
               "GIT_SSL_CAINFO", "GIT_SSL_CAPATH", "GIT_PROXY_SSL_CAINFO",
           }}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_LITERAL_PATHSPECS="1", GIT_ATTR_NOSYSTEM="1")
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo),
         "-c", f"core.hooksPath={os.devnull}", "-c", "core.autocrlf=false",
         "-c", "core.fileMode=true", "-c", "core.symlinks=true",
         "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false",
         "-c", f"core.attributesFile={os.devnull}", "-c", "protocol.ext.allow=never", *map(str, args)],
        input=data, capture_output=True, env=env,
    )
    if result.returncode:
        # Git diagnostics may contain sensitive pathnames or remote URLs; do
        # not reproduce arbitrary stderr from a failed external process.
        hint = {"fetch": "; check trusted CA, connectivity and locked commit",
                "apply": "; patch does not apply cleanly to the locked tree"}.get(args[0], "")
        raise ForkError(f"Git {args[0]} failed (exit {result.returncode}){hint}")
    return result.stdout


def git_text(repo, *args, **kwargs):
    return git(repo, *args, **kwargs).decode("utf-8").strip()


def decode_nul_paths(raw):
    return [p.decode("utf-8") for p in raw.split(b"\0") if p]


def plain_file(path):
    require(path.is_file() and not path.is_symlink(), f"Not a regular file: {path.name}")
    return path.read_bytes()


def is_sha1(value_):
    return isinstance(value_, str) and re.fullmatch(r"[0-9a-f]{40}", value_) is not None


def parse_lock(data):
    lock = json.loads(data)
    require(isinstance(lock, dict) and is_sha1(lock.get("commit")) and is_sha1(lock.get("tree"))
            and lock.get("url") == "https://github.com/zulip/zulip-flutter.git"
            and isinstance(lock.get("tag"), str) and bool(lock["tag"]),
            "Invalid upstream lock")
    return lock


def read_lock(root):
    return parse_lock(plain_file(root / "upstream.lock.json"))


def check_path(path):
    p = PurePosixPath(path)
    require(path and not p.is_absolute() and p.as_posix() == path
            and all(part not in ("", ".", "..") and part.casefold() != ".git"
                    for part in p.parts)
            and "\\" not in path and not any(ord(c) < 32 or ord(c) == 127 for c in path),
            f"Unsafe or unsupported Git path: {path!r}")
    return p


def check_new_content(path, mode, content=None):
    p = check_path(path)
    lower = [part.casefold() for part in p.parts]
    require(not any(part in {"build", ".dart_tool", ".gradle", ".workspace", "__pycache__", ".venv"}
                    for part in lower)
            and not any(part == ".env" or
                        (part.startswith(".env.") and part != ".env.example")
                        for part in lower)
            and lower[-1] not in {"local.properties", "key.properties", "google-services.json"}
            and not lower[-1].endswith((".jks", ".keystore", ".p12", ".mobileprovision", ".pfx", ".p8", ".pem", ".key",
                                    ".pyc", ".apk", ".aab", ".apks", ".ipa", ".dex", ".class")),
            f"Secret/generated path is not a permissible delta: {path!r}")
    require(mode in {"100644", "100755", "120000"},
            f"Unsupported changed Git mode {mode}: {path!r}")
    if mode == "120000":
        target = content.decode("utf-8")
        combined = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        require(target and not posixpath.isabs(target) and combined not in (".", "..")
                and not combined.startswith("../"),
                f"Symlink escapes or aliases workspace root: {path!r}")
        check_path(combined)


def entries(repo, tree):
    result = {}
    for record in git(repo, "ls-tree", "-r", "-z", tree).split(b"\0"):
        if record:
            info, path = record.split(b"\t", 1)
            mode, _, object_id = info.decode("ascii").split()
            result[path.decode("utf-8")] = (mode, object_id)
    return result


def changed(repo, base, tree, diff_filter=None):
    options = ["--diff-filter=" + diff_filter] if diff_filter else []
    return decode_nul_paths(git(repo, "diff", "--name-only", "-z", "--no-renames",
                     *options, base, tree, "--"))


def validate_symlinks(repo, result):
    """Resolve each relative symlink against Git tree entries, never the host FS."""
    directories = {parent.as_posix() for path in result
                   for parent in PurePosixPath(path).parents if parent.as_posix() != "."}
    links = {path: git(repo, "cat-file", "blob", oid).decode("utf-8")
             for path, (mode, oid) in result.items() if mode == "120000"}
    for path, target in links.items():
        current = list(PurePosixPath(path).parent.parts)
        require(target and not posixpath.isabs(target), f"Unsafe symlink: {path!r}")
        pending = deque(target.split("/"))
        traversals = 0
        while pending:
            part = pending.popleft()
            if part in ("", "."):
                continue
            if part == "..":
                require(current, f"Symlink escapes workspace: {path!r}")
                current.pop()
                continue
            check_path(part)
            current.append(part)
            candidate = "/".join(current)
            check_new_content(candidate, "100644")
            if candidate in links:
                traversals += 1
                require(traversals <= 40, f"Symlink cycle: {path!r}")
                target = links[candidate]
                require(target and not posixpath.isabs(target), f"Unsafe symlink: {candidate!r}")
                current.pop()
                pending.extendleft(reversed(target.split("/")))
            elif pending:
                require(candidate in directories, f"Symlink traverses a missing/non-directory: {path!r}")
        resolved = "/".join(current)
        require(resolved and (resolved in result or resolved in directories),
                f"Symlink target must exist within tracked tree: {path!r}")


def validate_tree(repo, base, tree):
    result = entries(repo, tree)
    for path in changed(repo, base, tree):
        check_path(path)
        if path in result:
            mode, oid = result[path]
            check_new_content(path, mode, git(repo, "cat-file", "blob", oid)
                              if mode == "120000" else None)
    validate_symlinks(repo, result)


def overlay_entries(folder, prefix=""):
    """Read ordinary files or leaf symlinks, never traverse a symlink."""
    require(not folder.is_symlink() and folder.is_dir(), "Overlay must be a real directory")
    for item in sorted(folder.iterdir()):
        path = prefix + item.name
        check_path(path)
        mode = item.lstat().st_mode
        if stat.S_ISDIR(mode):
            yield from overlay_entries(item, path + "/")
        elif stat.S_ISLNK(mode):
            yield path, "120000", os.fsencode(os.readlink(item))
        elif stat.S_ISREG(mode):
            yield path, "100755" if mode & 0o111 else "100644", item.read_bytes()
        else:
            raise ForkError(f"Unsupported special file: {path!r}")


def delta_signature(folder):
    return tuple((path, mode, hashlib.sha256(data).digest())
                 for path, mode, data in overlay_entries(folder))


def reconstruct(repo, delta, lock, index):
    require(delta.is_dir() and not delta.is_symlink(), "Invalid delta directory")
    require({p.name for p in delta.iterdir()} <= {"manifest.json", "upstream.patch", "overlay"},
            "Unknown file in delta directory")
    manifest = json.loads(plain_file(delta / "manifest.json"))
    require(isinstance(manifest, dict) and manifest.get("format") == 1
            and manifest.get("base") == lock["commit"] and is_sha1(manifest.get("tree")),
            "Delta manifest does not match pinned commit")
    require(git_text(repo, "rev-parse", lock["commit"] + "^{tree}") == lock["tree"],
            "Pinned upstream tree mismatch")
    git(repo, "read-tree", lock["commit"], index=index)
    patch = plain_file(delta / "upstream.patch")
    if patch:
        git(repo, "apply", "--cached", "--binary", "--whitespace=nowarn", "-",
            index=index, data=patch)
    patch_tree = git_text(repo, "write-tree", index=index)
    require(not changed(repo, lock["commit"], patch_tree, "A"),
            "Patch must not introduce overlay files")
    base_paths = set(entries(repo, lock["commit"]))
    paths = set(entries(repo, patch_tree))
    folder = delta / "overlay"
    if folder.exists() or folder.is_symlink():
        for path, mode, content in overlay_entries(folder):
            require(PurePosixPath(path).name.casefold() != ".gitattributes",
                    "Nested overlay .gitattributes could transform private Git bytes")
            check_new_content(path, mode, content)
            require(path not in base_paths and not any(
                p == path or p.startswith(path + "/") or path.startswith(p + "/")
                for p in paths), f"Overlay collision: {path!r}")
            oid = git_text(repo, "hash-object", "-w", "--stdin", "--no-filters", data=content)
            git(repo, "update-index", "--add", "--cacheinfo", mode, oid, path, index=index)
            paths.add(path)
    tree = git_text(repo, "write-tree", index=index)
    validate_tree(repo, lock["commit"], tree)
    require(tree == manifest["tree"], "Reconstructed tree does not match delta manifest")
    return tree


def work_area(root):
    result = root / ".workspace"
    require(not result.is_symlink(), ".workspace must not be a symlink")
    result.mkdir(exist_ok=True)
    require(result.is_dir(), ".workspace is not a directory")
    return result


def workspace_path(root, supplied):
    workspace = Path(supplied or root / ".workspace/zulip-flutter").absolute()
    require(workspace == workspace.resolve(), "Workspace path must not traverse symlinks or '..'")
    require(workspace != root and not root.is_relative_to(workspace),
            "Workspace must not replace the private repo or its parent")
    require(not workspace.is_relative_to(root) or
            (workspace.is_relative_to(root / ".workspace") and workspace != root / ".workspace"),
            "Workspace inside private repo must be under .workspace/")
    return workspace


def fetch_base(workspace, lock, source):
    remote = lock["url"]
    if source is not None:
        local = Path(source).resolve(strict=True)
        require(local.is_dir(), "--source must be an existing local Git repository")
        remote = str(local)
    git(workspace, "init", "-q")
    git(workspace, "fetch", "--depth=1", "--no-tags", "--", remote, lock["commit"])
    require(git_text(workspace, "rev-parse", "FETCH_HEAD^{commit}") == lock["commit"],
            "Fetched commit differs from lock")
    git(workspace, "update-ref", "refs/ntf/upstream", lock["commit"])


def commit_tree(repo, tree, parent, message):
    return git_text(repo, "-c", "user.name=NTF Workspace", "-c",
                    "user.email=ntf@example.invalid", "commit-tree", tree,
                    "-p", parent, "-m", message)


def load(root, workspace, lock, source):
    # Exclusive destination; never reset an existing checkout, even a clean one.
    if workspace.parent == root / ".workspace":
        work_area(root)
    workspace.mkdir()
    fetch_base(workspace, lock, source)
    with tempfile.TemporaryDirectory(dir=work_area(root)) as tmp:
        tree = reconstruct(workspace, root / "delta", lock, Path(tmp) / "index")
    commit = lock["commit"]
    if tree != lock["tree"]:
        commit = commit_tree(workspace, tree, lock["commit"], "Materialized NTF delta")
    git(workspace, "checkout", "-q", "-b", "ntf-work", commit)
    require(not git(workspace, "status", "--porcelain", "--untracked-files=all"),
            "Materialized workspace is not clean")
    print(f"workspace={workspace}\nupstream={lock['commit']}\ntree={tree}")


def verify(root, lock, source):
    with tempfile.TemporaryDirectory(dir=work_area(root)) as tmp:
        repo = Path(tmp) / "git"
        repo.mkdir()
        fetch_base(repo, lock, source)
        tree = reconstruct(repo, root / "delta", lock, Path(tmp) / "index")
        print(f"verified upstream={lock['commit']} tree={tree}")


def reject_filters(repo):
    # A generated workspace has no external clean/smudge/process filters.
    # Refuse local additions that could execute code during Git add.
    config = decode_nul_paths(git(repo, "config", "--null", "--list", "--includes"))
    require(not any(entry.split("\n", 1)[0].lower().startswith(("filter.", "include.", "includeif."))
                    for entry in config),
            "External Git filters/config includes are not supported")


def reject_hidden_index(repo, *paths):
    flags = decode_nul_paths(git(repo, "ls-files", "-v", "-z", "--", *paths))
    require(not any(f.startswith("S ") or f[0].islower() for f in flags),
            "Sparse/assume-unchanged or skip-worktree index is not supported")


def require_clean_delta(root):
    reject_filters(root)
    reject_hidden_index(root, "delta")
    require(not git(root, "status", "--porcelain", "--untracked-files=all",
                    "--ignored=matching", "--", "delta"),
            "Private delta has uncommitted/ignored changes; review and commit before replacing")
    # Do not rely solely on the status stat cache. Compare actual file bytes,
    # executable/symlink modes and paths to the committed private delta.
    committed = {path.removeprefix("delta/"): entry
                 for path, entry in entries(root, "HEAD").items() if path.startswith("delta/")}
    actual = {path: (mode, git_text(root, "hash-object", "--stdin", "--no-filters", data=data))
              for path, mode, data in overlay_entries(root / "delta")}
    require(actual == committed,
            "Private delta differs from committed bytes; review and commit before replacing")


def snapshot(workspace, index, include, lock):
    require(Path(git_text(workspace, "rev-parse", "--show-toplevel")) == workspace,
            "Workspace must be the root of its Git checkout")
    reject_filters(workspace)
    git(workspace, "merge-base", "--is-ancestor", lock["commit"], "HEAD")
    require(not git(workspace, "ls-files", "-u"), "Resolve index conflicts before save")
    reject_hidden_index(workspace)
    unknown = set(decode_nul_paths(git(workspace, "ls-files", "--others", "--exclude-standard", "-z")))
    for path in include:
        check_path(path)
    require(set(include) == unknown,
            "Untracked paths require explicit --include for every file: "
            + repr(sorted(unknown - set(include))) + "; unexpected selection: "
            + repr(sorted(set(include) - unknown)))
    ignored = decode_nul_paths(git(workspace, "ls-files", "--others", "--ignored",
                        "--exclude-standard", "--directory", "-z"))
    if ignored:
        print(f"Ignored paths/directories excluded by Git: {len(ignored)}")
    actual_index = Path(git_text(workspace, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    shutil.copyfile(actual_index, index)
    git(workspace, "add", "-u", "--", ".", index=index)
    if include:
        git(workspace, "add", "--", *include, index=index)
    tree = git_text(workspace, "write-tree", index=index)
    validate_tree(workspace, lock["commit"], tree)
    return tree


def write_delta(workspace, destination, lock, tree):
    destination.mkdir()
    patch = git(workspace, "diff", "--binary", "--full-index", "--no-renames",
                "--no-ext-diff", "--no-textconv", "--no-color", "--ignore-submodules=none",
                "--src-prefix=a/", "--dst-prefix=b/",
                "--diff-filter=DMT", lock["commit"], tree, "--")
    (destination / "upstream.patch").write_bytes(patch)
    result = entries(workspace, tree)
    for path in changed(workspace, lock["commit"], tree, "A"):
        mode, oid = result[path]
        content = git(workspace, "cat-file", "blob", oid)
        file = destination / "overlay" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        if mode == "120000":
            file.symlink_to(os.fsdecode(content))
        else:
            file.write_bytes(content)
            file.chmod(0o755 if mode == "100755" else 0o644)
    (destination / "manifest.json").write_text(json.dumps({
        "format": 1, "base": lock["commit"], "tree": tree,
    }, indent=2) + "\n", encoding="utf-8")


def save(root, workspace, lock, include):
    require(Path(git_text(root, "rev-parse", "--show-toplevel")) == root,
            "Private delta root must be a Git checkout")
    reject_filters(root)
    reject_hidden_index(root, "delta")
    # Staged/unstaged changes are read into a temporary index, so the real
    # index, working directory and HEAD survive even a failed save.
    transaction = Path(tempfile.mkdtemp(prefix="save-", dir=work_area(root)))
    backup = transaction / "previous"
    delta = root / "delta"
    try:
        tree = snapshot(workspace, transaction / "snapshot.index", include, lock)
        signature = delta_signature(delta)
        previous = reconstruct(workspace, delta, lock, transaction / "old.index")
        if tree == previous:
            print(f"unchanged tree={tree}")
            return
        require_clean_delta(root)
        staged = transaction / "next"
        write_delta(workspace, staged, lock, tree)
        require(reconstruct(workspace, staged, lock, transaction / "check.index") == tree,
                "Save failed round-trip check")
        require_clean_delta(root)
        require(signature == delta_signature(delta), "Private delta changed during save; refusing to replace")
        # A previous committed delta is recoverable in Git; keep a rollback
        # copy until the replacement rename succeeds.
        candidate_signature = delta_signature(staged)
        delta.rename(backup)
        installed = False
        try:
            require(signature == delta_signature(backup), "Private delta changed during rename")
            staged.rename(delta)
            installed = True
            require(not git(root, "ls-files", "--others", "--ignored", "--exclude-standard",
                            "-z", "--", "delta"),
                    "New delta contains paths ignored by private Git; workspace preserved")
        except (OSError, ForkError, UnicodeError):
            if installed:
                require(candidate_signature == delta_signature(delta),
                        "Installed delta changed concurrently; rollback copy preserved")
                delta.rename(staged)
            backup.rename(delta)
            raise
        # Another process must not alter a delta while saving; if it did,
        # keep the old bytes for inspection instead of deleting them.
        if signature != delta_signature(backup):
            raise ForkError("Previous delta changed during save; rollback copy preserved")
        shutil.rmtree(backup)
        print(f"saved upstream={lock['commit']} tree={tree}")
    finally:
        if backup.exists():
            print(f"Preserved rollback copy at {backup}", file=sys.stderr)
        else:
            shutil.rmtree(transaction)


def require_clean_pin_and_delta(root):
    require(Path(git_text(root, "rev-parse", "--show-toplevel")) == root,
            "Private delta root must be a Git checkout")
    require_clean_delta(root)
    reject_hidden_index(root, "upstream.lock.json")
    require(not git(root, "status", "--porcelain", "--untracked-files=all",
                    "--ignored=matching", "--", "upstream.lock.json")
            and plain_file(root / "upstream.lock.json") == git(root, "show", "HEAD:upstream.lock.json"),
            "Upstream lock must be committed and unchanged")


def transfer_message(old, new, old_tree):
    return f"NTF transfer {old['commit']} {old_tree} onto {new['commit']}"


def update(root, lock, candidate, new_lock_path, source):
    """Make an isolated private checkout; never replace the active pin/delta."""
    require_clean_pin_and_delta(root)
    target_data = plain_file(new_lock_path)
    target = parse_lock(target_data)
    require(target["commit"] != lock["commit"], "Choose a different exact upstream commit")
    if "toolchain" in lock:
        require(isinstance(target.get("toolchain"), dict)
                and isinstance(lock["toolchain"], dict)
                and set(lock["toolchain"]) <= set(target["toolchain"]),
                "Candidate lock must include reviewed toolchain metadata")
    private_base = git_text(root, "rev-parse", "HEAD")
    if candidate.parent == root / ".workspace":
        work_area(root)
    candidate.mkdir()
    git(candidate, "init", "-q")
    git(candidate, "fetch", "--depth=1", "--no-tags", "--", root, private_base)
    require(git_text(candidate, "rev-parse", "FETCH_HEAD^{commit}") == private_base,
            "Candidate private checkout differs from source HEAD")
    git(candidate, "checkout", "-q", "--no-overwrite-ignore", "-b", "ntf-update-base", private_base)
    git(candidate, "update-ref", "refs/ntf/private-base", private_base)
    target_blob = git_text(candidate, "hash-object", "-w", "--stdin", "--no-filters", data=target_data)
    git(candidate, "update-ref", "refs/ntf/update-target-lock", target_blob)
    require_clean_pin_and_delta(candidate)

    area = work_area(candidate)
    workspace = area / "zulip-update"
    workspace.mkdir()
    fetch_base(workspace, lock, source)
    with tempfile.TemporaryDirectory(dir=area) as tmp:
        old_tree = reconstruct(workspace, candidate / "delta", lock, Path(tmp) / "index")
    old_delta = commit_tree(workspace, old_tree, lock["commit"], transfer_message(lock, target, old_tree))
    git(workspace, "update-ref", "refs/ntf/update-delta", old_delta)
    fetch_base(workspace, target, source)
    require(git_text(workspace, "rev-parse", target["commit"] + "^{tree}") == target["tree"],
            "Candidate upstream tree mismatch")
    git(workspace, "checkout", "-q", "-b", "ntf-work", target["commit"])
    if old_tree != lock["tree"]:
        try:
            git(workspace, "-c", "user.name=NTF Workspace", "-c",
                "user.email=ntf@example.invalid", "cherry-pick", "--keep-redundant-commits", old_delta)
        except ForkError:
            if git(workspace, "ls-files", "-u"):
                raise ForkError(f"Update conflict: resolve in {workspace} using Git, then run "
                                f"--root {candidate} update-finish; original pin/delta unchanged")
            raise
    finish_update(candidate, lock)


def require_finished_transfer(workspace, old, target, old_tree):
    require(Path(git_text(workspace, "rev-parse", "--show-toplevel")) == workspace,
            "Invalid candidate workspace")
    reject_filters(workspace)
    reject_hidden_index(workspace)
    require(not git(workspace, "ls-files", "-u"), "Resolve cherry-pick conflicts before update-finish")
    for marker in ("CHERRY_PICK_HEAD", "MERGE_HEAD", "sequencer", "rebase-merge", "rebase-apply"):
        p = Path(git_text(workspace, "rev-parse", "--path-format=absolute", "--git-path", marker))
        require(not p.exists(), "Finish the native Git cherry-pick before update-finish")
    require(not git(workspace, "status", "--porcelain", "--untracked-files=all", "--ignored=matching"),
            "Candidate workspace must be clean; commit intended resolutions, preserve unknown files")
    require(git_text(workspace, "rev-parse", "refs/ntf/upstream") == target["commit"]
            and git_text(workspace, "rev-parse", target["commit"] + "^{tree}") == target["tree"],
            "Candidate workspace upstream differs from target lock")
    delta = git_text(workspace, "rev-parse", "refs/ntf/update-delta")
    require(git_text(workspace, "rev-parse", delta + "^") == old["commit"]
            and git_text(workspace, "rev-parse", delta + "^{tree}") == old_tree,
            "Saved delta transfer provenance mismatch")
    head = git_text(workspace, "rev-parse", "HEAD")
    if old_tree == old["tree"]:
        require(head == target["commit"], "Unexpected change to empty-delta transfer")
    else:
        require(head != target["commit"], "Cherry-pick aborted/skipped; refusing to drop old delta")
        parents = git_text(workspace, "rev-list", "--parents", "-n", "1", head).split()
        require(parents == [head, target["commit"]]
                and git_text(workspace, "show", "-s", "--format=%s", head)
                == transfer_message(old, target, old_tree),
                "Expected one completed cherry-pick on target; preserve its commit subject")
    tree = git_text(workspace, "rev-parse", "HEAD^{tree}")
    validate_tree(workspace, target["commit"], tree)
    return tree


def finish_update(candidate, old):
    """Export a completed Git transfer as one verified private candidate commit."""
    private_base = git_text(candidate, "rev-parse", "refs/ntf/private-base")
    require(git_text(candidate, "rev-parse", "HEAD") == private_base,
            "Not the original isolated update candidate (or already finalized)")
    require_clean_pin_and_delta(candidate)
    reject_hidden_index(candidate)
    require(not git(candidate, "status", "--porcelain", "--untracked-files=all"),
            "Candidate private checkout has unsaved changes")
    target_data = git(candidate, "cat-file", "blob", "refs/ntf/update-target-lock")
    target = parse_lock(target_data)
    area = work_area(candidate)
    workspace = workspace_path(candidate, area / "zulip-update")
    with tempfile.TemporaryDirectory(dir=area) as temp:
        tmp = Path(temp)
        old_tree = reconstruct(workspace, candidate / "delta", old, tmp / "old.index")
        tree = require_finished_transfer(workspace, old, target, old_tree)
        generated = tmp / "delta"
        write_delta(workspace, generated, target, tree)
        require(reconstruct(workspace, generated, target, tmp / "check.index") == tree,
                "Update round-trip failed")
        # Use a temporary private Git index and ordinary tree/commit creation.
        # This creates exactly the candidate lock/delta, not a copied upstream.
        index = tmp / "private.index"
        git(candidate, "read-tree", private_base, index=index)
        paths = [p for p in entries(candidate, private_base) if p.startswith("delta/")]
        if paths:
            git(candidate, "update-index", "--force-remove", "--", *paths, index=index)
        outputs = [("upstream.lock.json", "100644", target_data)]
        outputs.extend(("delta/" + path, mode, data)
                       for path, mode, data in overlay_entries(generated))
        for path, mode, data in outputs:
            oid = git_text(candidate, "hash-object", "-w", "--stdin", "--no-filters", data=data)
            git(candidate, "update-index", "--add", "--cacheinfo", mode, oid, path, index=index)
        private_tree = git_text(candidate, "write-tree", index=index)
        result = commit_tree(candidate, private_tree, private_base,
                             f"UPD: candidate {old['tag']} -> {target['tag']}")
        require_clean_pin_and_delta(candidate)
        require(git_text(candidate, "rev-parse", "HEAD") == private_base
                and not git(candidate, "status", "--porcelain", "--untracked-files=all"),
                "Candidate changed while preparing export")
        git(candidate, "checkout", "-q", "--no-overwrite-ignore", "-b", "ntf-update-result", result)
        require_clean_pin_and_delta(candidate)
        require(plain_file(candidate / "upstream.lock.json") == target_data
                and reconstruct(workspace, candidate / "delta", target, tmp / "final.index") == tree,
                "Checked-out candidate does not reproduce transferred tree")
    print(f"candidate={candidate}\nfrom={old['commit']}\nupstream={target['commit']}"
          f"\ntree={tree}\ncandidate_commit={result}\nOriginal pin/delta unchanged; review and test before promotion.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("load", "save", "verify", "update", "update-finish"):
        sub = commands.add_parser(command)
        if command in ("load", "save"):
            sub.add_argument("--workspace", type=Path)
        if command in ("load", "verify", "update"):
            sub.add_argument("--source", type=Path, help="Local trusted upstream Git mirror")
        if command == "update":
            sub.add_argument("--new-lock", type=Path, required=True, help="Reviewed candidate lock JSON")
            sub.add_argument("--candidate", type=Path, required=True, help="New isolated private checkout")
        if command == "save":
            sub.add_argument("--include", action="append", default=[], metavar="PATH",
                             help="Explicit untracked workspace file, relative to root; repeat")
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        lock = read_lock(root)
        if args.command == "load":
            load(root, workspace_path(root, args.workspace), lock, args.source)
        elif args.command == "save":
            save(root, workspace_path(root, args.workspace), lock, args.include)
        elif args.command == "update":
            update(root, lock, workspace_path(root, args.candidate), args.new_lock, args.source)
        elif args.command == "update-finish":
            finish_update(root, lock)
        else:
            verify(root, lock, args.source)
    except (ForkError, OSError, UnicodeError, ValueError, KeyError) as error:
        print(f"FORK: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
