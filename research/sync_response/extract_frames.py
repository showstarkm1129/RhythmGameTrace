"""Decode every frame of the play recordings once into a small grayscale cache with exact frame times.

Output per pair: <cache>/<name>.npy (N, 417, 597) uint8 and <cache>/<name>.json {W, H, N, packets, src, pts_ms}.
Frame times come from the stream's packet timestamps (sorted), not frame index x 16.67 ms: iPad recordings are
~60 fps but some frames last 18-25 ms. Decoding uses VideoToolbox; ~40-60 s per 3.5 min video on an M4.

    .venv/bin/python research/sync_response/extract_frames.py            # all pairs, skips existing caches
    .venv/bin/python research/sync_response/extract_frames.py dread --force
"""
import argparse
import json
import subprocess
import time
from pathlib import Path

import numpy as np

from common import DEFAULT_CACHE, DEFAULT_VIDEOS, FRAME_H, FRAME_W, PAIR, PAIRS


def extract(video, out_stem, W=FRAME_W, H=FRAME_H):
    t0 = time.time()
    pk = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                         '-of', 'csv=p=0', str(video)], capture_output=True, text=True, check=True).stdout.split()
    pts = np.sort(np.array([float(x) for x in pk if x not in ('', 'N/A')])) * 1000
    src = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                          '-of', 'csv=p=0', str(video)], capture_output=True, text=True, check=True).stdout.strip().split(',')
    cmd = ['ffmpeg', '-v', 'error', '-hwaccel', 'videotoolbox', '-i', str(video),
           '-vf', f'scale={W}:{H}:flags=area,format=gray', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'gray', '-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=W * H * 64)
    tmp = Path(str(out_stem) + '.tmp.npy')
    mm = np.lib.format.open_memmap(tmp, mode='w+', dtype=np.uint8, shape=(len(pts) + 50, H, W))
    n, fs = 0, W * H
    while True:
        b = p.stdout.read(fs)
        if len(b) < fs:
            break
        mm[n] = np.frombuffer(b, np.uint8).reshape(H, W)
        n += 1
    p.wait()
    mm.flush()
    del mm
    if n != len(pts):
        print(f'  warning: decoded {n} frames but the stream has {len(pts)} packets')
    tmp.replace(str(out_stem) + '.npy')
    Path(str(out_stem) + '.json').write_text(json.dumps(
        {'W': W, 'H': H, 'N': n, 'packets': len(pts), 'src': [int(src[0]), int(src[1])], 'pts_ms': pts[:n].round(3).tolist()}))
    return n, len(pts), time.time() - t0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names', nargs='*', help='pairs to extract (default: all)')
    ap.add_argument('--cache', default=DEFAULT_CACHE, type=Path)
    ap.add_argument('--videos', default=DEFAULT_VIDEOS, type=Path)
    ap.add_argument('--force', action='store_true', help='decode again even if the cache exists')
    a = ap.parse_args()
    a.cache.mkdir(parents=True, exist_ok=True)
    for name in a.names or [p[0] for p in PAIRS]:
        _, video, _ = PAIR[name]
        stem = a.cache / name
        if not a.force and (a.cache / f'{name}.json').is_file():
            print(f'{name}: cached')
            continue
        n, packets, secs = extract(a.videos / video, stem)
        print(f'{name}: {n} frames ({packets} packets), {secs:.0f}s')


if __name__ == '__main__':
    main()
