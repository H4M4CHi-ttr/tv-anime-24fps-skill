#!/usr/bin/env python3
"""Audit RGB differences and apparent face dimensions in one registered 24p shot.

Optional NumPy/SciPy. No registration, drawing, retiming or colour correction.
An exact repeat means the decoded full RGB raster is unchanged, not a cel ID.
"""
import argparse
import base64
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import zlib

from inspect_motion import dimensions
from shoot import require, unique, integers

try:
    import numpy as np
    from scipy import ndimage as ndi
except ImportError:
    np = ndi = None


def validate(c, width, height):
    expected = {'frames', 'region', 'skin', 'hair', 'crown', 'crown_rows', 'margin',
                'flat_range', 'threshold', 'min_pixels', 'min_coverage', 'wide_fraction',
                'size_fraction', 'near_fraction', 'compare'}
    require(isinstance(c, dict) and set(c) - {'skin_open', 'max_chin_y'} == expected,
            'wrong calibration fields')
    i, j = c['frames']
    require(integers(i, j) and 1 <= i < j, 'need at least two frames')
    x, y, w, h = c['region']
    require(integers(x, y, w, h) and min(x, y) >= 0 and min(w, h) > 0
            and x+w <= width and y+h <= height, 'region outside image')
    for key in ('skin', 'hair', 'crown'):
        a, b = c[key]
        require(len(a) == len(b) == 3 and integers(*a, *b)
                and all(0 <= lo <= hi <= 255 for lo, hi in zip(a, b)), f'bad {key} RGB box')
    require(any(c['skin'][1][k] < c['hair'][0][k] or c['hair'][1][k] < c['skin'][0][k]
                for k in range(3)), 'skin/hair boxes must be disjoint')
    opening = c.get('skin_open', 0)
    require(integers(opening) and 0 <= opening < min(w, h)/2, 'bad skin opening')
    limit = c.get('max_chin_y', y+h-1)
    require(integers(limit) and y <= limit < y+h, 'max_chin_y outside region')
    cols, rows = c['crown_rows']
    r = c['margin']
    require(integers(cols, rows, r, c['min_pixels']) and 1 <= cols <= w and 1 <= rows <= h
            and 1 <= r < min(w, h)/2 and 0 < c['min_pixels'] <= w*h, 'bad spatial limits')
    require(integers(c['flat_range'], c['threshold']) and 0 <= c['flat_range'] <= 255
            and 1 <= c['threshold'] <= 255, 'bad RGB thresholds')
    for key in ('min_coverage', 'wide_fraction', 'size_fraction', 'near_fraction'):
        require(type(c[key]) in (float, int) and 0 < c[key] <= 1, f'bad {key}')
    require(isinstance(c['compare'], list), 'compare must be a list')
    for a, b in c['compare']:
        require(integers(a, b) and i <= a < b <= j, 'reference pair outside shot')


def in_range(rgb, bounds):
    lo, hi = bounds
    mask = np.ones(rgb.shape[:2], bool)
    for channel, a, b in zip(rgb.transpose(2, 0, 1), lo, hi):
        mask &= (a <= channel) & (channel <= b)
    return mask


def largest(mask):
    labels, n = ndi.label(mask, np.ones((3, 3), bool))
    if not n:
        return mask
    return labels == (1 + np.bincount(labels.ravel())[1:].argmax())


def geometry(face, cap, c):
    """Projected lit-face box, and a robust horizontal band to skip loose tufts."""
    x, y, w, h = c['region']
    width, rows = c['crown_rows']
    hits = (cap.sum(axis=1) >= width).astype(np.int32)
    bands = np.flatnonzero(np.convolve(hits, np.ones(rows, np.int32), 'valid') == rows)
    fy, fx = np.where(face)
    g = dict(left=None, right=None, forehead=None, chin=None, crown=None,
             face_px=None, head_px=None, skin_area=int(fx.size))
    # A neck bridge may survive opening. Reject the geometry rather than
    # clipping the mask and reporting the cut-off as an invented chin.
    if (fx.size < c['min_pixels'] or fx.min() == 0 or fx.max() == w-1
            or fy.min() == 0 or fy.max() == h-1
            or y + fy.max() > c.get('max_chin_y', y+h-1)):
        return g
    g.update(left=x+int(fx.min()), right=x+int(fx.max()), forehead=y+int(fy.min()),
             chin=y+int(fy.max()), face_px=int(fx.max()-fx.min()+1))
    if bands.size and 0 < bands[0] < fy.min():
        g.update(crown=y+int(bands[0]), head_px=int(fy.max()-bands[0]+1))
    return g


def classify(rgb, c):
    skin = in_range(rgb, c['skin'])
    radius = c.get('skin_open', 0)
    if radius:
        # Remove a narrow bridge to the neck before choosing the face.
        size = 2*radius + 1
        inside = largest(ndi.minimum_filter(skin, size, mode='constant', cval=0))
        skin &= ndi.maximum_filter(inside, size, mode='constant', cval=0)
    else:
        skin = largest(skin)
    hair = in_range(rgb, c['hair'])
    geo = geometry(skin, in_range(rgb, c['crown']), c)
    # Exclude ink, antialiasing and shading boundaries on BOTH frames.
    low = ndi.minimum_filter(rgb, size=(3, 3, 1))
    high = ndi.maximum_filter(rgb, size=(3, 3, 1))
    flat = ((high - low) <= c['flat_range']).all(2)
    labels = np.zeros(skin.shape, np.uint8)
    for tag, mask in enumerate((skin, hair), 1):
        core = ndi.minimum_filter(mask, 2*c['margin']+1, mode='constant', cval=0)
        labels[core & flat] = tag
    # Bit 2 preserves the projected face mask even where the core is excluded.
    labels[skin] |= 4
    for tag, name in enumerate(('skin', 'hair'), 1):
        sel = (labels & 3) == tag
        med = np.median(rgb[sel], axis=0).tolist() if sel.any() else [None]*3
        geo.update({name+'_'+ch: val for ch, val in zip('rgb', med)})
    return labels, geo


def cluster(a, b, common, count, c):
    """Coverage uses the larger core to penalise a disappearing region."""
    n = int(common.sum())
    coverage = n / count if count else 0
    result = dict(px=n, coverage=round(coverage, 5), changed=None, fraction=None, median=None,
                  dr=None, dg=None, db=None, wide=None)
    if n < c['min_pixels'] or coverage < c['min_coverage']:
        return result
    delta = b[common].astype(np.int16) - a[common]
    step = np.abs(delta).max(1)
    changed = int((step >= c['threshold']).sum())
    ratio = changed / n
    dr, dg, db = np.median(delta, axis=0).tolist()
    result.update(changed=changed, fraction=round(ratio, 6), median=float(np.median(step)),
                  dr=dr, dg=dg, db=db, wide=ratio >= c['wide_fraction'])
    return result


def compare(a, b, c):
    result = {}
    for tag, name in enumerate(('skin', 'hair'), 1):
        am, bm = (a['mask'] & 3) == tag, (b['mask'] & 3) == tag
        data = cluster(a['rgb'], b['rgb'], am & bm, max(int(am.sum()), int(bm.sum())), c)
        result.update({f'{name}_{k}': v for k, v in data.items()})
    am, bm = (a['mask'] & 4) != 0, (b['mask'] & 4) != 0
    union = int((am | bm).sum())
    # A nearly overlapping silhouette prioritises a review. It cannot prove stillness.
    xor = None
    if union and a['geo']['face_px'] and b['geo']['face_px']:
        xor = float((am ^ bm).sum()) / union
    result['face_xor'] = round(xor, 6) if xor is not None else None
    result['near'] = xor <= c['near_fraction'] if xor is not None else None
    sizes = []
    for key in ('face_px', 'head_px'):
        u, v = a['geo'][key], b['geo'][key]
        ratio = v/u - 1 if u and v else None
        result[key + '_change'] = None if ratio is None else round(ratio, 6)
        if ratio is not None:
            sizes.append(abs(ratio))
    result['check_size'] = max(sizes) >= c['size_fraction'] if len(sizes) == 2 else None
    return result


def rebound(frames, c):
    """Check for a one-exposure colour jump on the SAME pixels in all three images."""
    row = {}
    for tag, name in enumerate(('skin', 'hair'), 1):
        masks = [(item['mask'] & 3) == tag for item in frames]
        common = masks[0] & masks[1] & masks[2]
        n = int(common.sum())
        row[name+'_px'] = n
        row[name+'_channel'] = row[name+'_out'] = row[name+'_back'] = row[name+'_pulse'] = None
        if n < c['min_pixels'] or n < c['min_coverage'] * max(m.sum() for m in masks):
            continue
        a, b, d = [item['rgb'][common].astype(np.int16) for item in frames]
        out, back = np.median(b-a, axis=0), np.median(d-b, axis=0)
        opposed = (out*back < 0) & (np.abs(out+back) <= c['threshold']/2)
        strength = np.where(opposed, np.minimum(np.abs(out), np.abs(back)), 0)
        k = int(np.argmax(strength))
        row[name+'_pulse'] = bool(strength[k] >= c['threshold'])
        if strength[k]:
            row[name+'_channel'] = 'RGB'[k]
            row[name+'_out'], row[name+'_back'] = float(out[k]), float(back[k])
    return row


def frames(movie, c, width, height):
    start, end = c['frames']
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-noautorotate', '-i', movie,
           '-map', '0:v:0', '-vf', f'trim=start_frame={start-1}:end_frame={end},format=rgb24',
           '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
        for f in range(start, end+1):
            data = p.stdout.read(3*width*height)
            require(len(data) == 3*width*height, f'missing or truncated frame {f}')
            yield f, np.frombuffer(data, np.uint8).reshape(height, width, 3)
        require(not p.stdout.read(1), 'unexpected extra frame')
        if p.wait():
            raise subprocess.CalledProcessError(p.returncode, cmd)


def audit(stream, c, assets=None):
    x, y, w, h = c['region']
    samples, sequence, numbers = {}, [], []
    for f, image in stream:
        key = hashlib.sha256(image).hexdigest()
        if key not in samples:
            rgb = image[y:y+h, x:x+w].copy()
            mask, geo = classify(rgb, c)
            k = None
            if assets is not None:
                raw = rgb.tobytes() + mask.tobytes()
                k = hashlib.sha256(raw).hexdigest()
                if k not in assets:
                    assets[k] = base64.b64encode(zlib.compress(raw, 4)).decode('ascii')
            samples[key] = dict(rgb=rgb, mask=mask, geo=geo, asset=k, id=len(samples)+1)
        row = samples[key]
        numbers.append(dict(frame=f, picture=row['id'], rgb_sha256=key, **row['geo']))
        sequence.append(row)
    first, last = c['frames']
    require([r['frame'] for r in numbers] == list(range(first, last+1)), 'wrong frame sequence')
    def inspect(i, j):
        lhs, rhs = sequence[i-first], sequence[j-first]
        return dict(a=i, b=j, same=lhs is rhs, **compare(lhs, rhs, c))
    pairs = [inspect(i, i+1) for i in range(first, last)]
    extra = [inspect(i, j) for i, j in c['compare']]
    changes = [first] + [p['b'] for p in pairs if not p['same']]
    triples = [dict(a=i, b=j, c=k, **rebound([sequence[t-first] for t in (i, j, k)], c))
               for i, j, k in zip(changes, changes[1:], changes[2:])]
    return dict(frames=numbers, pairs=pairs, refs=extra, triples=triples,
                keys=[item['asset'] for item in samples.values()])


def summary(rows):
    moving = [r for r in rows if not r['same']]
    stats = dict(neighbors=len(rows), identical=len(rows)-len(moving), changes=len(moving))
    for kind in ('skin', 'hair'):
        valid = [r for r in moving if r[kind + '_wide'] is not None]
        vals = [r[kind + '_fraction'] for r in valid]
        stats[kind] = dict(valid=len(valid), unmeasured=len(moving)-len(valid),
                           wide=sum(r[kind + '_wide'] for r in valid),
                           median=round(float(np.median(vals)), 6) if valid else None,
                           peak=max(vals, default=None))
    stats.update(check_size=sum(r['check_size'] is True for r in moving),
                 size_unknown=sum(r['check_size'] is None for r in moving))
    near = [r for r in moving if r['near']]
    comparable = [r for r in near if None not in (r['skin_wide'], r['hair_wide'])]
    stats['near'] = dict(total=len(near), valid=len(comparable),
                         unknown_shape=sum(r['near'] is None for r in moving),
                         flagged=sum(r['skin_wide'] or r['hair_wide'] for r in comparable),
                         size_checks=sum(r['check_size'] is True for r in near))
    return stats


def save_table(path, rows):
    if not rows:
        return
    with path.open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run(config, movies, output, html=True):
    require(np is not None, 'pair inspection requires NumPy and SciPy')
    c = json.loads(config.read_text(encoding='utf-8'), object_pairs_hook=unique)
    sizes = []
    for _, movie in movies:
        meta = dimensions(movie)
        sizes.append((meta['width'], meta['height']))
        validate(c, *sizes[-1])
    require(len(set(sizes)) == 1, 'use a common delivery size')
    output.mkdir(parents=True, exist_ok=False)
    assets = {} if html else None
    reports, details = [], []
    for i, (label, movie) in enumerate(movies, 1):
        digest = hashlib.sha256()
        with movie.open('rb') as f:
            for data in iter(lambda: f.read(1 << 20), b''):
                digest.update(data)
        result = audit(frames(movie, c, *sizes[0]), c, assets)
        key = f'v{i:02d}'
        for table in ('frames', 'pairs', 'refs', 'triples'):
            save_table(output / f'{key}-{table}.csv', result[table])
        stats = dict(label=label, id=key, sha256=digest.hexdigest(),
                     pictures=len(result['keys']), **summary(result['pairs']))
        reports.append(stats)
        details.append(dict(info=stats, **result))
    meta = dict(size=sizes[0], calibration=c, versions=reports)
    (output / 'summary.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2)+'\n',
                                         encoding='utf-8')
    if html:
        template = Path(__file__).resolve().parent.parent / 'assets' / 'inspect-pairs.html'
        text = template.read_text(encoding='utf-8')
        payload = json.dumps(dict(c=c, shots=details, assets=assets), separators=(',', ':'))
        require(text.count('__PAIR_DATA__') == 1, 'invalid report template')
        # Labels come from the caller, and must not terminate the JSON script element.
        text = text.replace('__PAIR_DATA__', payload.replace('<', r'\u003c'))
        (output / 'index.html').write_text(text, encoding='utf-8')
    return reports


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('config', type=Path)
    p.add_argument('movie', type=Path)
    p.add_argument('output', type=Path, help='a fresh directory')
    p.add_argument('--label', default='A')
    p.add_argument('--also', action='append', nargs=2, default=[], metavar=('LABEL', 'MOVIE'))
    p.add_argument('--no-html', action='store_true', help='CSV + summary only')
    a = p.parse_args()
    try:
        movies = [(a.label, a.movie)] + [(label, Path(s)) for label, s in a.also]
        result = run(a.config, movies, a.output, not a.no_html)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, TypeError, OSError, KeyError, IndexError, subprocess.CalledProcessError) as err:
        p.error(str(err))


if __name__ == '__main__':
    main()
