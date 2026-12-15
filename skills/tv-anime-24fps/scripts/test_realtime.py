"""The viewer can be used locally. Check its input clock and embedded bytes."""
import base64
import hashlib
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

import realtime
from shoot import ff


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.html = self.base/'review.html'

    def sample(self, rate=24):
        out = self.base/'sample.mp4'
        ff('-f', 'lavfi', '-i', f'testsrc2=s=32x32:r={rate}', '-frames:v', '5',
           '-c:v', 'libx264', '-pix_fmt', 'yuv420p', out)
        return out

    @unittest.skipUnless(shutil.which('ffprobe'), 'no ffprobe')
    def test_source_and_timeline(self):
        mp4 = self.sample()
        self.assertEqual(realtime.check_timeline(mp4), 5)
        realtime.build(mp4, self.html)
        page = self.html.read_text(encoding='utf-8')
        payload = re.search(r'data:video/mp4;base64,([^"]+)', page)[1]
        self.assertEqual(base64.b64decode(payload, validate=True), mp4.read_bytes())
        self.assertIn(hashlib.sha256(mp4.read_bytes()).hexdigest(), page)
        with self.assertRaises(FileExistsError):
            realtime.build(mp4, self.html)

    @unittest.skipUnless(shutil.which('ffprobe'), 'no ffprobe')
    def test_refuse_non_24(self):
        with self.assertRaises(ValueError):
            realtime.build(self.sample(25), self.html)
        self.assertFalse(self.html.exists())

    def test_without_ffprobe(self):
        mp4 = self.sample()
        with patch('realtime.shutil.which', return_value=None):
            self.assertIsNone(realtime.check_timeline(mp4))
            realtime.build(mp4, self.html)
        self.assertIn('checkedFrames=null', self.html.read_text(encoding='utf-8'))
