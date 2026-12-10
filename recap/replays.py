"""Find the replays that aired after a play, straight from the program recording.

On the Bees broadcast the score bug is on screen for every live shot and comes off for
every replay (checked across the whole May 24 game: every 5-30 s gap in the bug was a
replay). So: watch the bug's corner after the pitch; the first stretch where it's gone is
the replay. Inside it, the first camera cut after the wipe starts angle 1 (on home runs,
the swing), and the next cut ends it.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass

from .export import ffmpeg_bin

FPS = 4
# Bally/MiLB bug on a 1920x1080 program feed: x, y, w, h.
DEFAULT_BUG_BOX = (77, 65, 444, 100)


@dataclass
class Replay:
    start: float           # recording seconds: the bug goes away (wipe begins)
    end: float             # the bug is back (live again)
    angle1: tuple[float, float]
    angles: list[tuple[float, float]]


def _frames(video: str, start: float, dur: float, vf: str, w: int, h: int) -> list[bytes]:
    cmd = [ffmpeg_bin(), "-v", "error", "-ss", f"{max(0, start):.3f}", "-i", video, "-t", f"{dur:.3f}",
           "-an", "-vf", f"fps={FPS},{vf},scale={w}:{h},format=gray", "-f", "rawvideo", "-"]
    out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    n = w * h
    return [out[i:i + n] for i in range(0, len(out) - n + 1, n)]


def _diff(a: bytes, b: bytes) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))


def find_replay(video: str, pitch_at: float, search_until: float, video_w: int = 1920, video_h: int = 1080,
                bug_box: tuple[int, int, int, int] = DEFAULT_BUG_BOX) -> Replay | None:
    """The first aired replay between the pitch and search_until (recording seconds)."""
    sx, sy = video_w / 1920, video_h / 1080
    x, y, w, h = (int(bug_box[0] * sx), int(bug_box[1] * sy), int(bug_box[2] * sx), int(bug_box[3] * sy))
    start = pitch_at - 2
    dur = max(10.0, search_until - start)
    bug = _frames(video, start, dur, f"crop={w}:{h}:{x}:{y}", 48, 12)
    if len(bug) < FPS * 6:
        return None
    ref = bug[:FPS * 2]                       # the bug as it looks right before the pitch
    present = [min(_diff(f, r) for r in ref) < 22 for f in bug]
    t = lambda i: start + i / FPS             # noqa: E731

    # First run of "bug gone" lasting 4-35 s, starting at least 5 s after the pitch.
    i, n = 0, len(present)
    while i < n:
        if not present[i] and t(i) > pitch_at + 5:
            j = i
            while j < n and not present[j]:
                j += 1
            length = (j - i) / FPS
            if 4 <= length <= 35:
                return _split_angles(video, t(i), t(j))
            i = j
        i += 1
    return None


WIPE_SECONDS = 2.0  # Bees wipe + gold flash at the start of every replay (May 24: angle 1 began 1.3-2.2 s in)


def _split_angles(video: str, r_start: float, r_end: float) -> Replay:
    thumbs = _frames(video, r_start, r_end - r_start, "null", 32, 18)
    cuts = [r_start + k / FPS for k in range(1, len(thumbs)) if _diff(thumbs[k], thumbs[k - 1]) > 20]
    # Soft dissolves between angles: no single big jump, but the picture changes a lot over ~1 s.
    span = max(2, int(FPS))
    for k in range(span, len(thumbs)):
        if _diff(thumbs[k], thumbs[k - span]) > 28 and max(_diff(thumbs[j], thumbs[j - 1]) for j in range(k - span + 1, k + 1)) <= 20:
            cuts.append(r_start + (k - span / 2) / FPS)
    cuts.sort()
    a1_start = r_start + WIPE_SECONDS
    later = [c for c in cuts if a1_start + 1.5 <= c <= r_end - 1.0]
    # Angle boundaries after the wipe, at least 2 s apart.
    bounds = [a1_start]
    for c in later:
        if c - bounds[-1] >= 2.0:
            bounds.append(c)
    bounds.append(r_end - 1.0)  # the last second is the wipe back out
    angles = [(bounds[k], bounds[k + 1]) for k in range(len(bounds) - 1) if bounds[k + 1] - bounds[k] >= 1.5]
    if not angles:
        angles = [(a1_start, min(r_end - 1.0, a1_start + 5.0))]
    return Replay(start=r_start, end=r_end, angle1=angles[0], angles=angles)
