"""No model, reference audio or network necessary for the portable checks."""
from pathlib import Path
import copy
import importlib.util
import json
import os
import re
import shutil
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


if __name__=="__main__":
    unittest.main()
