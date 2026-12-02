"""Paths, the recording pairs and loaders shared by the sync-response scripts.

Run the scripts from anywhere with the project's Python (numpy, opencv-python-headless, matplotlib; ffmpeg/ffprobe
on PATH), e.g. `.venv/bin/python research/sync_response/sync_pairs.py`.
"""
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'source'))
import touchlog  # noqa: E402  (source/touchlog.py: the shared JSONL parser)

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
DEFAULT_CACHE = REPO / 'build' / 'frames'          # decoded frames, ~3 GB per video (git-ignored)
DEFAULT_VIDEOS = REPO / 'プレイ動画'                 # the play recordings (git-ignored)
CAPTURES = REPO / 'data' / 'captures'              # touch logs recorded from the viewer (git-ignored)

# Frames are kept at a quarter of the recording's pixels: 597x417 for a 2388x1668 iPad recording, i.e. half the
# 1194x834 touch point grid
FRAME_W, FRAME_H = 597, 417
TOUCH_W = 1194

# (short name, video file in DEFAULT_VIDEOS, touch log in CAPTURES); paired by the MP4 start time (mvhd)
PAIRS = [
    ('dread', 'ScreenRecording_10-19-2026 20-39-04_1.mp4', 'touch_20261019_203946.jsonl'),          # DREAD AREA
    ('hyzy', 'HYZY0348.MP4', 'touch_20261019_215155.jsonl'),
    ('osnw', 'OSNW7312.MP4', 'touch_20261019_215521.jsonl'),
    ('hxss', 'HXSS5905.MP4', 'touch_20261019_220025.jsonl'),
    ('deinos', 'DEINOS.MP4', 'touch_20261019_220358_DEINOS PHAINEIN(INS.jsonl'),
    ('telepa', 'テレパシ.MP4', 'touch_20261020_205537_テレパシ.jsonl'),
    ('vulcan', 'Vulcanus.MP4', 'touch_20261020_212411_vulcanus.jsonl'),
    # 2026-11-28: the same chart (Live Fast Die Young, Future) three times, for repeatability; the 2nd take
    # (touch_20261128_154641.jsonl, no video) was a mistake and is not used
    ('lfdy1', 'ScreenRecording_11-28-2026 15-43-41_1.MP4', 'touch_20261128_154346.jsonl'),
    ('lfdy3', 'ScreenRecording_11-28-2026 15-50-58_1.MP4', 'touch_20261128_155052.jsonl'),
    ('lfdy4', 'ScreenRecording_11-28-2026 15-53-59_1.MP4', 'touch_20261128_155354.jsonl'),
]
PAIR = {p[0]: p for p in PAIRS}


def load_frames(cache, name):
    """Frames (N, H, W) uint8 as a read-only memmap and their presentation times in ms."""
    cache = Path(cache)
    meta = json.loads((cache / f'{name}.json').read_text())
    frames = np.load(cache / f'{name}.npy', mmap_mode='r')[:meta['N']]
    return frames, np.array(meta['pts_ms']), meta


def taps_from_log(path, px_per_pt):
    """Touch-downs as rows (log ms, x px, y px, contact length ms), plus the parsed log.

    Only contacts whose first sample is a real 'down' are used. Log times are ms from the first record; XY are
    converted from the log's doubled points to frame pixels.
    """
    d = touchlog.load(path)
    out = []
    for ident, st, en, pts in d['strokes']:
        if pts[0][3] != 1:
            continue
        out.append((st, pts[0][1] / 2 * px_per_pt, pts[0][2] / 2 * px_per_pt, en - st))
    return np.array(out), d


LONG_MS, RETOUCH_GAP_MS = 200, 80


def long_retouch(d, px_per_pt, radius):
    """For each row of taps_from_log: True if it starts less than RETOUCH_GAP_MS after a long contact (LONG_MS or
    more: a hold or an arc) ended within `radius` (same units as the taps' xy) of where it starts. Such a touch is
    the finger slipping off a long note and going back on, not a note of its own; checked 2026-11-30 on 10 plays:
    34 such touches, those near a note met it 14 ms early with 13% beyond 40 ms (other short touches 2.6%). Touches
    made by another finger while one holds are not affected (they spread like any other)."""
    st = [s for s in d['strokes'] if s[3][0][3] == 1]
    ends = np.array([(en, pts[-1][1] / 2 * px_per_pt, pts[-1][2] / 2 * px_per_pt) for _, s0, en, pts in st
                     if en - s0 >= LONG_MS]).reshape(-1, 3)
    out = []
    for _, s0, en, pts in st:
        x, y = pts[0][1] / 2 * px_per_pt, pts[0][2] / 2 * px_per_pt
        gap = s0 - ends[:, 0]
        out.append(bool(np.any((gap >= 0) & (gap < RETOUCH_GAP_MS) & (np.hypot(ends[:, 1] - x, ends[:, 2] - y) < radius))))
    return np.array(out, bool)
