"""How much of a play the note reading covers: the share of the player's short touch-downs that meet a sure note
read from the video (floor touches: a sure floor note in the lane; upper touches: a sure sky-note shadow), within
+-60 ms. Taps are only the denominator here; the notes are read without them. Long touches (arcs) are left out.

    .venv/bin/python research/chart_read/coverage.py lfdy1 lfdy3 lfdy4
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

WIN, SHORT, FLOOR_Y = 60.0, 200.0, 500


def coverage(name):
    R = json.loads((RESULTS / f'notes_{name}.json').read_text())
    g = load_geometry(name)
    O = {r['name']: r for r in json.loads((SYNC_RESULTS / 'sync_results.json').read_text())}[name]['offset_ms']
    taps, _ = taps_from_log(CAPTURES / PAIR[name][2], 1.0)
    vt, x, y, ln = taps[:, 0] - O, taps[:, 1], taps[:, 2], taps[:, 3]
    tl = np.argmin(abs(x[:, None] - np.array([lane_center(g, k, g['judge_y']) for k in range(4)])[None, :]), 1)
    notes = R['notes']
    T = np.array([n['T'] for n in notes])
    L = np.array([n['lane'] for n in notes])
    K = np.array([n['kind'] for n in notes])
    S = np.array([n['sure'] for n in notes])
    inplay = (vt > T.min() - 2000) & (vt < T.max() + 2000) & (ln < SHORT)
    out = {}
    for side, sel in (('floor', inplay & (y > FLOOR_Y)), ('upper', inplay & (y <= FLOOR_Y))):
        idx = np.where(sel)[0]
        hit_sure = hit_any = 0
        for j in idx:
            near = abs(T - vt[j]) < WIN
            if side == 'floor':
                near &= (L == tl[j]) & (K != 'shadow')
                sure = near & (K == 'tap') & S
            else:
                sure = near & (K == 'shadow') & S
            hit_any += bool(near.any())
            hit_sure += bool(sure.any())
        out[side] = {'touches': int(len(idx)), 'with_sure_note': hit_sure, 'with_any_candidate': hit_any}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    a = ap.parse_args()
    for name in a.names:
        c = coverage(name)
        print(name + ': ' + '; '.join(f"{k} touches {v['touches']}, with a sure note {v['with_sure_note']} "
                                       f"({v['with_sure_note'] / max(1, v['touches']):.0%}), with any candidate {v['with_any_candidate']}"
                                       for k, v in c.items()))


if __name__ == '__main__':
    main()
