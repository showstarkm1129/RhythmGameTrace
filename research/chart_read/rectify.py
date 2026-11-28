"""Straighten the floor of every frame into a rectangle: across = position on the floor in lane widths, down = depth.

The depth axis is u = 1 / (y - vanishing point row), evenly spaced, so anything lying on the floor and moving with
it (notes, holds, the shadows of sky notes and arcs) moves straight down this image at one constant speed, the
note speed C found by read_notes.py. Across, 0 is the left edge of lane 0 and 4 the right edge of lane 3; the
floor's own edges are near -0.02 and 4.02.

Output: <cache>/<name>_floor.npy (N, NU, NX, 3) uint8 RGB, memory-mapped, and <name>_floor.json
{x_lanes, u, pts_ms, geometry}. About 2 GB for a 3 minute recording.

    .venv/bin/python research/chart_read/rectify.py lfdy1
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
NX, NU = 200, 420
X_LO, X_HI = -0.5, 4.5
ROW_FAR, ROW_NEAR = 130, 700


def maps(g):
    xl = np.linspace(X_LO, X_HI, NX)
    u = np.linspace(1 / (ROW_FAR - g['vp_y']), 1 / (ROW_NEAR - g['vp_y']), NU)
    y = g['vp_y'] + 1 / u
    # x of a floor point at lane coordinate xl on row y: lane 0's centre is at 0.5
    x = lane_center(g, 0, y)[:, None] + (xl[None, :] - 0.5) * lane_width(g, y)[:, None]
    return xl, u, x.astype(np.float32), np.repeat(y[:, None], NX, 1).astype(np.float32)


def run(video, g, out_stem):
    t0 = time.time()
    pk = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                         '-of', 'csv=p=0', str(video)], capture_output=True, text=True, check=True).stdout.split()
    pts = np.sort(np.array([float(v) for v in pk if v not in ('', 'N/A')])) * 1000
    xl, u, mx, my = maps(g)
    cmd = ['ffmpeg', '-v', 'error', '-hwaccel', 'videotoolbox', '-i', str(video), '-vf', f'scale={W}:{H}:flags=area',
           '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=W * H * 3 * 8)
    tmp = Path(str(out_stem) + '_floor.tmp.npy')
    mm = np.lib.format.open_memmap(tmp, mode='w+', dtype=np.uint8, shape=(len(pts) + 10, NU, NX, 3))
    n, fs = 0, W * H * 3
    while True:
        b = p.stdout.read(fs)
        if len(b) < fs or n >= mm.shape[0]:
            break
        f = np.frombuffer(b, np.uint8).reshape(H, W, 3)
        mm[n] = cv2.remap(f, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        n += 1
    p.wait()
    mm.flush()
    del mm
    tmp.replace(str(out_stem) + '_floor.npy')
    Path(str(out_stem) + '_floor.json').write_text(json.dumps(
        {'N': n, 'x_lanes': xl.tolist(), 'u': u.tolist(), 'pts_ms': pts[:n].round(3).tolist(), 'geometry': g}))
    return n, time.time() - t0


def load(cache, name):
    meta = json.loads((Path(cache) / f'{name}_floor.json').read_text())
    F = np.load(Path(cache) / f'{name}_floor.npy', mmap_mode='r')[:meta['N']]
    return F, meta


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='+')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    ap.add_argument('--videos', default=DEFAULT_VIDEOS, type=Path)
    a = ap.parse_args()
    for name in a.names:
        n, secs = run(a.videos / PAIR[name][1], load_geometry(name), a.cache / name)
        print(f'{name}: {n} frames, {secs:.0f}s')


if __name__ == '__main__':
    main()
