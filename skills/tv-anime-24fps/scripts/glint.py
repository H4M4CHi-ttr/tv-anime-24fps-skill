"""Expose one unscaled, connected highlight from an existing RGB cel. No synthesis."""
from dataclasses import dataclass
import hashlib
import math

try:
    import numpy as np
    from scipy import ndimage as ndi
except ImportError:
    np = ndi = None


def _check(test, message):
    if not test:
        raise ValueError(message)


def _image(a):
    _check(np is not None, 'requires NumPy and SciPy')
    _check(isinstance(a, np.ndarray) and a.dtype == np.uint8 and a.ndim == 3
           and a.shape[2] == 3 and min(a.shape[:2]) > 0, 'expected RGB8 array')


def _color(rgb):
    _check(len(rgb) == 3 and all(type(k) is int and 0 <= k <= 255 for k in rgb),
           'expected a three-channel RGB8 swatch')


@dataclass(frozen=True)
class Glint:
    dy: object
    dx: object
    rgb: object

    @classmethod
    def pick(cls, source, seed, low, high, *, pixels):
        """User identifies a whole, isolated reflection on a protected source cel."""
        _image(source)
        _color(low)
        _color(high)
        _check(all(a <= b for a, b in zip(low, high)), 'reversed RGB bounds')
        x, y = seed
        h, w = source.shape[:2]
        _check(type(x) is type(y) is int and 0 <= x < w and 0 <= y < h, 'bad sample point')
        _check(type(pixels) is int and pixels > 0, 'specify the reviewed source area')
        mask = ((source >= low) & (source <= high)).all(axis=2)
        labels, _ = ndi.label(mask)  # 4-connected. Never bridge an ink line.
        key = labels[y, x]
        _check(key != 0, 'sample point outside the color selection')
        sy, sx = np.nonzero(labels == key)
        _check(len(sy) == pixels, 'check the reflection contour and area')
        _check(0 < sx.min() and sx.max() < w-1 and 0 < sy.min() and sy.max() < h-1,
               'reflection touches crop boundary')
        return cls(sy-round(sy.mean()), sx-round(sx.mean()), source[sy, sx].copy())

    def expose(self, base, center, flat, *, tolerance, margin):
        """Copy only original pixels at integer offsets and report the measured clearance."""
        _image(base)
        _color(flat)
        x, y = center
        _check(type(x) is type(y) is int, 'integer registration required')
        _check(type(tolerance) is int and 1 <= tolerance <= 255
               and type(margin) in (int, float) and math.isfinite(margin) and margin >= 0,
               'invalid flatness or margin')
        h, w = base.shape[:2]
        iy, ix = self.dy+y, self.dx+x
        edge = min(iy.min()+1, ix.min()+1, h-iy.max(), w-ix.max())
        _check(edge > margin, 'reflection too close to crop boundary')
        area = (np.abs(base.astype(np.int16)-flat) < tolerance).all(2)
        distance = ndi.distance_transform_edt(np.pad(area, 1))[iy+1, ix+1]
        gap = float(distance.min())
        _check(gap > margin, 'reflection would touch linework, shadow or other paint')
        out = base.copy()
        out[iy, ix] = self.rgb
        shape = np.stack([self.dy, self.dx], axis=1).astype('<i4').tobytes()
        receipt = dict(center=[x, y], pixels=len(ix), flat_clearance=gap,
                       footprint_sha256=hashlib.sha256(shape + self.rgb.tobytes()).hexdigest(),
                       rgb_sha256=hashlib.sha256(out.tobytes()).hexdigest())
        return out, receipt
