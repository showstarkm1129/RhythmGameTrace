"""Decode a play recording once into per-lane strips: for every frame, every row along each of Arcaea's 4 floor lanes,
the mean brightness in three bands across the lane and the mean colour saturation.

Coordinates are the touch point grid (1194x834 for an iPad); the recording is scaled to it. The lanes come from
geometry.py (fitted to the video itself). Output: <cache>/<name>_lanes.npz with
  L    (N, 4 lanes, R rows, 3 bands) uint8   brightness (luma) in the left / middle / right third of the inner 70% of the lane
  S    (N, 4, R) uint8                       saturation (max - min of R, G, B) over the inner 70%
  rows (R,) the y of each row, pts_ms (N,) frame times, geometry (dict as json)

    .venv/bin/python research/chart_read/extract_lanes.py osnw
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'sync_response'))
from common import DEFAULT_CACHE, DEFAULT_VIDEOS, PAIR  # noqa: E402
from geometry import lane_center, lane_width, load_geometry  # noqa: E402

W, H = 1194, 834
Y0, Y1 = 100, 720          # rows kept (the judgement line is near 678)
INNER = 0.70               # share of the lane width sampled (keeps clear of the divider lines)


def band_edges(g):
    rows = np.arange(Y0, Y1 + 1)
    ed = np.zeros((4, len(rows), 4), int)
    for k in range(4):
        c, w = lane_center(g, k, rows), lane_width(g, rows)
        for b in range(4):
            ed[k, :, b] = np.clip(np.round(c + (b / 3 - 0.5) * INNER * w), 0, W - 1)
    return rows, ed


def extract(video, g, out):
    t0 = time.time()
    pk = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                         '-of', 'csv=p=0', str(video)], capture_output=True, text=True, check=True).stdout.split()
    pts = np.sort(np.array([float(x) for x in pk if x not in ('', 'N/A')])) * 1000
    rows, ed = band_edges(g)
    R = len(rows)
    ri = np.arange(R)[None, :]
    cmd = ['ffmpeg', '-v', 'error', '-hwaccel', 'videotoolbox', '-i', str(video), '-vf', f'scale={W}:{H}:flags=area',
           '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=W * H * 3 * 8)
    Ls, Ss = [], []
    fs = W * H * 3
    while True:
        b = p.stdout.read(fs)
        if len(b) < fs:
            break
        f = np.frombuffer(b, np.uint8).reshape(H, W, 3)[Y0:Y1 + 1]
        y = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY).astype(np.float32)
        s = (f.max(2) - f.min(2)).astype(np.float32)
        cy = np.concatenate([np.zeros((R, 1), np.float32), np.cumsum(y, 1)], 1)
        cs = np.concatenate([np.zeros((R, 1), np.float32), np.cumsum(s, 1)], 1)
        L = np.zeros((4, R, 3), np.float32)
        S = np.zeros((4, R), np.float32)
        for k in range(4):
            e = ed[k]
            for bnd in range(3):
                x0, x1 = e[:, bnd], e[:, bnd + 1]
                L[k, :, bnd] = (cy[ri[0], x1] - cy[ri[0], x0]) / np.maximum(x1 - x0, 1)
            S[k] = (cs[ri[0], e[:, 3]] - cs[ri[0], e[:, 0]]) / np.maximum(e[:, 3] - e[:, 0], 1)
        Ls.append(np.clip(L, 0, 255).astype(np.uint8))
        Ss.append(np.clip(S, 0, 255).astype(np.uint8))
    p.wait()
    n = len(Ls)
    if n != len(pts):
        print(f'  warning: decoded {n} frames but the stream has {len(pts)} packets')
    np.savez(out, L=np.stack(Ls), S=np.stack(Ss), rows=rows, pts_ms=pts[:n], geometry=json.dumps(g))
    return n, time.time() - t0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    ap.add_argument('--videos', default=DEFAULT_VIDEOS, type=Path)
    a = ap.parse_args()
    a.cache.mkdir(parents=True, exist_ok=True)
    for name in a.names:
        g = load_geometry(name)
        n, secs = extract(a.videos / PAIR[name][1], g, a.cache / f'{name}_lanes.npz')
        print(f'{name}: {n} frames, {secs:.0f}s')


if __name__ == '__main__':
    main()
