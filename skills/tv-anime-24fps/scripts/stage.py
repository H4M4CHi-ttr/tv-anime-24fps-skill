#!/usr/bin/env python3
"""Expose intact ImageGen cels at integer offsets, one fixed camera per shot."""
import argparse
import csv
import json
from pathlib import Path
import re
import struct
import subprocess
import wave

from origins import artwork, asset, receipts
from rush import timeline
from shoot import ff, integers, require, encode, unique, verify


def png(root, name, kind):
    path = asset(root, name)
    with path.open('rb') as f:
        data = f.read(26)
    require(data[:8] == b'\x89PNG\r\n\x1a\n' and data[12:16] == b'IHDR'
            and data[24:26] == bytes([8, kind]), f"check PNG color type: {path}")
    return path, *struct.unpack('>II', data[16:24])


def read_stage(path, originals=None):
    doc = json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique)
    cells = layout(path.parent, doc)
    sources = receipts(path.parent, artwork(doc), originals)
    ids, notes = validate_order(doc)
    require(set(ids) == set(cells), 'unused exposure ID')
    used = {cel['source'][0] for cel in doc['cels'].values()}
    if 'ground' in doc:
        require(any('shade' in c for c in doc['cels'].values()), 'unused ground')
        used.add(doc['ground']['sheet'])
    require(used == set(doc['sheets']), 'unused cel sheet')
    require({c['plate'] for c in doc['cels'].values()} == set(doc['plates']), 'unused background')
    return doc, sources, cells, ids, notes


def validate_order(doc):
    ids, notes = timeline(doc)
    seen = set()
    for key in ids:
        parent = doc['cels'][key].get('repeat_of')
        if parent:
            require(parent in seen, f'{key}: repeat before original')
        seen.add(key)
    for a, b in zip(ids, ids[1:]):
        if a != b:
            require(doc['cels'][a]['source'] != doc['cels'][b]['source'],
                    'a held drawing must not move between frames')
    return ids, notes


def rectangles(label, rects, width, height):
    """Unscaled rectangles in the original sheet, in reading order."""
    checked = []
    for x, y, w, h in rects:
        require(integers(x, y, w, h) and w > 0 and h > 0
                and 0 <= x <= width-w and 0 <= y <= height-h, f'{label}: invalid drawing area')
        for a, b, c, d in checked:
            require(x+w <= a or a+c <= x or y+h <= b or b+d <= y,
                    f'{label}: drawing areas overlap')
        checked.append((x, y, w, h))
    require(checked, f'{label}: no drawings')
    return checked


def layout(root, doc):
    required = {'size', 'fps', 'frames', 'plates', 'sheets', 'cels', 'exposures'}
    require(required <= doc.keys() <= required | {'audio', 'credit', 'ground'}, 'unknown or missing stage fields')
    w, h = doc['size']
    require(integers(w, h, doc['fps'], doc['frames']) and w > 0 and h > 0
            and not (w % 2 or h % 2) and doc['fps'] == 24 and doc['frames'] > 0, 'invalid size/time')
    plates, sheets, cells, marks = {}, {}, {}, {}
    for key, spec in doc['plates'].items():
        require(len(spec) in (3,5), 'invalid background fields')
        file, x, y, pw, ph = spec if len(spec) == 5 else [*spec, w, h]
        p, iw, ih = png(root, file, 2)
        require(integers(x, y, pw, ph) and min(pw, ph) > 0
                and 0 <= x <= iw-pw and 0 <= y <= ih-ph, 'bad plate crop')
        require(pw*h == ph*w, 'camera and delivery aspect ratios must match')
        plates[key] = p, x, y, pw, ph
    for key, spec in doc['sheets'].items():
        require(re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', key), 'invalid sheet ID')
        require(len(spec) in (2,3), 'invalid sheet fields')
        file = spec[0]
        p, pw, ph = png(root, file, 6)
        require(p not in {s[0] for s in sheets.values()}, 'use a single layout per sheet')
        if len(spec) == 2:
            regions = rectangles(key, spec[1], pw, ph)
        else:
            _, cols, rows = spec
            require(integers(cols, rows) and min(cols, rows) > 0 and not (pw % cols or ph % rows),
                    'sheet must divide into equal cells')
            cw, ch = pw//cols, ph//rows
            regions = [(c*cw, r*ch, cw, ch) for r in range(rows) for c in range(cols)]
        sheets[key] = p, regions
    if 'ground' in doc:
        opt = doc['ground']
        require(set(opt) == {'sheet','opacity'} and opt['sheet'] in sheets
                and integers(opt['opacity']) and 0 < opt['opacity'] <= 100,
                'ground requires a separate cel sheet and constant opacity in percent')
    used = {}
    for key, spec in doc['cels'].items():
        require(re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', key), 'invalid cel ID')
        keys = {'plate', 'source', 'at', 'pins'}
        require(keys <= spec.keys() <= keys | {'repeat_of','shade'}, f'{key}: unexpected fields')
        sid, num = spec['source']
        require(sid != doc.get('ground', {}).get('sheet'), 'ground cannot replace a figure')
        p, regions = sheets[sid]
        require(integers(num) and 1 <= num <= len(regions), f'{key}: invalid drawing number')
        if 'repeat_of' in spec:
            base = spec['repeat_of']
            require(isinstance(base, str) and base in doc['cels'] and base != key
                    and 'repeat_of' not in doc['cels'][base]
                    and doc['cels'][base]['source'] == spec['source'], f'{key}: invalid repeat')
        else:
            require((sid, num) not in used, f'{key}: reused cel must declare repeat_of')
            used[sid, num] = key
        sx, sy, cw, ch = regions[num-1]
        x, y = spec['at']
        b = spec['plate']
        pw, ph = plates[b][-2:]
        require(integers(x, y) and -cw < x < pw and -ch < y < ph, f'{key}: offscreen')
        points = []
        for mark, u, v in spec['pins']:
            require(isinstance(mark, str) and mark and integers(u, v)
                    and 0 <= u < cw and 0 <= v < ch and 0 <= x+u < pw and 0 <= y+v < ph,
                    f'{key}: bad pin')
            point = x+u, y+v
            require(marks.setdefault((b, mark), point) == point, f'{key}: contact drift {mark}')
            points.append(point)
        layers = []
        if 'shade' in spec:
            require('ground' in doc and points and 1 <= len(spec['shade']) <= 2,
                    f'{key}: ground cel only under a planted figure')
            shade, panels = sheets[opt['sheet']]
            for number, dx, dy in spec['shade']:
                require(integers(number, dx, dy) and 1 <= number <= len(panels),
                        f'{key}: invalid shade cel')
                a, c, gw, gh = panels[number-1]
                require(0 <= dx <= pw-gw and 0 <= dy <= ph-gh
                        and dy <= max(pt[1] for pt in points) < dy+gh,
                        f'{key}: shade outside ground')
                layers.append((shade, gw, gh, a, c, dx, dy, opt['opacity']))
        cells[key] = plates[b], (p, cw, ch, sx, sy), (x, y), points, layers
    return cells


def sole_band(spans, column, depth=7):
    """Contiguous visible footprint near the floor. Ignore unrelated shapes."""
    lowest = max(j for j, _, _ in spans)
    ranges = sorted((l, r) for j, l, r in spans if j >= lowest-depth)
    merged = []
    for left, right in ranges:
        if merged and left <= merged[-1][1]+1:
            merged[-1][1] = max(right, merged[-1][1])
        else:
            merged.append([left, right])
    for left, right in merged:
        if left <= column <= right:
            return lowest, left, right
    return lowest, None, None


def inspect_contacts(cells, size, bands=None):
    """Measure the raster, not just the requested registration coordinates."""
    rows = []
    for key, (plate, (sheet,cw,ch,sx,sy), (x,y), points, _) in cells.items():
        w, h = plate[-2:]
        if not points:
            continue
        alpha = ff('-i', sheet, '-vf',f'crop={cw}:{ch}:{sx}:{sy}:exact=1,alphaextract',
                   '-frames:v','1','-pix_fmt','gray','-f','rawvideo','-')
        spans = [(j,m.start(),m.end()-1) for j in range(ch)
                 for m in re.finditer(rb'[\x80-\xff]+', alpha[j*cw:(j+1)*cw])]
        require(spans, f'{key}: empty cel')
        margin = min(min(x+l, w-1-x-r, h-1-y-j) for j,l,r in spans if y+j >= 0)
        margin = min(margin, y+min(j for j,l,r in spans))
        require(margin > 0, f'{key}: full figure touches or crosses edge')
        for px,py in points:
            bottom = max((j for j,l,r in spans if l <= px-x <= r), default=-1)
            error = bottom+y-py
            require(bottom >= 0 and abs(error) <= 1, f'{key}: sole error {error}px')
            rows.append((key,px,py,bottom+y,error,margin))
            if bands is not None:
                lowest, left, right = sole_band(spans, px-x)
                bounds = (None, None, None) if left is None else (
                    x+left, x+right, right-left+1)
                bands[key, px, py] = (lowest+y, *bounds)
    return rows


def shadow_clearance(cells, measurements):
    """At each ankle/sole mark measure any clear rows directly under the real sole.

    Only checks the registered x, using the source alpha before group opacity.
    Missing shadow below the sole is reported explicitly, never counted as zero.
    """
    cache = {}
    rows = []
    for key, px, _, bottom, _, _ in measurements:
        layers = cells[key][-1]
        if not layers:
            continue
        below = set()
        for path, w, h, sx, sy, x, y, _ in layers:
            if not x <= px < x+w:
                continue
            rect = path, w, h, sx, sy
            if rect not in cache:
                cache[rect] = ff('-i', path, '-vf', f'crop={w}:{h}:{sx}:{sy}:exact=1,alphaextract',
                                 '-frames:v', '1', '-pix_fmt', 'gray', '-f', 'rawvideo', '-')
            alpha = cache[rect][px-x::w]
            below.update(y+j for j, a in enumerate(alpha) if a >= 128 and y+j > bottom)
        gap = min(below) - bottom - 1 if below else None
        rows.append((key, px, bottom, gap, len(below)))
    return rows


def composite(cell, size, output, native):
    """Photograph intact rectangles. Screen resolution conversion happens after exposure."""
    (plate, a, b, w, h), (sheet, cw, ch, u, v), (x, y), _, shadows = cell
    inputs = ['-i',plate,'-i',sheet]
    graph = [f'[0:v]crop={w}:{h}:{a}:{b}:exact=1,format=rgb24[bg0]',
             f'[1:v]crop={cw}:{ch}:{u}:{v}:exact=1,format=rgba[cel]']
    for i, (src, sw, sh, sx, sy, dx, dy, opacity) in enumerate(shadows):
        inputs.extend(['-i',src])
        graph.append(f'[{i+2}:v]crop={sw}:{sh}:{sx}:{sy}:exact=1,format=rgba[shade{i}]')
        if not i:
            graph.append(f'[shade0]pad={w}:{h}:{dx}:{dy}:color=black@0,format=rgba[g1]')
        else:
            graph.append(f'[g{i}][shade{i}]overlay={dx}:{dy}:format=rgb:eval=init,format=rgba[g{i+1}]')
    if shadows:
        # Photograph ground cels together at constant group opacity to avoid double density.
        graph += [f'[g{len(shadows)}]colorchannelmixer=aa={opacity/100}[ground]',
                  '[bg0][ground]overlay=0:0:format=rgb:eval=init[bg1]']
    graph.append(f'[bg{int(bool(shadows))}][cel]overlay={x}:{y}:format=rgb:eval=init,format=rgb24[out]')
    ff(*inputs, '-filter_complex', ';'.join(graph), '-map', '[out]', '-frames:v', '1', native)
    if [w, h] == size:
        output.hardlink_to(native)
    else:
        # Constant output resolution conversion of the entire photographed shot.
        fw, fh = size
        ff('-i', native, '-vf', f'scale={fw}:{fh}:flags=lanczos,setsar=1',
           '-frames:v', '1', output)


def stage(src, out, originals=None):
    doc, sources, cells, ids, _ = read_stage(src, originals)
    print(f"{len(sources)} original files | "
          + ('checked against tool outputs' if originals else 'package hashes only'))
    bands = {}
    measurements = inspect_contacts(cells, doc['size'], bands)
    gaps = shadow_clearance(cells, measurements)
    audio = None
    if 'audio' in doc:
        audio = asset(src.parent,doc['audio'])
        with wave.open(str(audio),'rb') as wav:
            require(wav.getframerate()==48000 and wav.getnframes()==doc['frames']*2000
                    and wav.getsampwidth()==2 and wav.getnchannels() in (1,2),
                    "expected full-length 48kHz 16-bit PCM mono/stereo")
    out.mkdir(parents=True,exist_ok=False)
    if gaps:
        with (out/'shadows.csv').open('w', encoding='utf8', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['id','x','sole_y','gap_px','covered_rows'])
            writer.writerows(gaps)
        review = [k for k, x, y, gap, count in gaps if gap != 0]
        if review:
            print('Check light gaps or missing floor shadows:', *review)
    with (out/'contacts.csv').open('w',encoding='utf8',newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['id','x','target_y','actual_y','error_px','margin_px'])
        writer.writerows(measurements)
    with (out/'support.csv').open('w',encoding='utf8',newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['first','id','plate','mark','x','y','lowest','left','right','width'])
        for first, _, key, _ in doc['exposures']:
            cel = doc['cels'][key]
            for mark, u, v in cel['pins']:
                px,py = cel['at'][0]+u, cel['at'][1]+v
                writer.writerow([first,key,cel['plate'],mark,px,py,*bands[key,px,py]])
    cut = {k:doc[k] for k in ('size','fps','frames','exposures')}
    cut['drawings'] = {}
    (out/'camera').mkdir()
    for key, cell in cells.items():
        composite(cell, doc['size'], out/(key+'.png'), out/'camera'/(key+'.png'))
        cut['drawings'][key] = [key+'.png',0,0]
    path = out/'cut.json'
    path.write_text(json.dumps(cut,ensure_ascii=False,indent=2),encoding='utf8')
    encode(path,out/'silent')
    if audio:
        movie = out/'film.mp4'
        # The default 1 kHz movie clock can truncate the AAC edit list between
        # milliseconds. One 24 fps frame is exactly 2000 ticks at 48 kHz.
        ff('-i',out/'silent/cut.mp4','-i',audio,'-map','0:v','-map','1:a','-c:v','copy',
           '-c:a','aac','-b:a','192k','-movie_timescale','48000','-movflags','+faststart',
           '-metadata','comment='+doc.get('credit','24 fps'),movie)
        verify(movie,*doc['size'],ids)
        stream = json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams',
            'a:0','-show_entries','stream=duration_ts,time_base','-of','json',movie]))['streams'][0]
        require(stream['time_base']=='1/48000' and stream['duration_ts']==len(ids)*2000,
                "audio length mismatch")
        print(movie)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',type=Path)
    cli.add_argument('output',type=Path)
    cli.add_argument('--originals', type=Path, help='original ImageGen tool output directory')
    args = cli.parse_args()
    try:
        stage(args.stage.resolve(), args.output.resolve(), args.originals)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, OSError, wave.Error, subprocess.CalledProcessError) as e:
        cli.error(str(e))
