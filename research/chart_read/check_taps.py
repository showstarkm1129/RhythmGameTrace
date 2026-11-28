"""Last check, after read_notes.py: do the notes read from the video meet the player's taps?

The note reading never uses the touch log; this script is the first place the two meet. With the screen-response sync
(research/sync_response, touchTime = videoTime + offset), each read note looks for a touch-down in the lower part of
the screen whose x is in the note's lane, within +-120 ms (a sky note's shadow: a touch in the upper part, any x).
Reported:
  - share of read notes with such a tap (are the read notes real notes?)
  - tap minus note per kind and lane: mean, median, sd (the mean includes delays that are out of scope, so only
    differences between lanes / kinds / songs mean something)
  - floor-level touch-downs with no read note nearby, by contact length (long ones are arcs, not floor notes)

    .venv/bin/python research/chart_read/check_taps.py osnw [more names]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import CAPTURES, PAIR, RESULTS as SYNC_RESULTS, taps_from_log  # noqa: E402
from geometry import lane_center, load_geometry  # noqa: E402

WIN = 120.0
FLOOR_Y = 500          # touch points below this row count as floor-level touches


def check(name):
    R = json.loads((RESULTS / f'notes_{name}.json').read_text())
    g = load_geometry(name)
    O = {r['name']: r for r in json.loads((SYNC_RESULTS / 'sync_results.json').read_text())}[name]['offset_ms']
    taps, _ = taps_from_log(CAPTURES / PAIR[name][2], 1.0)
    vt, x, y, dur = taps[:, 0] - O, taps[:, 1], taps[:, 2], taps[:, 3]
    lane = np.argmin(abs(x[:, None] - np.array([lane_center(g, k, g['judge_y']) for k in range(4)])[None, :]), 1)
    floor = y > FLOOR_Y
    notes = R['notes']
    T = np.array([n['T'] for n in notes])
    nl = np.array([n['lane'] for n in notes])
    kind = np.array([n['kind'] for n in notes])
    out = {'name': name, 'offset_ms': O}
    for kd in ('tap', 'shadow', 'hold', 'other'):
        dev, ln = [], []
        idx = np.where(kind == kd)[0]
        for i in idx:
            # a sky note's shadow is met by a touch in the upper part of the screen, in any lane
            near = (~floor) if kd == 'shadow' else (floor & (lane == nl[i]))
            c = np.where(near & (abs(vt - T[i]) < WIN))[0]
            if len(c):
                j = c[np.argmin(abs(vt[c] - T[i]))]
                dev.append(vt[j] - T[i])
                ln.append(nl[i])
        dev, ln = np.array(dev), np.array(ln)
        out[kd] = {'read': int(len(idx)), 'with_tap': int(len(dev)),
                   'mean_ms': float(dev.mean()) if len(dev) else None, 'median_ms': float(np.median(dev)) if len(dev) else None,
                   'sd_ms': float(dev.std()) if len(dev) else None,
                   'lanes': [{'n': int((ln == k).sum()), 'mean_ms': float(dev[ln == k].mean()) if (ln == k).any() else None,
                              'se_ms': float(dev[ln == k].std() / np.sqrt((ln == k).sum())) if (ln == k).sum() > 1 else None}
                             for k in range(4)]}
    inplay = (vt > T.min() - 1000) & (vt < T.max() + 1000) & floor
    lonely = [j for j in np.where(inplay)[0] if not np.any((nl == lane[j]) & (abs(T - vt[j]) < WIN))]
    out['floor_touches'] = int(inplay.sum())
    out['floor_touches_without_note'] = {'all': len(lonely), 'shorter_than_100ms': int((dur[lonely] < 100).sum()),
                                         'longer_than_200ms': int((dur[lonely] > 200).sum())}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    a = ap.parse_args()
    for name in a.names:
        r = check(name)
        (RESULTS / f'taps_{name}.json').write_text(json.dumps(r, indent=1) + '\n')
        print(f"{name}: floor touches {r['floor_touches']}, without a read note {r['floor_touches_without_note']}")
        for kd in ('tap', 'shadow', 'hold', 'other'):
            d = r[kd]
            if not d['with_tap']:
                continue
            ln = ' '.join(f"L{k}:{x['mean_ms']:+.1f}±{x['se_ms']:.1f}" for k, x in enumerate(d['lanes']) if x['se_ms'] is not None)
            print(f"   {kd:5s} read {d['read']:4d} with a tap {d['with_tap']:4d} ({d['with_tap'] / d['read']:.0%})  "
                  f"tap-note mean {d['mean_ms']:+.1f} median {d['median_ms']:+.1f} sd {d['sd_ms']:.1f}   {ln}")


if __name__ == '__main__':
    main()
