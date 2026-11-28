"""The sync anchor: where the touch-tied response sits, to well under a millisecond.

Touch samples (120 Hz) and recorded frames (60 Hz) run on one clock with a fixed phase, so the frame in which a touch
first shows can only fall on a few fixed points relative to the touch. Taps split into two phase groups (which of the
two touch samples per frame the touch-down landed on); each group responds on its own frame lattice
(phase + k x 16.67 ms). The game reacts after some fixed delay, so the two groups respond at neighbouring points of the
merged lattice, one touch sample (8.33 ms) apart. The anchor is the midpoint of the two groups' mean response times;
shifting the touch log moves it one for one.

Two simpler estimators were tried first and dropped (2026-11-28): the centroid of the response depends on the window
edges and did not follow a deliberate shift of the log; clustering each phase group on its own sometimes picked the
neighbouring frame for one group, which moved the anchor by 8.33 ms between halves of a song.
"""
import numpy as np

from response import collect, control_positions

FRAME = 1000 / 60
TOUCH = 1000 / 120
WIN = (-90.0, 60.0)      # around the provisional offset, ms
THR = 25.0               # a tap's response frame must beat the control by this much (0-255 grey levels)


def per_tap(F, pts, taps, off, rng, win=WIN):
    """Per tap: (relative ms of each frame, |change| at the tap minus |change| at a control position), or None."""
    ctrl = control_positions(taps, rng)
    R = collect(F, pts, taps, off, win=win)
    C = collect(F, pts, taps, off, win=win, pos=ctrl)
    out = []
    for r, c in zip(R, C):
        if r is None or c is None or len(r[0]) != len(c[0]):
            out.append(None)
            continue
        out.append((r[0], r[1] - c[1]))
    return out


def peak_times(items):
    """Per tap: the relative time of the frame with the largest contrast (NaN if none beats THR)."""
    v = []
    for it in items:
        if it is None:
            v.append(np.nan)
            continue
        k = int(np.argmax(it[1]))
        v.append(it[0][k] if it[1][k] > THR else np.nan)
    return np.array(v)


def touch_phase(pts, taps, off):
    """Time from each touch-down to the next frame (ms)."""
    vt = taps[:, 0] - off
    k = np.clip(np.searchsorted(pts, vt), 0, len(pts) - 1)
    return pts[k] - vt


def anchor(pk, phase, tol=2.5):
    """Lattice-consistent anchor. Returns (anchor ms, [(mean, share within tol, sd, taps) per group])."""
    ok = np.isfinite(pk)
    th = np.median(phase[ok])
    gsel = [ok & (phase < th), ok & (phase >= th)]
    pc = [float(np.angle(np.exp(2j * np.pi * phase[s] / FRAME).mean()) % (2 * np.pi) / (2 * np.pi) * FRAME) for s in gsel]
    best = None
    for g in (0, 1):
        for k in range(-6, 4):
            x = pc[g] + k * FRAME                   # a lattice point of group g; the other group sits one touch later
            o = 1 - g
            y = pc[o] + np.round((x + TOUCH - pc[o]) / FRAME) * FRAME
            cnt = (np.abs(pk[gsel[g]] - x) <= tol).sum() + (np.abs(pk[gsel[o]] - y) <= tol).sum()
            if best is None or cnt > best[0]:
                best = (cnt, g, x, o, y)
    _, g, x, o, y = best
    mx = pk[gsel[g]][np.abs(pk[gsel[g]] - x) <= tol]
    my = pk[gsel[o]][np.abs(pk[gsel[o]] - y) <= tol]
    if not len(mx) or not len(my):
        return np.nan, []
    groups = [(mx.mean(), len(mx) / gsel[g].sum(), mx.std(), int(gsel[g].sum())),
              (my.mean(), len(my) / gsel[o].sum(), my.std(), int(gsel[o].sum()))]
    return (mx.mean() + my.mean()) / 2, groups


def bootstrap_anchor(pk, phase, rng, n=500):
    """95% range of the anchor over taps resampled with replacement, and the share of resamples with no anchor."""
    out = []
    for _ in range(n):
        i = rng.integers(len(pk), size=len(pk))
        out.append(anchor(pk[i], phase[i])[0])
    out = np.array(out)
    return np.nanpercentile(out, [2.5, 97.5]), float(np.isnan(out).mean())


def phase_lock(d, pts, off):
    """Touch samples against frames: phase (ms, mod 8.33) and concentration overall and per quarter of the log."""
    samp = np.array(sorted({p[0] for st in d['strokes'] for p in st[3]}), float) - off
    samp = samp[(samp > pts[0] + 50) & (samp < pts[-1] - 50)]
    ang = (pts[np.searchsorted(pts, samp)] - samp) % TOUCH / TOUCH * 2 * np.pi

    def ph(a):
        z = np.exp(1j * a).mean()
        return float(np.angle(z) % (2 * np.pi) / (2 * np.pi) * TOUCH), float(abs(z))
    return ph(ang), [ph(q) for q in np.array_split(ang, 4)]
