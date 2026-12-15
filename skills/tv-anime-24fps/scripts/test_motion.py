"""Regression checks for per-frame motion diagnostics. No private settings or art needed."""
import math
import unittest
from io import BytesIO

from inspect_motion import chin_bottom, flexion, gait, guides, ink_bounds, series_summary, patch, patch_steps


class FixedPatch(unittest.TestCase):
    def test_frame_numbers_and_rgb_channels(self):
        level = bytes([2, 40, 255, 50, 1, 32])
        next_level = bytes([2, 42, 5, 49, 0, 30])
        rows = patch_steps(BytesIO(level+level+next_level), 6, 38, 40)
        self.assertEqual(rows, [dict(first=38, last=39, mean_abs_rgb=0),
                                dict(first=39, last=40, mean_abs_rgb=round(256/6, 6))])

    def test_reject_short_extra_and_invalid(self):
        for length in (0, 5, 8, 10, 12):
            with self.subTest(length=length), self.assertRaises(ValueError):
                patch_steps(BytesIO(bytes(length)), 3, 10, 12)
        for zone in [(-1, 2, 2, 3), (0, 2, 0, 3), (0, 2, 3.5, 4)]:
            with self.assertRaisesRegex(ValueError, 'region'):
                patch(None, (1, 2), zone)
        with self.assertRaisesRegex(ValueError, 'two frames'):
            patch(None, (40, 40), (0, 0, 1, 1))


def leg(knee_x=0, **ankle):
    return dict(hip=dict(x=0, y=0), knee=dict(x=knee_x, y=1),
                ankle=dict(x=0, y=2, **ankle))


class Body(unittest.TestCase):
    def test_signed_knee(self):
        self.assertEqual(0, flexion(leg()))
        self.assertAlmostEqual(90, flexion(leg(-1)))
        self.assertAlmostEqual(-90, flexion(leg(1)))
        self.assertAlmostEqual(90, flexion(leg(1), right=True))
        for joint in (leg(math.nan), dict(leg(), knee=dict(x=0, y=0))):
            with self.assertRaises(ValueError):
                flexion(joint)

    def test_support_and_interval(self):
        a = leg(-.25, pin=['a', 0, 2], gap=0)
        sample = dict(f=8, legs=[a, leg(-.8, gap=2)])
        valid = dict(f=9, legs=[a, leg(-.9, gap=1)])
        rows = gait(dict(wide=[sample, valid]))
        self.assertEqual(rows, gait(dict(parts=[sample, valid])))
        self.assertEqual([r['pin'] for r in rows], ['a', '', 'a', ''])
        self.assertEqual(rows[-1]['design_gap_px'], 1)
        for bad in [dict(valid, f=11), dict(valid, legs=valid['legs'][::-1]),
                    dict(valid, legs=[leg(pin=['a', 1, 2]), leg()]),
                    dict(valid, legs=[leg(pin=['a', 0, 2], gap=1), leg()]),
                    dict(valid, legs=[leg(pin=[]), leg()]), dict(valid, legs=[leg(gap=-1), leg()])]:
            with self.assertRaises(ValueError):
                gait(dict(wide=[sample, bad]))


class Expression(unittest.TestCase):
    def test_windows(self):
        seq = dict(mouth_windows=[[2, 4, 20, 41.1], [5, 6, 20, 39]])
        self.assertEqual({4: (20, 41), 5: (20, 39)}, guides(seq, 4, 5))
        seq2 = dict(close=[dict(f=f, marks=dict(mouth=[20, y])) for f, y in [(4, 41), (5, 39)]])
        self.assertEqual(guides(seq2, 4, 5), guides(seq, 4, 5))
        with self.assertRaisesRegex(ValueError, 'cover'):
            guides(seq, 1, 5)
        seq['mouth_windows'].append([5, 5, 13, 16])
        with self.assertRaisesRegex(ValueError, 'overlap'):
            guides(seq, 4, 5)

    def test_ink(self):
        # A nose entering at the top must not shift the mouth position.
        green = bytearray([208]*81)
        for x, y in [(7, 0), (6, 1), (5, 2), (2, 5), (3, 5), (4, 6), (5, 5)]:
            green[9*y+x] = 60
        self.assertEqual((2, 5, 5, 6), ink_bounds(green, 9, 9, 161))
        green[5*9:5*9+2] = bytes([60, 60])
        with self.assertRaisesRegex(ValueError, 'clipped'):
            ink_bounds(green, 9, 9, 161)
        with self.assertRaisesRegex(ValueError, 'threshold'):
            ink_bounds(green, 9, 9, 256)

    def test_chin(self):
        pic = bytearray(3*63*97)
        with self.assertRaisesRegex(ValueError, 'no lit'):
            chin_bottom(pic, 63, 97, 31, 10)
        def draw(row, start, count):
            i = 3*(63*row+start)
            pic[i:i+count*3] = bytes((255, 213, 181))*count
        draw(68, 29, 5)
        draw(73, 27, 2)
        self.assertEqual(68, chin_bottom(pic, 63, 97, 31, 10))
        draw(95, 28, 4)
        with self.assertRaisesRegex(ValueError, 'clipped'):
            chin_bottom(pic, 63, 97, 31, 10)
        with self.assertRaisesRegex(ValueError, 'outside'):
            chin_bottom(pic, 63, 97, 28, 10)

    def test_hold_and_jump(self):
        rows = [dict(frame=f, x=x, y=y) for f, (x, y) in
                enumerate([(0, 2), (0, 2), (3, 6), (3, 8)], 30)]
        r = series_summary(rows, ('x', 'y'))
        self.assertEqual([31, 32], r['pair'])
        self.assertEqual(5, r['peak_step_px'])
        self.assertEqual(5, r['peak_second_difference'])
        self.assertEqual(1, r['unchanged_pairs'])
        self.assertEqual(.6667, r['peak_y_fraction'])
        self.assertIsNone(series_summary(rows[:2], ('y',))['peak_y_fraction'])

    def test_vertical_pause_during_motion(self):
        # A stop in the middle of a nod is different from the pause at its low point.
        rows = [dict(frame=i, x=i, y=y) for i,y in
                enumerate([3, 3, 11, 11, 11, 17, 17, 10, 10, 4, 4], 8)]
        report = series_summary(rows, ('x','y'))
        self.assertEqual(report['unchanged_pairs'], 0)
        self.assertEqual(report['same_direction_y_pauses'], [
            {'first':10,'last':12,'incoming':8,'outgoing':6},
            {'first':15,'last':16,'incoming':-7,'outgoing':-6}])

    def test_vertical_pause_moved_before_motion(self):
        def score(seq):
            rows = [dict(frame=i, y=y) for i,y in enumerate(seq, 82)]
            return series_summary(rows, ('y',))
        a = score([439,439,447,447,447,453,457])
        b = score([439,439,439,439,447,453,457])
        self.assertEqual(a['peak_step_px'], b['peak_step_px'])
        self.assertEqual(a['unchanged_pairs'], b['unchanged_pairs'])
        self.assertEqual(len(a['same_direction_y_pauses']), 1)
        self.assertEqual(b['same_direction_y_pauses'], [])
        self.assertEqual(score([3,3,3])['same_direction_y_pauses'], [])


if __name__ == '__main__':
    unittest.main()
