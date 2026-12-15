import unittest
from check_cut import edges, isolate, flat
from trace import validate


class CheckCut(unittest.TestCase):
    def test_edges_and_overlap(self):
        def area(values):
            return b''.join(bytes([v,v,v]) for v in values)
        self.assertEqual(edges(area([255,12,8,123,255,255,255,254,0,255]),5,100),(1,3))
        for row in [[255,255,255,255,255],[255,0,255,0,255],[0,0,0,255,255]]:
            with self.assertRaisesRegex(ValueError,'ambiguous'):
                edges(area(row),5,100)
        with self.assertRaisesRegex(ValueError,'bad flat'):
            flat(None,[8,8],120,[1,12,6,3,12,7,55])

    def test_accent_leak_or_missing(self):
        isolate('abc','axc',2)
        for other in ['abc','xab','axz','zbc','ab']:
            with self.assertRaises(ValueError):
                isolate('abc',other,2)

    def test_any_unregistered_picture_change(self):
        validate(['a','a','b'], ['a','a','b'])
        with self.assertRaisesRegex(ValueError, 'frames .*2'):
            validate(['a','x','b'], ['a','a','b'])
        with self.assertRaisesRegex(ValueError, 'count'):
            validate(['a','a'], ['a','a','b'])


if __name__ == "__main__":
    unittest.main()
