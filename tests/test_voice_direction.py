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
PLAN = json.loads(re.search(r"(?s)json\n(\{.*?\n\})\n",MANUAL.read_text("utf8"))[1])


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
