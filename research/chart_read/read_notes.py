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
    into sharp peaks. Found from the video alone: first per 8 s window, then the median of the windows with a clear
    peak (menus around the song and sections where the track tilts gave wrong whole-song peaks: DREAD AREA), then
    refined per lane and checked to agree across lanes.
 4. Notes. Peaks of the votes are candidates. For each, the lane's profile along depth is followed through the frames
    up to 40 ms before T (closer than that, hit effects that depend on the player's tap cover the line). Each frame
    gives a near edge and a centroid of the bar, each a time the note reaches the line. T is the plain median over
    frames of whichever of the two is more precise on this recording (dark floor: centroid; light floor: near edge).
    How sure T is comes from a weighted fit in which each frame counts by its precision: far away one pixel row is
    several ms, close in a fraction of one, so a few coarse far frames no longer make a note look unsure. The weighted
    value itself is not used for T: leaning on the close frames shifted some lanes by 0.1-0.4 ms (the 3D bar's side
    shows more close up). A note is 'sure' when that fit's standard error is under SURE_SE and most frames agree.
 5. Kind, from the bar frame by frame: a tap note's bar ends within the profile and has the usual width (what lies
    behind it does not matter: in a fast stream that is the next note); a hold head's body runs on past the profile.
    Everything else is 'other' (overlaps with arcs, effects). On a light floor the short bars are split by colour:
    saturated = floor note ('tap'), grey = the shadow a sky note casts ('shadow'). Hold heads are read by the near
    edge plus the tap notes' edge-to-centre distance.
 6. Check without taps (local_grid): each note against the beat grid fitted to its sure neighbours (leave-one-out,
    +-6 s, BPM and phase free, 1/16 and 1/12 lines); chance level reported alongside.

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
ESTIMATE = 'median'      # T from the plain median of the frames; 'weighted' leans on the close frames, which shifted
                         # some lanes by 0.1-0.4 ms (the 3D bar's side shows more close up), so it is not used for T
ROBUST_FLOOR = 0.5       # ms added to every frame's precision (the bar is not a perfect edge even close up)
SURE_SE = 0.5            # ms: a note whose time is known this well (weighted over its frames) is 'sure'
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


SAT_WEIGHT = 0.0         # dark floor: subtract this x the colour saturation above the floor's (notes are near white,
                         # arcs over them strongly coloured)


def likeness(L, rows, g, S=None):
    bg = np.median(L[::5], 0)
    light = float(np.median(bg[:, (rows > 300) & (rows < 600)])) > 128
    X = np.min((bg[None] - L) if light else (L - bg[None]), 3)
    if not light and S is not None and SAT_WEIGHT:
        sbg = np.median(S[::5], 0)
        X = X - SAT_WEIGHT * np.clip(S - sbg[None], 0, None)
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
    # coarse speed per 8 s window, then the median of the windows with a clear peak: menus before and after the song
    # and sections where the track tilts (DREAD AREA) give wrong peaks that can win a whole-song vote
    best = []
    for a in np.arange(pts[0], pts[-1] - 8000, 8000):
        sel = (pts >= a) & (pts < a + 8000)
        sc = np.zeros(len(coarse))
        for k in range(4):
            for ci, c in enumerate(coarse):
                h, _ = votes(M[sel, k], pts[sel], ug, uj, c, binw=2.0)
                sc[ci] += (h ** 2).sum() / max(h.sum(), 1) ** 2 if h.sum() > 0 else 0
        if sc.max() > 2.5 * np.median(sc):
            best.append(coarse[int(np.argmax(sc))])
    if best:
        c0 = float(np.median(best))
    else:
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


def robust(v, px, base=0.3, floor=None, cut=3.0):
    """Weighted mean of per-frame readings v (ms), each worth px ms per pixel row (its precision is about
    base x px, plus floor), leaving out frames more than cut sigmas off. Returns T, its standard error (scaled up
    when the frames scatter more than their precision explains), frames used and the plain scatter of those."""
    floor = ROBUST_FLOOR if floor is None else floor
    ok = np.isfinite(v)
    if ok.sum() < 3:
        return {'T': None, 'se': None, 'n': int(ok.sum()), 'scatter': None, 'median': None}
    sig = np.sqrt((base * px) ** 2 + floor ** 2)
    use = ok.copy()
    m = float(np.median(v[ok]))
    for _ in range(6):
        w = 1 / sig[use] ** 2
        m = float((v[use] * w).sum() / w.sum())
        new = ok & (abs(v - m) <= cut * sig + 0.5)
        if new.sum() < 3 or (new == use).all():
            break
        use = new
    w = 1 / sig[use] ** 2
    m = float((v[use] * w).sum() / w.sum())
    chi = float((((v[use] - m) / sig[use]) ** 2).sum() / max(1, use.sum() - 1))
    se = float(np.sqrt(1 / w.sum()) * np.sqrt(max(1.0, chi)))
    return {'T': m, 'se': se, 'n': int(use.sum()), 'scatter': float(np.std(v[use])), 'median': float(np.median(v[ok]))}


def read(Xu, M, ug, uj, pts, C, light=False):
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
            # per frame: near edge, far edge, centroid of the bar, and how many ms one pixel row is worth there
            # (far away a row covers several ms, close in a fraction of one: a far frame's reading is much coarser)
            fr, fb_, ce, px, after = [], [], [], [], []
            for t, p in prof:
                ee = edges(p)
                if ee is None:
                    continue
                y = 1 / (uj + C * (T0 - t))                   # rows below the vanishing point
                fr.append(T0 + ee[0])
                px.append(1 / (C * y * y))
                # does a body go on behind the near edge (a hold) or not (a note; light-floor notes fade behind the
                # front, so their far edge is often not found, but nothing is left 30-55 ms behind the front)
                sel = (OFF >= ee[0] + 30) & (OFF <= ee[0] + 55)
                after.append(float(p[sel].mean() / ee[2]) if sel.any() else np.nan)
                if ee[1] is not None:
                    s_ = (OFF >= ee[0] - 3) & (OFF <= ee[1] + 3)
                    w = np.clip(p[s_], 0, None)
                    ce.append(T0 + (OFF[s_] * w).sum() / w.sum())
                    fb_.append(ee[1] - ee[0])
                else:
                    ce.append(np.nan)
                    fb_.append(np.nan)
            if len(fr) < 8:
                continue
            fr, ce, fb_, px = map(np.array, (fr, ce, fb_, px))
            out.append({'lane': k, 'front': robust(fr, px), 'centre': robust(ce, px), 'frames': int(len(fr)),
                        'body_after': float(np.nanmedian(after)) if np.isfinite(after).any() else None,
                        'far_edge_share': float(np.isfinite(fb_).mean()),
                        'width_ms': float(np.nanmedian(fb_)) if np.isfinite(fb_).any() else None,
                        'width_ms_mean_profile': None if fb is None else float(fb - fa), 'peak': float(pk),
                        'tail': float(mean[(OFF >= 25) & (OFF <= 55)].mean() / pk),
                        'head': float(mean[(OFF >= -55) & (OFF <= -25)].mean() / pk)})
    # kinds, from the bar itself frame by frame (not from what lies before or after it, which in a fast stream is the
    # next note): a tap note's bar ends within the profile in most frames and has the usual width; a hold head's body
    # runs on past the profile
    clean = [r['width_ms'] for r in out if r['tail'] < 0.15 and r['head'] < 0.15 and r['width_ms'] is not None]
    w0 = float(np.median(clean)) if clean else 25.0
    for r in out:
        ba = r['body_after']
        if (r['far_edge_share'] >= 0.6 and r['width_ms'] is not None and 0.6 * w0 <= r['width_ms'] <= 1.5 * w0) \
                or (light and ba is not None and ba < 0.2):
            r['kind'] = 'tap'
        elif r['far_edge_share'] < 0.4 and r['head'] < 0.15 and (ba is None or ba > 0.4):
            r['kind'] = 'hold'
        else:
            r['kind'] = 'other'
    # Which feature to read: whichever is more precise on this recording's tap notes. On a dark floor the bar glows
    # and its near edge is soft, so the centroid wins; on a light floor the bar is dark at the front and fades towards
    # the back, so its centre is ill defined and the near edge wins. Hold heads are always read by the near edge,
    # moved by the tap notes' edge-to-centre distance.
    taps = [r for r in out if r['kind'] == 'tap' and r['centre']['se'] is not None and r['front']['se'] is not None]
    med_c = float(np.median([r['centre']['se'] for r in taps])) if taps else np.inf
    med_f = float(np.median([r['front']['se'] for r in taps])) if taps else np.inf
    feature = 'centre' if med_c < med_f else 'front'
    both = [r['centre']['T'] - r['front']['T'] for r in taps if r['centre']['se'] < SURE_SE and r['front']['se'] < 2 * SURE_SE]
    k_edge = float(np.median(both)) if both else 0.0
    for r in out:
        use = r['centre'] if (feature == 'centre' and r['kind'] == 'tap' and r['centre']['T'] is not None) else r['front']
        r['T'] = use['T'] + (0.0 if use is r['centre'] else k_edge) if use['T'] is not None else None
        r['se'], r['frames_used'] = use['se'], use['n']
        r['T_median'] = use['median'] + (0.0 if use is r['centre'] else k_edge) if use.get('median') is not None else None
        r['T_weighted'] = r['T']
        if ESTIMATE == 'median' and r['T_median'] is not None:
            r['T'] = r['T_median']
        r['sure'] = bool(use['se'] is not None and use['se'] < SURE_SE and use['n'] >= 6 and use['n'] >= 0.5 * r['frames'])
        # kept for the older readers (check_taps, trends, compare_plays use T, kind, sure)
        r['T_front'] = r['front']['T'] + 0.0 if r['front']['T'] is not None else None
        r['T_centre'] = r['centre']['T']
        r['front_sd'], r['centre_sd'] = r['front']['scatter'], r['centre']['scatter']
    out = [r for r in out if r['T'] is not None]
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
    ap.add_argument('--lead', type=float, default=None, help='ms before the hit closer than which frames are not used')
    ap.add_argument('--tag', default='', help='suffix for the output file (experiments)')
    ap.add_argument('--estimate', choices=('median', 'weighted'), default=None)
    ap.add_argument('--robust-floor', type=float, default=None)
    ap.add_argument('--sat-weight', type=float, default=None)
    a = ap.parse_args()
    global LEAD, ESTIMATE, ROBUST_FLOOR, SAT_WEIGHT
    if a.lead is not None:
        LEAD = a.lead
    if a.estimate:
        ESTIMATE = a.estimate
    if a.robust_floor is not None:
        ROBUST_FLOOR = a.robust_floor
    if a.sat_weight is not None:
        SAT_WEIGHT = a.sat_weight
    RESULTS.mkdir(exist_ok=True)
    for name in a.names:
        L, rows, pts, g, S = load(a.cache, name)
        X, light = likeness(L, rows, g, S)
        Xu, M, ug, uj = to_depth(X, rows, g)
        C, per_lane = speed(M, pts, ug, uj)
        notes, k_edge, by = read(Xu, M, ug, uj, pts, C, light)
        colour(notes, S, rows, pts, g, C, light)
        grid = grid_check(notes)
        local_grid(notes)
        summ = summary(notes, grid) if grid else None
        res = {'name': name, 'lead_ms': LEAD, 'light_floor': light, 'speed_u_per_ms': C, 'speed_per_lane': per_lane,
               'ms_far_to_line': float((ug[0] - uj) / C), 'edge_to_centre_ms': k_edge, 'read_by': by, 'grid': grid, 'summary': summ,
               'notes': notes}
        (RESULTS / f'notes_{name}{a.tag}.json').write_text(json.dumps(res, ensure_ascii=False) + '\n')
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
