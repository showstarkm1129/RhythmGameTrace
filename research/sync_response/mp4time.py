"""Recording start time from an MP4/MOV header (the movie header 'mvhd', whole seconds)."""
import datetime as dt
import os
import struct


def _boxes(f, start, end):
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        h = f.read(16)
        ln, typ = struct.unpack('>I4s', h[:8])
        hdr = 8
        if ln == 1:
            ln = struct.unpack('>Q', h[8:16])[0]
            hdr = 16
        elif ln == 0:
            ln = end - pos
        if ln < 8:
            return
        yield typ, pos + hdr, pos + ln
        pos += ln


def created_local(path):
    """mvhd creation time (UTC, whole seconds) as naive local time of this machine, or None.

    The touch log's timestamps are the iPad's local time, so this machine must be in the iPad's time zone.
    """
    with open(path, 'rb') as f:
        size = os.path.getsize(path)
        for t, a, b in _boxes(f, 0, size):
            if t != b'moov':
                continue
            for t2, a2, _ in _boxes(f, a, b):
                if t2 != b'mvhd':
                    continue
                f.seek(a2)
                v = f.read(1)[0]
                f.seek(a2 + 4)
                c = struct.unpack('>Q', f.read(8))[0] if v == 1 else struct.unpack('>I', f.read(4))[0]
                utc = dt.datetime(1904, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=c)
                return utc.astimezone().replace(tzinfo=None)
    return None
