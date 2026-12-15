"""Reference guides may only repeat the original RGBA rectangles."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from pair import pair, pixels, region
from shoot import ff

from sample_fixture import pair_inputs


def setUpModule():
    global ART, A, B
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    ART = Path(folder.name)
    pair_inputs(ART)
    A, B = ART / "dip.png", ART / "lift.png"


class GuideTest(unittest.TestCase):
    def test_pair_order_and_full_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "pair.png"
            record = pair(A, 8, B, 9, target, 4, 3)
            self.assertEqual(record["role"], "reference only")
            self.assertEqual(record["row_order"], ["A", "B", "A", "B"])
            for i, (src, x, y) in enumerate([(A, 1086, 362), (B, 0, 724)]):
                box = [x, y, 362, 362]
                expected = pixels(src, *box)
                self.assertEqual(record["cels"][i]["xywh"], box)
                self.assertEqual(record["cels"][i]["rgba_sha256"], hashlib.sha256(expected).hexdigest())
                for j in (0, 1):
                    self.assertEqual(pixels(target, 362*i, 362*j, 362, 362), expected)
            with self.assertRaisesRegex(ValueError, "new PNG"):
                pair(A, 1, B, 2, target, 4, 3)

    def test_odd_grid_and_one_based_id(self):
        self.assertEqual(region(A, 48, 8, 6)[1:], (1267, 905, 181, 181))
        for args in [(0,4,3), (13,4,3), (1,0,3), (1,3,2), (1,4,1.5), (True,4,3)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                region(A, *args)
        with self.assertRaisesRegex(ValueError, "color type"):
            region(ART/"sea.png", 1, 1, 1)

    def test_size_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            short = dest / "first-row.png"
            ff("-i", B, "-vf", "crop=1448:362:0:0:exact=1", "-frames:v", "1", short)
            with self.assertRaisesRegex(ValueError, "different cel size"):
                pair(A, 1, short, 2, dest/"pair.png", 4, 1)
            self.assertFalse((dest/"pair.png").exists())


if __name__ == "__main__":
    unittest.main()
