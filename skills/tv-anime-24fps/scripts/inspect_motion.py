#!/usr/bin/env python3
"""Inspect knees, mouth ink or a fixed region of a 24p shot. Does not make frames."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess

from shoot import require, unique, ff, integers


def xy(joint):
    point = joint['x'], joint['y']
    require(all(type(n) in (int, float) and math.isfinite(n) for n in point), 'bad joint')
    return point


def flexion(leg, right=False):
    """Signed angle, screen y down. A straight knee is zero, negative suggests back bend."""
    (x, y), (i, j), (u, v) = map(xy, (leg['hip'], leg['knee'], leg['ankle']))
    a, b, c, d = i-x, j-y, u-i, v-j
    require(math.hypot(a, b) > 0 and math.hypot(c, d) > 0, 'zero-length segment')
    return math.degrees(math.atan2(a*d-b*c, a*c+b*d)) * (1 if right else -1)


def gait(doc, right=False):
    frames = doc.get('wide', doc.get('parts'))
    require(isinstance(frames, list) and frames, 'expected a wide shot with hips, knees and ankles')
    pins, rows = {}, []
    first = frames[0]['f']
    require(type(first) is int and first >= 1, 'expected a positive first frame number')
    for n, pose in enumerate(frames, first):
        require(type(pose['f']) is int and n == pose['f'] and len(pose['legs']) == 2,
                'expected consecutive frames, far then near leg')
        for side, leg in zip(('far', 'near'), pose['legs']):
            ankle = leg['ankle']
            pin = ankle.get('pin')
            if pin is not None:
                require(isinstance(pin, list) and len(pin) == 3 and isinstance(pin[0], str) and pin[0]
                        and all(type(v) in (int, float) and math.isfinite(v) for v in pin[1:]),
                        f'invalid support at {n}')
                key, x, y = pin
                require(pins.setdefault(key, (side, x, y)) == (side, x, y),
                        f'moved or reassigned support {key} at {n}')
            if 'gap' in ankle:
                gap = ankle['gap']
                require(type(gap) in (int, float) and math.isfinite(gap) and gap >= 0
                        and (not pin or gap == 0), f'invalid clearance at {n}')
            rows.append(dict(frame=n, leg=side, pin=pin[0] if pin else '',
                             hip_x=xy(leg['hip'])[0], hip_y=xy(leg['hip'])[1],
                             knee_x=xy(leg['knee'])[0], knee_y=xy(leg['knee'])[1],
                             ankle_x=xy(ankle)[0], ankle_y=xy(ankle)[1],
                             bend_deg=round(flexion(leg, right), 4),
                             design_gap_px=ankle.get('gap', '')))
    return rows


def guides(doc, first, last):
    """An anchor locates a search window only. Never use the guide as the measurement."""
    g = {}
    require(1 <= first < last, 'expected at least two frames')
    if 'mouth_windows' in doc:
        source = doc['mouth_windows']
    else:
        source = [[p['f'], p['f'], *p['marks']['mouth']] for p in doc['close']]
    for start, end, x, y in source:
        require(type(start) is int and type(end) is int and 1 <= start <= end, 'bad window range')
        require(all(type(v) in (int, float) and math.isfinite(v) for v in (x, y)), 'bad anchor')
        for f in range(max(first, start), min(end, last)+1):
            require(f not in g, f'overlapping windows at {f}')
            g[f] = round(x), round(y)
    require(set(g) == set(range(first, last+1)), 'guide does not cover requested interval')
    return g


def ink_bounds(pixels, width, height, threshold):
    """Keep dark regions fully inside the window; discard edge-connected nose/hair pixels."""
    require(width >= 3 and height >= 3 and len(pixels) == width*height, 'invalid ink window')
    require(0 < threshold <= 255, 'bad green threshold')
    dark = {divmod(i, width) for i, g in enumerate(pixels) if g < threshold}
    inside = []
    while dark:
        stack = [dark.pop()]
        component = []
        touches = False
        while stack:
            y, x = stack.pop()
            component.append((x, y))
            touches |= x in (0, width-1) or y in (0, height-1)
            for i in (x-1, x, x+1):
                for j in (y-1, y, y+1):
                    if (j, i) in dark:
                        dark.remove((j, i))
                        stack.append((j, i))
        if not touches:
            inside.extend(component)
    require(len(inside) > 3, 'mouth ink missing or clipped')
    xs, ys = zip(*inside)
    return min(xs), min(ys), max(xs), max(ys)


def chin_bottom(data, w, h, x, y):
    """Lowest sufficiently wide patch of lit skin. Calibrated to the shore example only."""
    require(x >= 29 and x+29 < w and y+12 < h and y >= 0, 'chin window outside image')
    bottom = min(h-1, y+85)
    for j in range(bottom, y+11, -1):
        hits = []
        for i in range(x-29, x+30):
            start = 3*(j*w+i)
            r, g, b = data[start:start+3]
            if r > 215 and g > 159 and b > 124 and r-g > 17 and g-b > 6:
                hits.append(i)
        if len(hits) >= 4:
            require(j < bottom and min(hits) > x-29 and max(hits) < x+29, 'clipped chin')
            return j
    raise ValueError('no lit chin found')


def dimensions(movie):
    info = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height,r_frame_rate,avg_frame_rate', '-of', 'json', movie]))
    stream = info['streams'][0]
    require(stream['r_frame_rate'] == stream['avg_frame_rate'] == '24/1', 'expected 24 fps')
    return stream


def patch_steps(pipe, size, first, last):
    """Mean absolute change per RGB channel. A still patch does not imply a held cel."""
    rows = []
    previous = pipe.read(size)
    require(len(previous) == size, 'missing first frame')
    for f in range(first+1, last+1):
        current = pipe.read(size)
        require(len(current) == size, f'short RGB read at frame {f}')
        delta = sum(abs(a-b) for a, b in zip(previous, current)) / size
        rows.append(dict(first=f-1, last=f, mean_abs_rgb=round(delta, 6)))
        previous = current
    require(not pipe.read(1), 'unexpected extra frame')
    return rows


def patch(movie, frames, region):
    """Read the same rectangle on every exposure, including holds. Never align or alter it."""
    first, last = frames
    x, y, w, h = region
    require(integers(first, last) and 1 <= first < last, 'expected at least two frames')
    require(integers(x, y, w, h) and min(x, y) >= 0 and min(w, h) > 0, 'invalid region')
    s = dimensions(movie)
    require(x+w <= s['width'] and y+h <= s['height'], 'region outside image')
    vf = f'trim=start_frame={first-1}:end_frame={last},format=rgb24,crop={w}:{h}:{x}:{y}:exact=1'
    args = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-map', '0:v:0',
            '-vf', vf, '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    with subprocess.Popen(args, stdout=subprocess.PIPE) as proc:
        rows = patch_steps(proc.stdout, 3*w*h, first, last)
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, args)
    worst = max(rows, key=lambda r: r['mean_abs_rgb'])
    return rows, dict(xywh=region, pairs=len(rows),
                      mean_abs_rgb=round(sum(r['mean_abs_rgb'] for r in rows)/len(rows), 6),
                      peak=worst)


def face(movie, anchors, green=161, chin=False, box=(25, 16, 25, 24)):
    """Only decode a region surrounding all guides. Passthrough keeps trim from adding holds."""
    stream = dimensions(movie)
    first, last = min(anchors), max(anchors)
    xs, ys = zip(*anchors.values())
    l, u, r, d = box
    require(min(box) >= 2, 'box margins must be positive')
    extra_x, extra_y = (31, 87) if chin else (0, 0)
    left = min(xs)-l-extra_x
    top = min(ys)-u
    right = max(xs)+r+extra_x
    bottom = max(ys)+d+extra_y
    left, top = max(0, left), max(0, top)
    right, bottom = min(stream['width']-1, right), min(stream['height']-1, bottom)
    require(left <= min(xs)-l and top <= min(ys)-u and right >= max(xs)+r and bottom >= max(ys)+d,
            'mouth window outside image')
    w, h = right-left+1, bottom-top+1
    vf = f'trim=start_frame={first-1}:end_frame={last},format=rgb24,crop={w}:{h}:{left}:{top}:exact=1'
    rgb = ff('-i', movie, '-map', '0:v:0', '-vf', vf, '-fps_mode', 'passthrough',
             '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-')
    size = 3*w*h
    require(len(rgb) == size*(last-first+1), 'unexpected frame count')
    rows = []
    for i, f in enumerate(range(first, last+1)):
        pic = rgb[i*size:(i+1)*size]
        cx, cy = anchors[f]
        x0, y0 = cx-left-l, cy-top-u
        gw, gh = l+r+1, u+d+1
        red_offsets = [3*(w*j+x0) for j in range(y0, y0+gh)]
        greens = b''.join(pic[o+1:o+3*gw:3] for o in red_offsets)
        try:
            a, b, e, g = ink_bounds(greens, gw, gh, green)
            x, y = cx-l+(a+e)/2, cy-u+(b+g)/2
            row = dict(frame=f, mouth_x=x, mouth_y=y, width=e-a+1, height=g-b+1, step_px='')
            if rows:
                row['step_px'] = round(math.hypot(x-rows[-1]['mouth_x'], y-rows[-1]['mouth_y']), 4)
            if chin:
                row['chin_y'] = top+chin_bottom(pic, w, h, round(x)-left, round(y)-top)
                row['chin_mouth_gap'] = row['chin_y']-y
        except ValueError as error:
            raise ValueError(f'frame {f}: {error}') from error
        rows.append(row)
    return rows


def series_summary(rows, fields):
    """Distinguish a smaller gesture from a more evenly spaced one."""
    points = [tuple(row[k] for k in fields) for row in rows]
    require(len(points) >= 2, 'too few samples')
    delta = [tuple(b-a for a, b in zip(i, j)) for i, j in zip(points, points[1:])]
    speeds = [math.hypot(*v) for v in delta]
    peak = max(speeds)
    k = speeds.index(peak)
    ys = [p[-1] for p in points]
    span = max(ys)-min(ys)
    ystep = max(abs(v[-1]) for v in delta)
    # Equal y need not mean a held image. Look for the stops with motion on both sides,
    # excluding reversals (e.g. the lowest point of a nod) and window boundaries.
    pauses = []
    start = 0
    while start < len(ys):
        after = start + 1
        while after < len(ys) and ys[after] == ys[start]:
            after += 1
        if start and after < len(ys) and after-start > 1:
            incoming = ys[start] - ys[start-1]
            outgoing = ys[after] - ys[start]
            if incoming * outgoing > 0:
                pauses.append(dict(first=rows[start]['frame'], last=rows[after-1]['frame'],
                                   incoming=incoming, outgoing=outgoing))
        start = after
    return dict(peak_step_px=round(peak, 4), pair=[rows[k]['frame'], rows[k+1]['frame']],
                unchanged_pairs=speeds.count(0), y_span_px=span, peak_y_step_px=ystep,
                same_direction_y_pauses=pauses,
                peak_y_fraction=round(ystep/span, 4) if span else None,
                peak_second_difference=round(max((math.dist(i, j) for i, j in zip(delta, delta[1:])),
                                                 default=0), 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    gp = commands.add_parser('gait', help='measure drawn joint axes, not pixels')
    gp.add_argument('source', type=Path)
    gp.add_argument('csv', type=Path)
    gp.add_argument('--right', action='store_true', help='character walks to screen right')
    fp = commands.add_parser('face', help='measure visible ink from a final movie')
    fp.add_argument('source', type=Path)
    fp.add_argument('movie', type=Path)
    fp.add_argument('csv', type=Path)
    fp.add_argument('--frames', type=int, nargs=2, required=True, metavar=('FIRST', 'LAST'))
    fp.add_argument('--box', type=int, nargs=4, default=(25, 16, 25, 24), metavar=('LEFT','UP','RIGHT','DOWN'))
    fp.add_argument('--green', type=int, default=161)
    fp.add_argument('--shore-chin', action='store_true', help='shore close-up only')
    pp = commands.add_parser('patch', help='measure change inside a fixed screen rectangle')
    pp.add_argument('movie', type=Path)
    pp.add_argument('csv', type=Path)
    pp.add_argument('--frames', type=int, nargs=2, required=True, metavar=('FIRST', 'LAST'))
    pp.add_argument('--region', type=int, nargs=4, required=True, metavar=('X', 'Y', 'W', 'H'))
    a = parser.parse_args()
    try:
        if a.action != 'patch':
            doc = json.loads(a.source.read_text(encoding='utf8'), object_pairs_hook=unique)
        if a.action == 'patch':
            rows, report = patch(a.movie, a.frames, a.region)
        elif a.action == 'gait':
            rows = gait(doc, a.right)
            supported = {r['frame'] for r in rows if r['pin']}
            report = dict(samples=len(rows), negative_bends=[(r['frame'], r['leg']) for r in rows
                                                             if r['bend_deg'] < -.01],
                          no_support_mark=sorted({r['frame'] for r in rows} - supported))
        else:
            rows = face(a.movie, guides(doc, *a.frames), a.green, a.shore_chin, a.box)
            report = dict(samples=len(rows), mouth=series_summary(rows, ('mouth_x','mouth_y')))
            if a.shore_chin:
                report['chin_y'] = series_summary(rows, ('chin_y',))
                report['chin_mouth_gap'] = series_summary(rows, ('chin_mouth_gap',))
        with a.csv.open('x', encoding='utf8', newline='') as stream:
            writer = csv.DictWriter(stream, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(json.dumps(report, indent=2))
    except (ValueError, TypeError, OSError, KeyError, IndexError, subprocess.CalledProcessError) as err:
        parser.error(str(err))


if __name__ == '__main__':
    main()
