"""Small RGB buffers for the optional exposure helper."""
import unittest
import glint as g


@unittest.skipIf(g.np is None, 'needs NumPy and SciPy')
class GlintTest(unittest.TestCase):
    def setUp(self):
        self.src = g.np.zeros((7, 6, 3), g.np.uint8)
        self.src[2, 1:4] = [[179, 180, 210], [180, 180, 210], [181, 180, 210]]
        self.src[3, 4] = [180, 180, 210]  # diagonal, not connected
        self.low, self.high = [179, 178, 200], [190, 184, 220]
        self.light = g.Glint.pick(self.src, (2, 2), self.low, self.high, pixels=3)
        self.flat = [60, 90, 110]
        self.base = g.np.zeros((15, 20, 3), g.np.uint8)
        self.base[1:-1] = self.flat

    def expose(self, center):
        return self.light.expose(self.base, center, self.flat, tolerance=5, margin=2)

    def test_integer_pass_and_immutable_plate(self):
        ref = self.base.copy()
        a, doc = self.expose((6, 4))
        b, doc2 = self.expose((7, 7))
        self.assertEqual(doc['flat_clearance'], 4)
        self.assertEqual(doc['footprint_sha256'], doc2['footprint_sha256'])
        self.assertNotEqual(doc['rgb_sha256'], doc2['rgb_sha256'])
        self.assertEqual(int((a != ref).any(axis=2).sum()), 3)
        self.assertTrue((a[4, 5:8] == self.src[2, 1:4]).all())
        self.assertTrue((b[7, 6:9] == a[4, 5:8]).all())
        self.assertTrue((ref == self.base).all())

    def test_rejects_clipping_contact_and_wrong_region(self):
        self.base[6, 10] = [0, 0, 0]
        for point in [(8, 6), (7, 6), (6, 2), (18, 5), (8.5, 6), (True, 7), (-5, 8)]:
            with self.subTest(point=point), self.assertRaises(ValueError):
                self.expose(point)
        for seed, n in [((0, 0), 3), ((2, 2), 4), ((7, 3), 3)]:
            with self.assertRaises(ValueError):
                g.Glint.pick(self.src, seed, self.low, self.high, pixels=n)
