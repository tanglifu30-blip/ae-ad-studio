"""Synthetic layout and matte measurements, no editor or source media."""
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest


from tools.public_guard import ROOT, PLUGIN
SCRIPTS = ROOT / PLUGIN / "skills" / Path(PLUGIN).name / "scripts"
sys.path.insert(0, str(SCRIPTS))
from auto_visual import apply_auto_visual
from core import Problem


J = {'width': 640, 'height': 360, 'frames': 60}
REQUEST = {'keep': ['north', 'south'], 'remove': ['back1', 'back2']}


def scene():
    hud = []
    for i, (key, label) in enumerate([('north', '北门'), ('south', '南门')]):
        x = 160 + 320*i
        fade = [[0, 0], [8 + 10*i, 100], [33 + 7*i, 100], [42 + 7*i, 0]]
        hud.append(dict(id='back'+str(i+1), name='plate', p=[x, 200], visible=False, o=fade,
                        shapes=[dict(type='rect', size=[180, 72], fill='#ffffff')]))
        hud.append(dict(id=key, name=key, text=label, font_size=42, o=deepcopy(fade),
                        p=[[0, x, 250], [12+9*i, x, 200], [38, x, 200], [55, x, 165]]))
    return dict(layers=[], hud=hud)


class Layout(unittest.TestCase):
    def test_two_fading_labels_share_stable_interval(self):
        plan = scene()
        prior = deepcopy(plan['hud'])
        self.assertEqual(apply_auto_visual(plan, REQUEST, J), 1)
        self.assertEqual(prior, plan['hud'])
        v = plan['checks'][0]['visual']
        self.assertEqual(len(set(v['frames'])), 3)
        self.assertTrue(all(21 <= f <= 33 for f in v['frames']))
        self.assertTrue(v['alpha'] and v['auto_opaque'])
        self.assertEqual(v['hide'], REQUEST['keep'] + REQUEST['remove'])
        self.assertEqual(len(v['inside']), 2)
        self.assertEqual(len(v['outside']), 4)
        for (x, y, w, h), mid in zip(v['inside'], (160, 480)):
            self.assertTrue(x < mid < x+w and y < 200 < y+h)
        for x, y, w, h in v['outside']:
            mid = 160 if x < 320 else 480
            self.assertTrue(mid-90 < x < x+w < mid+90 and 164 < y < y+h < 236)
            self.assertTrue(x+w < mid-42 or x > mid+42)
        saved = deepcopy(plan)
        self.assertEqual(apply_auto_visual(plan, REQUEST, J), 0)
        self.assertEqual(saved, plan)

    def test_explicit_checks_post_repair_only(self):
        plan = scene()
        c = dict(id='main', w=640, h=360, n=60, layers=plan['hud'])
        rule = dict(type='badge', comp='main', **REQUEST)
        doc = dict(master='main', comps=[c], checks=[rule])
        c['layers'][0]['visible'] = True
        self.assertEqual(apply_auto_visual(doc), 0)
        self.assertNotIn('visual', doc['checks'][0])
        c['layers'][0]['visible'] = False
        self.assertEqual(apply_auto_visual(doc), 1)
        v = doc['checks'][0]['visual']
        v['opaque'] = [[130, 193, 4, 4]]
        before = deepcopy(doc)
        self.assertEqual(apply_auto_visual(doc), 0)
        self.assertEqual(before, doc)

    def test_infer_only_unambiguous_pairs(self):
        plan = scene()
        self.assertEqual(apply_auto_visual(plan, True, J), 1)
        self.assertEqual(plan['checks'][0]['text'], {'north':'北门', 'south':'南门'})
        ambiguous = scene()
        ambiguous['hud'].append({**ambiguous['hud'][1], 'id':'twin', 'name':'twin'})
        with self.assertRaises(Problem):
            apply_auto_visual(ambiguous, True, J)
        self.assertNotIn('checks', ambiguous)

    def test_rejects_missing_evidence_without_partial_rules(self):
        for index, change in [(3, dict(f=43)), (1, dict(o=50)), (1, dict(t=19)),
                              (0, dict(r=35)), (1, dict(s=0)), (3, dict(p=[660, 190])),
                              (3, dict(text='   ')), (3, dict(text='上\n下')),
                              (0, dict(shapes=[dict(type='rect',size=[94,47],fill='#111111')]))]:
            with self.subTest(change=change), self.assertRaises(Problem):
                plan = scene()
                plan['hud'][index].update(change)
                apply_auto_visual(plan, REQUEST, J)
            self.assertNotIn('checks', plan)

    def test_invalid_links_and_incomplete_visual_rejected(self):
        for change in [dict(keep=['back1']), dict(keep=['missing']), dict(remove=['plate']),
                       dict(visual={'frames': []})]:
            with self.subTest(change=change), self.assertRaises(Problem):
                apply_auto_visual(scene(), {**REQUEST, **change}, J)

    def test_world_camera_projection_and_manual_alpha_scope(self):
        plan = dict(layers=scene()['hud'], camera=dict(p=[345,180], s=75))
        self.assertEqual(apply_auto_visual(plan, dict(comp='world', **REQUEST), J), 1)
        v = plan['checks'][0]['visual']
        self.assertNotIn('alpha', v)
        for (x,y,w,h), mid in zip(v['inside'], (225, 465)):
            self.assertTrue(x < mid < x+w and y < 195 < y+h)


@unittest.skipUnless(all(find_spec(k) for k in ('cv2', 'numpy', 'PIL')), 'image libraries required')
class Matte(unittest.TestCase):
    def setUp(self):
        import vision
        import numpy as np
        self.module = vision
        self.np = np
        self.hidden = np.full((60, 90, 3), 30, dtype=np.uint8)
        self.seen = self.hidden.copy()
        self.seen[15:45, 33:42] = 210
        self.seen[15:45, 50:58] = 210
        self.v = dict(inside=[[24, 10, 45, 40]], outside=[[1,5,12,43]])
        self.cores = vision.opaque_cores(self.seen, self.hidden, self.v['inside'])
        self.matte = np.zeros((60,180,3), dtype=np.uint8)
        self.matte[:,90:] = 255
        self.matte[15:45,123:132] = 0
        self.matte[15:45,140:148] = 0

    def measure(self, images, cores=None, ids=(0,)):
        return self.module._matte_measure(images, 0, dict(width=90,height=60), self.v, ids, cores)

    def test_cores_frozen_before_mattes_and_fail_on_translucent_core(self):
        self.assertGreater(len(self.cores), 0)
        result = self.measure([self.matte], {0:self.cores})
        self.assertEqual(result['inside_min_median'], 1)
        self.assertEqual(result['outside_max_p99'], 0)
        self.assertEqual(result['opaque_by_frame']['0'], self.cores)
        x,y,w,h = self.cores[0]
        self.matte[y:y+h,90+x:90+x+w] = 128
        with self.assertRaises(Problem):
            self.measure([self.matte], {0:self.cores})

    def test_plate_residue_and_missing_frames_fail(self):
        with self.assertRaises(Problem):
            self.measure([self.matte], {0:self.cores}, (0,1))
        self.matte[:,90:104] = 40
        with self.assertRaises(Problem):
            self.measure([self.matte], {0:self.cores})

    def test_single_pixel_artifact_and_empty_roi_are_not_cores(self):
        for noise in (0, 255):
            image = self.hidden.copy()
            image[20, 40] = noise
            with self.assertRaises(Problem):
                self.module.opaque_cores(image, self.hidden, self.v['inside'])
        with self.assertRaises(Problem):
            self.module.opaque_cores(self.seen, self.hidden, [])

    def test_explicit_opaque_probe_has_no_dynamic_fallback(self):
        self.v['opaque'] = [[33, 20, 5, 5]]
        self.assertNotIn('opaque_by_frame', self.measure([self.matte]))
        self.v['opaque'] = [[24, 20, 5, 5]]
        with self.assertRaises(Problem):
            self.measure([self.matte])


if __name__ == '__main__':
    unittest.main()
