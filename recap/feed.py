"""Play-by-play data: load a game's plays and turn them into simple Play records.

The data comes in the MLB Stats API "live feed" shape (the same feed the
graphics app reads). It can come from a saved JSON file or, where allowed,
straight from the API by game id.

NOTE: MLB Stats API data is licensed for individual, non-commercial use only.
Using it on paid productions needs written permission from MLBAM (or a
licensed feed through the team/league).
"""
from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

LIVE_FEED_URL = "https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live"


def parse_time(value: str | None) -> datetime | None:
    """Parse the API's ISO-8601 UTC timestamps ("2025-07-04T01:12:33.120Z")."""
    if not value:
        return None
    value = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass
class Pitch:
    start: datetime | None
    end: datetime | None
    description: str
    is_in_play: bool = False


@dataclass
class Play:
    index: int
    inning: int
    half: str                    # "top" or "bottom"
    event: str                   # "Home Run", "Strikeout", ...
    event_type: str              # "home_run", "strikeout", ...
    description: str
    batter: str
    pitcher: str
    start: datetime | None
    end: datetime | None
    away_score: int
    home_score: int
    rbi: int = 0
    outs_after: int = 0
    is_scoring: bool = False
    has_review: bool = False
    captivating: int = 0         # MLB's own 0-100 "how exciting" score, when present
    runners_on_before: int = 0
    bases_before: int = 0        # 1 = first, 2 = second, 4 = third (added together)
    bases_after: int = 0
    outs_before: int = 0
    pitcher_team: str = ""       # "home" or "away": the side in the field
    pitches: list[Pitch] = field(default_factory=list)

    @property
    def decisive_time(self) -> datetime | None:
        """When the deciding moment happened: the last pitch of the at-bat."""
        for p in reversed(self.pitches):
            if p.start:
                return p.start
        return self.end or self.start

    @property
    def first_pitch_time(self) -> datetime | None:
        for p in self.pitches:
            if p.start:
                return p.start
        return self.start

    def to_json(self) -> dict:
        d = asdict(self)
        for k in ("start", "end"):
            d[k] = d[k].isoformat() if d[k] else None
        d["decisive_time"] = self.decisive_time.isoformat() if self.decisive_time else None
        d.pop("pitches")
        return d


@dataclass
class Game:
    game_pk: int | None
    away: str
    home: str
    date: str
    plays: list[Play]
    final_away: int = 0
    final_home: int = 0
    is_final: bool = False
    away_abbr: str = ""
    home_abbr: str = ""
    away_short: str = ""
    home_short: str = ""


def load_feed_file(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def fetch_feed(game_pk: int, timeout: float = 15) -> dict:
    url = LIVE_FEED_URL.format(game_pk=game_pk)
    req = urllib.request.Request(url, headers={"User-Agent": "vxi-recap/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _count_runners(matchup: dict) -> int:
    return sum(1 for k in ("postOnFirst", "postOnSecond", "postOnThird") if matchup.get(k))


def _bases(matchup: dict) -> int:
    return sum(bit for k, bit in (("postOnFirst", 1), ("postOnSecond", 2), ("postOnThird", 4)) if matchup.get(k))


def parse_game(feed: dict) -> Game:
    gd = feed.get("gameData", {})
    teams = gd.get("teams", {})
    away = teams.get("away", {}).get("name", "Away")
    home = teams.get("home", {}).get("name", "Home")
    date = gd.get("datetime", {}).get("officialDate") or gd.get("datetime", {}).get("dateTime", "")[:10]
    status = gd.get("status", {}).get("abstractGameState", "")

    raw_plays = feed.get("liveData", {}).get("plays", {}).get("allPlays", [])
    plays: list[Play] = []
    runners_on = 0
    bases = outs = 0
    last_half = None
    for raw in raw_plays:
        about = raw.get("about", {})
        result = raw.get("result", {})
        if result.get("type") not in (None, "atBat"):
            continue
        if not about.get("isComplete", True):
            continue  # at-bat still in progress during a live game
        half = about.get("halfInning", "top")
        inning = int(about.get("inning", 1))
        if (inning, half) != last_half:
            runners_on = bases = outs = 0
            last_half = (inning, half)
        pitches = [
            Pitch(
                start=parse_time(ev.get("startTime")),
                end=parse_time(ev.get("endTime")),
                description=ev.get("details", {}).get("description", ""),
                is_in_play=bool(ev.get("details", {}).get("isInPlay")),
            )
            for ev in raw.get("playEvents", [])
            if ev.get("isPitch")
        ]
        matchup = raw.get("matchup", {})
        play = Play(
            index=int(about.get("atBatIndex", len(plays))),
            inning=inning,
            half=half,
            event=result.get("event", ""),
            event_type=result.get("eventType", ""),
            description=result.get("description", ""),
            batter=matchup.get("batter", {}).get("fullName", ""),
            pitcher=matchup.get("pitcher", {}).get("fullName", ""),
            start=parse_time(about.get("startTime")),
            end=parse_time(about.get("endTime")),
            away_score=int(result.get("awayScore", 0)),
            home_score=int(result.get("homeScore", 0)),
            rbi=int(result.get("rbi", 0) or 0),
            outs_after=int(raw.get("count", {}).get("outs", 0)),
            is_scoring=bool(about.get("isScoringPlay")),
            has_review=bool(about.get("hasReview")),
            captivating=int(about.get("captivatingIndex", 0) or 0),
            runners_on_before=runners_on,
            bases_before=bases,
            outs_before=outs,
            pitcher_team="home" if half == "top" else "away",
            pitches=pitches,
        )
        play.bases_after = _bases(matchup) if play.outs_after < 3 else 0
        plays.append(play)
        runners_on = _count_runners(matchup)
        bases, outs = play.bases_after, play.outs_after

    final_away = plays[-1].away_score if plays else 0
    final_home = plays[-1].home_score if plays else 0
    return Game(
        game_pk=gd.get("game", {}).get("pk") or feed.get("gamePk"),
        away=away,
        home=home,
        date=date,
        plays=plays,
        final_away=final_away,
        final_home=final_home,
        is_final=status == "Final",
        away_abbr=teams.get("away", {}).get("abbreviation", ""),
        home_abbr=teams.get("home", {}).get("abbreviation", ""),
        away_short=teams.get("away", {}).get("shortName") or teams.get("away", {}).get("locationName") or away,
        home_short=teams.get("home", {}).get("shortName") or teams.get("home", {}).get("locationName") or home,
    )


SCHEDULE_URL = "https://statsapi.mlb.com/api/v1/schedule?sportId={sports}&date={date}"


def parse_schedule(data: dict) -> list[dict]:
    games = []
    for d in data.get("dates", []):
        for g in d.get("games", []):
            t = g.get("teams", {})
            games.append({
                "game_pk": g.get("gamePk"),
                "time": g.get("gameDate"),
                "status": g.get("status", {}).get("detailedState", ""),
                "away": t.get("away", {}).get("team", {}).get("name", "Away"),
                "home": t.get("home", {}).get("team", {}).get("name", "Home"),
                "venue": g.get("venue", {}).get("name", ""),
            })
    # Bees games first, then by start time.
    games.sort(key=lambda g: ("Salt Lake" not in (g["away"] + g["home"]), g["time"] or ""))
    return games


def fetch_schedule(date: str, sports: str = "1,11", timeout: float = 15) -> list[dict]:
    """Games on a date. sportId 1 = MLB, 11 = Triple-A."""
    url = SCHEDULE_URL.format(sports=sports, date=date)
    req = urllib.request.Request(url, headers={"User-Agent": "vxi-recap/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse_schedule(json.loads(r.read().decode("utf-8")))
