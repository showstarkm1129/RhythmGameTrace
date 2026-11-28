"""The chart picture: the straightened floor of every frame (rectify.py) stacked by the time each row reaches the
judgement line. Row = hit time (BIN ms), column = position across the floor in lane widths.

A frame at time t shows, at depth u, what will reach the line at T = t + (u - u_judge) / C (C from read_notes.py).
Each (T, column) is the mean over the frames that showed it 40-600 ms ahead (closer rows are covered by hit
effects that depend on the player's taps). Anything on the floor (notes, holds, sky-note and arc shadows, arcs
lying on the floor) comes out sharp; arcs up in the air do not move with the floor and come out smeared. No taps
are used.

    .venv/bin/python research/chart_read/chart_image.py lfdy1   -> <cache>/lfdy1_chart.npz {img (T, X, 3), T0, BIN, x}
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import DEFAULT_CACHE  # noqa: E402
from rectify import load  # noqa: E402

BIN = 4.0
NEAR, FAR = 40.0, 600.0


def build(cache, name):
    C = json.loads((HERE / 'results' / f'notes_{name}.json').read_text())['speed_u_per_ms']
    F, m = load(cache, name)
    pts, u, g = np.array(m['pts_ms']), np.array(m['u']), m['geometry']
    tau = (u - 1 / (g['judge_y'] - g['vp_y'])) / C
    use = np.where((tau >= NEAR) & (tau <= FAR))[0]
    T0 = pts[0]
    nb = int((pts[-1] + FAR + 100 - T0) / BIN) + 1
    acc = np.zeros((nb, F.shape[2], 3), np.float32)
    cnt = np.zeros(nb, np.float32)
    for n in range(len(pts)):
        b = ((pts[n] + tau[use] - T0) / BIN).astype(int)
        np.add.at(acc, b, F[n, use].astype(np.float32))
        np.add.at(cnt, b, 1)
    img = (acc / np.maximum(cnt, 1)[:, None, None]).astype(np.uint8)
    np.savez(Path(cache) / f'{name}_chart.npz', img=img, T0=T0, BIN=BIN, x=np.array(m['x_lanes']))
    return img.shape


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    a = ap.parse_args()
    for name in a.names:
        print(name, build(a.cache, name))


if __name__ == '__main__':
    main()
