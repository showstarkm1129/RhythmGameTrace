"""Sync every recording pair from the screen's response to touches, with no manual input, and check it.

Per pair:
 1. Coarse offset from the clocks: MP4 start (mvhd, whole seconds) - first touch-log record. touchTime = videoTime + offset.
 2. Scan +-10 s around it for the tap-locked response (response.scan): the single peak gives the offset to a few ms.
 3. Anchor (estimate.anchor) at that offset; move the offset by it until the anchor is 0 (within 0.05 ms).
 4. Checks at the final offset: the anchor (~0), its 95% bootstrap range, first half vs second half,
    and the phase of all touch samples against the frames (the same in every play if the anchor means the same thing).

    .venv/bin/python research/sync_response/sync_pairs.py [names...] [--cache build/frames]
Writes results/sync_results.json (merged with earlier runs of other pairs).
"""
import argparse
import json
from pathlib import Path

import numpy as np

from common import CAPTURES, DEFAULT_CACHE, DEFAULT_VIDEOS, PAIR, PAIRS, RESULTS, TOUCH_W, load_frames, taps_from_log
from estimate import anchor, bootstrap_anchor, peak_times, per_tap, phase_lock, touch_phase
from mp4time import created_local
from response import scan

SCAN = 10000


def sync_pair(name, cache, videos):
    _, video, log = PAIR[name]
    F, pts, meta = load_frames(cache, name)
    taps, d = taps_from_log(CAPTURES / log, meta['W'] / TOUCH_W)
    start = created_local(videos / video)
    O0 = (start - d['zero']).total_seconds() * 1000
    vt = taps[:, 0] - O0
    taps = taps[(vt > pts[0] + SCAN + 1000) & (vt < pts[-1] - SCAN - 1000)]

    _, _, best, z, z2 = scan(F, pts, taps, O0, np.random.default_rng(1), half=SCAN)
    # The anchor measured from the scan's 8 ms bin can be a few tenths of a ms off its own value at the result
    # (which frames fall inside the window and the tolerance shift slightly), so repeat until it settles at 0
    O = O0 - best
    for it in range(4):
        pk = peak_times(per_tap(F, pts, taps, O, np.random.default_rng(7)))
        ph = touch_phase(pts, taps, O)
        a, groups = anchor(pk, ph)
        if abs(a) < 0.05 or it == 3:
            break
        O -= a
    ci, nan_share = bootstrap_anchor(pk, ph, np.random.default_rng(3))
    h = len(pk) // 2
    halves = anchor(pk[h:], ph[h:])[0] - anchor(pk[:h], ph[:h])[0]
    (lock_phase, lock), quarters = phase_lock(d, pts, O)
    qp = [q[0] for q in quarters]
    found = np.isfinite(pk)
    return {
        'name': name, 'video': video, 'touch_log': log, 'taps': int(len(pk)),
        'offset_ms': round(O, 1),
        'coarse_offset_ms': round(O0, 1), 'coarse_error_ms': round(O - O0, 1),
        'scan_z': round(z, 1), 'scan_second_z': round(z2, 1),
        'response_found': round(float(found.mean()), 2),
        'anchor_at_final_ms': round(float(a), 2), 'anchor_ci95_ms': [round(float(ci[0]), 2), round(float(ci[1]), 2)],
        'bootstrap_failed_share': round(nan_share, 3),
        'halves_diff_ms': round(float(halves), 2),
        'groups': [{'mean_ms': round(float(m), 2), 'share_within_2.5ms': round(float(s), 2), 'sd_ms': round(float(sd), 2),
                    'taps': n} for m, s, sd, n in groups],
        'phase_ms': round(lock_phase, 2), 'phase_concentration': round(lock, 2),
        'phase_drift_ms': round(max(qp) - min(qp), 2),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='*')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    ap.add_argument('--videos', default=DEFAULT_VIDEOS, type=Path)
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / 'sync_results.json'
    rows = {r['name']: r for r in json.loads(path.read_text())} if path.is_file() else {}
    print(f"{'pair':7s} {'taps':>5s} {'offset ms':>11s} {'coarse err':>10s} {'scan z':>7s} {'2nd z':>6s} "
          f"{'anchor':>7s} {'95% range':>16s} {'halves':>7s} {'group sd':>11s} {'phase':>6s} {'drift':>6s}")
    for name in a.names or [p[0] for p in PAIRS]:
        r = sync_pair(name, a.cache, a.videos)
        rows[name] = r
        print(f"{name:7s} {r['taps']:5d} {r['offset_ms']:11.1f} {r['coarse_error_ms']:10.1f} {r['scan_z']:7.1f} "
              f"{r['scan_second_z']:6.1f} {r['anchor_at_final_ms']:7.2f} [{r['anchor_ci95_ms'][0]:6.2f}, {r['anchor_ci95_ms'][1]:6.2f}] "
              f"{r['halves_diff_ms']:7.2f} {r['groups'][0]['sd_ms']:5.2f}/{r['groups'][1]['sd_ms']:<5.2f} "
              f"{r['phase_ms']:6.2f} {r['phase_drift_ms']:6.2f}")
    order = [p[0] for p in PAIRS]
    path.write_text(json.dumps(sorted(rows.values(), key=lambda r: order.index(r['name'])), ensure_ascii=False, indent=1) + '\n')
    ph = [r['phase_ms'] for r in rows.values()]
    print(f'phase across pairs: {min(ph):.2f}-{max(ph):.2f} ms (spread {max(ph) - min(ph):.2f})')


if __name__ == '__main__':
    main()
