"""Offline tests for issue triage. No API, tokens, or user files required."""
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from tools import feedback_report as feedback


REPO = "example/ae-ad-studio"
NOW = datetime(2026, 1, 12, 1, tzinfo=timezone.utc)


def issue(number, title="[Bug] test", module="AE 工程", **kwargs):
    return {
        "state": "open", "number": number, "title": title,
        "body": f"### 功能模块\r\n\r\n{module}\r\n\r\n### 插件版本\r\n\r\n0.7.0",
        "created_at": "2026-01-10T23:00:00Z", **kwargs,
    }


class FeedbackReportTests(unittest.TestCase):
    def test_only_open_issues_once(self):
        items = [issue(3), issue(3), issue(1, state="closed"), issue(2, pull_request={})]
        result = feedback.report(REPO, items, NOW)
        self.assertIn("未关闭 **1** 条", result)
        self.assertEqual(result.count("/issues/"), 1)
        self.assertIn("[#3](https://github.com/example/ae-ad-studio/issues/3)", result)
        self.assertIn("2026-01-11", result)
        self.assertIn("没有待处理", feedback.report(REPO, [], NOW))

    def test_categories_and_order(self):
        items = [
            issue(1, "[Feature] test", "渲染与音频"),
            issue(2, "[Quality] test"),
            issue(3, "[BUG] test"),
            issue(4, title=None, body=None, created_at="invalid"),
            issue(5, created_at="2026-01-05T01:00:00Z"),
        ]
        result = feedback.report(REPO, items, NOW)
        self.assertIn("近 7 天新建 **3**", result)
        self.assertIn("| AE 工程 | 2 | 1 | 0 | 0 | 3 |", result)
        self.assertIn("| 合计 | 2 | 1 | 1 | 1 | 5 |", result)
        self.assertEqual([int(line.split("]")[0][4:]) for line in result.splitlines()
                          if line.startswith("| [#")], [5, 3, 2, 1, 4])
        for module in feedback.MODULES:
            self.assertEqual(feedback.classify(issue(1, module=module)), ("故障", module))

    def test_no_external_content_or_injected_links(self):
        unsafe = "private-text](https://evil.invalid) @user | ::error::"
        items = [
            issue(5, "[Bug] " + unsafe, unsafe, html_url=unsafe, user={"login": unsafe}, created_at=unsafe),
            issue(unsafe), issue(-1), issue(0), issue(True), issue(1.5), issue(2**64),
        ]
        result = feedback.report(REPO, items, NOW)
        for text in ("private-text", "evil.invalid", "@user", "::error::"):
            self.assertNotIn(text, result)
        self.assertIn("| 其他 | 1 |", result)
        self.assertEqual(result.count("/issues/"), 1)
        for invalid in ("github.com/x/y", "user/..", "x/y?z", "x/y\n", "x/y](https://other)"):
            with self.assertRaises(ValueError):
                feedback.report(invalid, items)

    def test_row_limit_preserves_totals(self):
        result = feedback.report(REPO, [issue(i + 1) for i in range(125)], NOW)
        self.assertIn("未关闭 **125**", result)
        self.assertEqual(result.count("/issues/"), feedback.MAX_ROWS)

    @patch.dict(os.environ, {"GITHUB_ACTIONS": "false", "GITHUB_TOKEN": "test-only"})
    @patch.object(feedback, "build_opener")
    def test_anonymous_pagination(self, opener):
        read = opener.return_value.open
        responses = [[issue(i + 1) for i in range(100)], [issue(101)]]
        read.side_effect = [BytesIO(json.dumps(page).encode()) for page in responses]
        items = list(feedback.fetch_issues(REPO))
        self.assertEqual(len(items), 101)
        self.assertEqual(read.call_count, 2)
        for page, call in enumerate(read.call_args_list, 1):
            request = call.args[0]
            self.assertEqual(request.get_method(), "GET")
            self.assertFalse(request.has_header("Authorization"))
            self.assertEqual(request.full_url, f"https://api.github.com/repos/{REPO}/issues?"
                             f"state=open&sort=created&direction=asc&per_page=100&page={page}")

    @patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": REPO, "GITHUB_TOKEN": "test-only"})
    @patch.object(feedback, "build_opener")
    def test_authenticated_run_never_follows_remote_urls(self, opener):
        read = opener.return_value.open
        read.side_effect = [BytesIO(b"[]"), BytesIO(b"[]")]
        list(feedback.fetch_issues(REPO))
        self.assertTrue(read.call_args.args[0].has_header("Authorization"))
        self.assertIsInstance(opener.call_args.args[0], feedback.NoRedirect)
        self.assertIsNone(opener.call_args.args[0].redirect_request(None, None, 302, "", {}, "https://bad.invalid"))
        list(feedback.fetch_issues("other/repo"))
        self.assertFalse(read.call_args.args[0].has_header("Authorization"))

    @patch.object(feedback, "MAX_PAGES", 1)
    @patch.object(feedback, "build_opener")
    def test_incomplete_data_fails(self, opener):
        data = json.dumps([issue(1)] * feedback.PAGE_SIZE).encode()
        opener.return_value.open.side_effect = [BytesIO(data), BytesIO(b"{}")]
        for _ in range(2):
            with self.assertRaises(ValueError):
                feedback.report(REPO, feedback.fetch_issues(REPO), NOW)

    def test_cli_offline(self):
        command = [sys.executable, "-B", "-X", "utf8", str(Path(feedback.__file__)),
                   "--repo", REPO, "--input", "-"]
        valid = subprocess.run(command, input=b"[]", capture_output=True, check=True)
        self.assertIn("未关闭 **0**", valid.stdout.decode())
        invalid = subprocess.run(command, input=b'{"private":true}', capture_output=True)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertFalse(invalid.stdout)
        self.assertNotIn(b"private", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
