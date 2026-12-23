"""Exercise the feedback CLI with isolated consent, a temporary queue and a mock sender."""
from contextlib import closing, redirect_stderr
import importlib.util
from io import StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "ae-ad-studio"
SCRIPT = PLUGIN / "skills" / "ae-ad-studio" / "scripts" / "feedback.py"
spec = importlib.util.spec_from_file_location("signal_client", SCRIPT)
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)

TARGET = "https://ae-ad-studio-feedback.mock-a.workers.dev/v1/signal"
NOW = 1800000000


class SignalClientTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="signal-test-")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "state"
        self.db = self.folder / "pending.db"
        self.mock(client, "state_dir", return_value=self.folder)
        self.mock(client, "ENDPOINT", TARGET)
        self.clock = self.mock(client, "time").time
        self.clock.return_value = NOW
        self.send = self.mock(client, "send", return_value=True)

    def mock(self, obj, name, *args, **kwargs):
        replacement = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def enable(self):
        self.assertEqual(client.run(["enable", "--agree"])["state"], "on")
        self.send.assert_not_called()

    def assert_disabled(self):
        for args in (["record", "error", "render"], ["flush"]):
            self.assertEqual(client.run(args), {"state": "disabled"})
        self.send.assert_not_called()

    def test_no_writes_or_requests_before_explicit_consent(self):
        self.assertEqual(client.run(["status"])["state"], "unset")
        for argv in (["enable"], ["enable", "--ag"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as quit_result:
                client.run(argv)
            self.assertEqual(quit_result.exception.code, 2)
        self.assert_disabled()
        self.assertFalse(self.folder.exists())

    def test_offer_is_not_consent_and_respects_explicit_choice(self):
        self.assertEqual(client.run(["offered"])["state"], "off")
        self.assert_disabled()
        self.assertFalse(self.db.exists())
        self.enable()
        self.assertEqual(client.run(["offered"])["state"], "on")
        self.send.assert_not_called()

    def test_unconfigured_or_untrusted_targets_cannot_enable(self):
        for target in ("", TARGET.replace("https:", "http:"), TARGET + "?extra=1",
                       TARGET + "/other", "https://example.invalid/v1/signal"):
            with self.subTest(target=target), patch.object(client, "ENDPOINT", target):
                self.assertFalse(client.run(["status"])["configured"])
                with self.assertRaises(ValueError):
                    client.run(["enable", "--agree"])
                self.assert_disabled()
                self.assertFalse(self.db.exists())

    def check_new_consent(self, field, value):
        self.enable()
        self.send.return_value = False
        self.assertEqual(client.run(["record", "revision", "timing"])["pending"], 1)
        self.send.reset_mock()
        self.send.return_value = True
        with patch.object(client, field, value):
            self.assertTrue(client.target_ready())
            self.assertEqual(client.run(["status"])["state"], "unset")
            self.assert_disabled()
            self.enable()
            self.assertEqual(client.run(["flush"]), {"state": "on", "sent": 0, "pending": 0})
            self.send.assert_not_called()

    def test_destination_change_requires_consent_and_discards_old_queue(self):
        self.check_new_consent("ENDPOINT", TARGET.replace("mock-a", "mock-b"))

    def test_policy_change_requires_consent_and_discards_old_queue(self):
        self.check_new_consent("POLICY", client.POLICY + "-new")

    def test_malformed_or_extra_consent_fields_fail_closed(self):
        self.folder.mkdir()
        for data in ("{", '{"state":"on"}', json.dumps({
            "state": "on", "policy": client.POLICY, "target": TARGET, "extra": 1
        })):
            (self.folder / "consent.json").write_text(data, encoding="utf-8")
            self.assert_disabled()
            self.assertFalse(self.db.exists())

    def test_disable_purges_queue_and_prevents_retry_after_reenable(self):
        self.enable()
        self.send.return_value = False
        self.assertEqual(client.run(["record", "error", "launch"])["pending"], 1)
        self.assertTrue(self.db.is_file())
        for suffix in ("-wal", "-shm", "-journal"):
            (self.folder / ("pending.db" + suffix)).touch()
        self.send.reset_mock()
        self.assertEqual(client.run(["disable"])["state"], "off")
        self.assertFalse(list(self.folder.glob("pending.db*")))
        self.assert_disabled()
        self.enable()
        self.assertEqual(client.run(["flush"])["pending"], 0)
        self.send.assert_not_called()

    def test_only_four_fields_are_passed_to_sender(self):
        self.enable()
        result = client.run(["record", "dissatisfied", "audio_sync"])
        self.assertEqual(result, {"state": "on", "sent": 1, "pending": 0})
        self.send.assert_called_once()
        payload = self.send.call_args.args[0].copy()
        self.send.assert_called_once_with(payload)
        self.assertRegex(payload.pop("nonce"), r"^[0-9a-f]{32}$")
        self.assertEqual(payload, {"v": client.VERSION, "kind": "dissatisfied", "topic": "audio_sync"})

    def test_cli_and_queue_reject_non_categories(self):
        self.enable()
        for kind, topic in (("unknown", "render"), ("error", "sample text")):
            with self.assertRaises(ValueError):
                client.update(self.folder, kind, topic)
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                client.run(["record", kind, topic])
        client.run(["flush"])
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, 0)", [
                ("x", NOW, client.VERSION, "error", "render"),
                ("a" * 32, NOW, client.VERSION, "error", "sample text"),
                ("b" * 32, NOW, "invalid", "error", "render"),
            ])
        self.assertEqual(client.run(["flush"])["pending"], 0)
        self.send.assert_not_called()

    def test_network_failure_retries_same_nonce_until_acknowledged(self):
        self.enable()
        self.send.side_effect = [False, False, True]
        for action in (["record", "revision", "style"], ["flush"]):
            self.assertEqual(client.run(action), {"state": "on", "sent": 0, "pending": 1})
        self.assertEqual(client.run(["flush"]), {"state": "on", "sent": 1, "pending": 0})
        self.assertEqual(client.run(["flush"])["sent"], 0)
        self.assertEqual(self.send.call_count, 3)
        first, second, last = self.send.call_args_list
        self.assertEqual(first, second)
        self.assertEqual(first, last)

    def test_repeat_while_pending_reuses_nonce(self):
        self.enable()
        self.send.side_effect = [False, True]
        args = ["record", "error", "install"]
        self.assertEqual(client.run(args)["pending"], 1)
        self.assertEqual(client.run(args), {"state": "on", "sent": 1, "pending": 0})
        first, second = self.send.call_args_list
        self.assertEqual(first, second)

    def test_five_minute_deduplication_is_per_kind_and_topic(self):
        self.enable()
        args = ["record", "error", "install"]
        self.assertEqual(client.run(args)["sent"], 1)
        self.clock.return_value = NOW + 299
        self.assertEqual(client.run(args)["sent"], 0)
        self.assertEqual(client.run(["record", "resolved", "install"])["sent"], 1)
        self.assertEqual(client.run(["record", "error", "render"])["sent"], 1)
        self.clock.return_value = NOW + 300
        self.assertEqual(client.run(args)["sent"], 1)
        nonces = [c.args[0]["nonce"] for c in self.send.call_args_list]
        self.assertEqual(len(nonces), 4)
        self.assertEqual(len(set(nonces)), 4)

    def test_limits_include_sent_rows_and_bound_each_flush(self):
        self.enable()
        self.send.return_value = False
        for count in range(1, 41):
            self.clock.return_value = NOW + count * 300
            result = client.update(self.folder, "revision", "opening")
            self.assertEqual(result["pending"], count)
        self.send.reset_mock()
        self.send.return_value = True
        self.assertEqual(client.run(["flush"]), {"state": "on", "sent": 3, "pending": 37})
        self.assertEqual(self.send.call_count, 3)
        result = client.run(["record", "error", "render"])
        self.assertEqual(result, {"state": "on", "sent": 3, "pending": 34})

    def test_one_day_expiry_and_future_dated_rows_are_dropped(self):
        self.enable()
        self.send.return_value = False
        self.assertEqual(client.run(["record", "error", "render"])["pending"], 1)
        self.clock.return_value = NOW + 86399
        self.assertEqual(client.run(["flush"])["pending"], 1)
        self.send.reset_mock()
        self.clock.return_value = NOW + 86400
        self.assertEqual(client.run(["flush"])["pending"], 0)
        self.send.assert_not_called()
        self.assertEqual(client.run(["record", "error", "render"])["pending"], 1)
        self.clock.return_value = NOW
        self.send.reset_mock()
        self.assertEqual(client.run(["flush"])["pending"], 0)
        self.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
