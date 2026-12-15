#!/usr/bin/env python3
"""Make a reference-only 2x2 guide from two intact, same-size RGBA cel rectangles."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from shoot import ff, integers, require
from stage import png


def pixels(path, x, y, w, h):
    raw = ff('-i', path, '-vf', f'format=rgba,crop={w}:{h}:{x}:{y}:exact=1',
             '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-')
    require(len(raw) == w*h*4, 'short RGBA read')
    return raw


def region(path, number, cols, rows):
    require(integers(number, cols, rows) and cols > 0 and rows > 0
            and 1 <= number <= cols*rows, 'invalid drawing or grid')
    path = path.resolve()
    _, width, height = png(path.parent, path.name, 6)
    require(width % cols == height % rows == 0, 'uneven grid')
    w, h = width//cols, height//rows
    return path, (number-1) % cols*w, (number-1)//cols*h, w, h


def pair(left, first, right, last, target, cols=2, rows=2):
    require(target.suffix.lower() == '.png' and not target.exists(), 'use a new PNG path')
    sources = [region(left, first, cols, rows), region(right, last, cols, rows)]
    w, h = sources[0][-2:]
    require(sources[1][-2:] == (w, h), 'different cel size')
    inputs, filters, evidence = [], [], []
    for i, (path, x, y, _, _) in enumerate(sources):
        inputs.extend(['-i', path])
        filters.append(f'[{i}:v]format=rgba,crop={w}:{h}:{x}:{y}:exact=1,split=2[a{i}][b{i}]')
        raw = pixels(path, x, y, w, h)
        require(any(raw[3::4]), 'empty cel')
        evidence.append(dict(source=path.name, xywh=[x,y,w,h],
                             rgba_sha256=hashlib.sha256(raw).hexdigest()))
    filters.append('[a0][a1][b0][b1]xstack=inputs=4:grid=2x2,format=rgba[out]')
    ff('-n', '-filter_complex_threads', '1', *inputs, '-filter_complex', ';'.join(filters),
       '-map', '[out]', '-frames:v', '1', target)
    for r in range(2):
        for c in range(2):
            proof = pixels(target, c*w, r*h, w, h)
            require(hashlib.sha256(proof).hexdigest() == evidence[c]['rgba_sha256'],
                    'reference pixels changed')
    return {'role': 'reference only', 'row_order': ['A','B','A','B'], 'cels': evidence}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('left', type=Path)
    cli.add_argument('first', type=int, help='one-based row-major cell number in left')
    cli.add_argument('right', type=Path)
    cli.add_argument('last', type=int, help='one-based row-major cell number in right')
    cli.add_argument('target', type=Path)
    cli.add_argument('--grid', nargs=2, type=int, default=(2,2), metavar=('COLS','ROWS'))
    args = cli.parse_args()
    try:
        log = pair(args.left, args.first, args.right, args.last, args.target, *args.grid)
        print(json.dumps(log, ensure_ascii=False, indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        cli.error(str(e))
