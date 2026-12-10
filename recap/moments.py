"""Decide which plays matter and where each clip starts and ends in the recording.

A clip runs from just before the deciding pitch until just before the next
pitch is thrown. Because the replay operator's replays air in that gap, the
clip picks up the live play AND the replays of it, without touching the
replay system.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .feed import Game, Play

# Points per kind of play. A play at or above the "keep" threshold is
# suggested to the Producer as Keep; everything else starts as Drop.
EVENT_POINTS = {
    "home_run": 100,
    "triple_play": 100,
    "triple": 70,
    "grounded_into_triple_play": 100,
    "double_play": 45,
    "grounded_into_double_play": 45,
    "strikeout_double_play": 50,
    "double": 45,
    "field_error": 25,
    "sac_fly": 25,
    "caught_stealing_home": 40,
    "pickoff_caught_stealing_home": 40,
    "fielders_choice_out": 10,
    "single": 15,
    "strikeout": 15,
    "walk": 5,
    "hit_by_pitch": 10,
}


@dataclass
class Settings:
    keep_threshold: int = 40
    # "highlights": short play-only clips picked to fit target_seconds (the end-of-game video).
    # "packages": long clips that run through the replays (half-inning replay packages).
    style: str = "highlights"
    target_seconds: float = 270.0 # 4:30 total for the highlights video
    pre_roll: float = 4.0         # seconds before the deciding pitch
    tail_before_next: float = 1.5 # stop this many seconds before the next pitch
    min_clip: float = 8.0
    max_clip: float = 75.0        # long gaps are usually a mound visit or a break
    end_of_half_max: float = 40.0 # after the 3rd out the show usually goes to break


@dataclass
class Moment:
    play: Play
    score: int
    reasons: list[str]
    keep: bool
    clip_start: datetime | None   # wall-clock time
    clip_end: datetime | None
    trim_in: float = 0.0          # Producer's nudge, seconds (+ later / - earlier)
    trim_out: float = 0.0
    note: str = ""

    @property
    def key(self) -> str:
        return str(self.play.index)

    def to_json(self) -> dict:
        return {
            "key": self.key,
            "play": self.play.to_json(),
            "score": self.score,
            "reasons": self.reasons,
            "keep": self.keep,
            "clip_start": self.clip_start.isoformat() if self.clip_start else None,
            "clip_end": self.clip_end.isoformat() if self.clip_end else None,
            "trim_in": self.trim_in,
            "trim_out": self.trim_out,
            "note": self.note,
        }


def score_play(play: Play, prev: Play | None, is_last: bool, game: Game) -> tuple[int, list[str]]:
    reasons: list[str] = []
    pts = EVENT_POINTS.get(play.event_type, 0)
    if pts:
        reasons.append(play.event or play.event_type)

    if play.event_type == "home_run" and play.rbi >= 4:
        pts += 40
        reasons.append("grand slam")

    if play.is_scoring:
        pts += 25 + 10 * max(0, play.rbi - 1)
        reasons.append(f"{play.rbi or 'run'} RBI" if play.rbi else "run scores")

    # Lead changes and ties.
    if prev is not None:
        before = prev.home_score - prev.away_score
        after = play.home_score - play.away_score
        if before != 0 and after == 0:
            pts += 20
            reasons.append("ties the game")
        elif (before <= 0 < after) or (before >= 0 > after):
            pts += 30
            reasons.append("takes the lead")

    # Big outs: strikeout or double play that strands runners.
    if play.event_type == "strikeout" and play.outs_after == 3 and play.runners_on_before >= 2:
        pts += 30
        reasons.append("strands runners")

    if play.has_review:
        pts += 25
        reasons.append("challenged/reviewed")

    if play.captivating:
        pts += min(30, play.captivating // 3)

    if is_last:
        walk_off = play.half == "bottom" and play.is_scoring and play.home_score > play.away_score
        pts += 120 if walk_off else 60
        reasons.append("walk-off" if walk_off else "final out")

    return pts, reasons


# How long after the pitch a highlight clip keeps rolling, by kind of play.
AFTER_PITCH = {
    "home_run": 22, "triple": 12, "double": 10, "single": 8, "sac_fly": 9, "field_error": 9,
    "double_play": 9, "grounded_into_double_play": 9, "strikeout_double_play": 8, "triple_play": 12,
    "strikeout": 4.5, "walk": 4, "hit_by_pitch": 6,
}
HIGHLIGHT_PRE_ROLL = 3.0


def clip_window(play: Play, nxt: Play | None, s: Settings) -> tuple[datetime | None, datetime | None]:
    t = play.decisive_time
    if t is None:
        return None, None
    if s.style == "highlights":
        start = t - timedelta(seconds=HIGHLIGHT_PRE_ROLL)
        end = t + timedelta(seconds=AFTER_PITCH.get(play.event_type, 8))
        if play.is_scoring:
            end += timedelta(seconds=5)  # runs crossing + the high-fives
        if nxt is not None and nxt.first_pitch_time is not None:
            end = min(end, nxt.first_pitch_time - timedelta(seconds=s.tail_before_next))
        return start, max(end, start + timedelta(seconds=5))
    start = t - timedelta(seconds=s.pre_roll)
    ends_half = play.outs_after == 3 or nxt is None or (nxt.inning, nxt.half) != (play.inning, play.half)
    cap = s.end_of_half_max if ends_half else s.max_clip
    end = None
    if nxt is not None and nxt.first_pitch_time is not None:
        end = nxt.first_pitch_time - timedelta(seconds=s.tail_before_next)
    if end is None or (end - start).total_seconds() > cap:
        end = start + timedelta(seconds=cap)
    if (end - start).total_seconds() < s.min_clip:
        end = start + timedelta(seconds=s.min_clip)
    return start, end


def find_moments(game: Game, settings: Settings | None = None) -> list[Moment]:
    s = settings or Settings()
    out: list[Moment] = []
    plays = game.plays
    for i, play in enumerate(plays):
        prev = plays[i - 1] if i > 0 else None
        nxt = plays[i + 1] if i + 1 < len(plays) else None
        is_last = nxt is None and game.is_final
        score, reasons = score_play(play, prev, is_last, game)
        start, end = clip_window(play, nxt, s)
        out.append(Moment(play, score, reasons, score >= s.keep_threshold, start, end))
    if s.style == "highlights":
        fit_to_length(out, s.target_seconds)
    return out


CARD_SECONDS = 1.9  # "TOP 1ST INNING" card in front of each half-inning


def half_key(m: Moment) -> tuple[int, int]:
    return (m.play.inning, 0 if m.play.half == "top" else 1)


HALF_INNING_MAX = 48.0  # like the 6-17 example: no half-inning segment runs much past 45 s


def fit_to_length(moments: list[Moment], target: float, card_seconds: float = CARD_SECONDS,
                  half_max: float = HALF_INNING_MAX) -> None:
    """Pick plays for the highlights video so it fits the target length.

    Like an editor would: every half-inning where runs scored gets its biggest play first,
    then the best of the rest (big outs, extra-base hits...) fill the remaining time.
    Each half-inning used costs one inning card.
    """
    for m in moments:
        m.keep = False
    budget = target
    half_time: dict[tuple[int, int], float] = {}

    def take(m: Moment) -> bool:
        nonlocal budget
        clip = (m.clip_end - m.clip_start).total_seconds()
        k = half_key(m)
        cost = clip + (0 if k in half_time else card_seconds)
        if cost > budget or (k in half_time and half_time[k] + clip > half_max):
            return False
        m.keep = True
        budget -= cost
        half_time[k] = half_time.get(k, 0) + clip
        return True

    usable = [m for m in moments if m.clip_start and m.clip_end]
    # Always end on the last play of a finished game (final out or walk-off).
    if usable and any("final out" in r or "walk-off" in r for r in usable[-1].reasons):
        take(usable[-1])
    best_scoring: dict[tuple[int, int], Moment] = {}
    for m in usable:
        if m.play.is_scoring:
            k = half_key(m)
            if k not in best_scoring or m.score > best_scoring[k].score:
                best_scoring[k] = m
    for m in sorted(best_scoring.values(), key=lambda m: -m.score):
        take(m)
    # Then the other run-scoring plays, then big non-scoring plays with whatever time is left.
    for m in sorted((m for m in usable if not m.keep and m.play.is_scoring), key=lambda m: -m.score):
        take(m)
    for m in sorted((m for m in usable if not m.keep and m.score >= 20), key=lambda m: -m.score):
        take(m)


def half_label(inning: int, half: str) -> str:
    return f"{'TOP' if half == 'top' else 'BOTTOM'} {inning_label(inning).upper()}"


def inning_label(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix} Inning"
