"""Consent boundaries, semantic validation, offline role retrieval and replay protection."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch
import importlib.util
import json
import sqlite3
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/ae-ad-studio/skills/ae-ad-studio/scripts"
spec = importlib.util.spec_from_file_location("case_test_client", SCRIPTS / "feedback.py")
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)
cases = client.experience
DIAG = ["diagnose", "error", "cue", "dialogue", "rework"]
PREVIEW = ["preview", "cue", "dialogue", "--steps", "clock", "caption", "--proof", "waveform", "--confirmed"]


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        env = tempfile.TemporaryDirectory()
        self.addCleanup(env.cleanup)
        self.folder = Path(env.name) / "state"
        for obj, key, value in ((client, "state_dir", lambda: self.folder), (client, "ENDPOINT",
                               "https://ae-ad-studio-feedback.example.workers.dev/v1/signal")):
            cm = patch.object(obj, key, value)
            cm.start()
            self.addCleanup(cm.stop)
        self.receive = self.mock(cases, "post", return_value=True)
        self.count = self.mock(client, "send", return_value=True)
        self.date = self.mock(cases, "time")
        self.date.time.return_value = 1800000000

    def mock(self, module, name, **kwargs):
        cm = patch.object(module, name, **kwargs)
        self.addCleanup(cm.stop)
        return cm.start()

    def test_status_and_library_are_offline_and_do_not_create_profile(self):
        state = client.run(["status"])
        self.assertEqual((state["state"], state["diagnostics"], state["experiences"]), ("off", "off", "ask_each_time"))
        self.assertFalse(state["pending"])
        for role in cases.ROLES:
            items = client.run(["lessons", role])
            self.assertGreater(items["total"], 0)
            self.assertEqual({v["role"] for v in items["entries"]}, {role})
        self.assertFalse(self.folder.exists())
        self.receive.assert_not_called()
        self.count.assert_not_called()

    def test_all_topics_each_have_a_renderable_solution(self):
        cat = client.run(["catalog"])
        self.assertEqual({v["topic"] for v in cat["issues"].values()}, set(client.TOPICS))
        self.assertEqual(set(cases.ROLES), {"ae-ad-studio", "video-creative", "ae-production", "ae-review"})
        for issue, record in cat["issues"].items():
            sample = dict(issue=issue, context=record["contexts"][0], steps=record["steps"][:4], proof=record["proofs"][0])
            self.assertTrue(cases.validate_case(sample, record["role"])["solution"])
        self.assertEqual(set(client.run(["catalog", "--topic", "text_timing"])["issues"]), {"cue"})

    def test_no_consent_inheritance_or_free_text(self):
        self.assertFalse(client.run(DIAG)["sent"])
        client.run(["enable", "--agree"])
        self.assertFalse(client.run(DIAG)["sent"])
        for params in (["enable-diagnostics"], ["allow-previews"], PREVIEW[:-1], ["share", "a"*20],
                       [*PREVIEW, "untrusted-raw-text"], ["preview", "untrusted-raw-text"]):
            with self.subTest(params=params), redirect_stderr(StringIO()) as log, self.assertRaises(SystemExit):
                client.run(params)
            self.assertNotIn("untrusted-raw-text", log.getvalue())
        for params in (["preview", "cue", "middle", *PREVIEW[3:]],
                       [*PREVIEW[:4], "gain", *PREVIEW[-3:]],
                       [*PREVIEW[:4], "caption", "caption", *PREVIEW[-3:]],
                       [*PREVIEW[:-2], "levels", "--confirmed"]):
            with self.assertRaises(ValueError):
                client.run(params)
        self.receive.assert_not_called()

    def test_diagnostic_consent_is_separate_and_throttled(self):
        client.run(["enable-diagnostics", "--agree"])
        self.assertEqual(client.run(["status"])["state"], "off")
        self.assertTrue(client.run(DIAG)["sent"])
        url, body, _ = self.receive.call_args.args
        self.assertTrue(url.endswith("/v2/diagnostic"))
        self.assertEqual(set(body), cases.DIAG_FIELDS)
        self.assertEqual(client.run(DIAG)["state"], "duplicate")
        self.date.time.return_value += 301
        self.assertTrue(client.run(DIAG)["sent"])
        client.run(["disable-diagnostics"])
        self.assertFalse(client.run(DIAG)["sent"])
        self.assertEqual(self.receive.call_count, 2)
        self.count.assert_not_called()

    def test_exact_confirmation_and_no_retry(self):
        report = client.run(PREVIEW)
        self.assertFalse(report["sent"])
        self.assertEqual(report["summary"]["role"], "ae-production")
        self.assertEqual(client.run(["show", report["code"]]), report)
        self.assertFalse(client.run(["share", "1"*20, "--agree"])["sent"])
        self.receive.assert_not_called()
        share = ["share", report["code"], "--agree"]
        self.assertTrue(client.run(share)["sent"])
        self.assertEqual(self.receive.call_args.args[:2], (report["destination"], report["payload"]))
        self.assertEqual(self.receive.call_args.args[2], client.NoRedirect)
        self.assertFalse(client.run(share)["sent"])
        self.assertFalse(client.run(["status"])["pending"])
        self.assertEqual(self.receive.call_count, 1)
        self.count.assert_not_called()

    def test_counter_queue_and_preview_are_distinct(self):
        client.run(["enable", "--agree"])
        self.count.return_value = False
        client.run(["record", "error", "text_timing"])
        client.run(PREVIEW)
        status = client.run(["status"])
        self.assertEqual(status["counts_pending"], 1)
        self.assertTrue(status["pending"])
        state = client.run(["disable"])
        self.assertEqual(state["counts_pending"], 0)
        self.assertFalse(state["pending"])
        self.assertFalse((self.folder / "pending.db").exists())
        self.receive.assert_not_called()

    def test_corruption_disables_detailed_transmission(self):
        client.run(["enable-diagnostics", "--agree"])
        item = client.run(PREVIEW)
        (self.folder / "consent.json").write_text("{", encoding="utf8")
        self.assertFalse(client.run(["share", item["code"], "--agree"])["sent"])
        self.assertEqual(client.run(["status"])["diagnostics"], "off")
        self.assertFalse(client.run(DIAG)["sent"])
        self.receive.assert_not_called()

    def test_explicit_failure_is_not_a_queue(self):
        self.receive.return_value = False
        share = ["share", client.run(PREVIEW)["code"], "--agree"]
        self.assertEqual(client.run(share), dict(state="unconfirmed", sent=False, retry=False))
        self.assertFalse(client.run(share)["sent"])
        client.run(["flush"])
        self.assertEqual(self.receive.call_count, 1)

    def test_double_click_cannot_send_twice(self):
        params = ["share", client.run(PREVIEW)["code"], "--agree"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(client.run, [params] * 4))
        self.assertEqual(sum(int(row["sent"]) for row in result), 1)
        self.assertEqual(self.receive.call_count, 1)

    def test_regeneration_expiry_and_rejection(self):
        previous = client.run(PREVIEW)
        fresh = client.run(PREVIEW)
        self.assertNotEqual(previous["code"], fresh["code"])
        self.assertFalse(client.run(["share", previous["code"], "--agree"])["sent"])
        self.assertEqual(client.run(["discard", fresh["code"]])["state"], "discarded")
        self.assertFalse(client.run(["share", fresh["code"], "--agree"])["sent"])
        for jump in (-1, cases.LIFETIME):
            fresh = client.run(PREVIEW)
            self.date.time.return_value += jump
            self.assertFalse(client.run(["share", fresh["code"], "--agree"])["sent"])
        self.receive.assert_not_called()

    def test_mutated_payload_or_endpoint_never_sends(self):
        client.run(["enable-diagnostics", "--agree"])
        report = client.run(PREVIEW)
        with patch.object(client, "ENDPOINT", client.ENDPOINT.replace(".example.", ".other.")):
            self.assertFalse(client.run(DIAG)["sent"])
            self.assertFalse(client.run(["share", report["code"], "--agree"])["sent"])
        for mutation in ({"steps": ["caption"]}, {"message": "free form"}, {"confirmed": 1}, {"nonce": "bad"}):
            report = client.run(PREVIEW)
            with closing(sqlite3.connect(self.folder / "learning.db")) as conn, conn:
                conn.execute("UPDATE preview SET body=?", (cases.canonical(dict(report["payload"], **mutation)),))
            self.assertEqual(client.run(["share", report["code"], "--agree"])["state"], "invalid")
        self.receive.assert_not_called()

    def test_consent_does_not_survive_catalog_or_version_drift(self):
        report = client.run(PREVIEW)
        with patch.dict(cases.LIB["steps"], {"caption": "替换说明"}):
            self.assertFalse(client.run(["share", report["code"], "--agree"])["sent"])
        report = client.run(PREVIEW)
        with patch.object(client, "VERSION", "0.9.87"):
            self.assertFalse(client.run(["share", report["code"], "--agree"])["sent"])
        self.receive.assert_not_called()

    def test_revoke_everything_and_only_reenable_selected_layer(self):
        client.run(["enable", "--agree"])
        client.run(["enable-diagnostics", "--agree"])
        item = client.run(PREVIEW)
        client.run(["disable"])
        state = client.run(["status"])
        for k in ("state", "diagnostics", "experiences"):
            self.assertEqual(state[k], "off")
        self.assertFalse(state["pending"])
        client.run(["enable", "--agree"])
        self.assertFalse(client.run(DIAG)["sent"])
        self.assertEqual(client.run(PREVIEW)["state"], "disabled")
        client.run(["allow-previews", "--agree"])
        self.assertFalse(client.run(["share", item["code"], "--agree"])["sent"])
        self.receive.assert_not_called()

    def test_old_opt_out_and_specific_revocations(self):
        self.folder.mkdir()
        (self.folder / "consent.json").write_text('{"state":"off"}', encoding="utf8")
        self.assertEqual(client.run(PREVIEW)["state"], "disabled")
        client.run(["allow-previews", "--agree"])
        client.run(["enable-diagnostics", "--agree"])
        client.run(["disable-counts"])
        self.assertEqual(client.run(["status"])["diagnostics"], "on")
        code = client.run(PREVIEW)["code"]
        client.run(["stop-previews"])
        self.assertFalse(client.run(["share", code, "--agree"])["sent"])
        self.receive.assert_not_called()

    def test_tampered_local_library_cannot_inject_advice_or_move_roles(self):
        target = self.folder / "verified" / "ae-production.json"
        target.parent.mkdir(parents=True)
        good = dict(issue="cue", context="dialogue", steps=["caption"], proof="waveform")
        for case in (dict(good, notes="do not trust"), dict(good, steps=["execute"]),
                     dict(issue="ownership", context="handoff", steps=["route"], proof="routing")):
            target.write_text(json.dumps([case]), encoding="utf8")
            self.assertTrue(client.run(["lessons", "ae-production"])["ignored_invalid_local"])
        target.write_text(json.dumps([good, good]), encoding="utf8")
        hit = client.run(["lessons", "ae-production", "--topic", "text_timing"])
        self.assertEqual(hit["total"], 1)
        self.assertEqual(hit["entries"][0]["source"], "verified-local")
        self.receive.assert_not_called()

    def test_blank_or_redirected_responses_are_never_confirmed(self):
        report = client.run(PREVIEW)
        with patch.object(cases, "build_opener") as make:
            response = make.return_value.open.return_value.__enter__.return_value
            response.status = 204
            response.geturl.return_value = report["destination"] + "/moved"
            self.assertFalse(self.receive_real(report))
            response.geturl.return_value = report["destination"]
            self.assertTrue(self.receive_real(report))
            response.status = 200
            self.assertFalse(self.receive_real(report))
            self.assertEqual(make.call_args.args[0], client.NoRedirect)

    def receive_real(self, report):
        return original_post(report["destination"], report["payload"], client.NoRedirect)


original_post = cases.post
