"""Tap-locked screen response: how the screen changes around each touch-down, in time relative to the tap.

Nothing here knows the game. For each touch-down at log time t and position p, the frame-to-frame change in a disk
around p is collected against (frame time - (t - offset)), with touchTime = videoTime + offset. One tap shows
nothing useful (notes, beat flashes and effects change the screen all the time), but averaged over hundreds of taps a
change caused by the touch stands out at a fixed lag. A control measures the same times at another tap's position,
so changes that are not tied to where the finger is cancel out.
"""
import numpy as np


def collect(F, pts, taps, offset, win=(-1500, 1500), r=12, pos=None):
    """Per tap: (relative ms, mean |change|, mean signed change) for the frames inside win, or None.

    F: frames (N, H, W); pts: frame times (ms); taps: rows (log ms, x px, y px, ...); pos: positions to use instead
    of the taps' own (the control). Change of frame k = frame k - frame k-1, placed at frame k's time.
    """
    N, H, W = F.shape
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disk = (xx ** 2 + yy ** 2) <= r * r
    res = []
    for i, (t, x, y, *_) in enumerate(taps):
        if pos is not None:
            x, y = pos[i]
        vt = t - offset
        k0, k1 = np.searchsorted(pts, vt + win[0]), np.searchsorted(pts, vt + win[1])
        k0 = max(k0, 1)
        k1 = min(k1, N)
        if k1 - k0 < 2:
            res.append(None)
            continue
        xi, yi = int(round(x)), int(round(y))
        if xi - r < 0 or yi - r < 0 or xi + r >= W or yi + r >= H:
            res.append(None)
            continue
        patch = F[k0 - 1:k1, yi - r:yi + r + 1, xi - r:xi + r + 1].astype(np.float32)
        d = np.diff(patch, axis=0)[:, disk]
        res.append((pts[k0:k1] - vt, np.abs(d).mean(1), d.mean(1)))
    return res


def binned(res, edges, which=1):
    """Mean, standard error and count per time bin over all taps (which: 1 = |change|, 2 = signed change)."""
    s = np.zeros(len(edges) - 1)
    s2 = np.zeros_like(s)
    c = np.zeros_like(s)
    for r in res:
        if r is None:
            continue
        idx = np.searchsorted(edges, r[0]) - 1
        ok = (idx >= 0) & (idx < len(s))
        np.add.at(s, idx[ok], r[which][ok])
        np.add.at(s2, idx[ok], r[which][ok] ** 2)
        np.add.at(c, idx[ok], 1)
    m = s / np.maximum(c, 1)
    sem = np.sqrt(np.maximum(s2 / np.maximum(c, 1) - m ** 2, 0) / np.maximum(c, 1))
    return m, sem, c


def control_positions(taps, rng, min_dist=60):
    """For each tap, the position of another tap at least min_dist px away (same spread of places on screen)."""
    xy = taps[:, 1:3]
    n = len(xy)
    out = np.empty_like(xy)
    for i in range(n):
        for _ in range(50):
            j = rng.integers(n)
            if np.hypot(*(xy[j] - xy[i])) >= min_dist:
                break
        out[i] = xy[j]
    return out


def scan(F, pts, taps, offset, rng, half=10000, step=8.0):
    """Tap minus control |change| over +-half ms. Returns (bin centres, contrast, best centre, z of the best bin,
    z of the best bin more than 200 ms away from it)."""
    ctrl = control_positions(taps, rng)
    edges = np.arange(-half, half + step, step)
    mid = (edges[:-1] + edges[1:]) / 2
    m = binned(collect(F, pts, taps, offset, win=(-half, half)), edges, 1)[0]
    mc = binned(collect(F, pts, taps, offset, win=(-half, half), pos=ctrl), edges, 1)[0]
    s = m - mc
    k = int(np.argmax(s))
    far = np.abs(mid - mid[k]) > 200
    bg = s[far]
    z = (s[k] - bg.mean()) / bg.std()
    z2 = (bg.max() - bg.mean()) / bg.std()
    return mid, s, float(mid[k]), float(z), float(z2)
