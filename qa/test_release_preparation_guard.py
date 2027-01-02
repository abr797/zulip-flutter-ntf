"""Model checks for the current irreversible-operation hold, no real credentials."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

QA = Path(__file__).resolve().parent


class PreparationGuardTest(unittest.TestCase):
    def test_signing_stops_before_arguments_or_external_commands(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            # Even realpath/build commands must not be reached. The sentinel
            # is fictional, never the existing permanent signing key.
            trap = directory / 'realpath'
            trap.write_text('#!/bin/sh\ntouch "$GUARD_SENTINEL"\nexit 91\n')
            trap.chmod(0o700)
            sentinel = directory / 'reached'
            env = dict(os.environ, PATH=str(directory)+':'+os.defpath,
                       GUARD_SENTINEL=str(sentinel),
                       PULSE_KEYSTORE_B64='fictional-guard-key',
                       PULSE_KEYSTORE_PASSWORD='fictional-guard-pass')
            result = subprocess.run(['/bin/bash', str(QA/'sign_pulse_candidate.sh'),
                                     str(directory/'run'), str(directory/'flutter')],
                                    env=env, capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertEqual(result.stderr, 'Permanent signing BLOCKED: actual audio-output repeatability proof absent\n')
            self.assertFalse(sentinel.exists())
            self.assertEqual(list(directory.iterdir()), [trap])


if __name__ == '__main__':
    unittest.main()
