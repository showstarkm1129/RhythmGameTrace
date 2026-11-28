"""Detailed checks and figures on the DREAD AREA pair (run sync_pairs.py first for its final offset).

 - dread_response.png   tap-locked change, tap position vs control, +-1.5 s
 - dread_scan.png       the same over +-10 s: one peak
 - dread_early_late.png taps early vs late against the floor notes of an older analysis (weak evidence, see README)
 - dread_frames_*.png   frames around a touch-down and around a release
 - dread_checks.json    the numbers, including deliberate shifts of the touch log

    .venv/bin/python research/sync_response/check_dread.py [--cache build/frames]
"""
import argparse
import bisect
import json
from pathlib import Path

import cv2
import matplotlib
import numpy as np

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

from common import CAPTURES, DEFAULT_CACHE, PAIR, REPO, RESULTS, TOUCH_W, load_frames, taps_from_log  # noqa: E402
from estimate import anchor, peak_times, per_tap, touch_phase  # noqa: E402
from response import binned, collect, control_positions, scan  # noqa: E402

from matplotlib import font_manager  # noqa: E402
_jp = next((f for f in ('Hiragino Sans', 'Noto Sans CJK JP', 'Yu Gothic', 'Meiryo')
            if any(e.name == f for e in font_manager.fontManager.ttflist)), None)
if _jp:
    plt.rcParams['font.family'] = _jp
OLD_ANALYSIS = REPO / 'data' / 'analysis' / '291bf06d148544ad8fd02fa9.json'   # windows-wip chart_analysis.py output


def fig_response(F, pts, taps, O, out):
    ctrl = control_positions(taps, np.random.default_rng(0))
    edges = np.arange(-1500, 1504, 4.0)
    mid = (edges[:-1] + edges[1:]) / 2
    R = collect(F, pts, taps, O)
    C = collect(F, pts, taps, O, pos=ctrl)
    fig, ax = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
    for a, which, title in ((ax[0], 1, '変化の大きさ（明るさの差の絶対値）'), (ax[1], 2, '明るさの増減（＋は明るくなる）')):
        for res, lab, col in ((R, 'タップの位置', '#d6336c'), (C, '比較用（別のタップの位置・同じ時刻）', '#868e96')):
            m, se, _ = binned(res, edges, which)
            a.plot(mid, m, label=lab, color=col)
            a.fill_between(mid, m - se, m + se, color=col, alpha=.2)
        a.axvline(0, color='k', lw=.6)
        a.set_title(title)
        a.legend(loc='upper left', fontsize=9)
    ax[1].set_xlabel('タップの時刻（最終オフセットで動画に置いた位置）からの時間 [ms]')
    fig.suptitle(f'DREAD AREA：タップの前後で、タップ位置の画面がどう変わるか（{len(taps)}打の平均）')
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


def fig_scan(F, pts, taps, O, out):
    mid, s, best, z, z2 = scan(F, pts, taps, O, np.random.default_rng(1))
    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(mid / 1000, s, color='#d6336c', lw=.8)
    ax.set_xlabel('オフセットを最終値からずらした量 [秒]')
    ax.set_ylabel('タップ位置の変化 − 比較用')
    ax.set_title(f'±10秒の範囲で、タッチについてくる反応が出る位置（{len(taps)}打、山の高さ z={z:.0f}、2番目 z={z2:.0f}）')
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)
    return {'best_ms': best, 'z': round(z, 1), 'second_z': round(z2, 1)}


def early_late(F, pts, taps, O, pk, ph, out):
    """Weak check: the notes' times come from an analysis that used taps to place them (README)."""
    if not OLD_ANALYSIS.is_file():
        return None
    A = json.loads(OLD_ANALYSIS.read_text())
    floor = np.sort([n[4] if n[4] is not None else n[0] for n in A['notes'] if n[1] == 0])
    vt = taps[:, 0] - O
    j = np.clip(np.searchsorted(floor, vt), 1, len(floor) - 1)
    near = np.where(np.abs(floor[j - 1] - vt) < np.abs(floor[j] - vt), floor[j - 1], floor[j])
    dev = vt - near
    ok = np.abs(dev) < 80
    med = np.median(dev[ok])
    sels = {'early': ok & (dev < med - 8), 'late': ok & (dev > med + 8)}
    res = {k: {'taps': int(s.sum()), 'dev_vs_median_ms': round(float(dev[s].mean() - med), 1),
               'anchor_ms': round(float(anchor(pk[s], ph[s])[0]), 2)} for k, s in sels.items()}
    edges = np.arange(-150, 402, 4.0)
    mid = (edges[:-1] + edges[1:]) / 2
    fig, ax = plt.subplots(figsize=(11, 4))
    for k, col in (('early', '#1c7ed6'), ('late', '#e8590c')):
        m, se, _ = binned(collect(F, pts, taps[sels[k]], O, win=(-200, 450)), edges, 1)
        lab = ('早め' if k == 'early' else '遅め') + f"に叩いたタップ（中央値より {res[k]['dev_vs_median_ms']:+.0f}ms、{res[k]['taps']}打）"
        ax.plot(mid, m, color=col, label=lab)
        ax.fill_between(mid, m - se, m + se, color=col, alpha=.2)
    ax.axvline(0, color='k', lw=.6)
    ax.legend(fontsize=9)
    ax.set_xlabel('タップの時刻からの時間 [ms]')
    ax.set_title('反応はタッチについてくるか（ノーツの時刻は古い解析の床ノーツ。弱い根拠）')
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)
    return res


def shifts(F, pts, taps, O, base):
    out = []
    for delta in (-5.0, -2.1, 3.7, 6.0, 10.0):
        t2 = taps.copy()
        t2[:, 0] += delta
        a = anchor(peak_times(per_tap(F, pts, t2, O, np.random.default_rng(7))), touch_phase(pts, t2, O))[0]
        out.append({'shift_ms': delta, 'anchor_moved_ms': round(float(a - base), 2), 'expected_ms': -delta})
    return out


def strip(F, pts, d, O, k_pt, t_log, xy, title, rels, out, half=40):
    vt = t_log - O
    x, y = xy
    x0, y0 = int(x - half), int(y - half)
    tiles = []
    for r in rels:
        k = int(np.searchsorted(pts, vt + r))
        tile = cv2.cvtColor(np.ascontiguousarray(F[k, max(0, y0):y0 + 2 * half, max(0, x0):x0 + 2 * half]), cv2.COLOR_GRAY2BGR)
        tile = cv2.resize(tile, (240, 240), interpolation=cv2.INTER_NEAREST)
        tt = pts[k] + O
        for ident, st, en, p in d['strokes']:
            if st <= tt <= en and abs(p[0][1] / 2 * k_pt - x) < 80 and abs(p[0][2] / 2 * k_pt - y) < 80:
                i = bisect.bisect_right([q[0] for q in p], tt) - 1
                cv2.drawMarker(tile, (int((p[i][1] / 2 * k_pt - x0) * 3), int((p[i][2] / 2 * k_pt - y0) * 3)),
                               (0, 0, 255), cv2.MARKER_CROSS, 22, 2)
        cv2.putText(tile, f'{pts[k] - vt:+.0f}ms', (6, 22), 0, 0.65, (0, 160, 0), 2)
        tiles.append(tile)
    img = np.hstack(tiles)
    head = np.full((34, img.shape[1], 3), 255, np.uint8)
    cv2.putText(head, title, (8, 24), 0, 0.6, (0, 0, 0), 1)
    cv2.imwrite(str(out), np.vstack([head, img]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    a = ap.parse_args()
    sync = {r['name']: r for r in json.loads((RESULTS / 'sync_results.json').read_text())}['dread']
    O = sync['offset_ms']
    F, pts, meta = load_frames(a.cache, 'dread')
    k_pt = meta['W'] / TOUCH_W
    taps, d = taps_from_log(CAPTURES / PAIR['dread'][2], k_pt)
    vt = taps[:, 0] - O
    taps = taps[(vt > pts[0] + 11000) & (vt < pts[-1] - 11000)]
    res = {'offset_ms': O, 'taps': int(len(taps))}

    fig_response(F, pts, taps, O, RESULTS / 'dread_response.png')
    res['scan'] = fig_scan(F, pts, taps, O, RESULTS / 'dread_scan.png')
    pk = peak_times(per_tap(F, pts, taps, O, np.random.default_rng(7)))
    ph = touch_phase(pts, taps, O)
    base, groups = anchor(pk, ph)
    res['anchor_ms'] = round(float(base), 2)
    res['per_tap_sd_ms'] = [round(float(g[2]), 2) for g in groups]
    res['early_late'] = early_late(F, pts, taps, O, pk, ph, RESULTS / 'dread_early_late.png')
    res['shifts'] = shifts(F, pts, taps, O, base)

    # frames: an isolated tap in the lower half, and the release of 0x3da4 (the "95 s" circles)
    cand = [(s[1], s[3][0][1] / 2 * k_pt, s[3][0][2] / 2 * k_pt, s[2] - s[1]) for s in d['strokes'] if s[3][0][3] == 1]
    cand = [c for c in cand if 70000 < c[0] - O < 200000 and c[2] > 300 and 60 < c[3] < 200]
    iso = [c for c in cand if all(abs(c[0] - o[0]) > 250 or c[0] == o[0] for o in cand if np.hypot(c[1] - o[1], c[2] - o[2]) < 60)]
    c = iso[len(iso) // 3]
    strip(F, pts, d, O, k_pt, c[0], (c[1], c[2]), f'touch-down at log {c[0]:.0f}ms (red = logged finger)',
          [-50, -33, -17, 0, 17, 33, 67], RESULTS / 'dread_frames_down.png')
    s = next(s for s in d['strokes'] if s[0] == 0x3da4)
    e = s[3][-1]
    strip(F, pts, d, O, k_pt, s[2], (e[1] / 2 * k_pt, e[2] / 2 * k_pt), f'release of 0x3da4 at log {s[2]}ms',
          [-17, 0, 17, 33, 50, 67, 83, 100, 133], RESULTS / 'dread_frames_release.png')

    (RESULTS / 'dread_checks.json').write_text(json.dumps(res, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
