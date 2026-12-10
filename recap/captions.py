"""On-screen play graphics, written from the play data: "TEODOSIO · 2-RUN HOME RUN"."""
from __future__ import annotations

from .feed import Play

SUFFIXES = {"jr.", "jr", "sr.", "sr", "ii", "iii", "iv"}


def last_name(full: str) -> str:
    parts = full.split()
    if not parts:
        return ""
    if len(parts) >= 3 and parts[-1].lower() in SUFFIXES:
        return f"{parts[-2]} {parts[-1]}".upper()
    return parts[-1].upper()


def _runs_phrase(rbi: int) -> str:
    return "RBI" if rbi == 1 else f"{rbi}-RUN"


HIT_NAMES = {"single": "SINGLE", "double": "DOUBLE", "triple": "TRIPLE"}


def caption_for(play: Play, reasons: list[str]) -> str:
    """Short headline for a play. The Producer can edit it on the Producer screen."""
    r = set(reasons)
    tag = ""
    if "walk-off" in r:
        tag = "WALK-OFF "
    elif "takes the lead" in r:
        tag = "GO-AHEAD "
    elif "ties the game" in r:
        tag = "GAME-TYING "
    batter, pitcher = last_name(play.batter), last_name(play.pitcher)
    et = play.event_type

    if et == "home_run":
        what = "GRAND SLAM" if play.rbi >= 4 else ("SOLO HOME RUN" if play.rbi <= 1 else f"{play.rbi}-RUN HOME RUN")
        return f"{batter} · {tag}{what}"
    if et in HIT_NAMES:
        hit = HIT_NAMES[et]
        if play.rbi:
            return f"{batter} · {tag}{_runs_phrase(play.rbi)} {hit}"
        return f"{batter} · {hit}"
    if et == "sac_fly":
        return f"{batter} · {tag}SACRIFICE FLY"
    if et == "field_error" and play.is_scoring:
        return f"{batter} · {tag or ''}REACHES ON ERROR, RUN SCORES".replace("  ", " ")
    if et in ("strikeout", "strikeout_double_play"):
        if "final out" in r:
            return f"{pitcher} · STRIKES OUT {batter} TO END IT"
        if play.outs_after == 3 and play.bases_before:
            return f"{pitcher} · STRIKES OUT {batter} TO END THE THREAT"
        return f"{pitcher} · STRIKES OUT {batter}"
    if et in ("grounded_into_double_play", "double_play"):
        return "INNING-ENDING DOUBLE PLAY" if play.outs_after == 3 else "DOUBLE PLAY"
    if et == "triple_play":
        return "TRIPLE PLAY"
    if play.is_scoring and play.rbi:
        return f"{batter} · {tag}{_runs_phrase(play.rbi)} {play.event.upper()}"
    if "final out" in r:
        return f"{pitcher} · FINAL OUT"
    return f"{batter} · {play.event.upper()}" if batter else play.event.upper()
