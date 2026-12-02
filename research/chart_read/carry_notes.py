"""Several plays of the same chart: use the other plays' readings where one play's reading falls short.

The chart is the same in every play, so after the shift between the plays (compare_plays.py) the same note sits at
the same time. Notes usable in two plays agree to 0.35-0.77 ms (robust sd; 0-0.5% differ by more than 5 ms on the
Last Flight of DOOM plays), so a reading carries over with less than a millisecond of error. Neither step looks at
the taps.

A usable note of another play with nothing usable at that place in this play is added with the other
   play's time + shift (mean of both when both have it), 'carried_from' naming the source. Checked against taps:
   69 pairs, spread 12.5 ms against 14.1 for the play's own notes, 2.9% beyond 40 ms.

Tried and dropped: taking an unsure reading as good when the other plays read the same note within 2 ms. Those notes
(about 20 per play) met taps 8-9 ms earlier than the rest and most sat 8-30 ms off the beat grid: the same picture
gives the same misreading in every play, so agreement between plays shows the noise is small, not that the reading
is right.

Run last, after read_notes / sky_boxes / free_shadows / chart_notes (it removes its own earlier additions first):
    .venv/bin/python research/chart_read/carry_notes.py lfdy1 lfdy3 lfdy4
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
from compare_plays import compare  # noqa: E402
from geometry import lane_center, load_geometry  # noqa: E402
from trends import usable  # noqa: E402

SAME_MS = 25.0
FLOOR = ('tap', 'hold')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+', help='plays of one chart')
    a = ap.parse_args()
    R = {}
    for n in a.names:
        R[n] = json.loads((RESULTS / f'notes_{n}.json').read_text())
        R[n]['notes'] = [m for m in R[n]['notes'] if not m.get('carried_from')]
    G = {n: load_geometry(n) for n in a.names}
    SH = {(p, q): compare(p, q)['shift_ms'] for p in a.names for q in a.names if p < q}
    shift = lambda p, q: SH[(p, q)] if p < q else -SH[(q, p)]          # T_q = T_p + shift(p, q)

    def X(name, m):
        g = G[name]
        return m.get('x_judge', lane_center(g, m['lane'], g['judge_y']))

    def same_place(name, m1, m2):
        f1, f2 = m1['kind'] in FLOOR, m2['kind'] in FLOOR
        if f1 != f2:
            return False
        return m1['lane'] == m2['lane'] if f1 else abs(X(name, m1) - X(name, m2)) < 0.5 * G[name]['lane_width_at_judge']

    # carried from the other plays
    own = {n: [m for m in R[n]['notes'] if usable(m, R[n]['light_floor'])] for n in a.names}
    for B in a.names:
        new = []
        for A in a.names:
            if A == B:
                continue
            for m in own[A]:
                t = m['T'] + shift(A, B)
                if any(abs(q['T'] - t) < SAME_MS and same_place(B, q, m) for q in own[B]):
                    continue
                for q in new:
                    if abs(q['T'] - t) < SAME_MS and same_place(B, q, m):
                        q['_t'].append(t)
                        q['T'] = float(np.mean(q['_t']))
                        q['carried_from'].append(A)
                        break
                else:
                    c = {k: m[k] for k in ('kind', 'lane', 'x_judge', 'height') if k in m}
                    c.update({'T': t, '_t': [t], 'carried_from': [A], 'sure': True})
                    new.append(c)
        for q in new:
            q.pop('_t')
        R[B]['notes'] = sorted(R[B]['notes'] + new, key=lambda m: m['T'])
        R[B]['carry_notes'] = {'plays': a.names, 'carried': len(new)}
        (RESULTS / f'notes_{B}.json').write_text(json.dumps(R[B], ensure_ascii=False) + '\n')
        print(f'{B}: carried {len(new)} ({sum(len(q["carried_from"]) == 2 for q in new)} from both)')


if __name__ == '__main__':
    main()
