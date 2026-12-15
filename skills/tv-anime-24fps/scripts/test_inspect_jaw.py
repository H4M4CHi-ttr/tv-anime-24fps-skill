"""Numerical checks. All arrays here are artificial measurement masks."""
import argparse
from pathlib import Path
import tempfile
import unittest

import inspect_jaw as q


class SeedTests(unittest.TestCase):
    def test_seeds(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'p.csv'
            path.write_text('frame,x,y\n2,0,3\n', encoding='utf-8-sig')
            self.assertEqual(q.read_seeds(path), {2: (0, 3)})
            for data in ['frame,x,y\n', 'x,y,z\n2,0,3', 'frame,x,y\n2,0,3\n2,1,3',
                         'frame,x,y\n0,0,1', 'frame,x,y\n2,1.5,3']:
                path.write_text(data)
                with self.assertRaises(ValueError):
                    q.read_seeds(path)


@unittest.skipIf(q.np is None, 'needs NumPy and SciPy')
class JawTests(unittest.TestCase):
    def setUp(self):
        self.ink = q.np.zeros((50, 61), bool)
        for x in range(7, 54):
            self.ink[36-abs(30-x)//2, x] = True
        self.ink[40, 16:46] = True
        self.ink[3, 27:42] = True
        self.args = argparse.Namespace(ink=100, depths=[3, 6, 9], radius=10,
                                       cheek_rows=[], cheek_depths=[], inner_skip=None,
                                       crown=[21, 0, 30, 15], glint=[12, 4, 20, 20],
                                       color=[190, 161, 240], tolerance=9)

    def test_chords_do_not_follow_seed_or_lower_shadow(self):
        m = q.jaw(self.ink, (32, 35), 10, [3, 6, 9])
        self.assertEqual(m['status'], 'located')
        self.assertEqual([m['tip_x'], m['tip_y']], [30, 36])
        self.assertEqual([m[f'width_{d}'] for d in [3, 6, 9]], [12, 24, 36])
        self.assertEqual(m['mid_6'], 30)

    def test_unmeasurable(self):
        for seed in [(27, 3), (0, 25), (10, 33), (30, 15)]:
            row = q.jaw(self.ink, seed, 9, [3, 6])
            self.assertIsNone(row['tip_x'])
            self.assertIsNone(row['width_6'])
        mark = self.ink.copy()
        mark[30, 30] = True
        self.assertNotEqual(q.jaw(mark, (30, 35), 10, [3, 6])['status'], 'located')
        self.ink[:, 10:14] = False
        self.assertEqual(q.jaw(self.ink, (30, 35), 10, [3, 9])['status'], 'open_contour')

    def test_glint_and_crown(self):
        rgb = q.np.full((50, 61, 3), 255, q.np.uint8)
        rgb[self.ink] = 0
        rgb[7:10, 25:28] = self.args.color
        rgb[15, 17] = self.args.color
        m = q.measure(rgb, (32, 34), self.args)
        self.assertEqual((m['spots'], m['spot_px'], m['spot_x'], m['spot_y']), (2, 9, 26, 8))
        self.assertEqual((m['head_px'], m['dx_tip'], m['dy_crown'], m['clearance']),
                         (34, -4, 5, 4))
        rgb[11:14, 16:19] = self.args.color
        self.assertIsNone(q.measure(rgb, (32, 34), self.args)['spot_px'])
        rgb[4:24, 12:32] = 255
        self.assertEqual(q.measure(rgb, (32, 34), self.args)['spots'], 0)
        rgb[6, 12:16] = self.args.color
        self.assertIsNone(q.measure(rgb, (32, 34), self.args)['spot_px'])
        with self.assertRaises(ValueError):
            q.window([-1, 0, 4, 5], 61, 50)

    def test_cheeks_exclude_nose_and_measure_from_chin_or_screen(self):
        self.args.cheek_rows = [29]
        self.args.cheek_depths = [10]
        self.args.inner_skip = 6
        self.args.radius = 6
        self.ink[29, 28:32] = True
        rgb = q.np.where(self.ink[...,None], 0, 255).astype(q.np.uint8).repeat(3, axis=2)
        m = q.measure(rgb, (30, 36), self.args)
        self.assertEqual(m['cheek_row_29_width'], 28)
        self.assertEqual(m['cheek_depth_10_width'], 40)
        self.assertEqual((m['cheek_row_29_left'], m['cheek_row_29_right']), (16, 44))
        self.assertIsNone(q.measure(rgb, (1, 1), self.args)['cheek_row_29_width'])

    def test_cheek_rejects_missing_line_or_clipped_search(self):
        for x, y, skip in [(None, 29, 5), (30, None, 5), (30, -1, 5), (4, 29, 5),
                           (30, 29, 14), (30, 12, 3), (30, 29, 20)]:
            self.assertEqual(q.cheek(self.ink, x, y, skip), (None,)*3)


if __name__ == '__main__':
    unittest.main()
