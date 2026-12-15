#!/usr/bin/env python3
"""Check flat foot contacts in decoded frames, and isolate one accent against a control."""
import argparse
import json
import re
import subprocess
from pathlib import Path

from rush import timeline
from shoot import ff, require, unique, verify


def edges(rgb, width, dark):
    """Return endpoints of one unambiguous dark run with clear space on either side."""
    cols = bytearray(width)
    for i in range(0, len(rgb), 3):
        if max(rgb[i:i+3]) < dark:
            cols[(i//3) % width] = 1
    runs = list(re.finditer(b'\x01+', cols))
    require(len(runs) == 1 and not cols[0] and not cols[-1], 'ambiguous, empty or clipped sole')
    return runs[0].start(), runs[0].end()-1


def flat(movie, size, length, window):
    start,end,x,y,w,h,dark = window
    require(1 <= start < end <= length and min(x,y) >= 0 and min(w,h)>0
            and x+w <= size[0] and y+h <= size[1] and 0 < dark <= 255, 'bad flat window')
    pixels = ff('-i',movie,'-map','0:v:0','-vf',
                f'trim=start_frame={start-1}:end_frame={end},format=rgb24,crop={w}:{h}:{x}:{y}',
                '-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-')
    step = w*h*3
    require(len(pixels)==(end+1-start)*step, 'short flat window')
    pairs = [edges(pixels[i:i+step],w,dark) for i in range(0,len(pixels),step)]
    left,right = zip(*pairs)
    return dict(frames=[start,end],left=[min(left)+x,max(left)+x],right=[min(right)+x,max(right)+x],
                peak_drift=max(max(left)-min(left),max(right)-min(right)))


def sound(path):
    return ff('-i',path,'-map','0:a:0','-c:a','copy','-f','adts','-')


def isolate(a, b, accent):
    changes = [i for i,(p,q) in enumerate(zip(a,b,strict=True),1) if p!=q]
    require(changes == [accent], f'unexpected changed frames: {changes}')


def check(src, movie, windows, control=None, accent=None):
    doc = json.loads(src.read_text(encoding='utf8'),object_pairs_hook=unique)
    ids,_ = timeline(doc)
    hashes = verify(movie,*doc['size'],ids)
    report = {'frames':len(ids),'distinct':len(set(hashes)),
              'flat':[flat(movie,doc['size'],len(ids),w) for w in windows]}
    if control is not None:
        require(accent is not None and 1<=accent<=len(ids), 'missing or invalid accent frame')
        isolate(hashes,verify(control,*doc['size'],ids),accent)
        report['only_changed_frame'] = accent
        if 'audio' in doc:
            require(sound(control)==sound(movie),'AAC differs')
            report['identical_AAC'] = True
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',type=Path)
    p.add_argument('movie',type=Path)
    p.add_argument('--flat',type=int,nargs=7,action='append',default=[],
                   metavar=('FIRST','LAST','X','Y','WIDTH','HEIGHT','DARK'))
    p.add_argument('--control',type=Path)
    p.add_argument('--accent',type=int)
    a=p.parse_args()
    if (a.control is None)!=(a.accent is None):
        p.error('supply --control together with --accent')
    try:
        print(json.dumps(check(a.stage,a.movie,a.flat,a.control,a.accent),indent=2))
    except (KeyError,ValueError,OSError,subprocess.CalledProcessError) as e:
        p.error(str(e))
