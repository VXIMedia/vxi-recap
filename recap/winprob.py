"""Win probability: the chance the home team wins from any game situation.

Built from standard public baseball tables (run expectancy by outs and runners, and how
often at least one run scores), so it needs no paid data. A play's importance is how far
it moves this number: a bases-loaded, two-out strikeout in a close 7th moves it a lot, a
leadoff double in the 1st barely moves it.
"""
from __future__ import annotations

from functools import lru_cache

# Bases are a 3-bit number: 1 = runner on first, 2 = second, 4 = third.
# Order below: empty, 1B, 2B, 1B+2B, 3B, 1B+3B, 2B+3B, loaded.
_ORDER = [0, 1, 2, 3, 4, 5, 6, 7]
# Average runs scored for the rest of the half-inning (MLB, 2010s).
RUNS_EXPECTED = {
    0: [0.481, 0.859, 1.100, 1.437, 1.350, 1.784, 1.964, 2.292],
    1: [0.254, 0.509, 0.664, 0.884, 0.950, 1.130, 1.376, 1.541],
    2: [0.098, 0.224, 0.319, 0.429, 0.353, 0.478, 0.580, 0.752],
}
# Chance at least one more run scores in the half-inning.
CHANCE_TO_SCORE = {
    0: [0.268, 0.414, 0.610, 0.610, 0.837, 0.846, 0.843, 0.857],
    1: [0.155, 0.265, 0.398, 0.408, 0.652, 0.629, 0.676, 0.661],
    2: [0.067, 0.128, 0.219, 0.226, 0.259, 0.274, 0.264, 0.312],
}
MAX_RUNS = 12
REGULATION = 9
EXTRA_INNINGS_HOME = 0.52  # home side's edge if it goes to extras


@lru_cache(maxsize=None)
def runs_distribution(outs: int, bases: int) -> tuple[float, ...]:
    """Chance of 0, 1, 2, ... more runs this half-inning from (outs, bases)."""
    if outs >= 3:
        return (1.0,)
    m = RUNS_EXPECTED[outs][bases]
    p = CHANCE_TO_SCORE[outs][bases]
    q = max(0.0, min(0.95, 1 - p / m))  # runs, once scoring starts, fall off geometrically
    dist = [1 - p] + [p * (1 - q) * q ** (k - 1) for k in range(1, MAX_RUNS)]
    total = sum(dist)
    return tuple(x / total for x in dist)


def _half_index(inning: int, half: str) -> int:
    return (inning - 1) * 2 + (0 if half == "top" else 1)


@lru_cache(maxsize=None)
def _from_start_of(idx: int, diff: int) -> float:
    """Home win chance when half-inning number idx (0 = top 1st) is about to start.
    diff = home runs minus away runs."""
    inning, bottom = idx // 2 + 1, idx % 2 == 1
    if inning > REGULATION or (inning == REGULATION and bottom):
        if bottom and diff > 0:
            return 1.0          # home leads after the top of the 9th or later: game over
        if not bottom and diff != 0:
            return 1.0 if diff > 0 else 0.0
        if inning > 15:
            return EXTRA_INNINGS_HOME if diff == 0 else (1.0 if diff > 0 else 0.0)
    return _play_out_half(idx, 0, 0, diff)


def _play_out_half(idx: int, outs: int, bases: int, diff: int) -> float:
    inning, bottom = idx // 2 + 1, idx % 2 == 1
    total = 0.0
    for runs, chance in enumerate(runs_distribution(outs, bases)):
        if chance < 1e-6:
            continue
        d = diff + runs if bottom else diff - runs
        if bottom and inning >= REGULATION and d > 0:
            total += chance  # walk-off
            continue
        total += chance * _from_start_of(idx + 1, max(-25, min(25, d)))
    return total


def home_win_probability(inning: int, half: str, outs: int, bases: int, home_minus_away: int) -> float:
    """Chance the home team wins from this exact situation (before the next pitch)."""
    idx = _half_index(inning, half)
    diff = max(-25, min(25, home_minus_away))
    if outs >= 3:
        if half == "bottom" and inning >= REGULATION and diff != 0:
            return 1.0 if diff > 0 else 0.0
        if half == "top" and inning >= REGULATION and diff > 0:
            return 1.0
        return _from_start_of(idx + 1, diff)
    if half == "bottom" and inning >= REGULATION and diff > 0:
        return 1.0
    return _play_out_half(idx, outs, bases, diff)
