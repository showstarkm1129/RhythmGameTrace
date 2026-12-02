"""Dark floor: floor notes from the chart picture (chart_image.py) that the lane strips left unsure.

Each row of the chart picture averages about 140 frames, so an arc or effect passing over a note for a few frames
no longer spoils it, where read_notes.py, following the note frame by frame, may give up. A floor note on a dark
floor is a short bright bar filling its lane: an edge across the whole lane width where it gets brighter, the lane
brighter than the floor all across, and an edge where it gets darker again 12-44 ms later. Its time is the near edge,
put on read_notes' footing by the median offset to the sure floor notes both found (Cataclysm Cry +15.45 ms with
1.2 ms scatter, DEINOS PHAINEIN +15.51 ms with 1.0 ms). Tried on light floors too (notes darker than the floor):
the 67-112 bars found per play there were almost never met by a floor touch (0-13), so they are not floor notes (hold
edges, shadows); light floors are left out. Bars that are not already a usable floor note or hold are added
to results/notes_<name>.json as sure floor notes with 'chart': true. Checked against taps (2026-11-29): the 42 and 58
added spread like sure floor notes (sd 16.5 and 19.2 ms, 2% and 6% beyond 40 ms).

    .venv/bin/python research/chart_read/chart_notes.py osnw hyzy deinos
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
sys.path.insert(0, str(HERE.parent / 'trends'))
from common import DEFAULT_CACHE  # noqa: E402
from trends import usable  # noqa: E402

EDGE, BRIGHT = 20.0, 25.0


def bars(cache, name, light=False):
    z = np.load(Path(cache) / f'{name}_chart.npz')
    img = z['img'].astype(np.float32)
    T0, B, x = float(z['T0']), float(z['BIN']), z['x']
    lum = img.mean(2)
    if light:                     # light floor: notes are darker than the floor; flip so a note is 'brighter'
        lum = 255 - lum
    order = np.argsort(lum, 0)
    half = order[:len(lum) // 2]                                         # the floor is the duller half
    floor = np.array([np.median(lum[half[:, c], c]) for c in range(lum.shape[1])])
    d1 = np.zeros_like(lum)
    d1[1:-1] = lum[2:] - lum[:-2]
    out = []
    for k in range(4):
        sub = [np.where((x >= k + a) & (x < k + a + 0.1))[0] for a in np.arange(0.15, 0.85, 0.1)]
        up = np.min(np.stack([d1[:, s].mean(1) for s in sub], 1), 1)
        down = np.min(np.stack([-d1[:, s].mean(1) for s in sub], 1), 1)
        bright = np.min(np.stack([(lum[:, s] - floor[s][None]).mean(1) for s in sub], 1), 1)
        for i in range(3, len(up) - 12):
            if up[i] <= EDGE or up[i] != up[i - 2:i + 3].max():
                continue
            j = i + 3 + int(np.argmax(down[i + 3:i + 11]))
            if down[j] < EDGE or bright[i + 1:j].min() < BRIGHT:
                continue
            w = up[i - 2:i + 3]
            out.append({'lane': k, 'Te': T0 + (i + (np.arange(-2, 3) * w).sum() / w.sum()) * B})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    a = ap.parse_args()
    for name in a.names:
        path = RESULTS / f'notes_{name}.json'
        R = json.loads(path.read_text())
        if R['light_floor']:
            print(f'{name}: light floor, skipped')
            continue
        R['notes'] = [n for n in R['notes'] if not n.get('chart')]
        P = bars(a.cache, name, R['light_floor'])
        sure = [(n['T'], n['lane']) for n in R['notes'] if n['kind'] == 'tap' and n['sure']]
        off = [m[0] - p['Te'] for p in P for m in [[t for t, l in sure if l == p['lane'] and abs(t - p['Te']) < 30]] if len(m) == 1]
        if len(off) < 20:
            print(f'{name}: too few notes in common ({len(off)}), skipped')
            continue
        k_off = float(np.median(off))
        U = [n for n in R['notes'] if usable(n, R['light_floor']) and n['kind'] in ('tap', 'hold')]
        new = [{'kind': 'tap', 'chart': True, 'T': p['Te'] + k_off, 'lane': p['lane'], 'sure': True, 'se': None}
               for p in P if not any(abs(n['T'] - p['Te'] - k_off) < 25 and n['lane'] == p['lane'] for n in U)]
        R['notes'] = sorted(R['notes'] + new, key=lambda n: n['T'])
        R['chart_notes'] = {'offset_ms': k_off, 'scatter_ms': float(1.4826 * np.median(abs(np.array(off) - k_off))),
                            'in_common': len(off), 'added': len(new)}
        path.write_text(json.dumps(R, ensure_ascii=False) + '\n')
        print(f"{name}: bars {len(P)}, in common {len(off)} (offset {k_off:+.2f} ms, scatter {R['chart_notes']['scatter_ms']:.2f}), added {len(new)}")


if __name__ == '__main__':
    main()
