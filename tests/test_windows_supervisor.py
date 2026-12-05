import subprocess
import unittest
from unittest.mock import patch

from focus.windows_supervisor import RESTART_DELAY_SECONDS, supervise


class SupervisorTests(unittest.TestCase):
    def test_retries_a_failed_worker_then_stops_on_clean_exit(self):
        command = ["pythonw.exe", "-m", "focus.server"]
        with patch("focus.windows_supervisor.subprocess.run") as run, \
                patch("focus.windows_supervisor.time.sleep") as sleep, \
                self.assertLogs(level="INFO") as logs:
            run.side_effect = [subprocess.CompletedProcess(command, -1), subprocess.CompletedProcess(command, 0)]
            self.assertEqual(supervise(command), 0)

        self.assertEqual(run.call_count, 2)
        sleep.assert_called_once_with(RESTART_DELAY_SECONDS)
        self.assertIn("退出码 -1", logs.output[0])
        self.assertIn("正常退出", logs.output[-1])

    def test_stops_after_three_restarts_in_a_failure_burst(self):
        command = ["pythonw.exe", "-m", "focus.server"]
        with patch("focus.windows_supervisor.subprocess.run") as run, \
                patch("focus.windows_supervisor.time.monotonic", return_value=0), \
                patch("focus.windows_supervisor.time.sleep") as sleep, \
                self.assertLogs(level="WARNING") as logs:
            run.return_value = subprocess.CompletedProcess(command, 1)
            self.assertEqual(supervise(command), 1)

        self.assertEqual(run.call_count, 4)
        self.assertEqual(sleep.call_count, 3)
        self.assertIn("已停止自动重启", logs.output[-1])

    def test_stable_run_restores_restart_budget(self):
        command = ["pythonw.exe", "-m", "focus.server"]
        with patch("focus.windows_supervisor.subprocess.run") as run, \
                patch("focus.windows_supervisor.time.monotonic", side_effect=[0, 1, 6, 7, 12, 13, 18, 83, 88]), \
                patch("focus.windows_supervisor.time.sleep"), \
                self.assertLogs(level="WARNING"):
            run.side_effect = [subprocess.CompletedProcess(command, 1)] * 4 + [subprocess.CompletedProcess(command, 0)]
            self.assertEqual(supervise(command), 0)

        self.assertEqual(run.call_count, 5)
