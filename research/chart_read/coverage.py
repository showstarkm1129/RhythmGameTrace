"""How much of a play the note reading covers: the share of the player's short touch-downs that meet a usable note
read from the video (trends.usable: floor touches: a sure floor note or grid-checked hold head in the lane; upper
touches: a sure sky note, from its shadow or its box), within +-60 ms. Taps are only the denominator here; the notes
are read without them. Long notes are not timed, so their touches are not counted (trends.touches: long contacts
except a finger kept still on a short note, re-touches after slipping off a long note). Short presses on a short
hold count like short notes.

    .venv/bin/python research/chart_read/coverage.py lfdy1 lfdy3 lfdy4
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'trends'))

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from geometry import lane_center, load_geometry  # noqa: E402

WIN, FLOOR_Y = 60.0, 500


def coverage(name):
    R = json.loads((RESULTS / f'notes_{name}.json').read_text())
    g = load_geometry(name)
    from trends import touches
    vt, x, y, ln, timed, _, tl = touches(name, R)
    notes = R['notes']
    T = np.array([n['T'] for n in notes])
    L = np.array([n['lane'] for n in notes])
    K = np.array([n['kind'] for n in notes])
    from trends import usable
    S = np.array([usable(n, R['light_floor']) for n in notes])
    lw = g['lane_width_at_judge']
    lx = np.array([lane_center(g, k, g['judge_y']) for k in range(4)])
    SX = np.array([n.get('x_judge', lx[n['lane']]) for n in notes])
    inplay = (vt > T.min() - 2000) & (vt < T.max() + 2000) & timed
    out = {}
    # any short touch: a usable floor note in its lane (touch in the lower part) or a usable sky note at its x
    hit = 0
    for j in np.where(inplay)[0]:
        near = abs(T - vt[j]) < WIN
        fl = near & np.isin(K, ['tap', 'hold']) & S & (L == tl[j]) & (y[j] > FLOOR_Y)
        sk = near & np.isin(K, ['shadow', 'sky_box']) & S & (abs(SX - x[j]) < 0.75 * lw)
        hit += bool(fl.any() or sk.any())
    out['all'] = {'touches': int(inplay.sum()), 'with_sure_note': hit, 'with_any_candidate': -1}
    for side, sel in (('floor', inplay & (y > FLOOR_Y)), ('upper', inplay & (y <= FLOOR_Y))):
        idx = np.where(sel)[0]
        hit_sure = hit_any = 0
        for j in idx:
            near = abs(T - vt[j]) < WIN
            if side == 'floor':
                near &= (L == tl[j]) & ~np.isin(K, ['shadow', 'sky_box'])
                sure = near & np.isin(K, ['tap', 'hold']) & S
            else:
                sure = near & np.isin(K, ['shadow', 'sky_box']) & S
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
