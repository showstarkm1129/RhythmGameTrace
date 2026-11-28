"""Repeatability: the same chart played several times. The chart is the same, so the note times read from each
recording must agree once the recordings are lined up (one shift per pair, nothing else). Nothing here uses taps.

For each pair of plays: the shift that makes the most sure tap notes coincide (same lane, within 3 ms) is found
from a coarse vote and refined by the median; the matched notes' differences then measure how well a single note
is read (each difference holds two readings, so one reading's sd is the differences' sd / sqrt 2). Also checked:
whether the difference drifts through the song (the recordings' clocks running at different rates), and whether it
depends on the lane (a reading bias that differs between recordings).

    .venv/bin/python research/chart_read/compare_plays.py lfdy1 lfdy3 lfdy4
"""
import argparse
import itertools
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
TOL = 3.0


def sure_taps(name):
    R = json.loads((RESULTS / f'notes_{name}.json').read_text())
    n = [x for x in R['notes'] if x['kind'] == 'tap' and x['sure']]
    return np.array([x['T'] for x in n]), np.array([x['lane'] for x in n])


def match(a, la, b, lb, shift):
    pairs = []
    for i in range(len(a)):
        j = np.where((lb == la[i]) & (abs(b - shift - a[i]) < TOL))[0]
        if len(j) == 1:
            pairs.append((i, j[0]))
    return pairs


def compare(n1, n2):
    a, la = sure_taps(n1)
    b, lb = sure_taps(n2)
    d = (b[None, :] - a[:, None]).ravel()
    same = (lb[None, :] == la[:, None]).ravel()
    h = np.bincount(np.floor(d[same] - d[same].min()).astype(int))
    shift = d[same].min() + np.argmax(np.convolve(h, np.ones(5), 'same')) + 0.5
    for _ in range(3):
        p = match(a, la, b, lb, shift)
        diff = np.array([b[j] - a[i] for i, j in p])
        shift = float(np.median(diff))
    p = match(a, la, b, lb, shift)
    i, j = np.array(p).T
    diff = b[j] - a[i] - shift
    t = a[i]
    slope = np.polyfit((t - t.mean()) / 60000, diff, 1)[0]            # ms per minute
    lanes = [float(diff[la[i] == k].mean()) for k in range(4)]
    return {'plays': [n1, n2], 'shift_ms': shift, 'matched': len(p), 'sure_taps': [len(a), len(b)],
            'diff_sd_ms': float(diff.std()), 'one_reading_sd_ms': float(diff.std() / np.sqrt(2)),
            'diff_mad_sd_ms': float(1.4826 * np.median(abs(diff - np.median(diff)))),
            'drift_ms_per_min': float(slope), 'lane_mean_diff_ms': lanes,
            'lane_se_ms': [float(diff[la[i] == k].std() / np.sqrt(max(1, (la[i] == k).sum()))) for k in range(4)]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    a = ap.parse_args()
    out = []
    for n1, n2 in itertools.combinations(a.names, 2):
        r = compare(n1, n2)
        out.append(r)
        print(f"{n1} vs {n2}: matched {r['matched']} of {r['sure_taps']} sure taps; difference sd {r['diff_sd_ms']:.2f} ms "
              f"(one reading {r['one_reading_sd_ms']:.2f}), drift {r['drift_ms_per_min']:+.3f} ms/min, lanes "
              + ' '.join(f"{m:+.2f}±{s:.2f}" for m, s in zip(r['lane_mean_diff_ms'], r['lane_se_ms'])))
    (RESULTS / f"plays_{'_'.join(a.names)}.json").write_text(json.dumps(out, indent=1) + '\n')


if __name__ == '__main__':
    main()
