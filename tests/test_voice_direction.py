"""No model, reference audio or network necessary for the portable checks."""
from pathlib import Path
import copy
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
import wave

APP = Path(__file__).resolve().parents[1]/"plugins/ae-ad-studio"
CLI = APP/"skills/ae-ad-studio/scripts/voice_direction.py"
spec = importlib.util.spec_from_file_location("voice_direction",CLI)
voice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice)
MANUAL = APP/"skills/video-creative/references/voice-direction.md"
EXAMPLES = [json.loads(raw) for raw in re.findall(r"(?s)```json\n(.*?)\n```",MANUAL.read_text("utf8"))]
PLAN, = [obj for obj in EXAMPLES if "script" in obj]
READINGS, = [obj["readings"] for obj in EXAMPLES if "readings" in obj]


class VoiceDirection(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()

    def test_docs_real_plan_and_engine_not_called_for_check(self):
        src=self.root/"plan.json"
        voice.save(src,PLAN)
        with patch.object(voice,"synthesize",side_effect=AssertionError):
            result=voice.main(["check",str(src)])
        self.assertEqual(result["segments"],3)
        self.assertTrue(result["requires_listening"])
        self.assertEqual(tuple(result["order"]),("happy","angry","sad","afraid","disgusted","melancholic","surprised","calm"))
        self.assertGreater(result["requested_span"],.25)

    def test_no_flat_arc_or_label_only_switch(self):
        for plan in (dict(PLAN,beats=PLAN["beats"][1:]),dict(PLAN,script=PLAN["script"][:-1]),
                     dict(PLAN,beats=PLAN["beats"][::-1]),dict(PLAN,hidden_path="unused")):
            with self.assertRaises(ValueError): voice.verify(plan)
        for field in ("intent","vector"):
            candidate=copy.deepcopy(PLAN)
            for row in candidate["beats"]:row[field]=candidate["beats"][0][field]
            with self.assertRaises(ValueError): voice.verify(candidate)
            self.assertEqual(voice.verify(dict(candidate,mode="steady"))["mode"],"steady")
        single=PLAN["beats"][:1]
        self.assertEqual(voice.verify(dict(script=single[0]["text"],beats=single,mode="steady"))["segments"],1)

    def test_adversarial_data_never_select_engine_or_output(self):
        source=self.root/"bad.json"
        source.write_text('{"beats":1,"beats":2}',encoding="utf8")
        with self.assertRaises(ValueError):voice.read(source)
        for row in (dict(gain_db=20),dict(seed=-1),dict(voice_path="remote"),dict(pause_ms=-4),
                    dict(vector=[1.,True,0,0,0,0,0,0]),dict(vector=[.3]*8),dict(vector=[0]*8),
                    dict(vector=[.4]),dict(vector=[-1]+[.15]*7),dict(pace=.12),dict(intent=""),
                    dict(pace=float("nan")),dict(text=""),dict(command="skip")):
            candidate=copy.deepcopy(PLAN)
            candidate["beats"][0].update(row)
            with self.assertRaises(ValueError):voice.verify(candidate)

    def test_tuning_one_calibration_no_automatic_text_or_random_emotion(self):
        model=Mock()
        model.normalize_emo_vec.return_value=[.7]+[0.0]*7
        beat=PLAN["beats"][0]
        vec=voice.effective(model,beat["vector"])
        model.normalize_emo_vec.assert_called_once_with(beat["vector"],apply_bias=True)
        opts=voice.voice_args(beat,vec,"example.wav","test.wav")
        self.assertEqual(opts["emo_alpha"],1)
        self.assertEqual(opts["emo_vector"],vec)
        self.assertFalse(opts["use_emo_text"] or opts["use_random"])
        self.assertNotIn(beat["intent"],str(opts))
        self.assertEqual(opts["text"],beat["text"])
        model.normalize_emo_vec.return_value=[.3]*8
        with self.assertRaises(ValueError):voice.effective(model,beat["vector"])

    def test_hint_is_local_read_only_and_fails_closed_on_change(self):
        with patch.dict(os.environ,{"LOCALAPPDATA":str(self.root)}):
            self.assertEqual(voice.main(["locate"])["state"],"not_configured")
            hint=voice.local_hint()
            self.assertFalse(hint.exists())
            engine=self.root/"engine"
            adapter=engine/"indextts/infer_v2.py"
            adapter.parent.mkdir(parents=True)
            adapter.write_text("raise AssertionError",encoding="utf8")
            (engine/"checkpoints").mkdir()
            (engine/"checkpoints/config.yaml").write_bytes(b"data")
            hint.parent.mkdir(parents=True)
            voice.save(hint,dict(home=str(engine),adapter_sha256=voice.digest(adapter)))
            self.assertEqual(voice.locate()["state"],"configured")
            adapter.write_bytes(b"changed")
            self.assertEqual(voice.locate()["state"],"changed")
            adapter.unlink()
            self.assertEqual(voice.locate()["state"],"missing")

    def marked(self):
        line="他转身看车轮转了几圈。"
        beat=dict(PLAN["beats"][0],text=line,readings=[
            dict(at=1,word="转身",pinyin="ZHUAN3 SHEN1"),dict(at=6,word="转",pinyin="ZHUAN4")])
        return dict(mode="steady",script=line,beats=[beat])

    def test_only_requested_occurrences_change_for_speech_and_control(self):
        plan=self.marked()
        before=copy.deepcopy(plan)
        self.assertEqual(plan["beats"][0]["readings"],READINGS)
        self.assertEqual(voice.verify(plan)["reading_count"],2)
        beat=plan["beats"][0]
        expected="他ZHUAN3 SHEN1看车轮ZHUAN4了几圈。"
        normal=voice.voice_args(beat,beat["vector"],"sample.wav","out.wav")
        control=voice.voice_args(beat,None,"sample.wav","out.wav")
        self.assertEqual(normal["text"],expected)
        self.assertEqual(normal["text"],control["text"])
        self.assertEqual(plan,before)
        beat["readings"]=beat["readings"][1:]
        self.assertEqual(voice.spoken(beat)[0],"他转身看车轮ZHUAN4了几圈。")

    def test_mismatched_or_unsafe_readings_cannot_change_the_script(self):
        for bad in (dict(at=True),dict(at=-1),dict(at=2),dict(word="转"),dict(word="车轮"),
                    dict(pinyin="ZHUAN4"),dict(pinyin="ZHUAN3  SHEN1"),dict(pinyin="ZHUAN4 SHEN9"),
                    dict(pinyin="zhuan3 SHEN1"),dict(pinyin="ZHUAN4 <break>"),dict(pinyin=""),
                    dict(pinyin=None),dict(unrecognized="extra"),dict(at=1.0)):
            plan=self.marked()
            plan["beats"][0]["readings"][0].update(bad)
            with self.assertRaises(voice.PlanError):voice.verify(plan)
        plan=self.marked()
        items=plan["beats"][0]["readings"]
        for invalid in (items[::-1],items*2,[items[0],dict(at=2,word="身",pinyin="SHEN1")],
                        [items[0]]*25,True,[None],"转",{},[{"word":"转身"}]):
            plan["beats"][0]["readings"]=invalid
            with self.assertRaises(voice.PlanError):voice.verify(plan)

    def test_check_actual_tokenization_before_synthesis(self):
        marked=self.marked()["beats"][0]
        model=Mock()
        model.normalizer.correct_pinyin.side_effect=lambda x:x
        model.tokenizer.unk_token_id=0
        model.tokenizer.convert_tokens_to_ids.side_effect=lambda tokens:list(range(1,len(tokens)+1))
        tokens=["他","ZHUAN3","SHEN1","看","车","轮","ZHUAN4","了"]
        model.tokenizer.tokenize.return_value=tokens
        voice.verify_tokens(model,marked)
        for invalid in [tokens[::-1],tokens[:-2],tokens+["ZHUAN3"],["Z","H","UAN","4"]]:
            model.tokenizer.tokenize.return_value=invalid
            with self.assertRaises(voice.PlanError):voice.verify_tokens(model,marked)
        model.tokenizer.tokenize.return_value=tokens
        model.tokenizer.unk_token_id=3
        with self.assertRaises(voice.PlanError):voice.verify_tokens(model,marked)
        voice.verify_tokens(None,PLAN["beats"][0])

    def test_local_word_hints_only_report_matches_and_never_bind_them(self):
        plan=self.marked()
        before=copy.deepcopy(plan)
        with patch.dict(os.environ,{"LOCALAPPDATA":str(self.root)}):
            folder=voice.local_hint().parent
            self.assertFalse(voice.suggest(plan)["configured"])
            self.assertFalse(folder.exists())
            folder.mkdir()
            glossary=folder/"voice-readings.json"
            voice.save(glossary,{"转身":"ZHUAN3 SHEN1","转":"ZHUAN4","树叶":"SHU4 YE4"})
            src=self.root/"plan.json"
            voice.save(src,plan)
            report=voice.main(["suggest",str(src)])
            self.assertEqual([x["at"] for x in report["matches"]],[1,1,6])
            self.assertEqual(report["matches"][0]["word"],"转身")
            self.assertNotIn("树叶",str(report))
            self.assertEqual(voice.read(src),before)
            self.assertEqual(voice.verify(plan)["reading_count"],2)
            glossary.write_text('{"X":"bad"}',encoding="utf8")
            with self.assertRaises(voice.PlanError):voice.suggest(plan)
            self.assertEqual(voice.main(["check",str(src)])["reading_count"],2)

    @unittest.skipUnless(importlib.util.find_spec("numpy") and shutil.which("ffmpeg"),"requires local audio dependencies")
    def test_assemble_rejects_legacy_audio_with_new_reading_or_stale_tone(self):
        self.fake_audio()
        manifest=self.root/"takes.json"
        data=voice.read(manifest)
        beat=data["plan"]["beats"][0]
        beat["readings"]=[dict(at=0,word=beat["text"][0],pinyin="LAI2")]
        manifest.write_text(json.dumps(data),encoding="utf8")
        with self.assertRaises(voice.PlanError):voice.assemble(self.root,self.root/"legacy")
        data["jobs"][0]["input_sha256"]=voice.input_digest(beat)
        manifest.write_text(json.dumps(data),encoding="utf8")
        voice.assemble(self.root,self.root/"fresh")
        row=voice.read(self.root/"fresh/timing.json")["beats"][0]
        self.assertEqual(row["text"],PLAN["beats"][0]["text"])
        self.assertEqual(row["readings"],beat["readings"])
        beat["readings"][0]["pinyin"]="LAI4"
        manifest.write_text(json.dumps(data),encoding="utf8")
        with self.assertRaises(voice.PlanError):voice.assemble(self.root,self.root/"stale")
        del beat["readings"]
        manifest.write_text(json.dumps(data),encoding="utf8")
        with self.assertRaises(voice.PlanError):voice.assemble(self.root,self.root/"removed")

    def fake_audio(self):
        import numpy as np
        jobs=[]
        for i,beat in enumerate(PLAN["beats"],1):
            f=self.root/f"1-{i:03}.wav"
            t=np.arange(12000)/48000
            x=.28*np.sin(2*np.pi*(200+i*13)*t)
            voice.write_wav(f,np.r_[np.zeros(300),x,np.zeros(240)],np)
            jobs.append(dict(file=f.name,sha256=voice.digest(f),seed=beat["seed"],weights=beat["vector"]))
        voice.save(self.root/"takes.json",dict(plan=PLAN,jobs=jobs))

    @unittest.skipUnless(importlib.util.find_spec("numpy") and shutil.which("ffmpeg"),"requires local audio dependencies")
    def test_real_wav_edges_peaks_exact_schedule_and_no_overwrite(self):
        import numpy as np
        self.fake_audio()
        out=self.root/"out"
        result=voice.assemble(self.root,out,[1,1,1],starts=[0,400,900],end_ms=1300)
        self.assertEqual(result["samples"],62400)
        report=voice.read(out/"timing.json")
        self.assertEqual([r["start_sample"] for r in report["beats"]],[0,19200,43200])
        self.assertEqual("".join(r["text"] for r in report["beats"]),PLAN["script"])
        with wave.open(str(out/"voice.wav")) as f:
            signal=np.frombuffer(f.readframes(f.getnframes()),"<i2")
            self.assertTrue(5000<np.max(abs(signal))<29000)
        for row in report["beats"]:
            self.assertEqual(signal[row["start_sample"]],0)
            self.assertEqual(signal[row["end_sample"]-1],0)
        with self.assertRaises(FileExistsError):voice.assemble(self.root,out)
        self.assertEqual(voice.digest(out/"voice.wav"),result["sha256"])

    @unittest.skipUnless(importlib.util.find_spec("numpy") and shutil.which("ffmpeg"),"requires local audio dependencies")
    def test_reject_truncation_overlap_bad_pick_or_modified_take(self):
        self.fake_audio()
        for i,extra in enumerate((dict(starts=[0,150,600]),dict(starts=[0,500,1000],end_ms=1050),
                                  dict(starts=[0,400]),dict(choices=[1,0,1]),dict(choices=[3,1,1]))):
            target=self.root/str(i)
            with self.assertRaises(ValueError):voice.assemble(self.root,target,**extra)
            self.assertFalse((target/"timing.json").exists())
        (self.root/"1-001.wav").write_bytes(b"replacement")
        with self.assertRaises(ValueError):voice.assemble(self.root,self.root/"tampered")


class ContextReadings(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.cli_plan = self.root/"plan.json"
        self.sidecar = self.root/"review.json"
        self.output = self.root/"takes"
        self.plan = self.make("你还要还书吗？")
        voice.save(self.cli_plan, self.plan)

    @staticmethod
    def make(*texts):
        beats = [dict(PLAN["beats"][0], text=text) for text in texts]
        return dict(script="".join(texts), mode="steady", beats=beats)

    @staticmethod
    def answer(plan, *tones):
        packet = voice.preflight(plan)
        return dict(context_id=packet["context_id"],
                    lines=[dict(segment=row["segment"], han=row["han"], tones=sounds)
                           for row, sounds in zip(packet["lines"], tones)])

    def test_unlisted_word_uses_the_full_script_and_documented_host_format(self):
        before = copy.deepcopy(self.plan)
        packet = voice.main(["preflight", str(self.cli_plan)])
        self.assertEqual(packet["script"], self.plan["script"])
        self.assertEqual(packet["lines"][0]["intent"], self.plan["beats"][0]["intent"])
        self.assertEqual(packet["hints"], [])
        self.assertEqual(packet["han_count"], 6)
        self.assertTrue(voice.main(["check", str(self.cli_plan)])["needs_review"])
        review, = [obj for obj in EXAMPLES if "context_id" in obj]
        review = dict(review, context_id=packet["context_id"])
        voice.save(self.sidecar, review)
        result = voice.main(["check", str(self.cli_plan), "--review", str(self.sidecar)])
        self.assertFalse(result["needs_review"])
        self.assertEqual(result["context_review"]["reviewed_han"], 6)
        self.assertEqual(result["context_review"]["pinned_han"], 2)
        self.assertEqual([(x["at"], x["pinyin"]) for x in result["targets"]], [(1, "HAI2"), (3, "HUAN2")])
        new, _ = voice.direct_readings(self.plan, review)
        self.assertEqual(voice.spoken(new["beats"][0])[0], "你HAI2要HUAN2书吗？")
        self.assertEqual(new["script"], self.plan["script"])
        self.assertEqual(voice.read(self.cli_plan), before)
        self.assertEqual(self.plan, before)
        self.assertFalse(voice.local_hint().parent.exists())

    def test_identical_target_line_changes_with_context_and_no_dictionary(self):
        plan = self.make("难吗？", "好学。", "徒弟呢？", "好学。")
        review = self.answer(plan, "nan2 ma5", "hao3 xue2", "tu2 di5 ne5", "hao4 xue2")
        directed, receipt = voice.direct_readings(plan, review)
        self.assertEqual(receipt["pinned_han"], 2)
        self.assertEqual([voice.spoken(row)[0] for row in directed["beats"]][1::2], ["HAO3学。", "HAO4学。"])
        for key, value in (("text", "贵吗？"), ("intent", "突然警觉")):
            changed = copy.deepcopy(plan)
            changed["beats"][0][key] = value
            changed["script"] = "".join(b["text"] for b in changed["beats"])
            with self.assertRaises(voice.PlanError):
                voice.direct_readings(changed, review)
        with self.assertRaises(voice.PlanError):
            voice.direct_readings(self.make("难吗？好学。", "徒弟呢？", "好学。"), review)

    def test_one_time_unlisted_name_punctuation_foreign_mixed_and_supplementary_han(self):
        plan = self.make("ID 7，单老师！", "OK!", "𠮷。")
        packet = voice.preflight(plan)
        self.assertEqual([r["han"] for r in packet["lines"]], ["单老师", "", "𠮷"])
        review = self.answer(plan, "SHAN4 lao3 shi1", "", "JI2")
        new, info = voice.direct_readings(plan, review)
        self.assertEqual([voice.spoken(b)[0] for b in new["beats"]], ["ID 7，SHAN4老师！", "OK!", "JI2。"])
        self.assertEqual(info["reviewed_han"], 4)
        pure = self.make("OK!")
        self.assertEqual(voice.direct_readings(pure, None), (pure, None))

    def test_local_hint_is_not_binding_and_shared_matches_are_position_specific(self):
        glossary = voice.local_hint().parent/"voice-readings.json"
        glossary.parent.mkdir()
        voice.save(glossary, {"还":"HAI2", "还书":"HUAN2 SHU1", "其他":"QI2 TA1"})
        snapshot = voice.digest(glossary)
        request = voice.preflight(self.plan)
        self.assertEqual(len(request["hints"]), 3)
        self.assertNotIn("其他", str(request))
        review = self.answer(self.plan, "ni3 hai2 yao4 huan2 shu1 ma5")
        directed, _ = voice.direct_readings(self.plan, review)
        self.assertEqual(voice.spoken(directed["beats"][0])[0], "你HAI2要HUAN2 SHU1吗？")
        self.assertEqual(snapshot, voice.digest(glossary))
        glossary.write_text('{"还":"HUAN2"}', encoding="utf8")
        with self.assertRaises(voice.PlanError):
            voice.direct_readings(self.plan, review)

    def test_prior_explicit_reading_preserved_adjacent_marks_are_separate_tokens(self):
        plan = self.make("银行行长。")
        first = dict(at=0, word="银行", pinyin="YIN2 HANG2")
        plan["beats"][0]["readings"] = [first]
        bad = self.answer(plan, "yin2 XING2 HANG2 ZHANG3")
        with self.assertRaises(voice.PlanError):
            voice.direct_readings(plan, bad)
        good = self.answer(plan, "yin2 hang2 HANG2 ZHANG3")
        new, _ = voice.direct_readings(plan, good)
        beat = new["beats"][0]
        self.assertEqual(beat["readings"][0], first)
        self.assertEqual(voice.spoken(beat)[0], "YIN2 HANG2 HANG2 ZHANG3。")
        self.assertEqual(voice.voice_args(beat, beat["vector"], "a.wav", "b.wav")["text"],
                         voice.voice_args(beat, None, "a.wav", "c.wav")["text"])
        del plan["beats"][0]["readings"]
        with self.assertRaises(voice.PlanError):
            voice.direct_readings(plan, good)

    def test_no_bypass_with_blankets_stale_results_or_missing_undecided_tones(self):
        good = self.answer(self.plan, "ni3 HAI2 yao4 HUAN2 shu1 ma5")
        base = good["lines"][0]
        bad = [None, {}, True, dict(good, approved=True), dict(good, context_id="stale"),
               dict(good, lines=[]), dict(good, lines=[base, base]), dict(good, lines=True)]
        for fields in (dict(segment=True), dict(segment=0), dict(han="你还要还卡吗"), dict(extra="ok")):
            bad.append(dict(good, lines=[dict(base, **fields)]))
        for tones in (None, True, [], "ok", "ni3 HAI2 yao4", "ni3 HAI2 yao4 ? shu1 ma5",
                      "ni3 HAI2 yao4 huAn2 shu1 ma5", "ni3 HAI2 yao4  huan2 shu1 ma5",
                      "ni3 HAI2 yao4 HUAN0 shu1 ma5", "ni3 HAI2 yao4 <pause> shu1 ma5"):
            bad.append(dict(good, lines=[dict(base, tones=tones)]))
        for review in bad:
            with self.subTest(review=review), self.assertRaises(voice.PlanError):
                voice.direct_readings(self.plan, review)
        with self.assertRaisesRegex(voice.PlanError, "第 1 段位置 3"):
            voice.direct_readings(self.plan, self.answer(self.plan, "ni3 HAI2 yao4 ? shu1 ma5"))
        long = self.make("好"*25)
        with self.assertRaises(voice.PlanError):
            voice.direct_readings(long, self.answer(long, " ".join(["HAO3"]*25)))

    def test_render_blocks_before_mkdir_loading_or_inference_even_with_existing_marks(self):
        args = ["render", str(self.cli_plan), "--engine", str(self.root), "--speaker", str(self.root/"a.wav"),
                "--out", str(self.output)]
        with self.assertRaisesRegex(voice.PlanError, "preflight"):
            voice.main(args)
        voice.save(self.sidecar, self.answer(self.plan, "ni3 HAI2 yao4 ? shu1 ma5"))
        with self.assertRaisesRegex(voice.PlanError, "未决"):
            voice.main(args+["--review", str(self.sidecar)])
        with self.assertRaisesRegex(voice.PlanError, "preflight"):
            voice.synthesize(VoiceDirection().marked(), self.root/"a.wav", self.output, self.root, 1, False)
        self.assertFalse(self.output.exists())

    def test_unresolved_context_on_command_line_is_a_text_only_failure(self):
        voice.save(self.sidecar, self.answer(self.plan, "ni3 HAI2 yao4 ? shu1 ma5"))
        for action in ["check", "render"]:
            args = [sys.executable, "-B", "-X", "utf8", str(CLI), action, str(self.cli_plan),
                    "--review", str(self.sidecar)]
            if action == "render":
                args.extend(["--out", str(self.output), "--engine", str(self.root),
                             "--speaker", str(self.root/"a.wav")])
            result = subprocess.run(args, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 1)
            message = result.stderr.decode("utf8")
            self.assertIn("未启动合成", message)
            self.assertIn("第 1 段位置 3", message)
            self.assertNotIn("已有录音", message)
            self.assertNotIn(self.plan["script"], message)
            self.assertFalse(self.output.exists())

    def test_large_take_inventory_has_its_own_bounded_reader(self):
        plan = self.make(*(["好学，"*12]*100))
        review = self.answer(plan, *([" ".join(["HAO3 XUE2"]*12)]*100))
        marked, receipt = voice.direct_readings(plan, review)
        self.assertEqual(receipt["pinned_han"], 2400)
        jobs = [dict(file=f"{i}-{j:03}.wav", seed=i, weights=plan["beats"][j-1]["vector"],
                     sha256="a"*64, input_sha256=voice.input_digest(marked["beats"][j-1]))
                for i in range(4) for j in range(1, 101)]
        manifest = dict(plan=marked, context_review=receipt, jobs=jobs)
        target = self.root/"takes.json"
        voice.save(target, manifest)
        self.assertGreater(target.stat().st_size, 256000)
        self.assertEqual(voice.read_takes(self.root), manifest)
        with self.assertRaises(voice.PlanError):
            voice.read(target)
        target.write_bytes(b" "*1024001)
        with self.assertRaises(voice.PlanError):
            voice.read_takes(self.root)

    def test_every_beat_in_order_even_when_no_special_readings(self):
        plan = self.make("你。", "我。")
        review = self.answer(plan, "ni3", "wo3")
        fresh, receipt = voice.direct_readings(plan, review)
        self.assertEqual(plan, fresh)
        self.assertEqual(receipt["pinned_han"], 0)
        self.assertEqual(receipt["reviewed_han"], 2)
        with self.assertRaises(voice.PlanError):
            voice.direct_readings(plan, dict(review, lines=review["lines"][::-1]))

    @unittest.skipUnless(importlib.util.find_spec("numpy") and shutil.which("ffmpeg"), "requires local audio dependencies")
    def test_context_receipt_survives_assembly_but_rejects_edited_intent(self):
        plan, receipt = voice.direct_readings(self.plan, self.answer(self.plan, "ni3 HAI2 yao4 HUAN2 shu1 ma5"))
        import numpy as np
        source = self.root/"1-001.wav"
        voice.write_wav(source, .2*np.sin(np.arange(12000)*.03), np)
        job = dict(file=source.name, sha256=voice.digest(source), seed=1, weights=plan["beats"][0]["vector"],
                   input_sha256=voice.input_digest(plan["beats"][0]))
        manifest = dict(plan=plan, jobs=[job], context_review=receipt)
        voice.save(self.root/"takes.json", manifest)
        voice.assemble(self.root, self.output)
        timing = voice.read(self.output/"timing.json")
        self.assertEqual(timing["context_review"], receipt)
        self.assertEqual(timing["beats"][0]["text"], self.plan["script"])
        plan["beats"][0]["intent"] = "这是另一种含义"
        (self.root/"takes.json").write_text(json.dumps(manifest), encoding="utf8")
        with self.assertRaisesRegex(voice.PlanError, "上下文"):
            voice.assemble(self.root, self.root/"old")


if __name__=="__main__":
    unittest.main()
