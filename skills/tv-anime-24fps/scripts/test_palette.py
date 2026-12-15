"""Small RGB byte arrays test colour transfer. No drawing fixtures."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('g++'), 'optional C++17 compiler not installed')
class GuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name)
        cls.bin = base/'palette'
        cls.source, cls.target = base/'base.txt', base/'target.txt'
        cls.source.write_text('45 44 68\n')
        cls.target.write_text('41 40 65\n')
        subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-O2',
                        Path(__file__).with_name('palette.cpp'), '-o', cls.bin], check=True)

    def apply(self, pixels, *options, code=0):
        p = subprocess.run([self.bin,'7','7', self.source, self.target, *options],
                           input=b''.join(map(bytes, pixels)), capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr)
        if not code:
            self.assertEqual(len(p.stdout), 147)
        return p.stdout[72:75]

    def test_neutral_ink_close_to_navy(self):
        a = [(45,44,68)]*49
        a[24] = (42,42,42)
        self.assertNotEqual(self.apply(a), bytes(a[24]))
        self.assertEqual(self.apply(a, '--ink-limit', '55'), bytes(a[24]))

    def test_support(self):
        a = [(220,207,200)]*49
        a[24] = (44,45,67)
        self.assertEqual(self.apply(a, '--ink-limit', '55'), bytes(a[24]))
        for j in [8,9,15,16]:
            a[j] = (45,44,68)
        self.assertEqual(self.apply(a, '--ink-limit', '55'), bytes([40,41,64]))
        self.assertEqual(self.apply([(44,45,67)]*49, '--ink-limit', '55'), bytes([41,40,65]))

    def test_bad_settings_and_truncated_input(self):
        a = [(45,44,68)]*49
        for args in [('--ink-limit','55x'),('--ink-limit','-1'),('--other','55')]:
            self.apply(a, *args, code=2)
        self.apply(a, '--ink-limit', '65', code=3)
        self.apply(a[:-1], '--ink-limit', '55', code=4)

    def tones(self, values, code=0):
        # Two swatches of the same iris, measured inside a verified crop.
        old = self.source, self.target
        self.source = self.bin.parent/'dark-and-light.txt'
        self.target = self.bin.parent/'matching.txt'
        self.source.write_text('145 75 55\n235 155 135\n')
        self.target.write_text('125 55 35\n215 135 115\n')
        try:
            return self.apply(values, '--tones', '100', code=code)
        finally:
            self.source, self.target = old

    def test_iris_midtones_and_boundaries(self):
        # A saturated midtone may be outside the radius of either swatch.
        for tone in [(145,75,55), (190,115,95), (235,155,135)]:
            values = [(245,245,245)]*49
            values[24] = tone
            self.assertEqual(self.tones(values), bytes(k-20 for k in tone))

    def test_eye_white_ink_and_skin_survive(self):
        for tone in [(241,241,241), (0,0,0), (99,40,31), (211,182,166), (254,220,202)]:
            values = [(255,255,255)]*49
            values[24] = tone
            self.assertEqual(self.tones(values), bytes(tone))

    def test_iris_requires_two_swatches_and_clear_border(self):
        self.apply([(0,0,0)]*49, '--tones', '5', code=3)
        a = [(255,255,255)]*49
        a[0] = (190,115,95)
        self.tones(a, code=5)
