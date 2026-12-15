"""Find a candidate row to join two registered RGB cels. Never generate pixels."""
import math

try:
    import numpy as np
except ImportError:
    np = None


def candidate(upper, lower, columns, rows, preferred, *, channel=0, penalty=.06, ink=110):
    """Zero-based, half-open intervals. Check one side at a time, over three rows.

    Input is uint8 RGB. Use a channel that separates the ink from both adjacent fills.
    The caller must exclude moving detail and inspect the chosen join at display size.
    """
    if np is None:
        raise RuntimeError('NumPy is required')
    if any(not isinstance(p, np.ndarray) or p.dtype != np.uint8 or p.ndim != 3
           or p.shape[2] != 3 for p in (upper, lower)) or upper.shape != lower.shape:
        raise ValueError('expected two equal-size RGB uint8 images')
    left, right = columns
    start, stop = rows
    h, w = upper.shape[:2]
    if not (all(type(i) is int for i in (*columns, *rows, preferred, channel, ink))
            and 0 <= left < right <= w and 1 <= start < stop <= h-1
            and 0 <= preferred < h and 0 <= channel < 3 and 0 < ink <= 255
            and math.isfinite(penalty) and penalty >= 0):
        raise ValueError('invalid box, channel or cost')
    a, b = (p[start-1:stop+1, left:right, channel].astype(float) for p in (upper, lower))
    usable = ((a.min(1) < ink) & (b.min(1) < ink)
              & (a.max(1) >= ink) & (b.max(1) >= ink))
    err = ((a-b)**2).mean(1)
    options = []
    for i, y in enumerate(range(start, stop)):
        if usable[i:i+3].all():
            mse = float(err[i:i+3].mean())
            options.append((mse + penalty*(y-preferred)**2, y, mse))
    if not options:
        raise ValueError('no three-row overlap with visible ink and fill in both cels')
    cost, y, mse = min(options)
    return dict(row=y, rms=math.sqrt(mse), cost=cost)
