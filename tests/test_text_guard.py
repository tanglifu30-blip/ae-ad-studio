"""Synthetic text layout cases. No AE, project files or network are needed."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

SCRIPT = (Path(__file__).resolve().parents[1] / "plugins/ae-ad-studio/skills"
          / "ae-ad-studio/scripts/text_guard.py")
spec = importlib.util.spec_from_file_location("text_guard", SCRIPT)
tg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tg)

JOB = dict(width=720, height=1280, frames=80)


def layer(kind="text", **kwargs):
    row = dict(kind=kind, p=[360,640], s=[100,100], r=0, o=100, f=0, t=80, start=0,
               curve="linear")
    if kind == "text":
        row.update(text="Title", font="MicrosoftYaHei-Bold", font_size=40, color="#FFFFFF")
    return dict(row, **kwargs)


def comp(name, *layers):
    return dict(id=name, w=720, h=1280, n=80, layers=list(layers))


def doc(*layers):
    return dict(master="master", comps=[comp("master", *layers)])


def codes(result):
    return {i["code"] for i in result["issues"]}


class TextGuard(unittest.TestCase):
    def setUp(self):
        # Predictable metrics for geometry tests on runners without Windows fonts.
        def fake(face, size, text, tracking):
            return max(map(len,text.splitlines()))*size, len(text.splitlines())*size
        mock = patch.object(tg, "_measure", side_effect=fake)
        self.addCleanup(mock.stop)
        mock.start()

    def test_boundary_fix_does_not_change_copy_or_keys(self):
        title = layer(text="Long headline", font_size=80, p=[[0,8,300],[79,16,500]])
        tree = doc(title)
        original = deepcopy(tree)
        self.assertIn("unsafe_bounds",codes(tg.guard(tree,JOB)))
        self.assertEqual(tree,original)
        report = tg.guard(tree,JOB,fix=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual(len(report["changes"]),1)
        self.assertLess(title["font_size"],80)
        self.assertEqual(title["text"],"Long headline")
        self.assertEqual(title["p"][1][1]-title["p"][0][1],8)
        self.assertEqual([r[0] for r in title["p"]],[0,79])
        self.assertEqual(tg.guard(tree,JOB,fix=True)["changes"],[])

    def test_dynamic_transforms_check_intermediate_frames(self):
        for kw in [dict(s=[[0,100,100],[30,400,400],[79,100,100]]),
                   dict(p=[[0,360,640],[30,20,640],[79,360,640]]),
                   dict(r=[[0,0],[79,180]],p=[360,130])]:
            report = tg.guard(doc(layer(**kw)),JOB)
            self.assertIn("unsafe_bounds",codes(report))
            self.assertGreater(report["issues"][0]["frame"],0)
            self.assertLess(report["issues"][0]["last_frame"],79)

    def test_camera_affects_world_not_hud(self):
        tree = doc(layer("src", src="world", p=[50,640]),layer(p=[360,1000]))
        tree["comps"].append(comp("world",layer()))
        report = tg.guard(tree,JOB)
        self.assertEqual({i["comp"] for i in report["issues"]},{"world"})
        self.assertEqual(report["checked_layers"],2)

    def test_overlays_contrast_and_temporal_separation(self):
        panel = layer("shape", shapes=[dict(type="rect",size=[400,80],fill="#FFFFFF")])
        self.assertIn("occlusion",codes(tg.guard(doc(layer(),panel), JOB)))
        self.assertIn("low_contrast",codes(tg.guard(doc(panel,layer()), JOB)))
        self.assertIn("text_overlap",codes(tg.guard(doc(layer(),layer()), JOB)))
        self.assertTrue(tg.guard(doc(layer(t=25),layer(f=25)), JOB)["ok"])
        unknown = layer("src",src="art")
        review = tg.guard(doc(unknown,layer()),JOB)
        self.assertTrue(review["ok"] and review["requires_review"])
        self.assertIn("contrast_review",{i["code"] for i in review["warnings"]})
        self.assertTrue(tg.guard(doc(unknown,layer(stroke="#111111",stroke_width=3)),JOB)["ok"])

    def test_fades_and_translucent_foreground_can_be_previewed(self):
        text = layer(o=[[0,0],[8,100],[65,100],[79,0]])
        self.assertTrue(tg.guard(doc(text),JOB)["ok"])
        flare = layer("shape",shapes=[dict(type="rect",size=[720,1280],fill="#FFFFFF")],
                      f=20,t=27,o=[[20,0],[23,80],[26,0]])
        report = tg.guard(doc(text,flare),JOB)
        self.assertTrue(report["ok"] and report["requires_review"])
        self.assertEqual(report["warnings"][0]["code"],"occlusion_review")

    def test_transactional_no_partial_fix(self):
        tree = doc(layer(p=[0,200]),layer(font_size=7,p=[360,900]))
        copy = deepcopy(tree)
        result = tg.guard(tree,JOB,fix=True)
        self.assertIn("too_small", codes(result))
        self.assertEqual(result["changes"],[])
        self.assertEqual(copy,tree)
        for kw in [dict(o=0),dict(o=20),dict(a=[10,20]),dict(s=[-100,100]),
                   dict(curve="smooth",s=[[0,100,100],[79,110,110]])]:
            self.assertFalse(tg.guard(doc(layer(**kw)),JOB)["ok"])

    def test_variants_checked_separately_protected_body_untouched(self):
        a,b = layer(t=60),layer(t=60,p=[710,200])
        tail = layer("src",src="master",f=60,t=75,mute=True)
        tree = dict(comps=[comp("head_A",a,tail),comp("head_B",b,deepcopy(tail))],cut=75)
        original = deepcopy(tree)
        report = tg.guard(tree,JOB,heads=["head_A","head_B"],join_frame=60,fix=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["checked_frames"],120)
        self.assertEqual([x["comp"] for x in report["changes"]],["head_B"])
        self.assertEqual(tree["comps"][0],original["comps"][0])
        self.assertEqual(tree["comps"][1]["layers"][1],tail)
        b["t"]=61
        self.assertIn("protected", codes(tg.guard(tree,JOB,heads=["head_A","head_B"],join_frame=60)))
        self.assertFalse(tg.guard(doc(a),JOB,heads=["master"],join_frame=60,fix=True)["ok"])

    def test_align_and_stroke(self):
        self.assertTrue(tg.guard(doc(layer(p=[33,200],align="left")),JOB)["ok"])
        self.assertFalse(tg.guard(doc(layer(p=[33,200],align="right")),JOB)["ok"])
        self.assertFalse(tg.guard(doc(layer(p=[33,200],align="left",stroke="#000000",
                                            stroke_width=8)),JOB)["ok"])

    def test_protected_body_uses_nested_placement_times(self):
        # Two offsets put child [37,48) at master [62,73), trimmed at 69.
        title = layer(f=37,t=48)
        child = comp("child",title)
        middle = comp("middle",layer("src",src="child",start=15,f=15,t=59))
        head = comp("head",layer("src",src="middle",start=10,f=10,t=80))
        tree = dict(comps=[head,middle,child])
        saved = deepcopy(tree)
        result = tg.guard(tree,JOB,heads=["head"],join_frame=60,fix=True)
        self.assertEqual(codes(result),{"protected"})
        problem, = result["issues"]
        self.assertEqual((problem["comp"],problem["layer"],problem["frame"],problem["last_frame"]),
                         ("child",0,62,68))
        self.assertEqual(result["checked_frames"],60)
        self.assertEqual(tree,saved)

    def test_clipped_hidden_and_transparent_children_do_not_cross_join(self):
        for placement, text in [
            (dict(t=60),{}), (dict(f=5,start=5),dict(t=55)),
            (dict(visible=False),{}), ({},dict(visible=False)),
            (dict(t=60),dict(f=60)), (dict(f=60,o=0),{}),
            (dict(o=[[0,100],[59,100],[60,0]]),{}),
            ({},dict(o=[[0,100],[59,100],[60,0]])),
            (dict(f=60,s=[0,0]),{}), ({},dict(f=60,p=[-400,200])),
        ]:
            with self.subTest(placement=placement,text=text):
                head = comp("head",layer("src",src="child",**placement))
                tree = dict(comps=[head,comp("child",layer(**text))])
                report = tg.guard(tree,JOB,heads=["head"],join_frame=60)
                self.assertTrue(report["ok"],report)

    def test_reused_precomp_and_delayed_fade_cannot_escape_guard(self):
        tree = dict(comps=[
            comp("head",layer("src",src="child",t=15),
                 layer("src",src="child",f=62,start=62,t=76)),
            comp("child",layer(o=[[0,0],[4,0],[5,100]],t=12))])
        report = tg.guard(tree,JOB,heads=["head"],join_frame=60)
        problem, = report["issues"]
        self.assertEqual((problem["code"],problem["frame"],problem["last_frame"]),("protected",67,73))


class ActualFonts(unittest.TestCase):
    def test_missing_font_requires_review(self):
        tree = doc(layer(font="NoSuchFixtureFont"))
        self.assertIn("manual_review",codes(tg.guard(tree,JOB,fix=True)))

    def test_windows_multiline_and_missing_glyph(self):
        try:
            tg._font("MicrosoftYaHei-Bold",40)
            tg._font("Impact",40)
        except tg.Review:
            self.skipTest("Windows fonts and Pillow required")
        self.assertTrue(tg.guard(doc(layer(text="开场 Test\r\n第二行")),JOB)["ok"])
        self.assertIn("manual_review",codes(tg.guard(doc(layer(text="中文",font="Impact")),JOB)))
        self.assertTrue(tg.guard(doc(layer(text="Hello 42",font="Impact")),JOB)["ok"])


if __name__ == "__main__":
    unittest.main()
