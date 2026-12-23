"""Exercise the shipped CLI and its local MCP server using synthetic inputs."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "ae-ad-studio"
SERVER = PLUGIN / "creative" / "server"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def opening_facts():
    return {
        "title": "Cloud Orchard",
        "fps": "25/1",
        "frames": 250,
        "seconds": 4,
        "count": 3,
        "join_frame": 80,
        "return_to": "返回果园入口",
        "threat": {"name": "冰雹", "place": "果园", "action": "落入果篮",
                   "begin": 130, "impact": 164},
        "choices": {"options": ["黄伞", "蓝伞"], "outcome": "黄伞", "action": 29},
        "growth": {"unit": "篮", "values": [{"label": "1", "at": 0},
                                           {"label": "2", "at": 81},
                                           {"label": "4", "at": 201}]},
    }


class PluginTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ae ad studio ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def cli(self, command, data=None, output=None, *, expect_error=False):
        args = ["node", str(SERVER / "cli.mjs"), command]
        if data is not None:
            path = self.work / "input.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            args.append(str(path))
        if output is not None:
            args.append(str(output))
        proc = subprocess.run(args, cwd=self.work, capture_output=True,
                              encoding="utf-8", timeout=60)
        if expect_error:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            return proc.stderr
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_local_mcp_discovery_and_versions(self):
        manifest = read_json(PLUGIN / "plugin.json")
        version = manifest["version"]
        for path in (PLUGIN / ".codex-plugin" / "plugin.json", SERVER / "package.json"):
            if path.exists():
                self.assertEqual(read_json(path)["version"], version, str(path))
        info = self.cli("doctor")
        self.assertEqual(info["version"], version)
        self.assertEqual(info["service"], {"name": "ae-creative", "version": version})
        self.assertEqual(info["transport"], "stdio")
        self.assertCountEqual(info["tools"], ["get_creative_patterns", "build_storyboard",
                                              "check_compliance", "design_ae_openings"])
        self.assertCountEqual(info["prompts"], ["write_ua_script", "deconstruct_creative"])

    def test_pattern_library(self):
        result = self.cli("patterns", {"limit": 17})
        ids = [row["id"] for row in result["patterns"]]
        self.assertEqual(len(ids), 17)
        self.assertEqual(len(set(ids)), 17)
        self.assertTrue({"gameplay-highlight", "opening-choice", "number-growth"} <= set(ids))

    def test_storyboard_and_copy_screening(self):
        script = ("| 1 | 0-2s | 果篮落地 | 全网最强 | 全网最强 |\n"
                  "| 2 | 2-4s | 游戏实机 | 登录就送 | 登录就送 |")
        result = self.cli("storyboard", {"script_text": script, "target_seconds": 4})
        self.assertEqual([(s["start"], s["end"]) for s in result["shots"]], [(0, 2), (2, 4)])
        self.assertEqual(result["total_seconds"], 4)
        self.assertEqual(result["issues"], [])
        hits = {(f["rule_id"], f["line"]) for f in result["copy"]["findings"]}
        self.assertEqual(hits, {("absolute-top", 1), ("free-gift", 2)})

    def test_voiceover_duration_at_decimal_boundaries(self):
        # Nine characters take 2s. Exactly 1.5s plus the existing 0.5s allowance fits.
        cases = [("2", "3.5", False), ("3.1", "4.6", False),
                 ("3.1", "4.59999999", True), ("3.1", "4.60000001", False)]
        boards = self.cli("batch", [
            {"script_text": f"|1|0-{start}s|色块|—|开始|\n"
                            f"|2|{start}-{end}s|游戏界面|一二三四五六七八九|倒数|"}
            for start, end, _ in cases
        ])["boards"]
        self.assertEqual(len(boards), len(cases))
        for (start, end, warn), board in zip(cases, boards):
            with self.subTest(start=start, end=end):
                shot = board["shots"][1]
                self.assertEqual((shot["start"], shot["end"]), (float(start), float(end)))
                self.assertEqual(shot["voiceover_seconds"], 2)
                self.assertEqual(any("念不完" in i for i in board["issues"]), warn, board["issues"])

    def test_openings_preserve_timing_and_audio_plan(self):
        plan = self.cli("openings", opening_facts())
        self.assertEqual(plan["change"], [0, 100])
        self.assertEqual(plan["protect"], [100, 250])
        self.assertEqual(plan["join_frame"], 80)
        self.assertIs(plan["original_audio"], True)
        self.assertEqual([v["code"] for v in plan["variants"]], ["A", "B", "C"])
        self.assertEqual(len(plan["receipt"]["runs"]), 3)
        for variant in plan["variants"]:
            with self.subTest(code=variant["code"]):
                cursor = 0
                for shot in variant["shots"]:
                    self.assertEqual(shot["f"], cursor)
                    self.assertGreater(shot["t"], cursor)
                    cursor = shot["t"]
                self.assertEqual(cursor, 100)
                self.assertLessEqual(variant["shots"][-1]["f"], plan["join_frame"])

    def test_reject_out_of_range_source_frame(self):
        facts = opening_facts()
        facts["threat"]["impact"] = facts["frames"]
        output = self.work / "invalid.json"
        error = self.cli("openings", facts, output, expect_error=True)
        self.assertIn("design_ae_openings", error)
        self.assertFalse(output.exists())

    def test_refuse_overwrite(self):
        output = self.work / "existing.json"
        output.write_bytes(b"{}\n")
        error = self.cli("patterns", {"limit": 1}, output, expect_error=True)
        self.assertIn("拒绝覆盖", error)
        self.assertEqual(output.read_bytes(), b"{}\n")
