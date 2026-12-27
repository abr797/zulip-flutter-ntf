#!/usr/bin/env python3
"""Test-only timing diagnostic, never an app-source change."""
from contextlib import contextmanager
import hashlib

TEST_PATH = 'android/app/src/androidTest/java/com/zulip/flutter/ntf/NtfForegroundTest.java'
ORIGINAL_BLOB = '837fc1ee9db9ee91821d55a692ac411c4ca30a52'
ORIGINAL_WAIT = b' + 10_000;'
DIAGNOSTIC_WAIT = b' + (expected ? 30_000 : 10_000);'


def git_blob(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()


@contextmanager
def foreground_timing_diagnostic(cwd):
    path = cwd / TEST_PATH
    original = path.read_bytes()
    if git_blob(original) != ORIGINAL_BLOB or original.count(ORIGINAL_WAIT) != 1:
        raise RuntimeError('Unexpected original NtfForegroundTest; timing diagnostic refused')
    candidate = original.replace(ORIGINAL_WAIT, DIAGNOSTIC_WAIT)
    print('QA-only NtfForegroundTest diagnostic: presence wait 30s, absence 10s; assertions unchanged; original failures retained', flush=True)
    print('Instrumentation test blob=' + git_blob(candidate), flush=True)
    try:
        path.write_bytes(candidate)
        yield
    finally:
        path.write_bytes(original)
        if path.read_bytes() != original:
            raise RuntimeError('Original test source was not restored')
