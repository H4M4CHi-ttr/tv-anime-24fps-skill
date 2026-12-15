"""Link the actual input files to captured ImageGen tool outputs. No image inference."""
import hashlib
import json
from pathlib import Path
import re

from shoot import require, unique


def asset(root, name):
    require(isinstance(name, str) and name and not Path(name).is_absolute(),
            'expected a relative asset path')
    p = (root / name).resolve()
    require(p.is_relative_to(root) and p.is_file(), f'expected local asset: {name}')
    return p


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def receipts(root, files, original_dir=None):
    """An independent original_dir must come from the generation run, not the cut."""
    root = Path(root).resolve()
    path = asset(root, 'origins.json')
    log = json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique)
    require(isinstance(log, dict) and set(log) == set(files),
            'origins.json must cover exactly the art files in this cut')
    if original_dir is not None:
        original_dir = Path(original_dir).resolve()
        require(original_dir.is_dir() and not original_dir.is_relative_to(root),
                'use an independent directory of original tool outputs')
    ids, digests = set(), set()
    for name, item in log.items():
        require(set(item) == {'generator', 'receipt', 'sha256'} and item['generator'] == 'ImageGen',
                f'{name}: expected ImageGen receipt')
        ref, digest = item['receipt'], item['sha256']
        require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*\.png', ref) and ref not in ids,
                f'{name}: repeated or invalid output name')
        require(re.fullmatch(r'[a-f0-9]{64}', digest) and digest not in digests,
                f'{name}: repeated or invalid SHA-256')
        ids.add(ref)
        digests.add(digest)
        source = asset(root, name)
        require(sha(source) == digest, f'{name}: source bytes differ from the recorded output')
        if original_dir is not None:
            raw = asset(original_dir, ref)
            require(not raw.samefile(source), f'{name}: expected a separate tool output')
            require(sha(raw) == digest, f'{name}: independent original does not match')
    return log


def artwork(doc):
    return {v[0] for k in ('sheets', 'plates') for v in doc[k].values()}
