import tempfile
import unittest
from pathlib import Path

import inspect_gap as check


@unittest.skipIf(check.np is None, 'need NumPy and SciPy')
class GapTests(unittest.TestCase):
    def setUp(self):
        self.rgb = check.np.full((21, 25, 3), 255, dtype='uint8')
        self.rgb[6:8, 7] = 50
        self.rgb[11:15, 10] = 20
        self.box = (2, 4, 15, 13, 7, 6, 10, 13)

    def test_minimum_not_seed_distance(self):
        row = check.gap(self.rgb, self.box, 100)
        self.assertEqual(row, dict(status='apart', distance=5, x1=7, y1=7, x2=10, y2=11))
        self.assertEqual(check.gap(self.rgb, self.box, 50)['status'], 'no_ink')

    def test_diagonal_contact(self):
        for i in range(4):
            self.rgb[8+i, 7+i] = 0
        row = check.gap(self.rgb, self.box, 100)
        self.assertEqual((row['status'], row['distance'], row['x1']), ('joined', 0, None))

    def test_clipped_endpoint(self):
        self.rgb[7, 7:17] = 0
        self.rgb[11, 10:17] = 0
        self.rgb[9:12, 16] = 0
        row = check.gap(self.rgb, self.box, 100)
        self.assertEqual((row['status'], row['distance']), ('check_border', None))

    def test_box_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/'seeds.csv'
            head = ','.join(check.HEADER)+'\n'
            line = '1,2,4,15,13,7,6,10,13\n'
            p.write_text(head+line)
            self.assertEqual(check.read_boxes(p), {1: self.box})
            for bad in (line+line, line.replace('7,6', '2,6'), line.replace('7,6', '10,13')):
                p.write_text(head+bad)
                with self.assertRaises(ValueError):
                    check.read_boxes(p)
