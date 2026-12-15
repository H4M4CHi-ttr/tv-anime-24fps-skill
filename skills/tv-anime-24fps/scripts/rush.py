#!/usr/bin/env python3
"""Audit holds, optional screen-space spacing, and rate from the final 24p render."""
import argparse
import csv
import json
from pathlib import Path
import subprocess

from shoot import integers, require, unique, verify


def timeline(doc):
    require(doc["fps"] == 24, "expected 24 fps")
    ids, notes = [], []
    for a, b, key, note in doc["exposures"]:
        require(integers(a, b) and a == len(ids) + 1 and a <= b <= doc["frames"],
                "non-contiguous exposure")
        require(key in doc["cels"] and isinstance(note, str) and note.strip(), "bad cel or note")
        ids.extend([key] * (b - a + 1))
        notes.extend([note] * (b - a + 1))
    require(ids and len(ids) == doc["frames"], "wrong frame count")
    return ids, notes


def marker(data, width, threshold):
    """The centroid of dark pixels, not object recognition. An empty ROI is unknown."""
    total = count = 0
    top = None
    for i in range(0, len(data), 3):
        if max(data[i:i+3]) < threshold:
            if top is None:
                top = i // (width * 3)
            total += (i // 3) % width
            count += 1
    return (total / count, top) if count else None


def positions(movie, doc, ids, region):
    if not region:
        return {}
    plate, *numbers = region
    x, y, w, h, threshold = map(int, numbers)
    require(plate in {doc["cels"][k]["plate"] for k in ids}, "track plate absent")
    require(0 < threshold <= 255 and min(x,y) >= 0 and min(w,h) > 0
            and x+w <= doc["size"][0] and y+h <= doc["size"][1], "bad ROI or cutoff")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", movie, "-map", "0:v:0",
           "-vf", f"format=rgb24,crop={w}:{h}:{x}:{y}:exact=1", "-fps_mode", "passthrough",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    result = {}
    length = w*h*3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            for key in ids:
                data = proc.stdout.read(length)
                require(len(data) == length, "short video")
                if key in result or doc["cels"][key]["plate"] != plate:
                    continue
                pt = marker(data, w, threshold)
                result[key] = (pt[0]+x, pt[1]+y) if pt else None
            require(not proc.stdout.read(1) and proc.wait() == 0, "failed to decode ROI")
        finally:
            if proc.poll() is None:
                proc.kill()
    return result


def runs(doc, ids, notes, hashes, coords):
    rows = []
    i = 0
    while i < len(ids):
        j = i + 1
        while j < len(ids) and hashes[j] == hashes[i]:
            j += 1
        k = ids[i]
        plate = doc["cels"][k]["plate"]
        row = dict(first=i+1, last=j, frames=j-i, ms=round((j-i)*1000/24, 2),
                   cel=k, plate=plate, x=None, top=None, dx=None, dy=None,
                   prev_frames=None, dx_per_frame=None,
                   note=" / ".join(dict.fromkeys(notes[i:j])), decoded_sha256=hashes[i])
        pt = coords.get(k)
        if pt is not None:
            row.update(x=round(pt[0], 2), top=pt[1])
        if rows and rows[-1]["plate"] == plate:
            prev = coords.get(ids[i-1])
            dt = rows[-1]["frames"]
            row["prev_frames"] = dt
            if pt is not None and prev is not None:
                dx = pt[0] - prev[0]
                row.update(dx=round(dx, 2), dy=pt[1]-prev[1], dx_per_frame=round(dx/dt, 2))
        rows.append(row)
        i = j
    return rows


def audit(src, movie, target, region=None):
    doc = json.loads(src.read_text(encoding="utf-8"), object_pairs_hook=unique)
    ids, notes = timeline(doc)
    hashes = verify(movie, *doc["size"], ids)
    coords = positions(movie, doc, ids, region)
    rows = runs(doc, ids, notes, hashes, coords)
    with target.open("x", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(ids)} frames / {len(set(hashes))} distinct / "
          f"{len(ids)-len(rows)} identical adjacent pairs out of {len(ids)-1}")
    if coords:
        missed = [k for k,v in coords.items() if v is None]
        if missed:
            print("No dark marker:", *missed)
        jumps = [r for r in rows if r["dx"] is not None]
        if jumps:
            peak = max(jumps, key=lambda r: abs(r["dx"]))
            print(f"Largest |dx| at frame {peak['first']}: {peak['dx']} px "
                  f"after {peak['prev_frames']} frames. Review the footage.")
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", type=Path)
    p.add_argument("movie", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--track", nargs=6, metavar=("PLATE","X","Y","W","H","DARK_BELOW"))
    a = p.parse_args()
    try:
        audit(a.stage, a.movie, a.output, a.track)
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))
