"""Timing trends of one player over several plays of the same chart: early / late per lane, side, section and pattern,
each with its count and a 95% range, and whether it repeats in every play.

Inputs: notes read from the video without taps (research/chart_read, sure floor notes and sky-note shadows) and the
synced touch log (research/sync_response). Steps:
 1. Pair notes and taps one to one: a floor note with a touch-down in the lower part of the screen in its lane, a
    sky note's shadow with a touch-down in the upper part within 0.75 lane widths, both within +-120 ms; closest
    pairs first. Deviation = tap time - note time (ms; + = late).
 2. Zero point: each play's own median deviation (option A). Differences between plays are kept separately
    (same chart, same device and floor, so the unknown constant delays cancel).
 3. Chart position: the plays are lined up by their read notes alone (compare_plays.py), so a note has the same
    chart time in every play; sections are 16 beats.
 4. Labels from the chart, not from the taps: lane, side (lanes 0-1 left, 2-3 right; which hand is not known),
    floor / sky, gap to the previous note, chords, alternation (trill-like), first note after a rest.
 5. Each category's mean against the play's zero, a 95% range by resampling taps (2000 times), per play and for
    all plays together. A trend is reported as 'repeats' when its sign is the same in every play and the pooled
    range excludes 0.
 6. All labels at once (least squares), because they overlap (chords sit more often in the end lanes, sky notes
    only in the inner ones); then each section's mean of what the labels leave over.

Taps more than OUTLIER ms from the play's median are left out of the means (wrong pairings and misses) and counted.

    .venv/bin/python research/trends/trends.py lfdy1 lfdy3 lfdy4
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
sys.path.insert(0, str(HERE.parent / 'sync_response'))
sys.path.insert(0, str(HERE.parent / 'chart_read'))
from common import CAPTURES, PAIR, RESULTS as SYNC_RESULTS, taps_from_log  # noqa: E402
from compare_plays import compare  # noqa: E402
from geometry import lane_center, load_geometry  # noqa: E402

CHART = HERE.parent / 'chart_read' / 'results'
WIN, FLOOR_Y, OUTLIER = 120.0, 500, 60.0
RNG = np.random.default_rng(0)


def pair(name):
    R = json.loads((CHART / f'notes_{name}.json').read_text())
    g = load_geometry(name)
    O = {r['name']: r for r in json.loads((SYNC_RESULTS / 'sync_results.json').read_text())}[name]['offset_ms']
    taps, _ = taps_from_log(CAPTURES / PAIR[name][2], 1.0)
    vt, x, y = taps[:, 0] - O, taps[:, 1], taps[:, 2]
    lx = np.array([lane_center(g, k, g['judge_y']) for k in range(4)])
    lw = g['lane_width_at_judge']
    tl = np.argmin(abs(x[:, None] - lx[None, :]), 1)
    notes = [n for n in R['notes'] if n['kind'] in ('tap', 'shadow') and n['sure']]
    cand = []
    for i, n in enumerate(notes):
        if n['kind'] == 'tap':
            ok = (y > FLOOR_Y) & (tl == n['lane'])
        else:
            ok = (y <= FLOOR_Y) & (abs(x - lx[n['lane']]) < 0.75 * lw)
        for j in np.where(ok & (abs(vt - n['T']) < WIN))[0]:
            cand.append((abs(vt[j] - n['T']), i, j))
    cand.sort()
    used_n, used_t, dev = set(), set(), {}
    for _, i, j in cand:
        if i in used_n or j in used_t:
            continue
        used_n.add(i)
        used_t.add(j)
        dev[i] = float(vt[j] - notes[i]['T'])
    return notes, dev, R


def labels(notes, beat):
    T = np.array([n['T'] for n in notes])
    lane = np.array([n['lane'] for n in notes])
    out = []
    for i, n in enumerate(notes):
        prev = T[(T < T[i] - 10)]
        gap = (T[i] - prev.max()) / beat if len(prev) else 99
        chord = bool(np.any((abs(T - T[i]) <= 10) & (np.arange(len(T)) != i)))
        # trill-like: previous two notes (outside chords) alternate lanes with this one at 1/8 or faster
        j = [k for k in np.where(T < T[i] - 10)[0][-2:]]
        trill = len(j) == 2 and not chord and lane[j[1]] != lane[i] and lane[j[0]] == lane[i] and gap <= 0.55 \
            and (T[j[1]] - T[j[0]]) / beat <= 0.55
        if gap >= 1.9:
            g = 'after_rest'
        elif gap <= 0.3:
            g = '1/16_or_faster'
        elif gap <= 0.55:
            g = '1/8'
        else:
            g = '1/4_or_slower'
        out.append({'lane': int(n['lane']), 'side': 'left' if n['lane'] < 2 else 'right',
                    'kind': 'floor' if n['kind'] == 'tap' else 'sky', 'gap': g, 'chord': chord, 'trill': bool(trill)})
    return out


def ci(v, n_boot=2000):
    v = np.asarray(v)
    if len(v) < 2:
        return [None, None]
    b = RNG.choice(v, (n_boot, len(v))).mean(1)
    return [float(np.percentile(b, 2.5)), float(np.percentile(b, 97.5))]


FACTORS = [('lane 0 (left end)', lambda r: r['lane'] == 0), ('lane 3 (right end)', lambda r: r['lane'] == 3),
           ('sky note', lambda r: r['kind'] == 'sky'), ('chord', lambda r: r['chord']),
           ('first after a rest', lambda r: r['gap'] == 'after_rest'), ('1/16 or faster', lambda r: r['gap'] == '1/16_or_faster'),
           ('1/4 or slower', lambda r: r['gap'] == '1/4_or_slower')]


def adjusted(rows, names, n_boot=2000):
    """All labels at once (least squares; baseline = an inner-lane single floor note at 1/8 after another note), so
    each effect is not someone else's in disguise (chords sit more often in the end lanes, sky notes only in the inner
    ones). Pooled with one constant per play, and per play. Then each section's mean of what the labels leave over."""
    def design(rs, with_play):
        cols = [[1.0] * len(rs)] + [[float(f(r)) for r in rs] for _, f in FACTORS]
        if with_play:
            cols += [[float(r['play'] == p) for r in rs] for p in names[1:]]
        return np.array(cols).T
    y = np.array([r['raw'] for r in rows])
    A = design(rows, True)
    b = np.linalg.lstsq(A, y, rcond=None)[0]
    B = np.array([np.linalg.lstsq(A[i], y[i], rcond=None)[0] for i in RNG.integers(len(y), size=(n_boot, len(y)))])
    lo, hi = np.percentile(B, [2.5, 97.5], 0)
    per = {}
    for p in names:
        m = np.array([r['play'] == p for r in rows])
        per[p] = np.linalg.lstsq(design([r for r in rows if r['play'] == p], False), y[m], rcond=None)[0][1:]
    eff = {}
    for k, (nm, _) in enumerate(FACTORS, start=1):
        signs = {np.sign(per[p][k - 1]) for p in names}
        eff[nm] = {'ms': float(b[k]), 'ci': [float(lo[k]), float(hi[k])], 'n': int(A[:, k].sum()),
                   'per_play': {p: float(per[p][k - 1]) for p in names},
                   'repeats': bool((lo[k] > 0 or hi[k] < 0) and len(signs) == 1)}
    res = y - A @ b
    sec = {}
    for s in sorted({r['section'] for r in rows}):
        m = np.array([r['section'] == s for r in rows])
        if m.sum() < 20:
            continue
        v = res[m]
        bb = RNG.choice(v, (n_boot, len(v))).mean(1)
        pp = {p: float(res[m & np.array([r['play'] == p for r in rows])].mean()) for p in names}
        c = [float(np.percentile(bb, 2.5)), float(np.percentile(bb, 97.5))]
        sec[int(s)] = {'n': int(m.sum()), 'ms': float(v.mean()), 'ci': c, 'per_play': pp,
                       'repeats': bool((c[0] > 0 or c[1] < 0) and len({np.sign(x) for x in pp.values()}) == 1)}
    return eff, sec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--section-beats', type=float, default=16)
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    ref = a.names[0]
    rows = []
    plays = {}
    for name in a.names:
        notes, dev, R = pair(name)
        beat = 60000 / R['grid']['bpm']
        shift = 0.0 if name == ref else compare(ref, name)['shift_ms']      # chart time = T - shift (in ref's terms)
        lab = labels(notes, beat)
        d = np.array([dev.get(i, np.nan) for i in range(len(notes))])
        zero = float(np.nanmedian(d))
        good = np.isfinite(d) & (abs(d - zero) <= OUTLIER)
        plays[name] = {'notes': len(notes), 'paired': int(np.isfinite(d).sum()), 'used': int(good.sum()),
                       'outliers': int((np.isfinite(d) & ~good).sum()), 'zero_ms': zero,
                       'raw_mean_ms': float(d[good].mean()), 'raw_ci': ci(d[good]), 'sd_ms': float(d[good].std()),
                       'beat_ms': beat}
        for i, n in enumerate(notes):
            if not good[i]:
                continue
            rows.append({'play': name, 'chart_ms': n['T'] - shift, 'dev': float(d[i] - zero), 'raw': float(d[i]), **lab[i]})
    t0 = min(r['chart_ms'] for r in rows)
    beat = plays[ref]['beat_ms']
    for r in rows:
        r['section'] = int((r['chart_ms'] - t0) // (a.section_beats * beat))

    def stat(sel, key='dev'):
        per = {}
        for p in a.names:
            v = [r[key] for r in rows if r['play'] == p and sel(r)]
            per[p] = {'n': len(v), 'mean': float(np.mean(v)) if v else None, 'ci': ci(v)}
        v = [r[key] for r in rows if sel(r)]
        m = float(np.mean(v)) if v else None
        c = ci(v)
        signs = {np.sign(x['mean']) for x in per.values() if x['mean'] is not None and x['n'] >= 5}
        repeats = bool(c[0] is not None and (c[0] > 0 or c[1] < 0) and len(signs) == 1
                       and all(x['n'] >= 5 for x in per.values()))
        return {'n': len(v), 'mean': m, 'ci': c, 'per_play': per, 'repeats': repeats}

    cats = {}
    for k in range(4):
        cats[f'lane {k}'] = stat(lambda r, k=k: r['lane'] == k)
    for s in ('left', 'right'):
        cats[f'side {s}'] = stat(lambda r, s=s: r['side'] == s)
    for kd in ('floor', 'sky'):
        cats[f'kind {kd}'] = stat(lambda r, kd=kd: r['kind'] == kd)
    for gp in ('after_rest', '1/4_or_slower', '1/8', '1/16_or_faster'):
        cats[f'gap {gp}'] = stat(lambda r, gp=gp: r['gap'] == gp)
    cats['chord'] = stat(lambda r: r['chord'])
    cats['single'] = stat(lambda r: not r['chord'])
    cats['trill-like'] = stat(lambda r: r['trill'])
    sections = {}
    for s in sorted({r['section'] for r in rows}):
        sections[s] = stat(lambda r, s=s: r['section'] == s)
        sections[s]['start_s'] = float(t0 / 1000 + s * a.section_beats * beat / 1000)
    # whole-play differences (raw, same constant delays in every play of this chart)
    ref_raw = plays[ref]['raw_mean_ms']
    for p in a.names:
        plays[p]['vs_first_ms'] = plays[p]['raw_mean_ms'] - ref_raw
    eff, sec_adj = adjusted(rows, a.names)
    for s_ in sec_adj:
        sec_adj[s_]['start_s'] = sections[s_]['start_s']
    out = {'plays': plays, 'categories': cats, 'sections': sections, 'section_beats': a.section_beats,
           'effects_adjusted': eff, 'sections_adjusted': sec_adj,
           'zero': 'each play\'s own median tap - note', 'outlier_ms': OUTLIER}
    (RESULTS / f"trends_{'_'.join(a.names)}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n')
    (RESULTS / f"pairs_{'_'.join(a.names)}.json").write_text(json.dumps(rows) + '\n')

    for p, d in plays.items():
        print(f"{p}: notes {d['notes']}, paired {d['paired']}, used {d['used']} (outliers {d['outliers']}), "
              f"tap-note mean {d['raw_mean_ms']:+.1f} [{d['raw_ci'][0]:+.1f}, {d['raw_ci'][1]:+.1f}] sd {d['sd_ms']:.1f}, "
              f"vs first {d['vs_first_ms']:+.1f}")
    print('\ncategory              n    mean   95% range        per play                         repeats')
    for k, s in cats.items():
        pp = '  '.join(f"{x['mean']:+5.1f}(n{x['n']})" if x['mean'] is not None else '   -   ' for x in s['per_play'].values())
        print(f"{k:18s} {s['n']:4d}  {s['mean']:+5.1f}  [{s['ci'][0]:+5.1f}, {s['ci'][1]:+5.1f}]  {pp}  {'*' if s['repeats'] else ''}")
    print('\nall labels at once (ms against an inner-lane single floor note at 1/8)')
    for k, e in eff.items():
        print(f"{k:20s} n{e['n']:4d} {e['ms']:+5.1f} [{e['ci'][0]:+5.1f}, {e['ci'][1]:+5.1f}]  per play "
              + ' '.join(f'{v:+5.1f}' for v in e['per_play'].values()) + ('  *' if e['repeats'] else ''))
    print('\nsections after the labels')
    for k, e in sec_adj.items():
        print(f"{k:3d} @{e['start_s']:6.1f}s n{e['n']:4d} {e['ms']:+5.1f} [{e['ci'][0]:+5.1f}, {e['ci'][1]:+5.1f}]  per play "
              + ' '.join(f'{v:+5.1f}' for v in e['per_play'].values()) + ('  *' if e['repeats'] else ''))
    print('\nsection (16 beats)')
    for k, s in sections.items():
        pp = '  '.join(f"{x['mean']:+5.1f}(n{x['n']})" if x['mean'] is not None else '   -   ' for x in s['per_play'].values())
        if s['n'] >= 2:
            print(f"{k:3d} @{s['start_s']:6.1f}s {s['n']:4d}  {s['mean']:+5.1f}  [{s['ci'][0]:+5.1f}, {s['ci'][1]:+5.1f}]  {pp}  {'*' if s['repeats'] else ''}")


if __name__ == '__main__':
    main()
