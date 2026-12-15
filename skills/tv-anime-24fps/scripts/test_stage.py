"""Registration, retake and source validation against a temporary test signal."""
from copy import deepcopy
import json
import shutil
import tempfile
import unittest
import wave
from pathlib import Path

from stage import layout, inspect_contacts, read_stage, rectangles, shadow_clearance, stage, validate_order
from inspect_motion import patch

from sample_fixture import stage_inputs


def setUpModule():
    global ROOT
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    ROOT = Path(folder.name)
    stage_inputs(ROOT)


class RegistrationTest(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((ROOT / "stage.json").read_text(encoding="utf8"))
        self.cels = self.doc["cels"]
        self.first, self.next = [e[2] for e in self.doc['exposures'][:2]]

    def test_final(self):
        doc, _, cells, ids, _ = read_stage(ROOT / "stage.json")
        bands = {}
        rows = inspect_contacts(cells, doc["size"], bands)
        self.assertEqual(len(rows), sum(len(c["pins"]) for c in self.cels.values()))
        self.assertTrue(rows and all(abs(r[-2]) <= 1 and r[-1] >= 30 for r in rows))
        self.assertEqual(len(set(ids)), len(cells))
        self.assertTrue(all(self.cels[c]["pins"] for c in ids[:50]))
        self.assertTrue(all(self.cels[c]["shade"] for c in ids[:50]))
        self.assertTrue(all(span[1] is not None for span in bands.values()))
        shadows = shadow_clearance(cells, rows)
        self.assertEqual(len(shadows), len(rows))
        self.assertTrue(all(gap == 0 and visible > 0 for _, _, _, gap, visible in shadows))

    def test_shadow_gap_under_visible_sole(self):
        c = self.cels[self.first]
        for layer in c["shade"]:
            layer[2] += 7
        cells = {self.first: layout(ROOT, self.doc)[self.first]}
        rows = inspect_contacts(cells, self.doc['size'])
        self.assertGreater(shadow_clearance(cells, rows)[0][3], 0)
        c["shade"] = [[c["shade"][0][0], 1, c["shade"][0][2]]]
        cells = {self.first: layout(ROOT, self.doc)[self.first]}
        self.assertEqual(shadow_clearance(cells, rows)[0][-2:], (None, 0))

    def test_repositioned_hold_even_if_declared(self):
        self.cels[self.next] = deepcopy(self.cels[self.first])
        self.cels[self.next]["repeat_of"] = self.first
        self.cels[self.next]["at"][0] += 1
        self.cels[self.next]["pins"][0][0] = "moved"
        layout(ROOT, self.doc)
        with self.assertRaisesRegex(ValueError, "held drawing must not move"):
            validate_order(self.doc)
        a, b = self.doc["exposures"][:2]
        a[2], b[2] = b[2], a[2]
        with self.assertRaisesRegex(ValueError, "repeat before original"):
            validate_order(self.doc)

    def test_old_procedural_chart_is_not_a_shot(self):
        with self.assertRaisesRegex(ValueError, "stage fields"):
            layout(ROOT, dict(wide=[{"legs": []}], close=[{"marks": {}}], fps=24))

    def test_reused_drawing(self):
        self.cels[self.next]["source"] = self.cels[self.first]["source"]
        with self.assertRaisesRegex(ValueError, "reused cel"):
            layout(ROOT, self.doc)
        self.cels[self.next]["repeat_of"] = "not_available"
        with self.assertRaisesRegex(ValueError, "invalid repeat"):
            layout(ROOT,self.doc)

    def test_horizontal_slip(self):
        self.cels[self.next]["at"][0] += 1
        with self.assertRaisesRegex(ValueError, "contact drift"):
            layout(ROOT, self.doc)

    def test_bad_landmark(self):
        key = self.first
        self.cels[key]["pins"][0][0] = "bad"
        self.cels[key]["pins"][0][2] -= 3
        with self.assertRaisesRegex(ValueError, "sole error"):
            inspect_contacts({key:layout(ROOT, self.doc)[key]}, self.doc["size"])

    def test_edge(self):
        key = self.first
        self.cels[key]["at"][1] = -24
        self.cels[key]["pins"][0][0] = "entry"
        self.cels[key].pop('shade')
        with self.assertRaisesRegex(ValueError, "edge"):
            inspect_contacts({key:layout(ROOT, self.doc)[key]}, self.doc["size"])

    def test_rectangles_are_exclusive(self):
        self.assertEqual(len(rectangles("A", [[0,0,7,4],[7,0,1,4]],8,4)), 2)
        for bad in [[6,0,2,4],[7.5,0,1,1],[0,4,3,1],[7,2,0,1]]:
            with self.assertRaises(ValueError):
                rectangles("A", [[0,0,7,4], bad], 8, 4)

    def test_undeclared_repainting(self):
        for name in ['mask', 'paint', 'zoom', 'mirror', 'scale', 'angle', 'layer', 'warp']:
            doc = deepcopy(self.doc)
            doc['cels'][self.first][name] = 1
            with self.assertRaisesRegex(ValueError, 'unexpected fields'):
                layout(ROOT, doc)
        self.doc["shadows"] = {self.first:"vector.png"}
        with self.assertRaisesRegex(ValueError, 'unknown'):
            layout(ROOT, self.doc)

    def test_shadow_is_bound_to_foot(self):
        for layer in [[[0,0,0]], [[1,0,0]], [[1.5,0,480]], []]:
            self.cels[self.first]['shade'] = layer
            with self.assertRaises(ValueError):
                layout(ROOT, self.doc)
        self.cels[self.first]['source'] = [self.doc['ground']['sheet'], 1]
        with self.assertRaisesRegex(ValueError,'cannot replace'):
            layout(ROOT, self.doc)

    def test_camera_aspect(self):
        self.doc['plates']['look'][-1] -= 1
        with self.assertRaisesRegex(ValueError, 'aspect'):
            layout(ROOT, self.doc)

    def test_audio_at_fractional_millisecond(self):
        # Like a 70-frame cut, 4/24 seconds does not end on a whole millisecond.
        key = self.doc['exposures'][-1][2]
        cel = self.cels[key]
        plate, sheet = cel['plate'], cel['source'][0]
        doc = dict(size=self.doc['size'], fps=24, frames=4, audio='mix.wav',
                   plates={plate: self.doc['plates'][plate]}, sheets={sheet: self.doc['sheets'][sheet]},
                   cels={key: cel}, exposures=[[1, 4, key, "test hold"]])
        names = [doc['plates'][plate][0], doc['sheets'][sheet][0]]
        origins = json.loads((ROOT/'origins.json').read_text(encoding='utf8'))
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            for name in names:
                (base/name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT/name, base/name)
            (base/'origins.json').write_text(json.dumps({n: origins[n] for n in names}), encoding='utf8')
            (base/'stage.json').write_text(json.dumps(doc), encoding='utf8')
            with wave.open(str(base/'mix.wav'), 'wb') as audio:
                audio.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                audio.writeframes(bytes(2*4*2000))
            # stage() checks the muxed track's time base and exact duration in ticks.
            stage(base/'stage.json', base/'out')
            movie = base/'out/film.mp4'
            self.assertTrue(movie.is_file())
            area = [7, 13, 75, 43]
            steps, info = patch(movie, (2, 4), area)
            self.assertEqual([step['last'] for step in steps], [3, 4])
            self.assertEqual((info['xywh'], info['pairs'], info['mean_abs_rgb']), (area, 2, 0))
            with self.assertRaisesRegex(ValueError, 'outside image'):
                patch(movie, (1, 2), [doc['size'][0], 0, 1, 1])
            with self.assertRaisesRegex(ValueError, 'short RGB read'):
                patch(movie, (2, 5), area)


if __name__ == "__main__":
    unittest.main()
