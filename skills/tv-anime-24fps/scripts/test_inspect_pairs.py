"""Numerical fixtures for the optional fixed-camera RGB audit."""
import base64
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
import zlib

import inspect_pairs as q


def calibration():
    return dict(frames=[1, 2], region=[2, 2, 40, 36],
                skin=[[200, 135, 110], [255, 200, 200]],
                hair=[[80, 25, 5], [150, 85, 55]],
                crown=[[70, 20, 0], [170, 90, 65]], crown_rows=[8, 3],
                min_pixels=24, margin=2, min_coverage=.4, flat_range=12,
                near_fraction=.15, wide_fraction=.5, size_fraction=.02,
                threshold=6, compare=[])


class CalibrationTest(unittest.TestCase):
    def test_calibration(self):
        c = calibration()
        q.validate(c, 44, 40)
        for k, v in [('region', [5, 1, 40, 36]), ('region', [-1, 0, 3, 3]),
                     ('frames', [1, 1]), ('frames', [True, 9]), ('min_pixels', 0),
                     ('compare', [[1, 3]]), ('margin', 0), ('threshold', 256),
                     ('max_chin_y', 38), ('max_chin_y', 1), ('max_chin_y', True),
                     ('near_fraction', 1.5), ('skin', c['hair']), ('crown_rows', [8, 37])]:
            with self.subTest(field=k), self.assertRaises(ValueError):
                q.validate({**c, k: v}, 44, 40)
        sample = Path(__file__).resolve().parents[1] / 'assets' / 'pairs-face.json'
        q.validate(json.loads(sample.read_text(encoding='utf8')), 1280, 720)


@unittest.skipIf(q.np is None, 'optional NumPy and SciPy not installed')
class PairTest(unittest.TestCase):
    def setUp(self):
        self.c = calibration()
        self.sample = q.np.zeros((40, 44, 3), q.np.uint8)
        self.sample[6:16, 10:30] = (110, 44, 25)
        self.sample[3:6, 16:17] = (110, 44, 25)
        self.sample[16:32, 10:30] = (240, 165, 160)
        self.sample[20:24, 36:39] = (255, 165, 160)

    def check(self, other):
        return q.audit([(1, self.sample), (2, other)], self.c)['pairs'][0]

    def test_thin_neck_connection(self):
        self.sample[32:34, 18] = (240, 165, 160)
        self.sample[34:37, 13:27] = (240, 165, 160)
        rgb = self.sample[2:38, 2:42]
        self.assertEqual(q.classify(rgb, self.c)[1]['chin'], 36)
        self.c['skin_open'] = 1
        q.validate(self.c, 44, 40)
        self.assertEqual(q.classify(rgb, self.c)[1]['chin'], 31)
        for radius in [-1, True, 18, 1.2]:
            with self.assertRaises(ValueError):
                q.validate({**self.c, 'skin_open': radius}, 44, 40)

    def test_neck_limit_is_absolute_and_never_clips(self):
        self.c['max_chin_y'] = 31
        neck = self.sample.copy()
        neck[32:37, 13:27] = (240, 165, 160)
        v = q.audit([(1, self.sample), (2, neck)], self.c)
        first, last = v['frames']
        self.assertEqual(first['chin'], 31)
        self.assertGreater(last['skin_area'], first['skin_area'])
        for k in ('head_px', 'chin', 'face_px', 'left'):
            self.assertIsNone(last[k])
        pair = v['pairs'][0]
        for k in ('face_xor', 'check_size', 'near', 'head_px_change'):
            self.assertIsNone(pair[k])
        self.assertEqual(pair['skin_fraction'], 0)
        self.assertEqual(q.summary([pair])['size_unknown'], 1)

    def test_projection_and_repeat(self):
        v = q.audit([(1, self.sample), (2, self.sample.copy())], self.c)
        geo, row = v['frames'][0], v['pairs'][0]
        self.assertEqual([geo[k] for k in ('left', 'right', 'face_px', 'crown', 'head_px')],
                         [10, 29, 20, 6, 26])
        self.assertTrue(row['same'])
        self.assertEqual(row['skin_px'], 16*12)
        self.assertEqual(row['skin_changed'], 0)
        self.assertEqual(q.summary([row])['skin']['valid'], 0)
        self.assertEqual(v['triples'], [])
        out = self.sample.copy()
        out[0, 0] = 255
        moved = self.check(out)
        self.assertFalse(moved['same'])  # Full frame hash, not the diagnostic crop.
        self.assertEqual(moved['skin_fraction'], 0)

    def test_signed_differences_and_edge_rejection(self):
        out = self.sample.copy()
        out[16:32, 10:30] = (238, 165, 154)
        out[6:16, 10:30] = (115, 44, 25)
        out[21:24, 16:18] = (15, 8, 4)
        row = self.check(out)
        self.assertLess(row['skin_px'], 16*12)
        self.assertEqual((row['skin_db'], row['skin_dr']), (-6, -2))
        self.assertTrue(row['skin_wide'])
        self.assertEqual(row['skin_fraction'], 1)
        self.assertEqual(row['hair_fraction'], 0)
        self.assertEqual(q.summary([row])['near']['flagged'], 1)
        a = q.np.full((8, 8, 3), 255, q.np.uint8)
        flat = q.np.ones((8, 8), bool)
        x = q.cluster(a, 255 - a, flat, 64, self.c)
        self.assertEqual((x['dr'], x['median']), (-255, 255))

    def test_position_size_and_shared_area(self):
        row = self.check(q.np.roll(self.sample, 3, axis=1))
        self.assertFalse(row['near'])
        self.assertFalse(row['check_size'])
        self.assertEqual((row['skin_fraction'], row['hair_fraction']), (0, 0))
        wide = self.sample.copy()
        wide[16:32, 30:32] = (240, 165, 160)
        row = self.check(wide)
        self.assertTrue(row['check_size'])
        self.assertEqual(row['face_px_change'], .1)
        self.assertEqual(row['skin_fraction'], 0)
        moved = self.sample.copy()
        moved[16:32] = 0
        moved[16:32, 21:41] = (240, 165, 160)
        row = self.check(moved)
        self.assertGreater(row['skin_px'], self.c['min_pixels'])
        self.assertIsNone(row['skin_wide'])  # Low coverage despite sufficient pixel count.

    def test_missing_and_clipped(self):
        out = self.sample.copy()
        out[16:32, 2:11] = (240, 165, 160)
        row = self.check(out)
        for k in ('face_px_change', 'check_size', 'face_xor', 'near'):
            self.assertIsNone(row[k])
        row = self.check(q.np.zeros_like(out))
        self.assertIsNone(row['skin_fraction'])
        self.assertIsNone(row['hair_changed'])
        self.assertEqual(q.summary([row])['skin']['unmeasured'], 1)
        with self.assertRaisesRegex(ValueError, 'sequence'):
            q.audit([(1, self.sample)], self.c)

    def test_three_distinct_exposures(self):
        c = dict(self.c, frames=[7, 11], compare=[[7, 11]])
        b = self.sample.copy()
        b[16:32, 10:30, 2] += 8
        b[6:16, 10:30, 1] -= 7
        v = q.audit(enumerate([self.sample, self.sample, b, b, self.sample], 7), c)
        self.assertTrue(v['refs'][0]['same'])
        self.assertEqual(q.summary(v['pairs'])['changes'], 2)
        self.assertEqual(len(v['triples']), 1)
        row = v['triples'][0]
        self.assertEqual((row['a'], row['b'], row['c']), (7, 9, 11))
        self.assertEqual((row['skin_channel'], row['skin_out'], row['skin_back']), ('B', 8, -8))
        self.assertTrue(row['hair_pulse'])
        end = b.copy()
        end[16:32, 10:30, 2] += 8
        row = q.audit(enumerate([self.sample, b, end], 7), dict(c, frames=[7, 9], compare=[]))
        self.assertFalse(row['triples'][0]['skin_pulse'])

    def test_local_report_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            config = root/'calibration.json'
            config.write_text(json.dumps(self.c))
            label = '例</script>手前'
            stream = [(1, self.sample), (2, self.sample.copy())]
            with patch.object(q, 'dimensions', return_value=dict(width=44, height=40)), \
                    patch.object(q, 'frames', return_value=stream):
                q.run(config, [(label, config)], root/'out')
                with self.assertRaises(FileExistsError):
                    q.run(config, [(label, config)], root/'out')
                q.run(config, [(label, config)], root/'csv', False)
            self.assertFalse((root/'csv'/'index.html').exists())
            html = (root/'out'/'index.html').read_text(encoding='utf-8')
            self.assertNotIn(label, html)
            node = re.search('<script type="application/json" id="data">(.*?)</script>', html)
            data = json.loads(node[1])
            self.assertEqual(data['shots'][0]['info']['label'], label)
            key, = data['shots'][0]['keys']
            restored = zlib.decompress(base64.b64decode(data['assets'][key]))
            rgb = self.sample[2:38, 2:42]
            self.assertEqual(restored, rgb.tobytes()+q.classify(rgb, self.c)[0].tobytes())


if __name__ == '__main__':
    unittest.main()
