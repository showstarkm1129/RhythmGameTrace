"""Figures for trends.py: what makes the taps early or late, and where in the song.

    .venv/bin/python research/trends/figures.py lfdy1 lfdy3 lfdy4   -> results/trends_*.png
"""
import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
_jp = next((f for f in ('Hiragino Sans', 'Noto Sans CJK JP', 'Yu Gothic', 'Meiryo')
            if any(e.name == f for e in font_manager.fontManager.ttflist)), None)
if _jp:
    plt.rcParams['font.family'] = _jp
SURFACE, INK, INK2, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#e4e3df'
PLAY_COLOURS = ['#2a78d6', '#eb6834', '#1baf7a']            # validated categorical slots 1-3 (light surface)
PLAY_MARKERS = ['o', 's', '^']
LABELS = {'lane 0 (left end)': '左端のレーン', 'lane 3 (right end)': '右端のレーン', 'sky note': '空中ノーツ', 'short hold': '短く押したホールド', 'while holding': '別の指で長押し中',
          'chord': '同時押し', 'first after a rest': '休みの後の1打目', '1/16 or faster': '1/16 以上の速い連打',
          '1/4 or slower': '1/4 以上あいた打'}


def style(ax):
    ax.set_facecolor(SURFACE)
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    for s in ('left', 'bottom'):
        ax.spines[s].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('names', nargs='+')
    a = ap.parse_args()
    key = '_'.join(a.names)
    R = json.loads((RESULTS / f'trends_{key}.json').read_text())
    names = a.names
    play_label = {p: f'{i + 1 if i == 0 else int(p[-1])}回目' for i, p in enumerate(names)}

    # 1. effects, all labels at once
    eff = R['effects_adjusted']
    items = list(eff.items())[::-1]
    fig, ax = plt.subplots(figsize=(8.6, 4.6), facecolor=SURFACE)
    style(ax)
    ax.axvline(0, color=INK2, lw=1)
    for y, (k, e) in enumerate(items):
        lo, hi = e['ci']
        ax.plot([lo, hi], [y, y], color=INK, lw=2, solid_capstyle='round', zorder=2)
        ax.plot(e['ms'], y, 'o', color=INK, ms=8, zorder=3, mec=SURFACE, mew=2)
        for i, p in enumerate(names):
            ax.plot(e['per_play'][p], y + 0.28, PLAY_MARKERS[i], color=PLAY_COLOURS[i], ms=6, mec=SURFACE, mew=1, zorder=3)
        tag = '  3回とも同じ向き' if e['repeats'] else ''
        ax.text(max(hi, max(e['per_play'].values())) + 0.6, y, f"{e['ms']:+.1f}ms（{e['n']}打）{tag}", va='center', fontsize=9, color=INK)
    ax.set_yticks(range(len(items)), [LABELS.get(k, k) for k, _ in items], color=INK, fontsize=10)
    ax.set_xlabel('ずれ [ms]（＋ = 遅い）。基準：内側のレーンの、1/8 で続く単発の床ノーツ', color=INK2, fontsize=9)
    ax.grid(axis='x', color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.set_xlim(-12, 21)
    handles = [plt.Line2D([], [], color=INK, marker='o', lw=2, ms=7, label='3回まとめ（線は95%の幅）')]
    handles += [plt.Line2D([], [], color=PLAY_COLOURS[i], marker=PLAY_MARKERS[i], lw=0, ms=6, label=play_label[p])
                for i, p in enumerate(names)]
    ax.legend(handles=handles, loc='lower right', fontsize=8, frameon=False)
    ax.set_title('何があると早く／遅く叩くか（区分を同時に当てはめた効果）', color=INK, fontsize=11, loc='left')
    fig.tight_layout()
    fig.savefig(RESULTS / f'trends_{key}_effects.png', dpi=130, facecolor=SURFACE)
    plt.close(fig)

    # 2. sections, after the labels
    sec = R['sections_adjusted']
    beats = R['section_beats']
    beat_s = R['plays'][names[0]]['beat_ms'] / 1000
    fig, ax = plt.subplots(figsize=(8.6, 3.8), facecolor=SURFACE)
    style(ax)
    ax.axhline(0, color=INK2, lw=1)
    xs = []
    for k, e in sec.items():
        x0 = e['start_s']
        xc = x0 + beats * beat_s / 2
        xs.append(xc)
        lo, hi = e['ci']
        ax.plot([xc, xc], [lo, hi], color=INK, lw=2, solid_capstyle='round', zorder=2)
        ax.plot(xc, e['ms'], 'o', color=INK, ms=8, mec=SURFACE, mew=2, zorder=3)
        for i, p in enumerate(names):
            ax.plot(xc + (i - 1) * 0.9, e['per_play'][p], PLAY_MARKERS[i], color=PLAY_COLOURS[i], ms=6, mec=SURFACE, mew=1, zorder=3)
        if e['repeats']:
            top = max(hi, *e['per_play'].values())
            ax.text(xc, top + 1.0, f"{e['ms']:+.1f}", ha='center', fontsize=9, color=INK)
    ax.set_xlabel('曲の時刻（1回目の動画の秒、16拍ずつ）', color=INK2, fontsize=9)
    ax.set_ylabel('ずれ [ms]（＋ = 遅い）', color=INK2, fontsize=9)
    ax.grid(axis='y', color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    handles = [plt.Line2D([], [], color=INK, marker='o', lw=2, ms=7, label='3回まとめ（線は95%の幅）')]
    handles += [plt.Line2D([], [], color=PLAY_COLOURS[i], marker=PLAY_MARKERS[i], lw=0, ms=6, label=play_label[p])
                for i, p in enumerate(names)]
    ax.legend(handles=handles, loc='upper left', fontsize=8, frameon=False, ncol=4)
    half = beats * beat_s
    ax.set_xlim(min(xs) - half, max(xs) + half)
    ax.set_ylim(min(e['ci'][0] for e in sec.values()) - 4, max(max(e['ci'][1], *e['per_play'].values()) for e in sec.values()) + 5)
    ax.set_title('曲のどこで早く／遅くなるか（上の区分の効果を除いた残り。20打以上の区間）', color=INK, fontsize=11, loc='left')
    fig.tight_layout()
    fig.savefig(RESULTS / f'trends_{key}_sections.png', dpi=130, facecolor=SURFACE)
    plt.close(fig)


if __name__ == '__main__':
    main()
