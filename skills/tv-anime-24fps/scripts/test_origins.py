"""Exercise claimed source vs. independently retained output using inert byte fixtures."""
import json
from pathlib import Path
import tempfile
import unittest

from origins import asset, receipts, sha
from shoot import unique
from trace import visible_hash


class VisibleTest(unittest.TestCase):
    def test_same_with_other_padding(self):
        empty, hidden = bytes(4), bytes([1, 3, 2, 0])
        a, b = bytes([2, 1, 0, 255]), bytes([3, 2, 1, 64])
        original = a + empty + b + empty + b + empty
        padded = empty*5 + hidden + a + hidden + b + hidden + empty*2 + b + empty*2
        self.assertEqual(visible_hash(original, 3), visible_hash(padded, 5))

    def test_position_within_drawing_and_alpha_count(self):
        a, b, gap = bytes([21, 34, 58, 255]), bytes([21, 34, 58, 254]), bytes(4)
        ref = visible_hash(a + gap + gap + a, 2)
        for sequence in (a + gap + a + gap, a + gap + gap + b, a + gap + gap*2):
            self.assertNotEqual(ref, visible_hash(sequence, 2))
        with self.assertRaisesRegex(ValueError, 'no visible'):
            visible_hash(gap*2, 2)


class SourceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.root = self.base / 'cut'
        self.raw = self.base / 'outputs'
        self.root.mkdir()
        self.raw.mkdir()
        self.source = self.root/'cel.png'
        self.output = self.raw/'output.png'
        for path in (self.source,self.output):
            path.write_bytes(b'original')
        self.info = {'generator':'ImageGen','receipt':self.output.name,'sha256':sha(self.output)}
        self.log = {self.source.name:self.info}

    def audit(self, external=True):
        (self.root/'origins.json').write_text(json.dumps(self.log), encoding='utf8')
        return receipts(self.root, [self.source.name], self.raw if external else None)

    def test_out_of_scope(self):
        for bad in [self.output.as_posix(), '../outputs/output.png', 'missing.png']:
            with self.assertRaises(ValueError):
                asset(self.root, bad)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            json.loads('{"cel.png": 1, "cel.png": 2}', object_pairs_hook=unique)

    def test_source_check(self):
        self.assertEqual(self.audit(), self.log)
        self.source.write_bytes(b'a different drawing')
        with self.assertRaisesRegex(ValueError,'bytes differ'):
            self.audit(False)
        self.info['sha256'] = sha(self.source)
        self.assertEqual(self.audit(False),self.log)
        with self.assertRaisesRegex(ValueError,'independent original'):
            self.audit()

    def test_missing_source_and_wrong_engine(self):
        self.info["generator"] = "procedural"
        with self.assertRaisesRegex(ValueError,'ImageGen'):
            self.audit()
        self.log.clear()
        with self.assertRaisesRegex(ValueError,'exactly'):
            self.audit()

    def test_no_self_attestation(self):
        self.assertEqual(self.audit(), self.log)
        with self.assertRaisesRegex(ValueError,'independent directory'):
            receipts(self.root,self.log,self.root)
        self.info['receipt'] = 'self.png'
        (self.raw/'self.png').hardlink_to(self.source)
        with self.assertRaisesRegex(ValueError,'separate'):
            self.audit()

    def test_receipt_reuse(self):
        extra = self.root/'other.png'
        extra.write_bytes(b'other file')
        self.log[extra.name] = dict(self.info, sha256=sha(extra))
        (self.root/'origins.json').write_text(json.dumps(self.log), encoding='utf8')
        with self.assertRaisesRegex(ValueError,'repeated'):
            receipts(self.root,self.log)


if __name__ == "__main__":
    unittest.main()
