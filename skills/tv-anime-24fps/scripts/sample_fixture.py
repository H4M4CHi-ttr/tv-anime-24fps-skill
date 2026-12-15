"""Ephemeral FFmpeg test signals for unit tests only. Never production art."""
from pathlib import Path
import json
import shutil

from origins import sha
from shoot import ff

TEMPLATE = Path(__file__).resolve().parents[1] / 'assets' / 'example' / 'stage.json'


def signal(root, name, graph):
    ff('-f', 'lavfi', '-i', graph, '-frames:v', '1', '-threads', '1', root/name)


def stage_inputs(root):
    shutil.copyfile(TEMPLATE, root/'stage.json')
    signal(root, 'plate.png', 'testsrc=s=320x180,format=rgb24')
    signal(root, 'sheet.png', 'testsrc2=s=400x100,format=rgba')
    signal(root, 'shade.png', 'color=c=black:s=60x8,format=rgba,pad=60:18:0:10:color=black@0')
    # Mock the schema only inside the temporary test directory.
    data = {p.name: dict(generator='ImageGen', receipt='test-signal-'+p.name, sha256=sha(p))
            for p in root.glob('*.png')}
    (root/'origins.json').write_text(json.dumps(data), encoding='utf-8')


def pair_inputs(root):
    signal(root, 'dip.png', 'testsrc=s=1448x1086,format=rgba')
    signal(root, 'lift.png', 'testsrc2=s=1448x1086,format=rgba')
    signal(root, 'sea.png', 'testsrc=s=320x180,format=rgb24')
