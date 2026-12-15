#!/usr/bin/env python3
"""Verify a delivered video against a fresh exposure of the source art. No intermediate cels."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from origins import asset, sha
from shoot import ff, require, verify
from stage import read_stage


def visible_hash(rgba, width):
    """Hash the visible runs relative to their bounds, ignoring transparent padding and RGB."""
    require(width > 0 and len(rgba) % (width * 4) == 0, 'invalid RGBA row length')
    alpha = rgba[3::4]
    spans = [(j, m.start(), m.end()) for j in range(len(alpha) // width)
             for m in re.finditer(rb'[^\x00]+', alpha[j*width:(j+1)*width])]
    require(spans, 'no visible pixels')
    top, left = spans[0][0], min(a for _, a, _ in spans)
    digest = hashlib.sha256()
    for y, start, end in spans:
        digest.update(struct.pack('>III', y-top, start-left, end-start))
        digest.update(rgba[4*(y*width+start):4*(y*width+end)])
    return digest.hexdigest()


def validate(actual, expected):
    require(len(actual) == len(expected), 'frame count differs from re-exposure')
    bad = [i for i, (a, b) in enumerate(zip(actual, expected), 1) if a != b]
    require(not bad, f'delivered picture differs from the source exposure on frames {bad}')


def raw_ref(root, log, path, originals):
    if originals is not None:
        return asset(originals, log[path.relative_to(root).as_posix()]['receipt'])
    return path


def compare(src, movie, target, originals=None, camera=None):
    root = src.parent
    doc, log, cells, ids, notes = read_stage(src, originals)
    w, h = doc['size']
    actual = verify(movie, w, h, ids)
    info, unique, shade_cache = {}, {}, {}
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        for key, cell in cells.items():
            (bg, bx, by, vw, vh), (path, cw, ch, x, y), (dx, dy), _, layers = cell
            raw = raw_ref(root, log, path, originals)
            plate = raw_ref(root, log, bg, originals)
            # Re-extract the exact RGBA rectangle directly from the tool output.
            rgba = ff('-i', raw, '-vf', f'crop={cw}:{ch}:{x}:{y}:exact=1',
                      '-pix_fmt', 'rgba', '-f', 'rawvideo', '-')
            require(len(rgba) == cw*ch*4 and max(rgba[3::4]) >= 128, f'{key}: empty crop')
            digest = hashlib.sha256(rgba).hexdigest()
            source = tuple(doc['cels'][key]['source'])
            visible = visible_hash(rgba, cw)
            require(unique.setdefault(visible, source) == source, f'{key}: duplicate visible source')
            # This verification path takes uncompressed pixels and never calls stage.composite.
            native = directory / (key + '.png')
            cmd = ['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-i', plate,
                   '-f', 'rawvideo', '-video_size', f'{cw}x{ch}', '-pixel_format', 'rgba',
                   '-i', 'pipe:0']
            layers_log = []
            graph = [f'[0:v]crop={vw}:{vh}:{bx}:{by}:exact=1,format=rgb24[b0]']
            for i, layer in enumerate(layers):
                file, sw, sh, x0, y0, left, top, alpha = layer
                panel = layer[:5]
                if panel not in shade_cache:
                    ref = raw_ref(root, log, file, originals)
                    pixels = ff('-i',ref,'-vf',f'crop={sw}:{sh}:{x0}:{y0}:exact=1',
                                '-pix_fmt','rgba','-f','rawvideo','-')
                    require(len(pixels) == sw*sh*4 and any(pixels[3::4]), 'empty floor shadow')
                    raw_shadow = directory / f'ground-{len(shade_cache)}.rgba'
                    raw_shadow.write_bytes(pixels)
                    shade_cache[panel] = raw_shadow
                raw_shadow = shade_cache[panel]
                cmd += ['-f','rawvideo','-video_size',f'{sw}x{sh}', '-pixel_format','rgba',
                        '-i',raw_shadow]
                if i == 0:
                    graph.append(f'[2:v]pad={vw}:{vh}:{left}:{top}:color=black@0,format=rgba[layer]')
                else:
                    graph.append(f'[layer][{i+2}:v]overlay=x={left}:y={top}:eval=init:format=rgb,format=rgba[pair]')
                name = file.relative_to(root).as_posix()
                layers_log.append(dict(file=name, receipt=log[name]['receipt'],
                    sha256=log[name]['sha256'], rect=[x0,y0,sw,sh], at=[left,top],
                    opacity=alpha, rgba_sha256=sha(raw_shadow)))
            if layers:
                bundle = 'pair' if len(layers) == 2 else 'layer'
                graph += [f'[{bundle}]colorchannelmixer=aa={alpha/100}[ground]',
                          '[b0][ground]overlay=x=0:y=0:eval=init:format=rgb[b1]']
            graph.append(f'[b{int(bool(layers))}][1:v]overlay=x={dx}:y={dy}:eval=init:format=rgb,format=rgb24')
            cmd += ['-filter_complex',';'.join(graph),'-frames:v','1',native]
            subprocess.run(cmd, input=rgba, check=True)
            if camera is not None:
                require(sha(native) == sha(asset(camera, key+'.png')), f'{key}: camera PNG mismatch')
            delivery = directory / (key + '-out.png')
            if (vw, vh) == (w, h):
                delivery.hardlink_to(native)
            else:
                ff('-i', native, '-vf', f'scale={w}:{h}:flags=lanczos,setsar=1',
                   '-frames:v', '1', delivery)
            sheet = path.relative_to(root).as_posix()
            background = bg.relative_to(root).as_posix()
            info[key] = dict(drawing=source[0]+str(source[1]), sheet=sheet,
                             receipt=log[sheet]['receipt'], file_sha256=log[sheet]['sha256'],
                             crop_x=x, crop_y=y, crop_w=cw, crop_h=ch, rgba_sha256=digest,
                             visible_sha256=visible, x=dx, y=dy,
                             shadows=json.dumps(layers_log,separators=(',',':')),
                             plate=doc['cels'][key]['plate'],
                             background=log[background]['receipt'], bg_sha256=log[background]['sha256'],
                             bg_x=bx, bg_y=by, view_w=vw, view_h=vh, master_w=w, master_h=h,
                             camera_png_sha256=sha(native), exposed_png_sha256=sha(delivery))
        for i, key in enumerate(ids, 1):
            (directory / f'{i:06}.png').hardlink_to(directory / (key+'-out.png'))
        control = directory / 'control.mp4'
        ff('-framerate', '24', '-start_number', '1', '-i', directory/'%06d.png',
           '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-g', '1', '-qp', '12',
           '-fps_mode', 'passthrough', control)
        expected = verify(control, w, h, ids)
        validate(actual, expected)
    rows = [dict(frame=i+1, time_s=f'{i}/24', cel=k, **info[k], note=notes[i],
                 decoded_sha256=actual[i], reference_sha256=expected[i])
            for i, k in enumerate(ids)]
    with target.open('x', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return dict(source_check='external originals' if originals else 'embedded copies only',
                source_files=len(log), unique_drawings=len(unique), registered_views=len(info),
                distinct_shadows=len(shade_cache),
                frames_checked=len(actual), distinct_decoded=len(set(actual)),
                identical_neighbors=sum(a == b for a, b in zip(actual, actual[1:])),
                camera_checked=camera is not None, movie_sha256=sha(movie))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', type=Path)
    p.add_argument('movie', type=Path)
    p.add_argument('csv', type=Path, help='new trace CSV')
    p.add_argument('--originals', type=Path, help='independent original ImageGen output directory')
    p.add_argument('--camera', type=Path, help='also compare the pre-resize PNGs from stage.py')
    a = p.parse_args()
    try:
        result = compare(a.stage.resolve(), a.movie.resolve(), a.csv,
                         a.originals.resolve() if a.originals else None,
                         a.camera.resolve() if a.camera else None)
        print(json.dumps(result, indent=2))
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, OSError, subprocess.CalledProcessError) as e:
        p.error(str(e))
