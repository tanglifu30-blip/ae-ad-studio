"""Offline coverage. All Wrangler processes are mocked, SQL runs in memory."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from io import StringIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

from tools import signal_report as report


TODAY = date(2027, 1, 4)


def sample(days_ago=0, **changes):
    return {"day": (TODAY - timedelta(days=days_ago)).isoformat(), "v": "0.7.1",
            "kind": "error", "topic": "install", "n": 1, **changes}


class SignalReportTests(unittest.TestCase):
    def test_window_and_patch_boundaries(self):
        data = [
            sample(-1, n=100), sample(14, n=100),
            sample(0, n=3), sample(6, n=2, v="0.7.99"),
            sample(7, n=1), sample(13, n=2),
        ]
        for version in ["0.7.0", "0.7.00", "0.7.01", "0.7.100", "0.8.1", "0.7.1\n", "0.7.1-x"]:
            data.append(sample(v=version, n=77))
        result = report.summarize(data, TODAY)
        self.assertIn("2026-12-29 至 2027-01-04", result)
        self.assertIn("2026-12-22 至 2026-12-28", result)
        self.assertIn("| 错误 | 5 | 3 | +2 |", result)
        self.assertIn("| 0.7.99 | 2 / 0 |", result)
        self.assertIn("| 0.7.1 | 3 / 3 |", result)

    def test_errors_and_dissatisfaction_precede_preferences(self):
        data = [
            sample(kind="revision", topic="style", n=93),
            sample(kind="dissatisfied", topic="audio_sync", n=8),
            sample(topic="install", n=5), sample(8, topic="install", n=7),
            sample(kind="resolved", topic="install", n=200),
        ]
        result = report.summarize(data, TODAY)
        self.assertLess(result.index("| 音画同步 |"), result.index("| 安装或依赖 |"))
        self.assertLess(result.index("| 安装或依赖 |"), result.index("| 视觉风格或配色 |"))
        self.assertIn("| 错误 | 5 | 7 | -2 |", result)
        self.assertIn("| 安装或依赖 | 5 / 7 | 0 / 0 | 0 / 0 | 200 / 0 |", result)
        self.assertIn("不能抵扣", result)
        self.assertIn("单凭偏好无法认定缺陷", result)

    def test_unknown_client_data_never_reflected(self):
        detail = "secret-text\n@owner [link](bad.invalid)"
        data = [
            sample(n=-100), sample(n=1.0), sample(n=True), sample(n="2"), sample(n=2**63),
            sample(day="20270104"), sample(topic=detail), sample(topic=[]), sample(kind=detail),
            sample(day=detail), sample(v=detail), sample(n=4, message=detail, user=detail),
        ]
        wrapper = {"success": True, "results": data, "meta": {"account": detail}}
        text = report.summarize([wrapper], TODAY)
        self.assertEqual(text, report.summarize(wrapper, TODAY))
        self.assertEqual(text, report.summarize(data, TODAY))
        self.assertIn("| 错误 | 4 | — | — |", text)
        for piece in ("secret-text", "@owner", "bad.invalid"):
            self.assertNotIn(piece, text)
        self.assertIn("已跳过", text)

    def test_missing_periods_are_not_zero_filled(self):
        for data in ([], [sample(n=0)], [{"results": [], "success": True}]):
            text = report.summarize(data, TODAY)
            self.assertIn("两期均无可用信号", text)
            self.assertNotIn("变化量", text)
        self.assertIn("| 错误 | — | 1 | — |", report.summarize([sample(8)], TODAY))
        self.assertIn("| 错误 | 1 | — | — |", report.summarize([sample()], TODAY))

    def test_failed_queries_are_not_empty_reports(self):
        invalid = [
            None, {}, {"success": False, "results": []}, {"results": "no"},
            [{"success": False}], [{"results": []}, {"results": []}], ["raw"],
        ]
        for response in invalid:
            with self.assertRaises(ValueError):
                report.summarize(response, TODAY)

    def test_select_against_local_sqlite(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE daily(day TEXT,v TEXT,kind TEXT,topic TEXT,n INTEGER)")
        for version in ["0.7.0", "0.7.1", "0.7.3", "0.7.42", "0.7.99", "0.7.100", "0.8.1"]:
            for offset in ["-14 days", "-13 days", "0 days", "+1 day"]:
                db.execute("INSERT INTO daily VALUES(date('now', ?), ?, 'error', 'install', 1)",
                           (offset, version))
        db.execute("PRAGMA query_only = 1")
        data = db.execute(report.SQL).fetchall()
        self.assertEqual(len(data), 8)
        self.assertEqual({r[1] for r in data}, {"0.7.1", "0.7.3", "0.7.42", "0.7.99"})

    @patch.object(Path, "resolve", lambda self, **_: self)
    @patch.object(report.shutil, "which", return_value="node")
    @patch.object(report.subprocess, "run")
    def test_fixed_remote_args_for_cmd_and_node(self, run, which):
        run.return_value.stdout = b'[{"success":true,"results":[]}]'
        for file, prefix in [("wrangler.cmd", ["wrangler.cmd"]), ("wrangler.js", ["node", "wrangler.js"])]:
            result = report.query_remote(file, "d1 config.jsonc")
            self.assertEqual(result, [{"success": True, "results": []}])
            self.assertEqual(run.call_args.args[0], prefix + [
                "d1", "execute", "ae-ad-studio-feedback", "--remote", "--command",
                report.SQL, "--json", "--profile", "ae-ad-studio", "--config", "d1 config.jsonc",
            ])
            self.assertTrue(run.call_args.kwargs["capture_output"])
            self.assertFalse(run.call_args.kwargs.get("shell"))
        with self.assertRaises(ValueError):
            report.query_remote("path&run.cmd")
        self.assertEqual(run.call_count, 2)

    @patch.object(report, "query_remote", side_effect=subprocess.CalledProcessError(
        1, "private-command", output=b"private-output", stderr=b"private-info"))
    def test_cli_errors_never_print_process_output(self, query):
        with patch.object(sys, "argv", ["signal_report.py", "--remote"]):
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(report.main(), 1)
            self.assertFalse(out.getvalue())
            self.assertNotIn("private", err.getvalue())
            query.assert_called_once()

    def test_default_input_needs_no_network(self):
        command = [sys.executable, "-B", "-X", "utf8", str(Path(report.__file__))]
        for options in [[], ["--input", "-"]]:
            proc = subprocess.run(command + options, input=json.dumps([]).encode(), capture_output=True, check=True)
            self.assertIn("两期均无可用信号", proc.stdout.decode())
        for options in [["--remote", "--input", "-"], ["--wrangler", "private-cli"], ["--private-option"]]:
            proc = subprocess.run(command + options, input=b"[]", capture_output=True)
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn(b"private", proc.stderr)


if __name__ == "__main__":
    unittest.main()
