#!/usr/bin/env python3
"""Inspect separation of two dark contours in a small, hand-checked region."""
import argparse
import csv
from pathlib import Path
import subprocess

from inspect_jaw import window
from inspect_motion import dimensions
from inspect_pairs import frames, ndi, np, save_table
from shoot import require

HEADER = 'frame,x,y,w,h,ax,ay,bx,by'.split(',')


def read_boxes(path):
    boxes = {}
    with path.open(encoding='utf-8-sig', newline='') as fp:
        rows = csv.reader(fp)
        require(next(rows, []) == HEADER, 'expected ' + ','.join(HEADER))
        for row in rows:
            f, x, y, w, h, ax, ay, bx, by = map(int, row)
            require(f > 0 and f not in boxes, 'use one row per positive frame number')
            require((ax, ay) != (bx, by) and
                    all(x < i < x+w-1 and y < j < y+h-1 for i, j in ((ax, ay), (bx, by))),
                    f'frame {f}: use two distinct interior points')
            boxes[f] = (x, y, w, h, ax, ay, bx, by)
    require(boxes, 'no windows')
    return boxes


def gap(image, box, threshold):
    x, y, w, h, ax, ay, bx, by = box
    roi = image[window((x, y, w, h), *image.shape[:2][::-1])]
    labels, _ = ndi.label(roi.max(2) < threshold, np.ones((3, 3), bool))
    a, b = labels[ay-y, ax-x], labels[by-y, bx-x]
    row = dict(status='no_ink', distance=None, x1=None, y1=None, x2=None, y2=None)
    if not a or not b:
        return row
    if a == b:
        # Check where the paths meet visually. A third line could connect them.
        return dict(row, status='joined', distance=0)
    distance, indices = ndi.distance_transform_edt(labels != a, return_indices=True)
    target = np.where(labels == b, distance, np.inf)
    j, i = np.unravel_index(target.argmin(), target.shape)
    v, u = indices[:, j, i]
    if min(u, i, w-u-1, w-i-1, v, j, h-v-1, h-j-1) == 0:
        return dict(row, status='check_border')
    return dict(row, status='apart', distance=round(float(distance[j, i]), 2),
                x1=x+int(u), y1=y+int(v), x2=x+int(i), y2=y+int(j))


def run(args):
    require(np is not None, 'requires NumPy and SciPy')
    require(1 <= args.ink <= 255, 'invalid threshold')
    boxes = read_boxes(args.boxes)
    info = dimensions(args.movie)
    config = dict(frames=[min(boxes), max(boxes)])
    rows = [dict(frame=f, **gap(rgb, boxes[f], args.ink))
            for f, rgb in frames(args.movie, config, info['width'], info['height']) if f in boxes]
    save_table(args.output, rows)
    print(f"{len(rows)} frames, {sum(r['distance'] is None for r in rows)} unmeasured")


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('movie', type=Path)
    p.add_argument('boxes', type=Path, help=','.join(HEADER))
    p.add_argument('output', type=Path)
    p.add_argument('--ink', type=int, default=100)
    try:
        run(p.parse_args())
    except (OSError, IndexError, KeyError, TypeError, ValueError, subprocess.CalledProcessError) as e:
        p.error(str(e))
