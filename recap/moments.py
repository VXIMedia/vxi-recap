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
    target_seconds: float = 0.0   # 0 = automatic length (quiet games shorter, great games longer)
    our_team: str = "Salt Lake"   # plays that help this team count a bit more
    our_team_boost: float = 1.25
    big_swing: float = 0.09       # a non-scoring play that moves win chance 9+ points gets in
    auto_min_seconds: float = 150.0
    auto_max_seconds: float = 390.0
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
    must: bool = False            # always in: every run, final out, milestones, starred
    star: bool = False            # Producer starred it
    swing: float = 0.0            # how far the play moved the home team's win chance (-1..1)
    wp_before: float = 0.5
    wp_after: float = 0.5
    weight: float = 0.0           # ranking value for optional plays
    skip: tuple[float, float] | None = None  # jump-cut: leave out this stretch (seconds from clip start)
    caption: str = ""             # play graphic text, e.g. "TEODOSIO · 2-RUN HOME RUN"
    replay_on: bool = False       # add the replay that aired (found in the recording at export)
    caption_on: bool = True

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
            "must": self.must,
            "star": self.star,
            "swing": round(self.swing, 3),
            "wp_before": round(self.wp_before, 3),
            "wp_after": round(self.wp_after, 3),
            "skip": list(self.skip) if self.skip else None,
            "caption": self.caption,
            "caption_on": self.caption_on,
            "replay_on": self.replay_on,
        }


WOW = {"home_run": 0.04, "triple": 0.03, "triple_play": 0.06, "double_play": 0.02,
       "grounded_into_double_play": 0.02, "strikeout_double_play": 0.02}


def score_play(play: Play, prev: Play | None, is_last: bool, game: Game, s: "Settings",
               milestones: dict[int, str]) -> dict:
    """Work out how much a play mattered and whether it must be in the recap."""
    from .winprob import home_win_probability

    diff_before = (prev.home_score - prev.away_score) if prev else 0
    diff_after = play.home_score - play.away_score
    before = home_win_probability(play.inning, play.half, play.outs_before, play.bases_before, diff_before)
    if is_last and game.is_final:
        after = 1.0 if diff_after > 0 else 0.0
    else:
        after = home_win_probability(play.inning, play.half, min(3, play.outs_after), play.bases_after, diff_after)
    swing = after - before

    ours_home = s.our_team.lower() in game.home.lower() if s.our_team else False
    ours_away = s.our_team.lower() in game.away.lower() if s.our_team else False
    helps_us = (swing > 0 and ours_home) or (swing < 0 and ours_away)
    weight = abs(swing) * (s.our_team_boost if helps_us else 1.0) + WOW.get(play.event_type, 0)

    reasons: list[str] = []
    must = False
    if play.is_scoring:
        must = True
        reasons.append(f"{play.rbi} RBI" if play.rbi else "run scores")
    if prev is not None:
        if diff_before != 0 and diff_after == 0:
            reasons.append("ties the game")
        elif (diff_before <= 0 < diff_after) or (diff_before >= 0 > diff_after):
            reasons.append("takes the lead")
    if is_last and game.is_final:
        must = True
        walk_off = play.half == "bottom" and play.is_scoring and diff_after > 0
        reasons.append("walk-off" if walk_off else "final out")
    if play.index in milestones:
        must = True
        reasons.append(milestones[play.index])
    if not play.is_scoring and abs(swing) >= s.big_swing:
        reasons.append("big moment")
    if play.has_review:
        reasons.append("reviewed")
    return {"swing": swing, "before": before, "after": after, "weight": weight,
            "must": must, "reasons": reasons}


def find_milestones(game: Game) -> dict[int, str]:
    """In-game milestones: a pitcher's 10th+ strikeout, a 2nd home run, hitting for the cycle."""
    out: dict[int, str] = {}
    ks: dict[str, int] = {}
    hrs: dict[str, int] = {}
    hits: dict[str, set] = {}
    for p in game.plays:
        if p.event_type in ("strikeout", "strikeout_double_play"):
            ks[p.pitcher] = ks.get(p.pitcher, 0) + 1
            if ks[p.pitcher] >= 10:
                out[p.index] = f"{p.pitcher}'s {ks[p.pitcher]}th strikeout"
        if p.event_type == "home_run":
            hrs[p.batter] = hrs.get(p.batter, 0) + 1
            if hrs[p.batter] >= 2:
                out[p.index] = f"{p.batter}'s {'2nd' if hrs[p.batter] == 2 else str(hrs[p.batter]) + 'th'} HR of the game"
        if p.event_type in ("single", "double", "triple", "home_run"):
            h = hits.setdefault(p.batter, set())
            had = len(h)
            h.add(p.event_type)
            if had == 3 and len(h) == 4:
                out[p.index] = f"{p.batter} hits for the cycle"
    return out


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
    milestones = find_milestones(game)
    for i, play in enumerate(plays):
        prev = plays[i - 1] if i > 0 else None
        nxt = plays[i + 1] if i + 1 < len(plays) else None
        is_last = nxt is None and game.is_final
        r = score_play(play, prev, is_last, game, s, milestones)
        start, end = clip_window(play, nxt, s)
        m = Moment(play, int(round(r["weight"] * 100)), r["reasons"], False, start, end,
                   must=r["must"], swing=r["swing"], wp_before=r["before"], wp_after=r["after"],
                   weight=r["weight"])
        m.keep = m.must or r["weight"] >= s.big_swing
        m.replay_on = s.style == "highlights" and wants_replay(m)
        from .captions import caption_for
        m.caption = caption_for(play, m.reasons)
        out.append(m)
    if s.style == "highlights":
        pick_highlights(out, s)
    return out


REPLAY_ANGLE_SECONDS = 6.0
REPLAY_SWING = 0.12  # plays that swing the game this much (Bees-weighted) get their replay


def wants_replay(m: Moment) -> bool:
    """Home runs, triples, the biggest moments and starred plays show the replay that aired."""
    return (m.play.event_type in ("home_run", "triple", "triple_play") or m.weight >= REPLAY_SWING or m.star)


CARD_SECONDS = 1.9  # "TOP 1ST INNING" card in front of each half-inning
HALF_INNING_MAX = 48.0  # optional plays can't push a half-inning past this


def half_key(m: Moment) -> tuple[int, int]:
    return (m.play.inning, 0 if m.play.half == "top" else 1)


def clip_len(m: Moment) -> float:
    if not (m.clip_start and m.clip_end):
        return 0.0
    full = (m.clip_end - m.clip_start).total_seconds()
    full -= (m.skip[1] - m.skip[0] if m.skip else 0.0)
    if m.replay_on and m.play.event_type != "home_run":
        full += REPLAY_ANGLE_SECONDS   # home runs already budget for it (swing replay replaces trot)
    return full


SHORT_RUN_SECONDS = 8.0  # minor runs: the hit and the run scoring, no reaction
# Minor home runs: show the swing and the ball leaving, jump-cut the trot, pick up again as
# the batter reaches home (he touches home ~26-28 s into the clip on the May 24 game).
HR_JUMP = (12.0, 24.0)


def quick_clip_seconds(play: Play) -> float:
    """Long enough for the run to actually cross the plate (checked on the May 24 game)."""
    if play.event_type == "home_run":
        return 30.0                      # whole trot; the middle of it is jump-cut (see HR_JUMP)
    if play.event_type in ("sac_fly", "sac_fly_double_play"):
        return 14.0                      # catch, tag up, slide home
    from_third_only = play.bases_before & 4 and play.rbi <= 1
    return SHORT_RUN_SECONDS if from_third_only else 11.0


def is_low_stakes_run(m: Moment, s: Settings) -> bool:
    """A run that has to be shown but didn't change much: gets a quick clip."""
    return (m.play.is_scoring and not m.star and m.weight < s.big_swing
            and not any(r in ("final out", "walk-off", "ties the game", "takes the lead") or "milestone" in r
                        or r.endswith("cycle") or "strikeout" in r or "HR of the game" in r for r in m.reasons))


def pick_highlights(moments: list[Moment], s: Settings) -> None:
    """Choose the plays for the end-of-game video.

    1. Must-haves: every run-scoring play, the final out or walk-off, milestones, starred plays.
    2. Then the biggest other moments (win-chance swings, Bees-weighted), best first.
    Automatic length: big moments keep coming in while they clear the bar, so quiet games end
    up shorter and wild games longer (between auto_min and auto_max). A fixed length instead
    fills up to target_seconds.
    """
    usable = [m for m in moments if m.clip_start and m.clip_end]
    for m in moments:
        m.keep = False
    half_time: dict[tuple[int, int], float] = {}
    total = 0.0

    def add(m: Moment, enforce_cap: bool) -> bool:
        nonlocal total
        k = half_key(m)
        if enforce_cap and k in half_time and half_time[k] + clip_len(m) > HALF_INNING_MAX:
            return False
        total += clip_len(m) + (0 if k in half_time else CARD_SECONDS)
        half_time[k] = half_time.get(k, 0) + clip_len(m)
        m.keep = True
        return True

    for m in usable:
        if m.must or m.star:
            if is_low_stakes_run(m, s):
                m.clip_end = min(m.clip_end, m.clip_start + timedelta(seconds=quick_clip_seconds(m.play)))
                if m.play.event_type == "home_run" and (m.clip_end - m.clip_start).total_seconds() > HR_JUMP[1] + 2:
                    m.skip = HR_JUMP
                m.reasons.append("quick clip")
            add(m, enforce_cap=False)

    fixed = s.target_seconds and s.target_seconds > 0
    limit = s.target_seconds if fixed else s.auto_max_seconds
    for m in sorted((m for m in usable if not m.keep), key=lambda m: -m.weight):
        cost = clip_len(m) + (0 if half_key(m) in half_time else CARD_SECONDS)
        if total + cost > limit:
            continue
        clears_bar = m.weight >= s.big_swing
        if fixed or clears_bar or total < s.auto_min_seconds:
            add(m, enforce_cap=True)


def fit_to_length(moments: list[Moment], target: float, card_seconds: float = CARD_SECONDS) -> None:
    """Older helper kept for callers: fixed-length pick."""
    pick_highlights(moments, Settings(target_seconds=target))


def half_label(inning: int, half: str) -> str:
    return f"{'TOP' if half == 'top' else 'BOTTOM'} {inning_label(inning).upper()}"


def inning_label(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix} Inning"
