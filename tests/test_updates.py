"""Only disposable Codex homes and simulated marketplace changes."""
import sys, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

from tools.public_guard import ROOT, PLUGIN
scripts = ROOT / PLUGIN / "skills" / Path(PLUGIN).name / "scripts"
sys.path.insert(0,str(scripts))
import updates as u


class UpdateTests(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base=Path(work.name).resolve()
        self.install=self.base/u.CACHE/u.VERSION
        self.source=self.base/u.SOURCE/"plugins"/u.PLUGIN
        self.config=self.base/"config.toml"
        self.config.write_text(f'[marketplaces.{u.MARKET}]\nsource_type="git"\nsource="{u.URL}"\n'
                               f'[plugins."{u.PLUGIN}@{u.MARKET}"]\nenabled=true\n',encoding="utf8")
        self.create(self.install,u.VERSION)
        self.create(self.source,u.VERSION)
        for name,obj in [("_store",lambda:self.base),("HOME",self.install/"skills/ae-ad-studio/scripts"),
                         ("_head",lambda root:"same"),("_latest",lambda:"1.5.1")]:
            m=patch.object(u,name,obj)
            m.start()
            self.addCleanup(m.stop)

    def create(self,path,version):
        path.mkdir(parents=True,exist_ok=True)
        for name in ("plugin.json",".codex-plugin/plugin.json"):
            p=path/name
            p.parent.mkdir(exist_ok=True)
            p.write_text(json.dumps(dict(version=version)))

    def test_no_permission_no_connection(self):
        with patch.object(u,"check",side_effect=AssertionError) as check:
            self.assertFalse(u.manage("check")["enabled"])
            with self.assertRaises(ValueError):u.manage("enable")
            self.assertTrue(u.manage("enable",True)["enabled"])
            u.manage("disable")
            self.assertFalse(u.manage("check")["enabled"])
            check.assert_not_called()

    def test_fixed_ref_does_not_move(self):
        u.manage("enable",True)
        self.config.write_text(self.config.read_text().replace("source_type", 'ref="v1.0.0"\nsource_type'))
        with patch.object(u,"_latest") as latest:
            self.assertEqual(u.manage("check")["state"],"unsupported_source")
            latest.assert_not_called()

    def test_offline_deferred(self):
        u.manage("enable",True)
        with patch.object(u,"_latest",side_effect=OSError):
            self.assertEqual(u.manage("check")["state"],"deferred")
        self.assertTrue((self.install/"plugin.json").is_file())

    def exercise(self,condition):
        before=u._summary(self.install)
        self.create(self.base/"future","1.5.1")
        new=self.install.parent/"1.5.1"
        expected=u._summary(self.base/"future")
        u.manage("enable",True)
        def simulate(root,*args):
            self.assertEqual(args,("marketplace","upgrade",u.MARKET))
            (self.install/"plugin.json").unlink()
            (self.source/"plugin.json").unlink()
            if condition=="crash":raise OSError()
            self.create(new,"1.5.1")
            self.create(self.source,"1.5.1")
            if condition=="tampered":(new/"extra").touch()
        with patch.object(u,"_stage",return_value=("same",expected)),patch.object(u,"_codex",side_effect=simulate):
            event=u.manage("check")
        if condition=="normal":
            self.assertEqual(event["state"],"updated")
            self.assertEqual(u._summary(new),expected)
        else:
            self.assertEqual(event["state"],"rolled_back")
            self.assertEqual(u._summary(self.install),before)
            self.assertEqual(u._summary(self.source),before)
            self.assertFalse(new.exists())

    def test_restore_corrupt(self):self.exercise("tampered")
    def test_restore_interrupted(self):self.exercise("crash")
    def test_change_after_staging(self):self.exercise("normal")

    def test_no_downgrade(self):
        u.manage("enable",True)
        with patch.object(u,"_latest",return_value="0.0.1"):
            self.assertEqual(u.manage("check")["state"],"current")
