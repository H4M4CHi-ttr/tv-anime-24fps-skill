import unittest

from inspect_join import candidate, np


@unittest.skipIf(np is None, 'requires NumPy')
class JoinTests(unittest.TestCase):
    def setUp(self):
        self.a = np.full((16, 20, 3), 250, np.uint8)
        self.a[:, (3, 15)] = 10
        self.b = self.a.copy()
        self.b[:, (3, 15)] = 250
        self.b[:, (4, 16)] = 10
        self.b[4:7, :9] = self.a[4:7, :9]
        self.b[9:12, 10:] = self.a[9:12, 10:]

    def test_separate_joins(self):
        for columns, y in [((0, 9), 5), ((10, 20), 10)]:
            result = candidate(self.a, self.b, columns, (2, 14), 7)
            self.assertEqual((result['row'], result['rms']), (y, 0))

    def test_missing_edge_and_limits(self):
        for cols, rows in [((7, 12), (1, 9)), ((0, 8), (0, 8)), ((0, 8), (1, 16))]:
            with self.assertRaises(ValueError):
                candidate(self.a, self.b, cols, rows, 6)
        with self.assertRaises(ValueError):
            candidate(self.a, self.b[1:], (1, 9), (2, 8), 6)

    def test_no_unsigned_wrap_or_blank_preference(self):
        self.b[:4] = 250
        result = candidate(self.a, self.b, (0, 9), (1, 14), 2)
        self.assertEqual(result['row'], 5)
        other = candidate(self.a, self.b, (0, 9), (9, 10), 9)
        self.assertGreater(other['rms'], 100)
