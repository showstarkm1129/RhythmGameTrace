"""Sky notes on a dark floor: find the floating boxes in every frame and fit when each reaches the judgement line.

On a light floor a sky note's time is read from the grey shadow it casts (read_notes.py, kind 'shadow'); on a dark
floor no shadow shows, so the box itself is followed. Anything moving with the scene, at any height, appears scaled
about the vanishing point: a point at P on the judgement plane is drawn, tau ms before it gets there, at
vp + (P - vp) x s, with s = u_j / (u_j + C x tau) (u_j and C as in read_notes.py). So the inverse of its distance
from the vanishing point, w = 1 / |p - vp|, is a straight line in time with slope -C / (u_j |P - vp|); where the line
reaches 1 / |P - vp| the box is at the judgement plane. Two unknowns per box (T and |P - vp|), fitted from all the
frames 40-650 ms before it arrives; the height never needs to be known. The line is fitted with each frame weighted
by r^4: a pixel of error in r moves w by 1/r^2, so far (small) boxes are much coarser. Against the plain fit this let
416 instead of 181 boxes pass a 1 ms fit, and at the 2 ms limit used for 'sure' 568 instead of 426, with the same
agreement with taps and the beat grid (2026-11-28, three dark songs). Tried and dropped: the box's width also grows
with the scene, so 1/width is a second straight line reaching zero at the same moment; but the times from it were
7.6 ms off those from the distance with 6.5 ms scatter and hardly met the beat grid (10-18%): the width of a 3D box
seen at an angle and partly covered is not a clean measure. Also tried: a looser box colour on light floors, to catch
boxes far away over the dark backdrop beyond the track (they show as (189,136,199)); on Telepa it found 5256 pieces
instead of ~1200 and fewer sure boxes (16 instead of 27): the extra pieces broke the tracking.

Detection: on a dark floor steel-blue pixels (B - R > 50, B > 120, G - R between 5 and 55: cyan arcs have far more
green); on a light floor lavender ones (B - G > 28, B - R between 20 and 60, R between 100 and 190); joined into
pieces wider than they are tall. On a light floor the shadows already give sky notes (read_notes.py); the boxes add
those whose shadow was not read. Tracking: pieces in later frames along the same direction from the vanishing point
(within 1.5 degrees) and further out.

    .venv/bin/python research/chart_read/sky_boxes.py osnw     -> results/sky_<name>.json (kept out of git)
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import DEFAULT_CACHE, DEFAULT_VIDEOS, PAIR  # noqa: E402
from geometry import load_geometry  # noqa: E402

W, H = 1194, 834
LEAD, VISIBLE = 40.0, 650.0
MAX_H = 140      # px; a wide sky note close to the line is up to ~130 px tall (60 cut tracks short before the line)
# The camera constant of the height correction, fitted once on Cataclysm Cry (osnw) by how many boxes land on the
# beat grid of its floor notes (0.25 -> 0.62), then applied unchanged to the two DEINOS PHAINEIN plays, which it
# improved the same way (0.24 -> 0.55, 0.16 -> 0.46). The heights it multiplies come out at 0.03-0.04 for things on
# the floor and 0.54-0.58 for sky notes in all three, as expected of notes placed at one sky height.
K_CAMERA = 0.42
SKY_HEIGHT = (0.45, 0.65)
LOW_HEIGHT = (-0.1, 0.12)   # dark floor: blue boxes at floor height are sky notes on low arcs (floor notes are white
                            # there); checked against taps they read as well as floor notes (sd 15.7 ms, 4% beyond 40)
                            # boxes in between (0.25-0.45) did not (sd 29 ms, 17% beyond 40) and are not used
SURE_FIT_MS, SURE_NEAREST_MS = 2.0, 100.0
WEIGHTED = True


def detect(video, light=False):
    pk = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                         '-of', 'csv=p=0', str(video)], capture_output=True, text=True, check=True).stdout.split()
    pts = np.sort(np.array([float(v) for v in pk if v not in ('', 'N/A')])) * 1000
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-hwaccel', 'videotoolbox', '-i', str(video), '-vf', f'scale={W}:{H}',
                          '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE,
                         bufsize=W * H * 3 * 4)
    out, n = [], 0
    while True:
        b = p.stdout.read(W * H * 3)
        if len(b) < W * H * 3 or n >= len(pts):
            break
        f = np.frombuffer(b, np.uint8).reshape(H, W, 3).astype(np.int16)
        R, G, B = f[..., 0], f[..., 1], f[..., 2]
        if light:    # lavender boxes on a light floor (floor ~240 grey or a faint lavender tint; cyan arcs B-R > 100)
            m = ((B - G) > 28) & ((B - R) > 20) & ((B - R) < 60) & (R > 100) & (R < 190)
        else:          # steel-blue boxes on a dark floor
            m = ((B - R) > 50) & (B > 120) & ((G - R) > 5) & ((G - R) < 55)
        m[:, :60] = False                                   # the life gauge on the left edge
        m[:230, 830:] = False                               # score and song panel, top right
        k, lab, st, cen = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
        for i in range(1, k):
            x, y, w, h, a = st[i]
            if a >= 12 and w >= 1.6 * h and h <= MAX_H:
                out.append((n, float(pts[n]), float(cen[i][0]), float(cen[i][1]), int(w), int(h), int(a)))
        n += 1
    p.wait()
    return np.array(out), pts[:n]


def join_chains(chains, D, ang, rad, gap_frames=10, tol=0.03):
    """A box is sometimes lost for a few frames (an effect or an arc passes over it) and picked up again as a new
    chain. Join a chain to a later one on the same ray (within 1.5 degrees) that starts within gap_frames of its end,
    further out, and lies on the straight line w(t) of the earlier one (within tol of w)."""
    order = sorted(range(len(chains)), key=lambda c: D[chains[c][0], 0])
    starts = np.array([D[chains[c][0], 0] for c in order])
    taken = set()
    out = []
    for oi, c in enumerate(order):
        if c in taken:
            continue
        cur = list(chains[c])
        taken.add(c)
        while True:
            end_f = D[cur[-1], 0]
            a_cur = float(np.median(ang[cur]))
            lo, hi = np.searchsorted(starts, end_f + 1), np.searchsorted(starts, end_f + gap_frames + 1)
            best = None
            if len(cur) >= 3:
                t = D[cur, 1]
                fit = np.polyfit(t, 1 / rad[cur], 1)
            for k in range(lo, hi):
                d = order[k]
                if d in taken:
                    continue
                nxt = chains[d]
                if abs(np.angle(np.exp(1j * (float(np.median(ang[nxt])) - a_cur)))) > np.radians(1.5) or rad[nxt[0]] < rad[cur[-1]]:
                    continue
                if len(cur) >= 3:
                    pred = np.polyval(fit, D[nxt, 1])
                    if np.median(abs(1 / rad[nxt] - pred) * rad[nxt]) > tol:
                        continue
                best = d
                break
            if best is None:
                break
            cur += list(chains[best])
            taken.add(best)
        out.append(cur)
    return out


def track(D, g, C):
    """Link pieces into boxes along rays from the vanishing point and fit T per box."""
    vx, vy = g['vp_x'], g['vp_y']
    uj = 1 / (g['judge_y'] - vy)
    ang = np.arctan2(D[:, 3] - vy, D[:, 2] - vx)
    rad = np.hypot(D[:, 2] - vx, D[:, 3] - vy)
    used = np.zeros(len(D), bool)
    order = np.argsort(D[:, 1])
    by_frame = {}
    for i in order:
        by_frame.setdefault(int(D[i, 0]), []).append(i)
    boxes, chains = [], []
    for i in order:
        if used[i]:
            continue
        chain = [i]
        used[i] = True
        cur = i
        miss = 0
        f = int(D[i, 0]) + 1
        last = int(D[:, 0].max())
        while miss <= 2 and f <= last:
            cands = [j for j in by_frame.get(f, []) if not used[j] and abs(np.angle(np.exp(1j * (ang[j] - ang[cur])))) < np.radians(1.5)
                     and rad[cur] <= rad[j] <= rad[cur] * 1.25]
            if cands:
                j = min(cands, key=lambda q: abs(rad[q] - rad[cur]))
                chain.append(j)
                used[j] = True
                cur = j
                miss = 0
            else:
                miss += 1
            f += 1
        chains.append(chain)
    for chain in join_chains(chains, D, ang, rad):
        if len(chain) < 6:
            continue
        t = D[chain, 1]
        w = 1 / rad[chain]
        # w = a + b t ; b = -C / (uj R) ; at T: w = 1 / R
        A = np.vstack([np.ones(len(t)), t]).T
        sol, res, *_ = np.linalg.lstsq(A, w, rcond=None)
        a, b = sol
        if b >= 0:
            continue
        R = -C / (uj * b)
        T = (1 / R - a) / b
        keep = (t > T - VISIBLE) & (t < T - LEAD)
        if keep.sum() < 6:
            continue
        # a pixel of error in r moves w = 1/r by 1/r^2: far (small) boxes are much coarser, so weight by r^4
        # (WEIGHTED; the plain fit is kept for comparison)
        rr = rad[chain][keep]
        sw = rr ** 2 / np.median(rr ** 2) if WEIGHTED else np.ones(keep.sum())
        sol, *_ = np.linalg.lstsq(A[keep] * sw[:, None], w[keep] * sw, rcond=None)
        a, b = sol
        if b >= 0:
            continue
        R = -C / (uj * b)
        T = (1 / R - a) / b
        resid_t = (w[keep] - (a + b * t[keep])) / abs(b)          # each frame's miss, in ms of time
        sd_t = float(np.sqrt(np.average(resid_t ** 2, weights=sw ** 2)))   # scatter about the line (weighted), ms
        phi = float(np.median(ang[chain]))
        P = np.array([vx, vy]) + R * np.array([np.cos(phi), np.sin(phi)])
        # height: with the camera tilted down, a point up in the air is nearer the camera (in depth along its view)
        # than a floor point crossing the same plane, so its w changes faster relative to its value. tau0 = u_j / C
        # is that time scale for the floor; D0 the judgement line's distance below the vanishing point. The relative
        # height a (0 = floor) follows from the slope and the direction alone: a = 1 - sin(phi) / (-b tau0 D0).
        # T0 is the time ignoring height; the height correction is tau0 x a x K (K a camera constant, fitted once)
        tau0 = uj / C
        D0 = g['judge_y'] - vy
        a_h = 1 - np.sin(phi) / (-b * tau0 * D0)
        # a real box grows with the scene: its width over its distance from the vanishing point stays put
        size = D[chain, 4][keep] * w[keep]
        size_cv = float(np.std(size) / np.mean(size))
        nearest = float(T - t[keep].max())                    # how close to the line the box was followed (ms)
        boxes.append({'nearest_ms': nearest, 'size_cv': size_cv, 'T0': float(T), 'height': float(a_h), 'tau0': float(tau0), 'R': float(R), 'x_judge': float(P[0]),
                      'y_judge': float(P[1]), 'frames': int(keep.sum()), 'fit_sd_ms': sd_t})
    return boxes


def merge(name, boxes, g):
    """Add the sky boxes to results/notes_<name>.json as kind 'sky_box' (replacing earlier ones). Only boxes at sky
    height are sky notes (those at floor height are floor objects already read by read_notes.py). Sure: the line fits
    within SURE_FIT_MS and the box was followed to within SURE_NEAREST_MS of the line (boxes lost far away are
    extrapolated a long way). Of two boxes within 20 ms and 60 px, the better fitted one is kept."""
    path = RESULTS / f'notes_{name}.json'
    R = json.loads(path.read_text())
    lw = g['lane_width_at_judge']
    x0 = g['c_a'] + g['c_b'] * g['judge_y'] - 2 * lw
    sky = []
    shadows = [(n['T'], n['lane']) for n in R['notes'] if n['kind'] == 'shadow' and n['sure']]
    light = R['light_floor']
    floor_notes = [(n['T'], n['lane']) for n in R['notes'] if n['kind'] in ('tap', 'hold') and n['sure']]
    for b in sorted(boxes, key=lambda q: q['fit_sd_ms']):
        low = not light and LOW_HEIGHT[0] < b['height'] < LOW_HEIGHT[1]
        if not (SKY_HEIGHT[0] < b['height'] < SKY_HEIGHT[1] or low):
            continue
        T = b['T0'] + b['tau0'] * b['height'] * K_CAMERA
        if any(abs(T - q['T']) < 20 and abs(b['x_judge'] - q['x_judge']) < 60 for q in sky):
            continue
        lane = int(np.clip((b['x_judge'] - x0) // lw, 0, 3))
        if any(abs(T - t_) < 20 and abs(lane - l_) <= 1 for t_, l_ in shadows):
            continue                                       # already read from its shadow
        if low and any(abs(T - t_) < 25 and lane == l_ for t_, l_ in floor_notes):
            continue                                       # already read as a floor note or hold
        sky.append({'kind': 'sky_box', 'T': T, 'x_judge': b['x_judge'], 'y_judge': b['y_judge'],
                    'lane': lane, 'height': b['height'], 'low': bool(low),
                    'fit_sd_ms': b['fit_sd_ms'], 'nearest_ms': b['nearest_ms'], 'frames': b['frames'],
                    'sure': bool(b['fit_sd_ms'] < SURE_FIT_MS and b['nearest_ms'] < SURE_NEAREST_MS)})
    R['notes'] = [n for n in R['notes'] if n['kind'] != 'sky_box'] + sky
    R['notes'].sort(key=lambda n: n['T'])
    from read_notes import local_grid                     # beat grid of the floor notes, for the boxes too
    local_grid(R['notes'])
    R['sky_boxes'] = {'k_camera': K_CAMERA, 'found': len(sky), 'sure': sum(q['sure'] for q in sky)}
    path.write_text(json.dumps(R, ensure_ascii=False) + '\n')
    print(f"{name}: sky boxes {len(sky)}, sure {R['sky_boxes']['sure']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--videos', default=DEFAULT_VIDEOS, type=Path)
    ap.add_argument('--merge-only', action='store_true', help='reuse results/sky_<name>.json, only merge again')
    ap.add_argument('--detect', action='store_true', help='detect again even if the detections are cached')
    ap.add_argument('--plain', action='store_true', help='unweighted line fit (for comparison)')
    ap.add_argument('--tag', default='', help='suffix for results/sky_<name><tag>.json; with a tag the notes are not changed')
    a = ap.parse_args()
    global WEIGHTED
    WEIGHTED = not a.plain
    for name in a.names:
        g = load_geometry(name)
        if a.merge_only:
            merge(name, json.loads((RESULTS / f'sky_{name}.json').read_text()), g)
            continue
        C = json.loads((RESULTS / f'notes_{name}.json').read_text())['speed_u_per_ms']
        light = json.loads((RESULTS / f'notes_{name}.json').read_text())['light_floor']
        cache = Path(DEFAULT_CACHE) / f'{name}_skydet.npy'          # detections, so tracking can be redone quickly
        if cache.is_file() and not a.detect:
            D = np.load(cache)
        else:
            D, pts = detect(a.videos / PAIR[name][1], light)
            np.save(cache, D)
        boxes = track(D, g, C)
        (RESULTS / f'sky_{name}{a.tag}.json').write_text(json.dumps(boxes) + '\n')
        if not a.tag:
            merge(name, boxes, g)
        else:
            print(name, a.tag, len(boxes), 'boxes')


if __name__ == '__main__':
    main()
