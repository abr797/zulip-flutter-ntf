"""Offline regression tests for rate-limit-only lint retry."""
from contextlib import redirect_stdout
import io
import subprocess
import unittest
from unittest.mock import Mock
from baseline_retry import run_lint

RATE_LIMIT = 'https://repo.maven.apache.org/maven2/ Received status code 429 from server: Too Many Requests'


class LintRetryTest(unittest.TestCase):
    def run_case(self, results, succeeded, sleeps):
        runner = Mock(side_effect=[subprocess.CompletedProcess([], code, log) for code, log in results])
        sleep = Mock()
        with redirect_stdout(io.StringIO()):
            if succeeded:
                self.assertEqual(run_lint(['gradle', '-q', ':app:lintDebug'], '.', {}, runner=runner, sleep=sleep), 'PASS')
            else:
                with self.assertRaises(RuntimeError):
                    run_lint(['gradle', '-q', ':app:lintDebug'], '.', {}, runner=runner, sleep=sleep)
        self.assertEqual(runner.call_count, len(results))
        self.assertEqual([x.args[0] for x in sleep.call_args_list], sleeps)

    def test_retry_429(self):
        self.run_case([(1, RATE_LIMIT), (0, 'PASS')], True, [30])

    def test_no_retry_for_actual_lint_error(self):
        self.run_case([(1, 'lint error')], False, [])

    def test_no_infinite_retry(self):
        self.run_case([(1, RATE_LIMIT)] * 3, False, [30, 60])


if __name__ == '__main__':
    unittest.main()
