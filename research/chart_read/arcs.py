"""Arcs from the chart picture (chart_image.py): where the arcs are across the floor at each hit time, checked
across plays, then how far the finger tracing an arc is from it, and whether it runs ahead or behind.

Across the screen, a point's x at the judgement line depends only on its position across the floor, not on its
height, so the finger's x while tracing an arc can be compared with the arc's position across the floor. That
position is read without taps from three things in the chart picture: pink and blue arcs lying on the floor (sharp),
and the grey shadows that arcs up in the air cast on the floor. The coloured bands of arcs up in the air are smeared
in the picture and give a wrong position; they are kept (no way yet to tell them apart from arcs on the floor) and
are the main known error.

Masks: pink = R - G > 45, blue = B - R > 75 (minus the holds found by holds.py), shadow = darker than the floor by
30 with little colour; only inside the floor; only pieces longer than 120 ms (not notes or effects).

    .venv/bin/python research/chart_read/arcs.py lfdy1 lfdy3 lfdy4   -> results/arcs_summary_<names>.json
"""
import argparse
import itertools
import json
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import CAPTURES, DEFAULT_CACHE, PAIR, RESULTS as SYNC_RESULTS, taps_from_log  # noqa: E402
from compare_plays import compare  # noqa: E402
from geometry import lane_center, load_geometry  # noqa: E402
from holds import picture  # noqa: E402

KINDS = ('pink', 'blue', 'shadow')
MIN_STROKE = 300.0       # ms: touches at least this long are taken as arc tracing
SHIFTS = np.arange(-120, 121, 4)


def masks(cache, name):
    img, T0, B, x, floor, _ = picture(cache, name)
    R, G, Bc = img[..., 0], img[..., 1], img[..., 2]
    lum = img.mean(2)
    floor_lum = floor.mean(1)
    chroma = img.max(2) - img.min(2)
    m = {'pink': (R - G) > 45, 'blue': (Bc - R) > 75, 'shadow': ((floor_lum[None] - lum) > 30) & (chroma < 25)}
    for h in json.loads((RESULTS / f'holds_{name}.json').read_text()):
        i0, i1 = int((h['start_edge'] - T0) / B) - 2, int((h['end_edge'] - T0) / B) + 3
        m['blue'][i0:i1, (x > h['lane'] - 0.02) & (x < h['lane'] + 1.02)] = False
    inside = (x > 0.04) & (x < 3.96)
    for k in KINDS:
        m[k][:, ~inside] = False
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m[k].astype(np.uint8), connectivity=8)
        keep = np.zeros(n, bool)
        keep[1:] = stats[1:, cv2.CC_STAT_HEIGHT] * B >= 120
        m[k] = keep[lab]
    return m, T0, B, x


def bands(row, x):
    """(centre, width) of each run of mask pixels in a row, in lane widths."""
    c = np.where(row)[0]
    if not len(c):
        return []
    return [(float(x[r].mean()), float(x[r[-1]] - x[r[0]])) for r in np.split(c, np.where(np.diff(c) > 1)[0] + 1)]


def finger(name, m, T0, B, x):
    g = load_geometry(name)
    O = {r['name']: r for r in json.loads((SYNC_RESULTS / 'sync_results.json').read_text())}[name]['offset_ms']
    _, d = taps_from_log(CAPTURES / PAIR[name][2], 1.0)
    x0 = lane_center(g, 0, g['judge_y']) - 0.5 * g['lane_width_at_judge']
    lw = g['lane_width_at_judge']
    strokes = [np.array([(t - O, (xx / 2 - x0) / lw, yy / 2) for t, xx, yy, _ in p]) for _, st, en, p in d['strokes']
               if en - st >= MIN_STROKE]
    rows = []
    for P in strokes:
        for vt, X, y in P:
            i = int(round((vt - T0) / B))
            if not 0 <= i < len(x) * 0 + m['pink'].shape[0]:
                continue
            best = None
            for k in KINDS:
                for cx, w in bands(m[k][i], x):
                    if w < 0.6 and (best is None or abs(X - cx) < abs(best[0])):
                        best = (X - cx, k)
            if best and abs(best[0]) < 0.5:
                rows.append((best[0], best[1], y <= 500))
    # lead / lag: per stroke, the time shift that brings the finger closest to any arc
    allm = m['pink'] | m['blue'] | m['shadow']
    cols = [np.where(r)[0] for r in allm]
    lead = []
    for P in strokes:
        sc = []
        for s in SHIFTS:
            dd = [np.min(abs(x[cols[i]] - X)) if 0 <= (i := int(round((vt + s - T0) / B))) < len(cols) and len(cols[i]) else np.nan
                  for vt, X, _ in P]
            dd = np.array(dd)
            sc.append(np.nanmedian(dd) if np.isfinite(dd).mean() > 0.6 else np.nan)
        sc = np.array(sc)
        if np.isfinite(sc).any():
            lead.append(float(SHIFTS[np.nanargmin(sc)]))
    return rows, np.array(lead), len(strokes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    a = ap.parse_args()
    M, summary = {}, {}
    for name in a.names:
        m, T0, B, x = masks(a.cache, name)
        M[name] = (m, T0, B, x)
        rows, lead, ns = finger(name, m, T0, B, x)
        dev = np.array([r[0] for r in rows])
        kind = np.array([r[1] for r in rows])
        upper = np.array([r[2] for r in rows])
        s = {'tracing_touches': ns, 'samples': len(rows), 'kinds': {}}
        for k in KINDS:
            for up in (False, True):
                v = dev[(kind == k) & (upper == up)]
                if len(v):
                    s['kinds'][f"{k}_{'upper' if up else 'floor'}_touch"] = {
                        'n': int(len(v)), 'median_abs_lanes': float(np.median(abs(v))), 'mean_lanes': float(v.mean())}
        s['lead_ms'] = {'median': float(np.median(lead)), 'q25': float(np.percentile(lead, 25)), 'q75': float(np.percentile(lead, 75)),
                        'n': int(len(lead))}
        summary[name] = s
        print(f"{name}: tracing touches {ns}, samples {len(rows)}")
        for k, v in s['kinds'].items():
            print(f"   {k:22s} n {v['n']:5d}  median |finger - arc| {v['median_abs_lanes']:.3f} lanes, mean {v['mean_lanes']:+.3f}")
        print(f"   finger matches the arc {s['lead_ms']['median']:+.0f} ms later (IQR {s['lead_ms']['q25']:+.0f}..{s['lead_ms']['q75']:+.0f}); + = finger ahead")
    for n1, n2 in itertools.combinations(a.names, 2):
        (m1, T1, B, x), (m2, T2, _, _) = M[n1], M[n2]
        sh = compare(n1, n2)['shift_ms']
        out = {}
        for k in KINDS:
            d = []
            for i in range(0, m1[k].shape[0], 5):
                j = int(round((T1 + i * B + sh - T2) / B))
                if not 0 <= j < m2[k].shape[0]:
                    continue
                b2 = [c for c, w in bands(m2[k][j], x) if w < 0.6]
                for c1, w in bands(m1[k][i], x):
                    if w < 0.6 and b2:
                        dd = min((c - c1 for c in b2), key=abs)
                        if abs(dd) < 0.3:
                            d.append(dd)
            d = np.array(d)
            out[k] = {'rows': int(len(d)), 'median': float(np.median(d)), 'sd_robust': float(1.4826 * np.median(abs(d - np.median(d)))),
                      'within_0.05': float(np.mean(abs(d) <= 0.05))}
        summary[f'{n1}_vs_{n2}'] = out
        print(f"{n1} vs {n2}: " + '; '.join(f"{k} {v['rows']} rows, within 0.05 lanes {v['within_0.05']:.2f}" for k, v in out.items()))
    (RESULTS / f"arcs_summary_{'_'.join(a.names)}.json").write_text(json.dumps(summary, indent=1) + '\n')


if __name__ == '__main__':
    main()
