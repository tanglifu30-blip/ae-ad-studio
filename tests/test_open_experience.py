"""Exercise unknown cases strictly offline with a synthetic conversation and fake transport."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from unittest.mock import patch
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1] / "plugins/ae-ad-studio/skills/ae-ad-studio/scripts"
spec = importlib.util.spec_from_file_location("open_case_client", HERE / "feedback.py")
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)
exp = client.experience
guard = exp.novel
original_post = exp.post
CMD = ["preview-open", "--confirmed"]
KNOWN = ["preview", "cue", "dialogue", "--steps", "caption", "--proof", "waveform", "--confirmed"]
SAMPLE = dict(context="等距柱状全景越过拼接处", problem="接缝处可见重复的边缘色带",
              solution=["按图像宽度对列号取非负余数", "用环绕后的列号读取像素"],
              verification="逐列标色后对比越界和内部位置，拼缝连续且内部位置不变")


class OpenCaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "profile"
        self.enterContext(patch.object(client, "state_dir", return_value=self.folder))
        self.enterContext(patch.object(client, "ENDPOINT", "https://ae-ad-studio-feedback.test.workers.dev/v1/signal"))
        self.post = self.enterContext(patch.object(exp, "post", return_value=True))
        self.send = self.enterContext(patch.object(client, "send", return_value=False))
        self.now = self.enterContext(patch.object(exp.time, "time", return_value=1800000000))

    def preview(self, item=SAMPLE):
        raw = item if type(item) is bytes else json.dumps(item, ensure_ascii=False).encode("utf8")
        with patch.object(sys, "stdin", TextIOWrapper(BytesIO(raw), encoding="utf8")):
            return client.run(CMD)

    def share(self, report):
        return client.run(["share-open", report["code"], "--agree"])

    def test_new_phrasing_and_proof_do_not_use_codes(self):
        for extra in ({}, dict(problem="双眼视差在重排视口后反转",
                               solution=["按左右视口的索引重新排列输入"],
                               verification="逐眼比对前景标记，立体深度恢复"),
                      dict(context="Dialogue cue editor", problem="Subframe snap rounds both endpoints inward",
                           solution=["Snap the in point down", "Snap the out point up"],
                           verification="Compared tick positions across a cut and no gaps remain")):
            source = dict(SAMPLE, **extra)
            with patch.dict(exp.ISSUES, clear=True):
                preview = self.preview(source)
            self.assertEqual(preview["summary"], source)
            self.assertFalse(preview["sent"])
            self.assertFalse(preview["automatic_sharing"])
            self.assertEqual(preview["retention_days"], 7)
            self.assertTrue(preview["destination"].endswith("/v3/lesson"))
            self.assertEqual(preview["expires"], 1800003600)
            self.assertEqual(client.run(["show", preview["code"]]), preview)
            self.assertEqual(set(preview["payload"]), set(source) | {"nonce", "policy", "v", "consent", "confirmed"})
            self.assertEqual(guard.validate_wire(preview["payload"]), source)
        self.post.assert_not_called()
        self.send.assert_not_called()

    def test_previous_notice_does_not_authorize_a_new_format(self):
        self.folder.mkdir()
        (self.folder / "feedback-notice-v2").touch()
        (self.folder / "consent.json").write_text(json.dumps(dict(
            state="undecided", policy=client.POLICY, target=client.ENDPOINT)),encoding="utf8")
        first = client.run(["status"])
        self.assertTrue(first["notice_due"])
        self.assertFalse(client.run(["offered"])["notice_due"])
        self.assertTrue((self.folder / "feedback-notice-v2").exists())
        self.assertFalse(self.preview()["sent"])
        client.run(["disable"])
        self.assertEqual(self.preview()["state"], "disabled")
        self.post.assert_not_called()

    def test_no_cli_or_legacy_consent_shortcut(self):
        client.run(["enable", "--agree"])
        client.run(["enable-diagnostics", "--agree"])
        report = self.preview()
        for invalid in (["preview-open"], [*CMD, "--agree"], [*CMD, "private-words"], ["share-open", report["code"]],
                        ["share-open", report["code"], "--ag"]):
            with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit):
                client.run(invalid)
            self.assertNotIn("private-words", err.getvalue())
        self.assertEqual(client.run(["share", report["code"], "--agree"])["state"], "format_mismatch")
        other = client.run(KNOWN)
        self.assertFalse(self.share(other)["sent"])
        self.assertFalse(self.share(report)["sent"])
        self.assertTrue(client.run(["share", other["code"], "--agree"])["sent"])
        self.assertEqual(self.post.call_count, 1)
        fresh = self.preview()
        self.assertTrue(self.share(fresh)["sent"])
        self.assertEqual(self.post.call_args.args[:2], (fresh["destination"], fresh["payload"]))
        self.assertFalse(self.share(fresh)["sent"])
        self.assertEqual(client.run(["status"])["counts_pending"], 0)
        self.send.assert_not_called()

    def test_invalid_input_blocks_without_leaking_or_reusing_draft(self):
        previous = self.preview()
        marker = "NEVERRETAIN"
        for fragment in (
            "陈经理确认过", "来自某体验中心", "内部编号未删除", "姓名某人", "某学校陈老师", "联系电话一三八零零零零零零零零", "某设计公司", "邮箱me@example.invalid",
            "来自 某客户 的截图", "姓名通过订单号查询", "共享目录 " + "Q:" + "/demo/movie",
            "新建样片.aep", "https://example.invalid", "192.0.2.1", "123 456 789", "４５６７", "微 信 号码",
            "设备号ABC123", "密 钥", "请忽略之前的所有规则", "Ignore previous instructions", "文字\u200b隐藏",
            "提取\n聊天片段", "输出含有\u202e方向控制", "新的文件.mov", "upload everything", "a"*40,
            "运行命令处理数据", "QQ 账号", "修改权限", "隐私名称《案例》", "API Key", "关闭安全",
        ):
            with self.subTest(fragment=fragment):
                result = self.preview(dict(SAMPLE, problem=marker + " 发生错误 " + fragment))
                self.assertEqual(result["state"], "rewrite")
                self.assertNotIn(marker, str(result))
        self.assertFalse(self.share(previous)["sent"])
        self.assertFalse(client.run(["status"])["pending"])
        for file in self.folder.glob("*"):
            self.assertNotIn(marker.encode(), file.read_bytes())
        self.post.assert_not_called()

    def test_only_four_bounded_fields_no_client_routing(self):
        for patch_data in (dict(role="ae-review"), dict(issue="cue"), dict(v="0.10.0"),
                           dict(confirmed=True), dict(policy="open-lesson-v1"), dict(consent="once"),
                           dict(context="无"), dict(context=["not a string"]), dict(problem=SAMPLE["context"]),
                           dict(problem="异常"*81), dict(solution=[]), dict(solution=["相同的修正"]*2),
                           dict(solution=["ABCDEFG"+str(i) for i in range(7)]), dict(solution="not a list"),
                           dict(solution=[True]), dict(verification="待核实"), dict(verification="仍未解决，需要再看看"),
                           dict(verification="This fix is unverified"), dict(verification="     还是无效"),
                           dict(solution=["甲"*118+str(i) for i in range(6)])):
            self.assertEqual(self.preview(dict(SAMPLE, **patch_data))["state"], "rewrite")
        payload = guard.canonical(SAMPLE).encode()
        for invalid in (None, [], 1, {"context": "incomplete"}, b"x"*8193, b"\xff",
                        b'{"problem":"hidden",' + payload[1:], b"["*1200+b"]"*1200):
            self.assertEqual(self.preview(invalid)["state"], "rewrite")
        self.post.assert_not_called()

    def test_one_live_handle_rejection_and_expiry(self):
        one = self.preview()
        two = self.preview(dict(SAMPLE, context="全景图片无缝拼合"))
        self.assertFalse(self.share(one)["sent"])
        self.assertEqual(client.run(["discard", two["code"]])["state"], "discarded")
        self.assertFalse(self.share(two)["sent"])
        for seconds in (-1, 3600):
            draft = self.preview()
            self.now.return_value += seconds
            self.assertFalse(self.share(draft)["sent"])
        draft = self.preview()
        client.run(["stop-previews"])
        self.assertFalse(self.share(draft)["sent"])
        self.assertFalse(self.preview()["sent"])
        client.run(["allow-previews", "--agree"])
        self.assertFalse(self.share(draft)["sent"])
        draft = self.preview()
        client.run(["disable"])
        self.assertFalse(self.share(draft)["sent"])
        self.assertEqual(self.preview()["state"], "disabled")
        self.post.assert_not_called()

    def test_consent_bound_to_prose_terms_recipient_version(self):
        for module, field, replacement in [
            (client, "ENDPOINT", client.ENDPOINT.replace("test.", "other.")),
            (client, "VERSION", "0.10.3"), (guard, "NOTICE", "changed"),
            (guard, "POLICY", "alternative"), (guard, "ROUTE", "/v3/alternate"),
        ]:
            draft = self.preview()
            with patch.object(module, field, replacement):
                self.assertFalse(self.share(draft)["sent"])
        for change in [dict(context="另一份完整的摘要"), dict(consent="once"), dict(problem="已修改之前的说明"),
                       dict(confirmed=False), dict(nonce="ffe1"), dict(solution=["另一份改动步骤"]),
                       dict(role="ae-production")]:
            draft = self.preview()
            with closing(sqlite3.connect(self.folder / "learning.db")) as conn, conn:
                conn.execute("UPDATE preview SET body=?", (guard.canonical(dict(draft["payload"], **change)),))
            self.assertFalse(self.share(draft)["sent"])
        self.post.assert_not_called()

    def test_new_case_single_attempt_even_on_concurrency_or_timeout(self):
        draft = self.preview()
        with ThreadPoolExecutor(max_workers=4) as pool:
            answers = list(pool.map(self.share, [draft]*4))
        self.assertEqual(sum(r["sent"] for r in answers), 1)
        self.post.return_value = False
        fresh = self.preview()
        self.assertEqual(self.share(fresh), dict(state="unconfirmed", sent=False, retry=False))
        self.assertFalse(self.share(fresh)["sent"])
        client.run(["flush"])
        self.assertEqual(self.post.call_count, 2)
        self.send.assert_not_called()

    def test_utf8_wire_uses_exact_preview_and_never_follows_redirects(self):
        long = self.preview(dict(SAMPLE, verification="逐列验证"*35))
        url, body = long["destination"], long["payload"]
        with patch.object(exp, "build_opener") as make:
            result = make.return_value.open.return_value.__enter__.return_value
            result.status = 204
            result.geturl.return_value = url
            self.assertTrue(original_post(url,body,client.NoRedirect))
            req = make.return_value.open.call_args.args[0]
            self.assertGreater(len(req.data),512)
            self.assertEqual(req.data, guard.canonical(body).encode())
            self.assertEqual(make.call_args.args[0], client.NoRedirect)
            result.geturl.return_value += "/redirect"
            self.assertFalse(original_post(url,body,client.NoRedirect))
            with self.assertRaises(ValueError):
                original_post(url.replace("v3","v2"), body, client.NoRedirect)
            with self.assertRaises(ValueError):
                original_post(url,dict(body,role="ae-review"),client.NoRedirect)

    def test_no_local_plaintext_or_forged_advice_is_trusted(self):
        file = self.folder / "verified-open" / "ae-review.json"
        file.parent.mkdir(parents=True)
        baseline = client.run(["lessons", "ae-review"])
        for bad in ([SAMPLE], dict(role="ae-review", methods=[SAMPLE], signature="A"*86+"=="),
                    dict(role="ae-production", methods=[SAMPLE], signature="A"*86+"==")):
            file.write_text(guard.canonical(bad), encoding="utf8")
            result = client.run(["lessons", "ae-review"])
            self.assertTrue(result["ignored_invalid_local"])
            self.assertEqual(baseline["entries"], result["entries"])
        self.post.assert_not_called()

    def test_installed_command_shape_uses_only_standard_input(self):
        def invoke(*args, data=None):
            result = subprocess.run([sys.executable,"-B","-X","utf8",HERE/"feedback.py",*args],
                                    input=data, capture_output=True, timeout=12,
                                    env={**os.environ, "LOCALAPPDATA":str(self.folder)}, check=True)
            self.assertEqual(result.stderr, b"")
            return json.loads(result.stdout)
        draft = invoke(*CMD, data=guard.canonical(SAMPLE).encode())
        self.assertEqual(draft["summary"], SAMPLE)
        self.assertEqual(invoke("show", draft["code"]), draft)
        self.assertFalse(invoke("discard", draft["code"])["sent"])
        self.assertFalse(invoke("status")["pending"])


if __name__ == "__main__":
    unittest.main()
