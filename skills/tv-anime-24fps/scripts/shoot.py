#!/usr/bin/env python3
"""Expose finished RGB drawings on an integer 24 fps timeline. No tweening."""
import argparse
import csv
import hashlib
import json
import os
from fractions import Fraction
from pathlib import Path
import re
import struct
import subprocess
import tempfile


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def integers(*values):
    return all(type(v) is int for v in values)


def plan(src):
    cut = json.loads(src.read_text(encoding="utf-8"), object_pairs_hook=unique)
    require(set(cut) == {"size", "fps", "frames", "drawings", "exposures"},
            "unknown or missing fields")
    w, h = cut["size"]
    n = cut["frames"]
    require(integers(w, h, n, cut["fps"]) and cut["fps"] == 24 and n > 0,
            "expected 24 fps and a positive integer duration in frames")
    require(min(w, h) > 0 and w % 2 == h % 2 == 0, "need positive even sizes")
    poses = {}
    for name, (file, x, y) in cut["drawings"].items():
        require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name), "invalid drawing id")
        path = (src.parent / file).resolve()
        require(path.is_relative_to(src.parent) and path.suffix.lower() == ".png",
                "use a local PNG inside the cut directory")
        with path.open("rb") as f:
            header = f.read(26)
        require(header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b'IHDR'
                and header[24:26] == bytes([8, 2]), f"{name}: expected opaque RGB8 PNG")
        width, height = struct.unpack(">II", header[16:24])
        require(integers(x, y) and min(x, y) >= 0 and x+w <= width and y+h <= height,
                f"{name}: aperture outside image")
        for other, (p, u, v) in poses.items():
            require(p != path or abs(x-u) >= w or abs(y-v) >= h,
                    f"{name} overlaps {other}: reuse an ID for holds")
        poses[name] = path, x, y
    frames = []
    for start, end, name, note in cut["exposures"]:
        require(integers(start, end) and start == len(frames)+1 and start <= end <= n,
                f"invalid interval at frame {len(frames)+1}")
        require(name in poses and isinstance(note, str) and note.strip(),
                f"{start}: missing drawing or action")
        frames.extend([name] * (end-start+1))
    require(len(frames) == n and set(frames) == poses.keys(), "wrong length or unused drawing")
    return w, h, poses, frames


def ff(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args])


def verify(movie, w, h, frames):
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height,avg_frame_rate,r_frame_rate,time_base,duration_ts:frame=pts",
        "-of", "json", movie]))
    s = info["streams"][0]
    tb = Fraction(s["time_base"])
    require((s["width"], s["height"]) == (w, h) and
            s["avg_frame_rate"] == s["r_frame_rate"] == "24/1", "wrong size or rate")
    require(s["duration_ts"] * tb == Fraction(len(frames), 24) and
            [f["pts"] * tb for f in info["frames"]] ==
            [Fraction(i, 24) for i in range(len(frames))], "timing mismatch")
    data = ff("-i", movie, "-map", "0:v:0", "-fps_mode", "passthrough",
              "-f", "framehash", "-hash", "sha256", "-").decode()
    hashes = [r.split(",")[-1].strip() for r in data.splitlines() if not r.startswith("#")]
    distinct = {}
    for name, digest in zip(frames, hashes, strict=True):
        require(distinct.setdefault(name, digest) == digest, f"hold changed: {name}")
    require(len(set(hashes)) == len(distinct), "different IDs decoded to the same drawing")
    return hashes


def encode(src, out):
    """Internal encoder. Provenance is verified at each public entry point."""
    w, h, poses, frames = plan(src)
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        raw = {}
        for name, (path, x, y) in poses.items():
            cel = work / f"{name}.png"
            ff("-i", path, "-vf", f"crop={w}:{h}:{x}:{y}:exact=1", "-frames:v", "1", cel)
            raw[name] = hashlib.sha256(cel.read_bytes()).hexdigest()
        for i, name in enumerate(frames, 1):
            os.link(work / f"{name}.png", work / f"{i:06}.png")
        movie = work / "cut.mp4"
        ff("-framerate", "24", "-start_number", "1", "-i", work / "%06d.png",
           "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "1", "-qp", "12",
           "-fps_mode", "passthrough", "-movflags", "+faststart", movie)
        hashes = verify(movie, w, h, frames)
        with (work / "frames.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["frame", "time_s", "drawing", "png_sha256", "decoded_sha256"])
            for i, name in enumerate(frames):
                writer.writerow([i+1, f"{i}/24", name, raw[name], hashes[i]])
        (work / "frames.csv").rename(out / "frames.csv")
        movie.rename(out / "cut.mp4")
    print(f"{out / 'cut.mp4'}: {w}x{h}, 24/1 fps, {len(frames)} frames, "
          f"{len(poses)} drawings, {len(frames)/24:.3f} s")


def shoot(src, out, originals=None):
    from origins import receipts
    _, _, poses, _ = plan(src)
    files = {p.relative_to(src.parent).as_posix() for p, _, _ in poses.values()}
    receipts(src.parent, files, originals)
    print('Original output bytes checked' if originals else 'Package hashes only')
    encode(src, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sheet", type=Path, help="cut.json")
    parser.add_argument("output", type=Path, help="new output folder")
    parser.add_argument("--originals", type=Path, help="independent ImageGen outputs")
    args = parser.parse_args()
    try:
        shoot(args.sheet.resolve(), args.output.resolve(), args.originals)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as e:
        parser.error(str(e))
