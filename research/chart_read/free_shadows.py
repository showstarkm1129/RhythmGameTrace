"""Light floor: sky-note shadows anywhere across the floor, read from the chart picture (chart_image.py).

read_notes.py finds sky-note shadows only near the four lane centres (its strips sample the middle 70% of each
lane), so a sky note placed between lanes casts a shadow it misses. In the chart picture any grey piece on the floor
shows. A sky note's shadow there is a short dark grey bar exactly one lane wide; the shapes of the shadows read_notes
already has (Live Fast Die Young: width 0.95-1.01 lanes, darkness 58-63, 16-24 ms thick) set the filter, which keeps
other dark pieces out (arc shadow fragments are mostly 0.2 lanes wide and half as dark). Its time is the
darkness-weighted centre in time, put on read_notes' footing by the median offset to the shadows both found (on
Live Fast Die Young 0.69 ms with 0.23 ms scatter). New shadows (not already a usable note at that time and place) are
added to results/notes_<name>.json as kind 'shadow' with 'free': true.

    .venv/bin/python research/chart_read/free_shadows.py lfdy1 lfdy3 lfdy4 telepa vulcan hxss
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
sys.path.insert(0, str(HERE.parent / 'trends'))
from common import DEFAULT_CACHE  # noqa: E402
from geometry import lane_center, load_geometry  # noqa: E402
from trends import usable  # noqa: E402

WIDTH, DARK, THICK = (0.85, 1.1), 45.0, (14.0, 28.0)


def pieces(cache, name):
    z = np.load(Path(cache) / f'{name}_chart.npz')
    img = z['img'].astype(np.float32)
    T0, B, x = float(z['T0']), float(z['BIN']), z['x']
    lum = img.mean(2)
    chroma = img.max(2) - img.min(2)
    order = np.argsort(lum, 0)
    half = order[len(lum) // 2:]
    floor_lum = np.array([np.median(lum[half[:, c], c]) for c in range(lum.shape[1])])
    dark = floor_lum[None] - lum
    m = (dark > 25) & (chroma < 30) & (x > 0.02)[None] & (x < 3.98)[None]
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    dx = x[1] - x[0]
    out = []
    for i in range(1, n):
        xx, yy, w, h, a = st[i]
        dur, wid = h * B, w * dx
        if not (THICK[0] <= dur <= THICK[1] and WIDTH[0] <= wid <= WIDTH[1] and a >= 0.5 * w * h):
            continue
        sel = lab[yy:yy + h, xx:xx + w] == i
        dk = dark[yy:yy + h, xx:xx + w]
        if dk[sel].mean() < DARK:
            continue
        prof = (dk * sel).sum(1)
        out.append({'Tc': T0 + (yy + (np.arange(h) * prof).sum() / prof.sum()) * B, 'X': float(x[xx] + wid / 2)})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    a = ap.parse_args()
    for name in a.names:
        path = RESULTS / f'notes_{name}.json'
        R = json.loads(path.read_text())
        if not R['light_floor']:
            print(f'{name}: dark floor, skipped')
            continue
        R['notes'] = [n for n in R['notes'] if not n.get('free')]
        g = load_geometry(name)
        lw = g['lane_width_at_judge']
        lx = np.array([lane_center(g, k, g['judge_y']) for k in range(4)])
        P = pieces(a.cache, name)
        known = [(n['T'], n['lane'] + 0.5) for n in R['notes'] if n['kind'] == 'shadow' and n['sure']]
        off = [k[0] - p['Tc'] for p in P for k in [[t for t, X in known if abs(X - p['X']) < 0.3 and abs(t - p['Tc']) < 30]] if len(k) == 1]
        k_off = float(np.median(off)) if len(off) >= 5 else None
        if k_off is None:
            print(f'{name}: too few shadows in common to set the time footing ({len(off)}), skipped')
            continue
        U = [n for n in R['notes'] if usable(n, True)]
        UT = np.array([n['T'] for n in U])
        UX = np.array([n.get('x_judge', lx[n['lane']]) for n in U])
        x0 = lx[0] - 0.5 * lw
        new = []
        for p in P:
            T, xs = p['Tc'] + k_off, x0 + p['X'] * lw
            if np.any((abs(UT - T) < 25) & (abs(UX - xs) < 0.75 * lw)):
                continue
            new.append({'kind': 'shadow', 'free': True, 'T': float(T), 'x_judge': float(xs),
                        'lane': int(np.clip(p['X'] // 1, 0, 3)), 'sure': True})
        R['notes'] = sorted(R['notes'] + new, key=lambda n: n['T'])
        R['free_shadows'] = {'offset_ms': k_off, 'in_common': len(off), 'added': len(new)}
        path.write_text(json.dumps(R, ensure_ascii=False) + '\n')
        print(f'{name}: shadow pieces {len(P)}, in common with read_notes {len(off)} (offset {k_off:+.2f} ms), added {len(new)}')


if __name__ == '__main__':
    main()
