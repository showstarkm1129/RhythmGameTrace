"""Read Arcaea's floor notes from a play recording, without the touch log: when each note reaches the judgement line.

Input: <cache>/<name>_lanes.npz from extract_lanes.py. Steps:
 1. Note-likeness. Per lane and row, how much brighter (dark floor) or darker (light floor) than the floor's median
    the lane is, taking the smallest of three bands across the lane: a floor note covers the whole lane width, a thin
    arc or line usually does not.
 2. Depth coordinate. With the camera above a flat floor, u = 1 / (y - vanishing point row) is proportional to the
    distance along the floor. A note moving at constant speed is a straight line in (time, u):
    u(t) = u_judge + C x (T - t), where T is when it reaches the judgement line. The rows are resampled to an even u
    grid and filtered for a bright core of a note's thickness against its surroundings.
 3. Speed C. Every (frame, depth) with a strong response votes for the T it implies; the right C gathers the votes
    into sharp peaks. Found from the video alone, per lane, and checked to agree across lanes.
 4. Notes. Peaks of the votes are candidates. For each, the lane's profile along depth is followed through the frames
    up to 40 ms before T (closer than that, hit effects that depend on the player's tap cover the line). The note's
    near edge and the centroid of the bar per frame each give a time the note reaches the line; T is the median over
    frames (a few frames are spoiled by arcs or effects passing over the lane) of whichever of the two scatters less
    on this recording (dark floor: centroid; light floor: near edge).
 5. Kind. From the mean profile: a tap note is a short bright bar with floor on both sides (its width in time is
    about 26 ms); a hold head has a long bright body behind it. Hold heads are read by the near edge plus the
    edge-to-centre distance measured on the tap notes. Everything else is kept as 'other' (overlaps with arcs, effects).

    .venv/bin/python research/chart_read/read_notes.py osnw     -> results/notes_osnw.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import DEFAULT_CACHE  # noqa: E402

NU = 800                 # depth bins between rows 130 and 640
CORE_U = 3.0e-4          # a note's thickness in u (fixed by the game's 3D layout, not by the speed setting)
VOTE_THR = 30.0
LEAD = 40.0              # ms before the hit: closer frames are not used
SHADOW_SAT = 15.0        # light floor: a tap-like object greyer than this is a sky note's shadow
SURE_SD = 1.5            # ms: a note whose per-frame readings scatter less than this is 'sure' (others had something over them)
VISIBLE = 650.0          # ms before the hit: farther frames are not used
OFF = np.arange(-60, 61, 1.0)


def load(cache, name):
    z = np.load(Path(cache) / f'{name}_lanes.npz')
    return z['L'].astype(np.float32), z['rows'], z['pts_ms'], json.loads(str(z['geometry'])), z['S'].astype(np.float32)


def colour(notes, S, rows, pts, g, C, light):
    """Colour saturation of each note's bar above the floor's (median over frames 150-450 ms before the hit). On a
    light floor, floor notes are saturated blue and the grey shadows that sky notes cast on the floor are not: tap-like
    objects split cleanly into 'tap' (floor note) and 'shadow' (a sky note's time, read from its shadow)."""
    bg = np.median(S[::5], 0)
    uj = 1 / (g['judge_y'] - g['vp_y'])
    for r in notes:
        k, T, v = r['lane'], r['T'], []
        for f in np.where((pts > T - 450) & (pts < T - 150))[0]:
            y = g['vp_y'] + 1 / (uj + C * (T - pts[f]))
            i = int(np.searchsorted(rows, y)) - 3
            if i >= 4:
                v.append(S[f, k, i - 3:i + 1].mean() - bg[k, i - 3:i + 1].mean())
        r['saturation'] = float(np.median(v)) if v else None
        if light and r['kind'] == 'tap' and r['saturation'] is not None and r['saturation'] < SHADOW_SAT:
            r['kind'] = 'shadow'


def likeness(L, rows, g):
    bg = np.median(L[::5], 0)
    light = float(np.median(bg[:, (rows > 300) & (rows < 600)])) > 128
    X = np.min((bg[None] - L) if light else (L - bg[None]), 3)
    return X, light


def to_depth(X, rows, g):
    u = 1 / (rows - g['vp_y'])
    ug = np.linspace(1 / (130 - g['vp_y']), 1 / (640 - g['vp_y']), NU)
    Xu = np.empty((X.shape[0], 4, NU), np.float32)
    for k in range(4):
        for n in range(X.shape[0]):
            Xu[n, k] = np.interp(ug[::-1], u[::-1], X[n, k][::-1])[::-1]
    w = int(round(CORE_U / abs(ug[1] - ug[0])))
    ker = np.concatenate([-np.ones(w) / (2 * w), np.ones(w) / w, -np.ones(w) / (2 * w)])
    M = np.apply_along_axis(lambda a: np.convolve(a, ker[::-1], 'same'), 2, Xu)
    return Xu, M, ug, 1 / (g['judge_y'] - g['vp_y'])


def votes(Mk, pts, ug, uj, C, binw=1.0, lead=0.0):
    tau = (ug - uj) / C
    m = (Mk > VOTE_THR) & (tau >= lead)[None, :]
    th = (pts[:, None] + tau[None, :])[m]
    h = np.bincount(np.floor((th - pts[0] + 1000) / binw).astype(int), Mk[m])
    return h, pts[0] - 1000


def speed(M, pts, ug, uj):
    def sharp(C, k):
        h, _ = votes(M[:, k], pts, ug, uj, C, binw=2.0)
        return (h ** 2).sum() / h.sum() ** 2
    coarse = np.geomspace(5e-6, 8e-5, 60)
    tot = sum(np.array([sharp(c, k) for c in coarse]) / max(sharp(c, k) for c in coarse) for k in range(4))
    c0 = coarse[int(np.argmax(tot))]
    fine = np.linspace(c0 * 0.92, c0 * 1.08, 81)
    per_lane = []
    tot = np.zeros(len(fine))
    for k in range(4):
        s = np.array([sharp(c, k) for c in fine])
        per_lane.append(float(fine[int(np.argmax(s))]))
        tot += s / s.max()
    return float(fine[int(np.argmax(tot))]), per_lane


def edges(p):
    i0 = int(np.argmin(abs(OFF)))
    seg = p[i0 - 20:i0 + 21]
    pk = seg.max()
    if pk < VOTE_THR:
        return None
    ipk = i0 - 20 + int(np.argmax(seg))
    half = pk / 2
    a = ipk
    while a > 0 and p[a - 1] >= half:
        a -= 1
    if a == 0:
        return None
    fa = OFF[a - 1] + (half - p[a - 1]) / (p[a] - p[a - 1])
    b = ipk
    while b < len(p) - 1 and p[b + 1] >= half:
        b += 1
    fb = None if b == len(p) - 1 else OFF[b] + (p[b] - half) / (p[b] - p[b + 1])
    return fa, fb, pk


def read(Xu, M, ug, uj, pts, C):
    du = ug[1] - ug[0]
    idx = np.arange(len(ug))
    out = []
    for k in range(4):
        h, h0 = votes(M[:, k], pts, ug, uj, C, lead=LEAD)
        hs = np.convolve(h, np.ones(9) / 9, 'same')
        for i in range(25, len(hs) - 25):
            if hs[i] <= 0 or hs[i] != hs[i - 20:i + 21].max():
                continue
            T0 = h0 + i
            prof = []
            for n in np.where((pts > T0 - VISIBLE) & (pts < T0 - LEAD))[0]:
                jj = ((uj + C * (T0 - pts[n]) + C * OFF) - ug[0]) / du
                if jj.min() >= 0 and jj.max() <= len(ug) - 1:
                    prof.append((pts[n], np.interp(jj, idx, Xu[n, k])))
            if len(prof) < 8:
                continue
            mean = np.mean([p for _, p in prof], 0)
            e = edges(mean)
            if e is None:
                continue
            fa, fb, pk = e
            fr, ce = [], []
            for t, p in prof:
                ee = edges(p)
                if ee is None:
                    continue
                fr.append(T0 + ee[0])
                if ee[1] is not None:            # centroid of the bright bar (half-maximum span +-3 ms)
                    s = (OFF >= ee[0] - 3) & (OFF <= ee[1] + 3)
                    w = np.clip(p[s], 0, None)
                    ce.append(T0 + (OFF[s] * w).sum() / w.sum())
            if len(fr) < 8:
                continue
            fr, ce = np.array(fr), np.array(ce)
            # medians: a few frames are spoiled by something passing over the lane
            mad = lambda a: float(1.4826 * np.median(abs(a - np.median(a))))
            out.append({'lane': k, 'T_front': float(np.median(fr)), 'front_sd': mad(fr),
                        'T_centre': float(np.median(ce)) if len(ce) >= 8 else None,
                        'centre_sd': mad(ce) if len(ce) >= 8 else None, 'frames': int(len(fr)),
                        'width_ms': None if fb is None else float(fb - fa), 'peak': float(pk),
                        'tail': float(mean[(OFF >= 25) & (OFF <= 55)].mean() / pk),
                        'head': float(mean[(OFF >= -55) & (OFF <= -25)].mean() / pk)})
    # kinds; the edge-to-centre distance is measured on the tap notes and used for hold heads
    for r in out:
        if r['tail'] < 0.15 and r['head'] < 0.15:
            r['kind'] = 'tap'
        elif r['tail'] > 0.4 and r['head'] < 0.15:
            r['kind'] = 'hold'
        else:
            r['kind'] = 'other'
    # Which feature to read: whichever scatters less from frame to frame on this recording's tap notes. On a dark
    # floor the bar glows and its near edge is soft, so the centroid wins; on a light floor the bar is dark at the
    # front and fades towards the back, so its centre is ill defined and the near edge wins. Hold heads are always
    # read by the near edge (their centre is not a note's), moved by the tap notes' edge-to-centre distance.
    taps = [r for r in out if r['kind'] == 'tap' and r['centre_sd'] is not None]
    med_c = float(np.median([r['centre_sd'] for r in taps])) if taps else np.inf
    med_f = float(np.median([r['front_sd'] for r in taps])) if taps else np.inf
    feature = 'centre' if med_c < med_f else 'front'
    clean = [r['T_centre'] - r['T_front'] for r in taps if r['centre_sd'] < SURE_SD and r['front_sd'] < 2 * SURE_SD]
    k_edge = float(np.median(clean)) if clean else 0.0
    for r in out:
        if feature == 'centre' and r['kind'] == 'tap' and r['T_centre'] is not None:
            r['T'], sd = r['T_centre'], r['centre_sd']
        else:
            r['T'], sd = r['T_front'] + k_edge, r['front_sd']
        r['sure'] = bool(sd is not None and sd < SURE_SD)
    out.sort(key=lambda r: r['T'])
    return out, k_edge, {'feature': feature, 'median_sd_centre_ms': med_c, 'median_sd_front_ms': med_f}


def grid_check(notes, bpm_lo=60, bpm_hi=300):
    """BPM and phase from the tap notes alone, and each note's distance to the nearest 1/16 or 1/12 line."""
    T = np.array([r['T'] for r in notes if r['kind'] in ('tap', 'shadow') and r['sure']])
    if len(T) < 20:
        return None

    def conc(bpm):
        p = 60000 / bpm / 4
        z = np.exp(2j * np.pi * T / p).mean()
        return abs(z), np.angle(z) / (2 * np.pi) * p % p
    grid = np.arange(bpm_lo, bpm_hi, 0.01)
    c = np.array([conc(b)[0] for b in grid])
    b0 = grid[int(np.argmax(c))]
    fine = np.arange(b0 - 0.02, b0 + 0.02, 0.0005)
    b = fine[int(np.argmax([conc(x)[0] for x in fine]))]
    ph = conc(b)[1]
    beat = 60000 / b
    for r in notes:
        r16 = (r['T'] - ph + beat / 8) % (beat / 4) - beat / 8
        r12 = (r['T'] - ph + beat / 6) % (beat / 3) - beat / 6
        r['grid_ms'], r['grid_div'] = (float(r16), 16) if abs(r16) <= abs(r12) else (float(r12), 12)
    second = sorted(c)[-2] if len(c) > 1 else 0
    return {'bpm': float(b), 'phase_ms': float(ph), 'concentration_1_16': float(conc(b)[0])}


def local_grid(notes, half=6000.0, bpms=np.arange(60, 400, 0.05)):
    """Leave-one-out local grid: for each note, the BPM and phase that best fit the sure tap notes within +-half ms
    (floor notes and sky-note shadows, not the note itself; 1/16 lines), then the note's distance to the nearest 1/16 or 1/12 line of that grid.
    Charts change BPM and subdivision; a local grid follows them. Chance level is reported with the times shuffled
    within each window (a note placed at random lands this close to a line this often)."""
    T = np.array([r['T'] for r in notes if r['kind'] in ('tap', 'shadow') and r['sure']])
    P = 60000 / bpms / 4
    rng = np.random.default_rng(0)
    for r in notes:
        nb = T[(abs(T - r['T']) < half) & (abs(T - r['T']) > 0.5)]
        r['local_ms'] = None
        if len(nb) < 8:
            continue
        Z = np.exp(2j * np.pi * nb[None, :] / P[:, None]).mean(1)
        i = int(np.argmax(abs(Z)))
        p, ph = P[i], np.angle(Z[i]) / (2 * np.pi) * P[i] % P[i]
        r16 = (r['T'] - ph + p / 2) % p - p / 2
        p12 = p * 4 / 3
        r12 = (r['T'] - ph + p12 / 2) % p12 - p12 / 2
        r['local_ms'] = float(r16 if abs(r16) <= abs(r12) else r12)
        r['local_bpm'] = float(bpms[i])
        r['local_conc'] = float(abs(Z[i]))
        x = r['T'] + rng.uniform(-p12, p12)
        c16 = (x - ph + p / 2) % p - p / 2
        c12 = (x - ph + p12 / 2) % p12 - p12 / 2
        r['chance_ms'] = float(c16 if abs(c16) <= abs(c12) else c12)


def summary(notes, grid):
    s = {}
    for kind in ('tap', 'tap_sure', 'shadow_sure', 'hold', 'hold_sure', 'other'):
        base = kind.replace('_sure', '')
        sel = [n for n in notes if n['kind'] == base and n.get('local_ms') is not None and (n['sure'] or base == kind)]
        r = np.array([n['local_ms'] for n in sel])
        lanes = np.array([n['lane'] for n in sel])
        ch = np.array([n['chance_ms'] for n in sel])
        on = np.abs(r) < 4
        d = {'n': int(len(r)), 'on_grid_4ms': float(on.mean()) if len(r) else None,
             'chance_on_grid_4ms': float((np.abs(ch) < 4).mean()) if len(r) else None,
             'sd_on_grid_ms': float(r[on].std()) if on.sum() > 1 else None,
             'mean_on_grid_ms': float(r[on].mean()) if on.sum() else None}
        d['lanes'] = [{'n': int((on & (lanes == k)).sum()), 'mean_ms': float(r[on & (lanes == k)].mean()) if (on & (lanes == k)).sum() else None,
                       'se_ms': float(r[on & (lanes == k)].std() / np.sqrt((on & (lanes == k)).sum())) if (on & (lanes == k)).sum() > 1 else None}
                      for k in range(4)]
        s[kind] = d
    return s


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    for name in a.names:
        L, rows, pts, g, S = load(a.cache, name)
        X, light = likeness(L, rows, g)
        Xu, M, ug, uj = to_depth(X, rows, g)
        C, per_lane = speed(M, pts, ug, uj)
        notes, k_edge, by = read(Xu, M, ug, uj, pts, C)
        colour(notes, S, rows, pts, g, C, light)
        grid = grid_check(notes)
        local_grid(notes)
        summ = summary(notes, grid) if grid else None
        res = {'name': name, 'light_floor': light, 'speed_u_per_ms': C, 'speed_per_lane': per_lane,
               'ms_far_to_line': float((ug[0] - uj) / C), 'edge_to_centre_ms': k_edge, 'read_by': by, 'grid': grid, 'summary': summ,
               'notes': notes}
        (RESULTS / f'notes_{name}.json').write_text(json.dumps(res, ensure_ascii=False) + '\n')
        print(f'{name}: floor {"light" if light else "dark"}, speed {C:.4g} (lanes {", ".join(f"{c:.4g}" for c in per_lane)}), '
              f'far->line {res["ms_far_to_line"]:.0f} ms, read by {by["feature"]} '
              f'(per-frame sd: centre {by["median_sd_centre_ms"]:.2f}, edge {by["median_sd_front_ms"]:.2f} ms)')
        if grid:
            print(f'   main BPM {grid["bpm"]:.3f} (1/16 concentration {grid["concentration_1_16"]:.2f}); lanes below use the local grid')
            for kind, d in summ.items():
                ln = ' '.join(f'L{k}:{x["mean_ms"]:+.2f}±{x["se_ms"]:.2f}(n{x["n"]})' if x['se_ms'] is not None else f'L{k}:-'
                              for k, x in enumerate(d['lanes']))
                print(f'   {kind:9s} n={d["n"]:4d} on local grid {d["on_grid_4ms"] or 0:.2f} (chance {d["chance_on_grid_4ms"] or 0:.2f}) '
                      f'sd {d["sd_on_grid_ms"] or 0:.2f}  {ln}')


if __name__ == '__main__':
    main()
