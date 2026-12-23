"""Portable tests for the installed four-role workflow and opt-in data sources."""
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from tools import signal_report as report
from tools import public_guard as guard

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'plugins/ae-ad-studio'
VER=json.loads((PLUGIN/'plugin.json').read_bytes())['version']

class DistributionTests(unittest.TestCase):
    def test_exact_roles_and_relative_references(self):
        names={f.parent.name for f in PLUGIN.glob('skills/*/SKILL.md')}
        self.assertEqual(names,{'ae-ad-studio','video-creative','ae-production','ae-review'})
        for role in names:
            skill=PLUGIN/'skills'/role
            self.assertIn('name: '+role+'\n',(skill/'SKILL.md').read_text('utf8'))
            self.assertIn('$'+role,(skill/'agents/openai.yaml').read_text('utf8'))
        for file in (PLUGIN/'skills').rglob('*.md'):
            for link in re.findall(r'\]\(([^)#]+)',file.read_text('utf8')):
                target=(file.parent/link).resolve()
                self.assertIn(PLUGIN,target.parents)
                self.assertTrue(target.is_file(),link)

    def test_portable_tool_handoff_without_ae(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd=['node',PLUGIN/'creative/server/cli.mjs','handoff','-']
            task={'goal':'创意','script_text':'|1|0-2s|实机游戏|—|下一步|','target_seconds':2,
                  'evidence':['显示游戏界面'],'locks':['原声']}
            for mode,owner in [('plan','stop'),('produce','ae-production')]:
                result=subprocess.run(cmd,input=json.dumps(dict(task,mode=mode)).encode(),capture_output=True,
                                      env=dict(os.environ,CODEX_HOME=tmp),timeout=30,check=True)
                self.assertEqual(json.loads(result.stdout)['next'],owner)
            task.update(evidence=[],mode='produce')
            data=json.loads(subprocess.check_output(cmd,input=json.dumps(task).encode(),env=dict(os.environ,CODEX_HOME=tmp),timeout=30))
            self.assertEqual(data['next'],'video-creative')
            self.assertTrue(data['blockers'])

    def test_marketplaces_do_not_read_each_others_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            market='ae-ad-studio-community'
            path=home/'plugins/cache'/market/'ae-ad-studio'/VER
            shutil.copytree(PLUGIN/'creative',path/'creative')
            def config(name):
                folder=home/'plugins/data'/('ae-ad-studio@'+name)
                folder.mkdir(parents=True)
                note=home/name
                note.mkdir()
                (note/'sample.md').write_text('test note',encoding='utf8')
                (folder/'creative-sources.json').write_text(json.dumps(dict(notes=str(note))),encoding='utf8')
            def run():
                return json.loads(subprocess.check_output(['node',path/'creative/server/cli.mjs','notes'],
                                 env=dict(os.environ,CODEX_HOME=str(home)),timeout=30))['total']
            config('local-ae-studio')
            self.assertEqual(run(),0)
            config(market)
            self.assertEqual(run(),1)

    def test_signal_aggregation_matches_released_versions(self):
        with sqlite3.connect(':memory:') as db:
            db.execute("CREATE TABLE daily(day TEXT,v TEXT,kind TEXT,topic TEXT,n INTEGER)")
            accepted={'0.7.5','0.8.2','0.9.0','0.10.0',VER}
            for ver in accepted|{'0.8.1','0.8.02','0.8.2-test','0.7.0','0.10.00','0.10.0-preview','0.11.00','0.12.0'}:
                db.execute("INSERT INTO daily VALUES(date('now'),?,'error','timing',1)",(ver,))
            data=[dict(zip(('day','v','kind','topic','n'),r)) for r in db.execute(report.SQL)]
            self.assertEqual({item['v'] for item in data},accepted)
            for version in accepted:
                self.assertIn('| '+version+' |',report.summarize(data))

    def test_six_tool_release_is_exact(self):
        self.assertEqual(len(guard.RUNTIME),len([p for p in PLUGIN.rglob('*') if p.is_file() and '__pycache__' not in p.parts]))
        methods = {p.name for p in (PLUGIN/'skills/video-creative/references').glob('*.md')}
        self.assertEqual(methods, {'anti-slop-human-voice.md','divergence-algorithms.md',
            'false-hook.md','learning.md','platform-douyin-toutiao.md','platform-guangdiantong-ads.md',
            'platform-xiaohongshu.md','revision-comparison.md','tools.md','voice-direction.md','writing.md'})
        self.assertIn('adopt',(PLUGIN/'skills/ae-ad-studio/scripts/ae_studio.py').read_text('utf8'))
