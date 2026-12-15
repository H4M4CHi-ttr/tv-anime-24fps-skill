#!/usr/bin/env python3
"""Measure the ink inside a frontal jaw, and one optional hair reflection.

Seeds are search windows, not measured coordinates. For a short fixed-camera 24p
shot with continuous dark outlines and an unobstructed, nearly level jaw.
"""
import argparse
import csv
from pathlib import Path
import subprocess

from inspect_motion import dimensions
from inspect_pairs import frames, in_range, ndi, np, save_table
from shoot import require


def read_seeds(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        rows = csv.reader(f)
        require(next(rows, []) == ['frame', 'x', 'y'], 'expected frame,x,y')
        seeds = {}
        for row in rows:
            num, x, y = map(int, row)
            require(num > 0 and num not in seeds, 'frame numbers must be unique and positive')
            seeds[num] = (x, y)
    require(seeds, 'at least one seed required')
    return seeds


def window(box, width, height):
    x, y, w, h = box
    require(x >= 0 and y >= 0 and min(w, h) > 0 and x+w <= width and y+h <= height,
            'box outside picture')
    return np.s_[y:y+h, x:x+w]


def jaw(ink, seed, radius, depths):
    """Find the lowest first-hit ink facing the interior, then measure horizontal chords."""
    x, y = seed
    h, w = ink.shape
    out = dict(status='no_tip', tip_x=None, tip_y=None)
    for d in depths:
        out.update({f'width_{d}': None, f'mid_{d}': None})
    if x-radius < 0 or y-radius < 0 or x+radius >= w or y+radius >= h:
        return dict(out, status='window_clipped')
    area = ink[y-radius:y+radius+1, x-radius:x+radius+1]
    if not area.any(axis=0).all() or area[0].any():
        return out
    first = area.argmax(axis=0)
    bottom = int(first.max())
    peak = np.flatnonzero(first >= bottom-1)
    # An extremum against a border or two separated dips is not a located tip.
    if (bottom >= 2*radius or peak[0] == 0 or peak[-1] == 2*radius
            or np.diff(peak).max(initial=0) > 2):
        return dict(out, status='ambiguous_tip')
    tx = x-radius + float(peak[0]+peak[-1])/2
    ty = y-radius + bottom
    k = round(tx)
    previous = 0
    chords = {}
    for d in depths:
        if ty-d < 0 or ink[ty-d, k]:
            return dict(out, status='blocked_midline')
        row = ink[ty-d]
        left = np.flatnonzero(row[:k])
        right = np.flatnonzero(row[k+1:])
        if not len(left) or not len(right):
            return dict(out, status='open_contour')
        a, b = int(left[-1]), k+1+int(right[0])
        if a == 0 or b == w-1 or b-a < previous:
            return dict(out, status='check_contour')
        previous = b-a
        chords.update({f'width_{d}': b-a, f'mid_{d}': (a+b)/2})
    return dict(out, status='located', tip_x=tx, tip_y=ty, **chords)


def glint(rgb, ink, box, color, tol):
    x, y, w, h = box
    part = rgb[window(box, *ink.shape[::-1])]
    lo, hi = [np.array(color, dtype=int)+a for a in (-tol, tol)]
    labels, n = ndi.label(in_range(part, [lo.clip(0, 255).tolist(), hi.clip(0, 255).tolist()]),
                          np.ones((3, 3), bool))
    result = dict(spots=n, spot_px=None, spot_x=None, spot_y=None, clearance=None)
    if not n:
        return result
    counts = np.bincount(labels.ravel())[1:]
    if (counts == counts.max()).sum() != 1:
        return result
    yy, xx = np.where(labels == 1 + counts.argmax())
    if 0 in (yy.min(), xx.min()) or yy.max() == h-1 or xx.max() == w-1:
        return result
    gap = None
    if ink.any():
        gap = round(float(ndi.distance_transform_edt(~ink)[yy+y, xx+x].min()), 2)
    return dict(result, spot_px=len(xx), spot_x=round(float(xx.mean())+x, 2),
                spot_y=round(float(yy.mean())+y, 2), clearance=gap)


def cheek(ink, x, y, skip):
    """Find the two inner edges outside the central strip containing nose and mouth."""
    h, w = ink.shape
    if x is None or y is None or not 0 <= y < h:
        return (None,)*3
    k = round(x)
    if k-skip < 1 or k+skip >= w-1:
        return (None,)*3
    row = ink[y]
    if row[k-skip] or row[k+skip]:
        return (None,)*3
    left = np.flatnonzero(row[:k-skip])
    right = np.flatnonzero(row[k+skip+1:])
    if not left.size or not right.size:
        return (None,)*3
    a, b = int(left[-1]), k+skip+1+int(right[0])
    if a == 0 or b == w-1:
        return (None,)*3
    return a, b, b-a


def measure(image, seed, a):
    ink = image.max(axis=2) < a.ink
    row = jaw(ink, seed, a.radius, a.depths)
    for ref, levels in [('row', a.cheek_rows), ('depth', a.cheek_depths)]:
        for v in levels:
            y = v if ref == 'row' else None if row['tip_y'] is None else row['tip_y']-v
            prefix = f'cheek_{ref}_{v}_'
            edges = cheek(ink, row['tip_x'], y, a.inner_skip)
            row.update({prefix+k: value for k, value in zip(('left', 'right', 'width'), edges)})
    if a.crown:
        ys, _ = np.nonzero(ink[window(a.crown, *ink.shape[::-1])])
        row.update(crown_y=None, head_px=None)
        if len(ys) and 0 < ys.min() < a.crown[3]-1:
            top = a.crown[1] + int(ys.min())
            row['crown_y'] = top
            if row['tip_y'] is not None and top < row['tip_y']:
                row['head_px'] = row['tip_y']-top+1
    if a.glint:
        row.update(glint(image, ink, a.glint, a.color, a.tolerance))
        row.update(dx_tip=None, dy_crown=None)
        if row['spot_px']:
            if row['tip_x'] is not None:
                row['dx_tip'] = round(row['spot_x']-row['tip_x'], 2)
            if row.get('crown_y') is not None:
                row['dy_crown'] = round(row['spot_y']-row['crown_y'], 2)
    return row


def run(a):
    require(np is not None, 'requires NumPy and SciPy')
    require(1 <= a.ink <= 255 and a.radius >= 3, 'bad ink or search radius')
    require(a.depths == sorted(set(a.depths)) and min(a.depths) > 0,
            'depths must be increasing positive integers')
    require(all(v >= 0 for v in a.cheek_rows) and all(v > 0 for v in a.cheek_depths)
            and all(len(v) == len(set(v)) for v in (a.cheek_depths, a.cheek_rows)),
            'expected unique, nonnegative cheek rows and unique, positive cheek depths')
    require((not (a.cheek_rows or a.cheek_depths) and a.inner_skip is None) or
            (a.inner_skip is not None and a.inner_skip > 0 and (a.cheek_rows or a.cheek_depths)),
            'supply cheek levels and a positive --inner-skip together')
    require(bool(a.color) == bool(a.glint) and 0 <= a.tolerance <= 255
            and all(0 <= k <= 255 for k in (a.color or [])), 'need both a glint ROI and RGB')
    seeds = read_seeds(a.seeds)
    info = dimensions(a.movie)
    require(all(y < info['height'] for y in a.cheek_rows+a.cheek_depths)
            and (a.inner_skip is None or a.inner_skip*2+3 < info['width']),
            'cheek search exceeds picture')
    config = dict(frames=[min(seeds), max(seeds)])
    rows = []
    for f, pic in frames(a.movie, config, info['width'], info['height']):
        if f in seeds:
            rows.append(dict(frame=f, **measure(pic, seeds[f], a)))
    save_table(a.output, rows)
    print(f"{len(rows)} samples, {sum(r['status'] != 'located' for r in rows)} jaws unmeasured")
    unknown = sum(v is None for r in rows for k, v in r.items()
                  if k.startswith('cheek_') and k.endswith('_width'))
    if unknown:
        print(f"{unknown} cheek sections unmeasured")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('movie', type=Path)
    p.add_argument('seeds', type=Path, help='CSV frame,x,y (1-based frame, 0-based pixels)')
    p.add_argument('output', type=Path)
    p.add_argument('--ink', type=int, default=100, help='ink when max(R,G,B) is below this')
    p.add_argument('--radius', type=int, default=26)
    p.add_argument('--depths', type=int, nargs='+', default=[6, 16, 32, 46])
    p.add_argument('--cheek-rows', type=int, nargs='+', default=[], help='absolute image rows')
    p.add_argument('--cheek-depths', type=int, nargs='+', default=[], help='pixels above chin')
    p.add_argument('--inner-skip', type=int, help='half-width to exclude nose and mouth')
    p.add_argument('--crown', type=int, nargs=4, metavar=('X', 'Y', 'W', 'H'))
    p.add_argument('--glint', type=int, nargs=4, metavar=('X', 'Y', 'W', 'H'))
    p.add_argument('--color', type=int, nargs=3, metavar=('R', 'G', 'B'))
    p.add_argument('--tolerance', type=int, default=28)
    try:
        run(p.parse_args())
    except (ValueError, TypeError, OSError, KeyError, IndexError, subprocess.CalledProcessError) as err:
        p.error(str(err))


if __name__ == '__main__':
    main()
