"""A recap project: one game, one recording, and the Producer's choices.

Saved as project.json in the project folder, so the app can be closed and
reopened mid-game without losing anything.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path

from .feed import Game, fetch_feed, load_feed_file, parse_game, parse_time
from .moments import Moment, Settings, find_moments


@dataclass
class ProjectConfig:
    video: str                         # path to the program recording
    title: str = ""                    # e.g. "Aces @ Salt Lake Bees, Jul 3"
    created: str = ""
    feed_file: str | None = None       # saved play-by-play JSON, or
    game_pk: int | None = None         # game id to fetch live
    recording_start: str | None = None # UTC time the recording started (ISO); None = sync by hand
    sync_offset: float = 0.0           # seconds, set with the "Sync" button
    synced: bool = False
    start_from_file: bool = False      # recording_start was read from the video file's own stamp
    output_dir: str = "output"
    font_file: str | None = None       # font for the inning title cards
    title_seconds: float = 2.5
    mute_audio: bool | None = None     # None = silent for highlights, game audio for packages
    card_folder: str | None = None
    graphics_folder: str | None = None # the MiLB graphics package (same folder as vxi-graphics)
    graphics: bool | None = None       # False turns the score box and play graphics off
    score_box: bool | None = None      # False: no score box over the bug
    bug_box: list | None = None        # score bug position (x, y, w, h on 1920x1080); default Bally/MiLB     # ready-made inning cards, e.g. "TOP 1ST INNING.mov"
    encoder: str = "auto"              # auto, h264_nvenc, libx264
    container: str = "mp4"             # mp4 or mov
    settings: dict = field(default_factory=dict)
    decisions: dict = field(default_factory=dict)  # play key -> {keep, trim_in, trim_out, note}


class Project:
    def __init__(self, folder: str | Path, config: ProjectConfig):
        self.folder = Path(folder)
        self.config = config
        self.lock = threading.Lock()
        self.game: Game | None = None
        self.moments: list[Moment] = []

    # ---------- files ----------
    @property
    def path(self) -> Path:
        return self.folder / "project.json"

    @classmethod
    def open(cls, folder: str | Path) -> "Project":
        folder = Path(folder)
        data = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        return cls(folder, ProjectConfig(**data))

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self.config), indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def resolve(self, p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else self.folder / q

    # ---------- data ----------
    def settings(self) -> Settings:
        return Settings(**self.config.settings)

    def refresh(self) -> None:
        """Reload play-by-play and rebuild the moment list, keeping the Producer's choices."""
        if self.config.feed_file:
            feed = load_feed_file(self.resolve(self.config.feed_file))
        elif self.config.game_pk:
            feed = fetch_feed(self.config.game_pk)
        else:
            raise ValueError("Project needs a feed_file or a game_pk")
        game = parse_game(feed)
        moments = find_moments(game, self.settings())
        for m in moments:
            d = self.config.decisions.get(m.key)
            if d:
                m.keep = d.get("keep", m.keep)
                m.trim_in = float(d.get("trim_in", 0))
                m.trim_out = float(d.get("trim_out", 0))
                m.note = d.get("note", "")
                m.star = bool(d.get("star", False))
                if d.get("caption"):
                    m.caption = d["caption"]
                m.caption_on = bool(d.get("caption_on", True))
                if "replay_on" in d:
                    m.replay_on = bool(d["replay_on"])
        with self.lock:
            self.game, self.moments = game, moments

    def decide(self, key: str, **changes) -> Moment:
        with self.lock:
            m = next(m for m in self.moments if m.key == key)
            for k in ("keep", "trim_in", "trim_out", "note", "star", "caption", "caption_on", "replay_on"):
                if k in changes:
                    setattr(m, k, changes[k])
            if changes.get("star"):
                m.keep = True
            self.config.decisions[key] = {
                "keep": m.keep, "trim_in": m.trim_in, "trim_out": m.trim_out, "note": m.note, "star": m.star,
                "caption": m.caption, "caption_on": m.caption_on, "replay_on": m.replay_on,
            }
            self.save()
            return m

    # ---------- time sync ----------
    def anchor(self) -> datetime | None:
        if self.config.recording_start:
            return parse_time(self.config.recording_start)
        # No start time known: treat the first pitch as 0:00 until the Producer syncs.
        for p in (self.game.plays if self.game else []):
            if p.first_pitch_time:
                return p.first_pitch_time
        return None

    def video_time(self, wall: datetime | None) -> float | None:
        a = self.anchor()
        if wall is None or a is None:
            return None
        return (wall - a).total_seconds() + self.config.sync_offset

    def sync_to(self, key: str, video_seconds: float) -> float:
        """The Producer says: this play's deciding pitch is at video_seconds in the recording."""
        m = next(m for m in self.moments if m.key == key)
        a = self.anchor()
        t = m.play.decisive_time
        if a is None or t is None:
            raise ValueError("That play has no pitch time to sync to")
        self.config.sync_offset = video_seconds - (t - a).total_seconds()
        self.config.synced = True
        self.save()
        return self.config.sync_offset

    def clip_times(self, m: Moment) -> tuple[float, float] | None:
        s, e = self.video_time(m.clip_start), self.video_time(m.clip_end)
        if s is None or e is None:
            return None
        s, e = max(0.0, s + m.trim_in), e + m.trim_out
        return (s, e) if e > s + 0.5 else None
