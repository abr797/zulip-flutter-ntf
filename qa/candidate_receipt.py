"""Private same-job Stage B receipt; never a signing or publication authority.

Only full-run execution writes it. A future accepting caller must re-observe
identity after independent device cleanup and separately check all build,
signer, physical-output and sensitive-content gates.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from stage_b_manifest import REQUIRED_CASES, fully_passed, summarize

MAX_RECEIPT_BYTES = 65536
MAX_APK_BYTES = 512 * 1024 * 1024
BRIDGE = '25fe40cf515d351ab1a03bdba50843450e91238d'
UPSTREAM = '92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1'
IDENTITY_PATTERNS = {
    'candidate_sha256': r'[0-9a-f]{64}',
    **dict.fromkeys(('source_sha', 'derived_tree', 'qa_sha', 'bridge_sha', 'upstream_sha'), r'[0-9a-f]{40}'),
    'run_id': r'[1-9][0-9]*', 'run_attempt': r'[1-9][0-9]*', 'job': r'[A-Za-z_][A-Za-z0-9_-]{0,99}',
}


def validate_identity(identity):
    if (not isinstance(identity, dict) or set(identity) != set(IDENTITY_PATTERNS)
            or any(not isinstance(identity[k], str) or not re.fullmatch(pattern, identity[k])
                   for k, pattern in IDENTITY_PATTERNS.items())):
        raise RuntimeError('Invalid exact candidate receipt identity')


def require_private_run(run):
    info = run.lstat()
    if (run != run.resolve(strict=True) or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise RuntimeError('Expected private owner-only canonical candidate workspace')


def file_identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def apk_digest(path):
    if path != path.resolve(strict=True):
        raise RuntimeError('Expected canonical candidate APK')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or not 0 < info.st_size <= MAX_APK_BYTES):
            raise RuntimeError('Expected bounded owner-owned single-link candidate file')
        hasher = hashlib.sha256()
        remaining = info.st_size
        while remaining:
            chunk = stream.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise RuntimeError('Candidate ended before recorded size')
            remaining -= len(chunk)
            hasher.update(chunk)
        if stream.read(1):
            raise RuntimeError('Candidate exceeded recorded size')
        digest = hasher.hexdigest()
        if file_identity(info) != file_identity(os.fstat(stream.fileno())) or file_identity(info) != file_identity(path.lstat()):
            raise RuntimeError('Candidate bytes/path changed while reading')
    return digest


def git_at(root, *args):
    return subprocess.check_output(['git', '--no-replace-objects', '-C', str(root), *args], timeout=30,
                                   env={k: v for k, v in os.environ.items() if not k.startswith('GIT_')})


def git_identity(root):
    root = root.resolve(strict=True)

    def git(*args):
        return git_at(root, *args)

    if Path(os.fsdecode(git('rev-parse', '--show-toplevel').strip())) != root:
        raise RuntimeError('Expected exact Git checkout root')
    if git('for-each-ref', '--format=%(refname)', 'refs/replace/'):
        raise RuntimeError('Git replacement refs are not allowed in exact QA context')
    if (git('status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none')
            or any(row and not row.startswith(b'H ') for row in git('ls-files', '-v', '-z').split(b'\0'))):
        raise RuntimeError('Receipt checkout is dirty or has hidden index entries')
    return (git('rev-parse', 'HEAD').decode().strip(), git('rev-parse', 'HEAD^{tree}').decode().strip())


def require_bridge_package(bridge_root, installed):
    # Compare actual selected installed code with the pinned tracked source.
    # Bytecode under __pycache__ is never used by full runner/child: both
    # select the same nonexistent private alternate prefix and disable writes.
    def files(directory):
        if not directory.is_dir() or directory.is_symlink() or directory.resolve(strict=True) != directory:
            raise RuntimeError('Expected canonical bridge package directory')
        result = {}
        for path in directory.rglob('*'):
            rel = path.relative_to(directory)
            if path.is_symlink():
                raise RuntimeError('Symlink in bridge package')
            if path.is_dir():
                continue
            if not path.is_file():
                raise RuntimeError('Unsupported bridge package entry')
            if '__pycache__' in rel.parts and path.suffix == '.pyc':
                continue
            if path.suffix != '.py':
                raise RuntimeError('Unexpected bridge package content')
            result[rel] = path
        return result

    # Ignore rules are not provenance. Use the actual committed blob set,
    # and require both filesystem packages to contain precisely those modules.
    if Path(os.fsdecode(git_at(bridge_root, 'rev-parse', '--show-toplevel').strip())) != bridge_root:
        raise RuntimeError('Expected exact bridge Git checkout root')
    source = bridge_root / 'ntfy4zulip'
    tracked = {}
    for entry in git_at(bridge_root, 'ls-tree', '-r', '-z', 'HEAD', '--', 'ntfy4zulip').split(b'\0'):
        if not entry:
            continue
        header, name = entry.split(b'\t', 1)
        mode, kind, blob = header.decode('ascii').split()
        rel = Path(os.fsdecode(name)).relative_to('ntfy4zulip')
        if (mode not in ('100644', '100755') or kind != 'blob' or rel.suffix != '.py'
                or '..' in rel.parts or rel.is_absolute() or rel in tracked or not re.fullmatch(r'[0-9a-f]{40}', blob)):
            raise RuntimeError('Unexpected tracked bridge package entry')
        tracked[rel] = blob
    checkout, actual = files(source), files(installed)
    if not tracked or set(checkout) != set(tracked) or set(actual) != set(tracked):
        raise RuntimeError('Bridge checkout/installed modules differ from pinned tracked set')
    for rel, blob in tracked.items():
        committed = git_at(bridge_root, 'cat-file', 'blob', blob)
        for path in (checkout[rel], actual[rel]):
            if path.stat().st_size != len(committed) or path.read_bytes() != committed:
                raise RuntimeError('Bridge checkout/installed bytes differ from pinned Git blob')


def cache_prefix(run):
    path = run / 'stage-b-unused-pycache'
    if path.exists() or path.is_symlink():
        raise RuntimeError('Expected unused isolated Python cache prefix')
    return path


def child_python_flags(run):
    return ('-E', '-s', '-B', '-X', 'pycache_prefix=' + str(cache_prefix(run)))


def require_isolated_python(run):
    if (not sys.flags.ignore_environment or not sys.flags.no_user_site or not sys.flags.dont_write_bytecode
            or sys.flags.optimize or sys.pycache_prefix != str(cache_prefix(run))):
        raise RuntimeError('Full run requires isolated Python import/cache settings')


def observe_bridge(run, qa, bridge_python, bridge_root):
    # -I drops the working directory. Reinsert only the actual server script
    # directory to use the same search order as its -E -s invocation.
    query = "import importlib.util,json,sys; sys.path.insert(0,sys.argv[1]); s=importlib.util.find_spec('ntfy4zulip'); print(json.dumps([sys.prefix,s.origin if s else None]))"
    result = subprocess.check_output([str(bridge_python), '-I', '-B', '-X',
        'pycache_prefix=' + str(cache_prefix(run)), '-c', query, str(qa)], timeout=15)
    prefix, origin = json.loads(result)
    if (not origin or Path(prefix).resolve(strict=True) != bridge_python.parent.parent.resolve(strict=True)
            or not (bridge_python.parent.parent / 'pyvenv.cfg').is_file()):
        raise RuntimeError('Expected exact bridge virtual environment')
    installed = Path(origin).parent
    if Path(origin).name != '__init__.py' or not installed.is_relative_to(Path(prefix).resolve(strict=True)):
        raise RuntimeError('Bridge import did not resolve inside verified venv')
    require_bridge_package(bridge_root, installed)


def require_run_context(run, qa, bridge_python):
    require_private_run(run)
    if (run != Path(os.environ['QA_RUN_DIR']).resolve(strict=True)
            or os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('CI') != 'true'
            or qa != Path(__file__).resolve().parent
            or bridge_python != Path(os.environ['QA_BRIDGE_PYTHON']).absolute()
            or os.environ['GITHUB_REPOSITORY'] != 'abr797/zulip-flutter-ntf'
            or os.environ['GITHUB_REF'] != 'refs/heads/qa/ntf-ux05-20261230'):
        raise RuntimeError('Full receipt requires exact run, QA checkout, bridge interpreter and admitted Actions branch')


def source_identity_for(run, qa, bridge_python):
    """Observe actual exact source/QA/upstream/bridge before any candidate."""
    require_run_context(run, qa, bridge_python)
    require_isolated_python(run)
    source = Path(os.environ['QA_EXACT_ROOT']).resolve(strict=True)
    bridge = Path(os.environ['QA_BRIDGE_ROOT']).resolve(strict=True)
    upstream = Path(os.environ['QA_UPSTREAM']).resolve(strict=True)
    source_sha, _ = git_identity(source)
    qa_sha, _ = git_identity(qa.parent)
    bridge_sha, _ = git_identity(bridge)
    upstream_sha, _ = git_identity(upstream)
    if (source_sha != os.environ['QA_EXPECTED_MAIN'] or qa_sha != os.environ['GITHUB_SHA']
            or bridge_sha != BRIDGE or upstream_sha != UPSTREAM):
        raise RuntimeError('Actual exact source/QA/bridge/upstream context differs')
    observe_bridge(run, qa, bridge_python, bridge)
    return {'source_sha': source_sha, 'qa_sha': qa_sha, 'bridge_sha': bridge_sha,
            'upstream_sha': upstream_sha}


def identity_for(run, qa, bridge_python, digest):
    source_identity = source_identity_for(run, qa, bridge_python)
    _, derived_tree = git_identity(run / 'zulip')
    actual = apk_digest(run / 'zulip/build/app/outputs/flutter-apk/app-release.apk')
    identity = {**source_identity, 'candidate_sha256': actual, 'derived_tree': derived_tree,
                'run_id': os.environ['GITHUB_RUN_ID'], 'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'],
                'job': os.environ['GITHUB_JOB']}
    validate_identity(identity)
    if actual != digest or derived_tree != os.environ['QA_EXPECTED_TREE']:
        raise RuntimeError('Receipt does not bind actual exact candidate/derived tree')
    return identity


def receipt_value(identity, rows):
    validate_identity(identity)
    rows = list(rows)
    if any(not isinstance(row, (tuple, list)) or len(row) != 2 or not all(isinstance(v, str) for v in row) for row in rows):
        raise RuntimeError('Malformed mandatory receipt row')
    parents = summarize(rows)
    if tuple(case for case, _ in rows) != REQUIRED_CASES:
        raise RuntimeError('Missing, duplicate, reordered or unexpected mandatory result')
    return {'schema': 1, 'identity': identity, 'cases': [list(row) for row in rows], 'parents': parents}


def write_receipt(path, identity, rows):
    require_private_run(path.parent)
    value = receipt_value(identity, rows)
    # Exclusive, owner-only, no overwrite of a prior candidate's result.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, separators=(',', ':'), sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def reject_duplicate_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('Duplicate receipt JSON key')
        value[key] = item
    return value


def require_receipt(path, identity):
    require_private_run(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > MAX_RECEIPT_BYTES):
            raise RuntimeError('Receipt must be a bounded private regular file')
        data = stream.read(MAX_RECEIPT_BYTES + 1)
        if file_identity(info) != file_identity(os.fstat(stream.fileno())) or file_identity(info) != file_identity(path.lstat()):
            raise RuntimeError('Receipt changed during read')
    if len(data) > MAX_RECEIPT_BYTES:
        raise RuntimeError('Oversized receipt')
    value = json.loads(data, object_pairs_hook=reject_duplicate_keys)
    if (not isinstance(value, dict) or set(value) != {'schema', 'identity', 'cases', 'parents'}
            or type(value['schema']) is not int or value['schema'] != 1 or value['identity'] != identity
            or value != receipt_value(identity, value['cases']) or not fully_passed(value['cases'])):
        raise RuntimeError('Stage B receipt is not complete PASS for this exact candidate/run/job')
    return value
