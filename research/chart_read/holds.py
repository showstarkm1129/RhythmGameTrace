"""Holds from the chart picture (chart_image.py): start and end, checked against the beat grid, the other plays and
the taps.

A hold is a box filling its lane: it starts at an edge across the whole lane width after which the lane is coloured
(a hold is blue/purple, the floor near grey) and differs from the floor evenly across the width, and it ends at the
next full-width edge where the colour changes again. Arcs smeared across a lane are not even across it and have no
full-width edges. This finds the holds that nothing else overlaps; holds with arcs over them are missed (counted as a
limitation, not guessed).

The edges are the near edges of the box, as a floor note's near edge is. Floor notes are measured the same way in
the chart picture and their offset to read_notes.py's T is added, so hold times are on the same footing as floor notes.

    .venv/bin/python research/chart_read/holds.py lfdy1 lfdy3 lfdy4
      -> results/holds_<name>.json (per hold, kept out of git) and results/holds_summary_<names>.json
"""
import argparse
import itertools
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import CAPTURES, DEFAULT_CACHE, PAIR, RESULTS as SYNC_RESULTS, taps_from_log  # noqa: E402
from compare_plays import compare  # noqa: E402
from geometry import lane_center, load_geometry  # noqa: E402

EDGE = 35.0          # full-width edge strength (sum of |RGB change| over 8 ms, weakest of 8 strips across the lane)
MIN_MS = 80.0


def picture(cache, name):
    z = np.load(Path(cache) / f'{name}_chart.npz')
    img = z['img'].astype(np.float32)
    lum = img.mean(2)
    light = np.median(lum) > 128
    order = np.argsort(lum, 0)
    half = order[len(lum) // 2:] if light else order[:len(lum) // 2]
    floor = np.stack([np.median(img[half[:, c], c], 0) for c in range(img.shape[1])])
    d1 = np.zeros_like(lum)
    d1[1:-1] = np.abs(img[2:] - img[:-2]).sum(2)
    return img, float(z['T0']), float(z['BIN']), z['x'], floor, d1


def lane_strips(x, k):
    return [np.where((x >= k + a) & (x < k + a + 0.1))[0] for a in np.arange(0.1, 0.9, 0.1)]


def edge_strength(d1, sub):
    return np.min(np.stack([d1[:, s].mean(1) for s in sub], 1), 1)


def sub_bin(E, i):
    w = E[i - 2:i + 3]
    return i + (np.arange(-2, 3) * w).sum() / w.sum()


def find(img, T0, B, x, floor, d1):
    out = []
    for k in range(4):
        sub = lane_strips(x, k)
        cfl = floor[np.concatenate(sub)].mean(0)
        E = edge_strength(d1, sub)
        S = np.stack([img[:, s].mean(1) for s in sub], 1)

        def filled(i0, i1):
            c = S[i0:i1].mean(0)
            dfl = np.abs(c - cfl).sum(1)
            chroma = c.max(1) - c.min(1)
            return c.mean(0), bool(dfl.min() > 50 and dfl.min() > 0.4 * np.median(dfl) and chroma.min() > 35)
        pk = [i for i in range(3, len(E) - 3) if E[i] > EDGE and E[i] == E[i - 2:i + 3].max()]
        for a in pk:
            c_after, ok = filled(a + 2, a + 6)
            if not ok or np.abs(c_after - S[a - 5:a - 1].mean((0, 1))).sum() < 40:
                continue
            end = None
            for b in (p for p in pk if p > a + 8):
                if (b - a) * B > 8000 or not filled(max(a + 2, b - 6), b - 1)[1]:
                    break
                if np.abs(S[b - 5:b - 1].mean((0, 1)) - S[b + 2:b + 6].mean((0, 1))).sum() > 40:
                    end = b
                    break
            if end is not None and (end - a) * B >= MIN_MS:
                out.append({'lane': k, 'start_edge': T0 + sub_bin(E, a) * B, 'end_edge': T0 + sub_bin(E, end) * B})
    return sorted(out, key=lambda o: o['start_edge'])


def floor_note_offset(name, T0, B, x, d1):
    """read_notes.py's T minus the near edge of the same floor note in the chart picture."""
    R = json.loads((RESULTS / f'notes_{name}.json').read_text())
    off = []
    for n in R['notes']:
        if n['kind'] != 'tap' or not n['sure'] or n.get('chart'):
            continue
        E = edge_strength(d1, lane_strips(x, n['lane']))
        i = int((n['T'] - T0) / B)
        j = i - 10 + int(np.argmax(E[i - 10:i + 2]))
        if E[j] >= EDGE:
            off.append(n['T'] - (T0 + sub_bin(E, j) * B))
    return float(np.median(off)), float(np.std(off)), len(off)


def grid_res(T, g):
    beat, ph = 60000 / g['bpm'], g['phase_ms']
    r16 = (T - ph + beat / 8) % (beat / 4) - beat / 8
    r12 = (T - ph + beat / 6) % (beat / 3) - beat / 6
    return r16 if abs(r16) <= abs(r12) else r12


def with_taps(name, holds):
    g = load_geometry(name)
    O = {r['name']: r for r in json.loads((SYNC_RESULTS / 'sync_results.json').read_text())}[name]['offset_ms']
    taps, _ = taps_from_log(CAPTURES / PAIR[name][2], 1.0)
    vt, x, y, ln = taps[:, 0] - O, taps[:, 1], taps[:, 2], taps[:, 3]
    tl = np.argmin(abs(x[:, None] - np.array([lane_center(g, k, g['judge_y']) for k in range(4)])[None, :]), 1)
    press, release = [], []
    for h in holds:
        c = np.where((y > 500) & (tl == h['lane']) & (abs(vt - h['start']) < 120))[0]
        if len(c):
            j = c[np.argmin(abs(vt[c] - h['start']))]
            press.append(vt[j] - h['start'])
            release.append(vt[j] + ln[j] - h['end'])
    return np.array(press), np.array(release)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    a = ap.parse_args()
    summary, H = {}, {}
    for name in a.names:
        img, T0, B, x, floor, d1 = picture(a.cache, name)
        k, ksd, kn = floor_note_offset(name, T0, B, x, d1)
        holds = find(img, T0, B, x, floor, d1)
        g = json.loads((RESULTS / f'notes_{name}.json').read_text())['grid']
        for h in holds:
            h['start'], h['end'] = h['start_edge'] + k, h['end_edge'] + k
            h['start_grid_ms'], h['end_grid_ms'] = grid_res(h['start'], g), grid_res(h['end'], g)
        H[name] = holds
        (RESULTS / f'holds_{name}.json').write_text(json.dumps(holds) + '\n')
        rs = np.array([h['start_grid_ms'] for h in holds])
        re_ = np.array([h['end_grid_ms'] for h in holds])
        press, release = with_taps(name, holds)
        mad = lambda v: float(1.4826 * np.median(abs(v - np.median(v))))
        summary[name] = {'holds': len(holds), 'floor_note_edge_offset_ms': [k, ksd, kn],
                         'start_on_grid_4ms': float(np.mean(abs(rs) < 4)), 'start_grid_median_ms': float(np.median(rs)),
                         'start_grid_sd_robust_ms': mad(rs), 'end_on_grid_4ms': float(np.mean(abs(re_) < 4)),
                         'end_grid_median_ms': float(np.median(re_)), 'end_grid_sd_robust_ms': mad(re_),
                         'with_press': int(len(press)), 'press_minus_start_mean_ms': float(press.mean()),
                         'press_sd_ms': float(press.std()), 'release_minus_end_median_ms': float(np.median(release)),
                         'releases_more_than_200ms_early': int((release < -200).sum())}
        s = summary[name]
        print(f"{name}: holds {s['holds']} (floor-note edge offset {k:.2f}±{ksd:.2f} ms, n {kn}); on grid start {s['start_on_grid_4ms']:.2f} "
              f"(median {s['start_grid_median_ms']:+.1f}, sd {s['start_grid_sd_robust_ms']:.2f}) end {s['end_on_grid_4ms']:.2f} "
              f"(median {s['end_grid_median_ms']:+.1f}, sd {s['end_grid_sd_robust_ms']:.2f}); press-start {s['press_minus_start_mean_ms']:+.1f}±{s['press_sd_ms']:.1f}, "
              f"release-end median {s['release_minus_end_median_ms']:+.0f} ({s['releases_more_than_200ms_early']} >200 ms early)")
    for n1, n2 in itertools.combinations(a.names, 2):
        sh = compare(n1, n2)['shift_ms']
        ds, de = [], []
        for h in H[n1]:
            c = [q for q in H[n2] if q['lane'] == h['lane'] and abs(q['start'] - sh - h['start']) < 20]
            if c:
                ds.append(c[0]['start'] - sh - h['start'])
                de.append(c[0]['end'] - sh - h['end'])
        ds, de = np.array(ds), np.array(de)
        mad = lambda v: float(1.4826 * np.median(abs(v - np.median(v))))
        summary[f'{n1}_vs_{n2}'] = {'matched': len(ds), 'of': [len(H[n1]), len(H[n2])], 'start_diff_sd_robust_ms': mad(ds),
                                    'end_diff_sd_robust_ms': mad(de), 'end_diff_over_5ms': int((abs(de - np.median(de)) > 5).sum())}
        s = summary[f'{n1}_vs_{n2}']
        print(f"{n1} vs {n2}: matched {s['matched']} of {s['of']}; start diff sd {s['start_diff_sd_robust_ms']:.2f}, end diff sd {s['end_diff_sd_robust_ms']:.2f} ms "
              f"({s['end_diff_over_5ms']} ends differ by > 5 ms)")
    (RESULTS / f"holds_summary_{'_'.join(a.names)}.json").write_text(json.dumps(summary, indent=1) + '\n')


if __name__ == '__main__':
    main()
