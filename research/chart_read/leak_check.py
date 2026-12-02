"""Does the player's tap timing leak into the note times read from the video?

The note reading never uses taps, but it uses frames up to 40 ms before each hit, and an early tap makes the note
vanish and a hit effect appear. With the same chart played several times this can be checked directly: for each
note found in two plays, compare how much its read time differs between the plays with how much the player's tap
on it differs. If tap timing leaked in, the two would move together.

    .venv/bin/python research/chart_read/leak_check.py lfdy1 lfdy3 lfdy4
"""
import argparse
import itertools
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'trends'))
from compare_plays import compare  # noqa: E402
from trends import pair  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    a = ap.parse_args()
    P = {}
    for n in a.names:
        notes, dev, _, _ = pair(n)
        P[n] = [(notes[i]['T'], notes[i]['lane'], dev.get(i)) for i in range(len(notes))]
    for n1, n2 in itertools.combinations(a.names, 2):
        sh = compare(n1, n2)['shift_ms']
        X = []
        for T1, l1, d1 in P[n1]:
            if d1 is None:
                continue
            c = [(T2, d2) for T2, l2, d2 in P[n2] if l2 == l1 and abs(T2 - sh - T1) < 3 and d2 is not None]
            if len(c) == 1:
                X.append((c[0][0] - sh - T1, c[0][1] - d1))
        X = np.array(X)
        X[:, 0] -= np.median(X[:, 0])
        r = np.corrcoef(X[:, 0], X[:, 1])[0, 1]
        slope = np.polyfit(X[:, 1], X[:, 0], 1)[0]
        print(f'{n1} vs {n2}: notes {len(X)}; correlation {r:+.3f}; the read time moves {slope * 1000:+.1f} us per ms the tap moves')


if __name__ == '__main__':
    main()
