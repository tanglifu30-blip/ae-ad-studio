"""Synthetic tests of the native intake boundary. No real Adobe process is started."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from urllib.parse import quote

from tools.public_guard import ROOT, PLUGIN
SCRIPTS = ROOT / PLUGIN / "skills" / Path(PLUGIN).name / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    # Do not import the Adobe renderer or its image stack in a receipt-only test.
    with patch.dict(sys.modules, {"ae_host": SimpleNamespace(host=None, invoke=None)}):
        import native_intake as native
finally:
    sys.path.pop(0)


def receipt(token, rows):
    encoded = ":".join("|".join(quote(str(v), safe="") for v in row) for row in rows)
    parts = [encoded[i:i+30] for i in range(0, len(encoded), 30)]
    return b"".join(f"{token}_{i}_{len(parts)}_{part}@{token}".encode() for i, part in reversed(list(enumerate(parts))))


class NativeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root / "source.aep"
        self.src.write_bytes(b"synthetic")
        self.media = self.root / "Media"
        self.media.mkdir()
        (self.media / "logo.png").write_bytes(b"logo")
        (self.media / "unused.png").write_bytes(b"unused")
        self.ref = self.root / "ref.mp4"
        self.ref.write_bytes(b"film")
        self.out = self.root / "work"
        self.args = self.src, self.media, self.ref, "果园", self.out

    def test_copy_and_readback_without_project_json(self):
        text = '改稿 | 速度: 80% "中文" @ 组合'
        def invoke(cmd, cwd):
            self.assertEqual(cmd[1:3], ["-m", "-r"])
            body = cmd[-1].read_text(encoding="utf-8-sig")
            data = json.loads(body.rsplit("})(", 1)[1].rstrip(");\r\n"))
            self.assertEqual(Path(data["src"]).read_bytes(), b"synthetic")
            self.assertNotEqual(Path(data["src"]), self.src)
            self.assertEqual(data["edit"]["text"], text)
            Path(data["dst"]).write_bytes(b"saved")
            rows = [["E", "旧", text, 48, 24, 150, 45, 149, 30],
                    ["F", 4, "图片", "logo.png", 80, 60, 0, 0, 1],
                    ["C", 20, "果园", 640, 480, 2, 25, 1, 2],
                    ["L", 20, 1, "标题", "ADBE Text Layer", 0, 0, 2, 0, 1, 1, text, 5, 3, 2, 1, 0],
                    ["R", 20, 1, 2]]
            Path(data["proof"]).write_bytes(receipt(data["token"], rows))
            return 0
        streams = [{"codec_type":"video", "width":640, "height":480, "avg_frame_rate":"25/1", "nb_read_frames":"50"}]
        with patch.object(native.ae_host, "host", return_value=self.root), \
             patch.object(native.ae_host, "invoke", side_effect=invoke), \
             patch.object(native, "probe", return_value={"streams":streams}):
            result = native.intake(*self.args, edit_comp="果园", layer=1, text=text, fit=True)
        self.assertEqual(self.src.read_bytes(), b"synthetic")
        self.assertEqual(result["summary"]["keys"], 5)
        self.assertEqual(result["summary"]["expressions"], 3)
        self.assertEqual(result["edit"]["after"], text)
        self.assertEqual(Path(result["aep"]).read_bytes(), b"saved")
        self.assertFalse((self.out/"AE/Media/unused.png").exists())
        self.assertTrue((self.media/"unused.png").exists())
        self.assertFalse(json.loads(Path(result["index"]).read_text(encoding="utf8"))["reconstructable"])

    def test_reject_unsafe_output_and_invalid_edits_before_launch(self):
        self.out.mkdir()
        with self.assertRaises(native.Problem):
            native.intake(*self.args)
        self.out.rmdir()
        with self.assertRaises(native.Problem):
            native.intake(*self.args[:-1], self.media/"work")
        for layer in [0, -1, False, 1.5]:
            with self.assertRaises(native.Problem):
                native.intake(*self.args, edit_comp="果园", layer=layer, text="改稿")
        with self.assertRaises(native.Problem):
            native.intake(*self.args, fit=True)

    def test_reject_executable_and_links(self):
        bad = self.media/"asset.jsx"
        bad.write_bytes(b"fixture")
        with self.assertRaises(native.Problem):
            native.intake(*self.args)
        bad.unlink()
        disguised = self.media/"look.png"
        disguised.write_bytes(b"MZ"+bytes(64))
        with self.assertRaises(native.Problem):
            native.intake(*self.args)
        disguised.unlink()
        with patch.object(native, "link", side_effect=lambda path: path == self.media):
            with self.assertRaises(native.Problem):
                native.intake(*self.args)

    def test_bad_receipts_fail_closed(self):
        error = receipt("tag", [["ERROR", "edit", 6, "not_static_text"]])
        for proof in [b"", error, error[:15], error+error]:
            with self.assertRaises(native.Problem):
                list(native._rows(proof, "tag"))
        with self.assertRaises(native.Problem):
            native._index([["E","old","wrong",12,10,50,20,42,18]], "target", {"text":"new"})
        with self.assertRaises(native.Problem):
            native._used({"footage":[{"path":"../unknown.png"}], "proxies":[]}, {"logo.png":"h"})

    def test_exact_sequence_excludes_neighbors_and_never_skips_holes(self):
        names = {f"part12/hero_{n:04}.png" for n in range(16, 23)}
        item = dict(path="part12/hero_0018.png", duration=3/25, fps=25, still=False, loop=1)
        def used(files, **changes):
            return native._used({"footage":[{**item, **changes}], "proxies":[]}, files)
        self.assertEqual(used(names), {f"part12/hero_{n:04}.png" for n in (18, 19, 20)})
        with self.assertRaises(native.Problem):
            used(names-{"part12/hero_0019.png"})
        for changes in (dict(duration=3.5/25), dict(loop=2), dict(fps=0), dict(loop=None),
                        dict(path="part12/image.png"), dict(duration=float("nan"))):
            with self.assertRaises(native.Problem):
                used(names | {"part12/image.png"}, **changes)
        with self.assertRaises(native.Problem):
            native._used({"footage":[], "proxies":[dict(path=item["path"], still=False)]}, names)

    def test_only_unique_target_branch_can_change(self):
        def graph(*refs):
            return {i:dict(layers=[dict(source_id=s, expressions=0, unreadable=0) for s in sources])
                    for i, sources in enumerate(refs, 1)}
        native._check_edit_path(graph([2], [3], []), 1, 1)
        native._check_edit_path(graph([2], [3], []), 1, 3)
        for g in (graph([2], [], []), graph([2,2], [3], []), graph([2], [3], [], [3]),
                  graph([2], [3], [], [1]), graph([], [3], [2])):
            with self.assertRaises(native.Problem):
                native._check_edit_path(g, 1, 3)
        g = graph([2], [])
        g[1]["layers"][0]["expressions"] = 1
        with self.assertRaises(native.Problem):
            native._check_edit_path(g, 1, 2)

    @unittest.skipUnless(shutil.which("node"), "Requires Node to exercise the JSX pre-edit guard")
    def test_jsx_rejects_shared_hidden_and_unreachable_before_edit(self):
        body = (SCRIPTS/"templates/native_intake.jsx").read_text(encoding="utf8")
        helper = body[body.index("function checkBranch("):body.index("function edit(")]
        program = """
            function CompItem(id){ this.id=id; this.numLayers=0; }
            function check(ok,key){ if(!ok) throw Error(key); }
            function details(c,l,guard){ if(guard && l.unknown) throw Error("uncertain_branch"); }
            function run(refs,target,edited,hidden,unknown){
                const cs = refs.map((_,i)=>new CompItem(i));
                for(let i=0;i<cs.length;i++){
                    cs[i].numLayers=refs[i].length;
                    cs[i].layer=j=>({source:cs[refs[i][j-1]],enabled:!hidden,unknown});
                }
                try{checkBranch({numItems:cs.length,item:i=>cs[i-1]},cs[target],cs[edited]);return "ok";}
                catch(e){return e.message;}
            }
        """ + helper + """
            console.log(JSON.stringify([
              run([[1],[]],0,0),run([[1],[]],0,1),run([[1,1],[]],0,1),
              run([[],[]],0,1),run([[1],[]],0,1,true),run([[1],[]],0,1,false,true),
              run([[1],[]],1,1)
            ]));
        """
        values = json.loads(subprocess.check_output(["node", "-e", program]))
        self.assertEqual(values, ["ok", "ok", "shared_or_unreachable", "shared_or_unreachable",
                                  "hidden_branch", "uncertain_branch", "target_shared"])

    @unittest.skipUnless(shutil.which("node"), "Requires Node to exercise the path helper in the shipped JSX")
    def test_relative_relink_cannot_fall_back_to_same_basename(self):
        body = (SCRIPTS/"templates/native_intake.jsx").read_text(encoding="utf8")
        helper = body[body.index("function locate("):body.index("function localize(")]
        program = """
            const d = {mediaName: 'Package'}, links = {}, path = f => f.toLowerCase();
            const assets = {'$logo.png':1,'$a/logo.png':2,'$b/logo.png':3};
        """ + helper + """
            const paths = ['/fixture/old/Media/Logo.png','/fixture/old/Media/A/Logo.png',
                '/fixture/old/Package/B/Logo.png','/fixture/old/Media/missing/Logo.png',
                '/fixture/other/Logo.png','/fixture/else/a/Logo.png'];
            console.log(JSON.stringify(paths.map(locate)));
        """
        values = json.loads(subprocess.check_output(["node", "-e", program]))
        self.assertEqual(values, [1, 2, 3, None, None, 2])
