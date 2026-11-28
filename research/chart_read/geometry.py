"""Where Arcaea's floor lanes and judgement line are, fitted to one recording (not assumed from the layout).

The median of frames sampled through the play leaves the still parts of the screen: the three lane divider lines and
the judgement line (on a light floor they are darker than the floor, so the median is inverted first). Each divider is found row by row as a thin bright line (sub-pixel peak) near where the usual
layout puts it, and fitted with a straight line. Lane width and centres follow from the dividers; the vanishing
point is where they meet. The judgement line's row is the centroid of its bright band.

Coordinates: the touch point grid (1194x834 for an iPad). A recording whose camera moves (DREAD AREA tilts the
track) gives blurred lines and large residuals; that is reported, not hidden.

    .venv/bin/python research/chart_read/geometry.py osnw     -> results/geometry_osnw.json
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import DEFAULT_VIDEOS, PAIR  # noqa: E402

W, H = 1194, 834
# the usual layout, only as a starting point for the search: vanishing point and lane width at the judgement line
SEED_VP = (597.0, 45.0)
SEED_W_AT = (678.0, 265.0)


def lane_width(g, y):
    return g['w_slope'] * (np.asarray(y, float) - g['vp_y'])


def lane_center(g, k, y):
    """x of lane k's centre (k = 0..3, left to right) at row y."""
    y = np.asarray(y, float)
    return g['c_a'] + g['c_b'] * y + (k - 1.5) * lane_width(g, y)


def load_geometry(name):
    return json.loads((RESULTS / f'geometry_{name}.json').read_text())


def median_frame(video, start_s=15, every_s=0.5, n=360):
    cmd = ['ffmpeg', '-v', 'error', '-ss', str(start_s), '-i', str(video), '-vf', f'fps={1 / every_s},scale={W}:{H},format=gray',
           '-frames:v', str(n), '-f', 'rawvideo', '-']
    b = subprocess.run(cmd, capture_output=True, check=True).stdout
    F = np.frombuffer(b, np.uint8).reshape(-1, H, W)
    return np.median(F, 0)


def row_peaks(med, y, thr=2.5):
    r = med[y - 2:y + 3].mean(0)
    c = r - np.convolve(r, np.ones(15) / 15, 'same')
    i = np.where((c[1:-1] > c[:-2]) & (c[1:-1] >= c[2:]) & (c[1:-1] > thr))[0] + 1
    den = c[i - 1] - 2 * c[i] + c[i + 1]
    return i + (c[i - 1] - c[i + 1]) / (2 * np.where(den == 0, -1e-9, den))


def fit(med):
    vx, vy = SEED_VP
    floor = np.median(med[400:600, int(vx - 200):int(vx + 200)])
    if floor > 128:                            # light floor: the lines are darker than the floor
        med = 255 - med
    s0 = SEED_W_AT[1] / (SEED_W_AT[0] - vy)
    ys = np.arange(160, 661, 4)
    lines = []
    for j in (-1, 0, 1):                       # left divider, centre divider, right divider
        P = []
        for y in ys:
            xp = vx + j * s0 * (y - vy)
            p = row_peaks(med, y)
            if len(p):
                q = p[np.argmin(abs(p - xp))]
                if abs(q - xp) < 6:
                    P.append((y, q))
        P = np.array(P)
        b, a = np.polyfit(P[:, 0], P[:, 1], 1)
        res = P[:, 1] - (a + b * P[:, 0])
        lines.append({'a': a, 'b': b, 'rows': len(P), 'resid_sd_px': float(res.std()), 'resid_max_px': float(abs(res).max())})
    L, C, R = lines
    w_slope = (R['b'] - L['b']) / 2             # lane width = w_slope * (y - vp_y)
    vp_y = -(R['a'] - L['a']) / (R['b'] - L['b'])
    # judgement line: bright band below the lanes' lower part, centroid of brightness above the floor
    xs = slice(int(vx - 300), int(vx + 300))
    prof = med[600:760, xs].mean(1)
    base = np.median(prof)
    k = int(np.argmax(prof))
    lo, hi = k, k
    while lo > 0 and prof[lo - 1] - base > 0.25 * (prof[k] - base):
        lo -= 1
    while hi < len(prof) - 1 and prof[hi + 1] - base > 0.25 * (prof[k] - base):
        hi += 1
    wts = prof[lo:hi + 1] - base
    judge_y = 600 + float((np.arange(lo, hi + 1) * wts).sum() / wts.sum())
    # is it level? centroid in the left and right thirds of the track
    tilt = []
    for x0 in (int(vx - 450), int(vx + 150)):
        pr = med[600:760, x0:x0 + 300].mean(1) - base
        tilt.append(600 + float((np.arange(lo, hi + 1) * pr[lo:hi + 1]).sum() / pr[lo:hi + 1].sum()))
    return {'c_a': C['a'], 'c_b': C['b'], 'w_slope': w_slope, 'vp_y': vp_y, 'vp_x': C['a'] + C['b'] * vp_y,
            'judge_y': judge_y, 'judge_band': [600 + lo, 600 + hi], 'judge_left_right_y': tilt,
            'dividers': lines, 'lane_width_at_judge': float(w_slope * (judge_y - vp_y))}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--videos', default=DEFAULT_VIDEOS, type=Path)
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    for name in a.names:
        g = fit(median_frame(a.videos / PAIR[name][1]))
        (RESULTS / f'geometry_{name}.json').write_text(json.dumps(g, indent=1) + '\n')
        print(name, json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in g.items() if k != 'dividers'}))
        for d in g['dividers']:
            print('   divider rows', d['rows'], 'resid sd %.2f max %.2f px' % (d['resid_sd_px'], d['resid_max_px']))


if __name__ == '__main__':
    main()
