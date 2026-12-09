"""Build a made-up game in the MLB live-feed shape, plus an optional test video.

Used only for testing until a real recorded game is available.
Run:  python tests/make_fixture.py OUT_DIR [--video]
"""
from __future__ import annotations

import json
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

START = datetime(2026, 7, 4, 2, 5, 0, tzinfo=timezone.utc)  # 8:05 PM Mountain
REC_LEAD = 60  # recording starts a minute before first pitch

# (inning, half, batter, eventType, event, outs_after, runs, review, runners_after)
SCRIPT = [
    (1, "top", "J. Ortiz", "strikeout", "Strikeout", 1, 0, False, 0),
    (1, "top", "M. Lee", "single", "Single", 1, 0, False, 1),
    (1, "top", "D. Park", "grounded_into_double_play", "Grounded Into DP", 3, 0, False, 0),
    (1, "bottom", "C. Ward", "walk", "Walk", 0, 0, False, 1),
    (1, "bottom", "R. Diaz", "flyout", "Flyout", 1, 0, False, 1),
    (1, "bottom", "T. Moss", "groundout", "Groundout", 2, 0, False, 1),
    (1, "bottom", "A. Kim", "lineout", "Lineout", 3, 0, False, 0),
    (2, "top", "B. Cole", "groundout", "Groundout", 1, 0, False, 0),
    (2, "top", "E. Ruiz", "flyout", "Flyout", 2, 0, False, 0),
    (2, "top", "F. Shaw", "strikeout", "Strikeout", 3, 0, False, 0),
    (2, "bottom", "G. Nash", "double", "Double", 0, 0, False, 1),
    (2, "bottom", "H. Bell", "single", "Single", 0, 1, False, 1),
    (2, "bottom", "I. Vega", "strikeout", "Strikeout", 1, 0, False, 1),
    (2, "bottom", "C. Ward", "grounded_into_double_play", "Grounded Into DP", 3, 0, False, 0),
    (3, "top", "J. Ortiz", "single", "Single", 0, 0, False, 1),
    (3, "top", "M. Lee", "home_run", "Home Run", 0, 2, False, 0),
    (3, "top", "D. Park", "flyout", "Flyout", 1, 0, False, 0),
    (3, "top", "B. Cole", "strikeout", "Strikeout", 2, 0, False, 0),
    (3, "top", "E. Ruiz", "pop_out", "Pop Out", 3, 0, False, 0),
    (3, "bottom", "R. Diaz", "groundout", "Groundout", 1, 0, False, 0),
    (3, "bottom", "T. Moss", "groundout", "Groundout", 2, 0, False, 0),
    (3, "bottom", "A. Kim", "flyout", "Flyout", 3, 0, False, 0),
    (4, "top", "F. Shaw", "walk", "Walk", 0, 0, False, 1),
    (4, "top", "J. Ortiz", "double", "Double", 0, 0, False, 2),
    (4, "top", "M. Lee", "intent_walk", "Intent Walk", 0, 0, False, 3),
    (4, "top", "D. Park", "strikeout", "Strikeout", 1, 0, False, 3),
    (4, "top", "B. Cole", "field_out", "Lineout", 2, 0, False, 3),
    (4, "top", "E. Ruiz", "strikeout", "Strikeout", 3, 0, False, 0),
    (4, "bottom", "G. Nash", "flyout", "Flyout", 1, 0, False, 0),
    (4, "bottom", "H. Bell", "groundout", "Groundout", 2, 0, False, 0),
    (4, "bottom", "I. Vega", "groundout", "Groundout", 3, 0, False, 0),
    (5, "top", "F. Shaw", "groundout", "Groundout", 1, 0, False, 0),
    (5, "top", "J. Ortiz", "flyout", "Flyout", 2, 0, False, 0),
    (5, "top", "M. Lee", "groundout", "Groundout", 3, 0, False, 0),
    (5, "bottom", "C. Ward", "single", "Single", 0, 0, False, 1),
    (5, "bottom", "R. Diaz", "triple", "Triple", 0, 1, False, 1),
    (5, "bottom", "T. Moss", "sac_fly", "Sac Fly", 1, 1, False, 0),
    (5, "bottom", "A. Kim", "strikeout", "Strikeout", 2, 0, False, 0),
    (5, "bottom", "G. Nash", "groundout", "Groundout", 3, 0, False, 0),
    (6, "top", "D. Park", "single", "Single", 0, 0, False, 1),
    (6, "top", "B. Cole", "field_out", "Flyout", 1, 0, False, 1),
    (6, "top", "E. Ruiz", "grounded_into_double_play", "Grounded Into DP", 3, 0, True, 0),
    (6, "bottom", "H. Bell", "groundout", "Groundout", 1, 0, False, 0),
    (6, "bottom", "I. Vega", "strikeout", "Strikeout", 2, 0, False, 0),
    (6, "bottom", "C. Ward", "flyout", "Flyout", 3, 0, False, 0),
    (7, "top", "F. Shaw", "flyout", "Flyout", 1, 0, False, 0),
    (7, "top", "J. Ortiz", "strikeout", "Strikeout", 2, 0, False, 0),
    (7, "top", "M. Lee", "groundout", "Groundout", 3, 0, False, 0),
    (7, "bottom", "R. Diaz", "groundout", "Groundout", 1, 0, False, 0),
    (7, "bottom", "T. Moss", "flyout", "Flyout", 2, 0, False, 0),
    (7, "bottom", "A. Kim", "strikeout", "Strikeout", 3, 0, False, 0),
    (8, "top", "D. Park", "groundout", "Groundout", 1, 0, False, 0),
    (8, "top", "B. Cole", "single", "Single", 1, 0, False, 1),
    (8, "top", "E. Ruiz", "flyout", "Flyout", 2, 0, False, 1),
    (8, "top", "F. Shaw", "strikeout", "Strikeout", 3, 0, False, 0),
    (8, "bottom", "G. Nash", "groundout", "Groundout", 1, 0, False, 0),
    (8, "bottom", "H. Bell", "flyout", "Flyout", 2, 0, False, 0),
    (8, "bottom", "I. Vega", "groundout", "Groundout", 3, 0, False, 0),
    (9, "top", "J. Ortiz", "strikeout", "Strikeout", 1, 0, False, 0),
    (9, "top", "M. Lee", "flyout", "Flyout", 2, 0, False, 0),
    (9, "top", "D. Park", "groundout", "Groundout", 3, 0, False, 0),
    (9, "bottom", "C. Ward", "walk", "Walk", 0, 0, False, 1),
    (9, "bottom", "R. Diaz", "home_run", "Home Run", 0, 2, False, 0),
]


def iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def build(seed: int = 7) -> tuple[dict, datetime]:
    rnd = random.Random(seed)
    t = START
    away = home = 0
    plays = []
    last_half = None
    for idx, (inn, half, batter, etype, event, outs, runs, review, runners) in enumerate(SCRIPT):
        if last_half and (inn, half) != last_half:
            t += timedelta(seconds=45)  # between half-innings (break)
        last_half = (inn, half)
        start = t
        n_pitches = rnd.randint(2, 5)
        events = []
        for k in range(n_pitches):
            ps = t + timedelta(seconds=2)
            final = k == n_pitches - 1
            in_play = final and etype not in ("strikeout", "walk", "intent_walk")
            events.append({
                "index": k, "isPitch": True, "type": "pitch",
                "startTime": iso(ps), "endTime": iso(ps + timedelta(seconds=6 if final else 3)),
                "details": {"description": "In play" if in_play else "Ball", "isInPlay": in_play},
            })
            t = ps + timedelta(seconds=(20 if final else 7))  # gap after final pitch = replays
        if etype == "home_run":
            t += timedelta(seconds=15)  # extra replays for a homer
        if half == "top":
            away += runs
        else:
            home += runs
        plays.append({
            "result": {"type": "atBat", "event": event, "eventType": etype,
                       "description": f"{batter} {event.lower()}.", "rbi": runs,
                       "awayScore": away, "homeScore": home},
            "about": {"atBatIndex": idx, "halfInning": half, "isTopInning": half == "top",
                      "inning": inn, "startTime": iso(start), "endTime": iso(t),
                      "isComplete": True, "isScoringPlay": runs > 0, "hasReview": review,
                      "captivatingIndex": 0},
            "count": {"balls": 1, "strikes": 2, "outs": outs},
            "matchup": {"batter": {"fullName": batter}, "pitcher": {"fullName": "P. Starter"},
                        **({"postOnFirst": {"id": 1}} if runners >= 1 else {}),
                        **({"postOnSecond": {"id": 2}} if runners >= 2 else {}),
                        **({"postOnThird": {"id": 3}} if runners >= 3 else {})},
            "playEvents": events,
        })
    feed = {
        "gamePk": 999001,
        "gameData": {
            "game": {"pk": 999001},
            "datetime": {"dateTime": iso(START), "officialDate": "2026-07-03"},
            "status": {"abstractGameState": "Final"},
            "teams": {"away": {"name": "Visitors"}, "home": {"name": "Salt Lake Bees"}},
        },
        "liveData": {"plays": {"allPlays": plays}},
    }
    return feed, t


def make_video(path: Path, seconds: float) -> None:
    """Small test video with the running time burned in, so cuts can be checked by eye."""
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30000/1001:d={seconds}",
        "-f", "lavfi", "-i", f"sine=f=440:d={seconds}",
        "-vf", "drawtext=font='Sans':text='%{pts\\:hms}':fontsize=40:fontcolor=white:box=1:boxcolor=black:x=20:y=20",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-g", "60", "-c:a", "aac", "-shortest", str(path),
    ], check=True)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    feed, end = build()
    (out / "game_feed.json").write_text(json.dumps(feed, indent=1), encoding="utf-8")
    rec_start = START - timedelta(seconds=REC_LEAD)
    print("recording_start", iso(rec_start), "length", (end - rec_start).total_seconds())
    if "--video" in sys.argv:
        make_video(out / "program.mp4", (end - rec_start).total_seconds() + 30)
