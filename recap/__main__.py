"""Start VXI Recap.

  python -m recap new  FOLDER --video program.mp4 (--feed game.json | --game 12345) [--recording-start 2026-07-04T02:04:00Z]
  python -m recap open FOLDER            open the Producer screen for a project
  python -m recap export FOLDER          build the videos without opening the screen
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .project import Project, ProjectConfig


def main(argv=None):
    ap = argparse.ArgumentParser(prog="recap", description="VXI Recap: automatic game recap builder")
    sub = ap.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new", help="start a project for one game")
    n.add_argument("folder")
    n.add_argument("--video", required=True, help="the program recording (MP4/MOV)")
    src = n.add_mutually_exclusive_group(required=True)
    src.add_argument("--feed", help="saved play-by-play JSON file")
    src.add_argument("--game", type=int, help="game id (gamePk) to pull play-by-play live")
    n.add_argument("--recording-start", help="UTC time the recording started, e.g. 2026-07-04T02:04:00Z")
    n.add_argument("--mov", action="store_true", help="export .mov instead of .mp4")
    n.add_argument("--no-browser", action="store_true")
    n.add_argument("--port", type=int, default=8765)

    o = sub.add_parser("open", help="open the Producer screen")
    o.add_argument("folder")
    o.add_argument("--no-browser", action="store_true")
    o.add_argument("--port", type=int, default=8765)

    e = sub.add_parser("export", help="build the videos from the saved choices")
    e.add_argument("folder")

    a = ap.parse_args(argv)
    from .server import serve

    if a.cmd == "new":
        folder = Path(a.folder)
        if (folder / "project.json").exists():
            sys.exit(f"{folder} already has a project. Use: python -m recap open {folder}")
        cfg = ProjectConfig(
            video=str(Path(a.video).resolve()),
            feed_file=str(Path(a.feed).resolve()) if a.feed else None,
            game_pk=a.game,
            recording_start=a.recording_start,
            container="mov" if a.mov else "mp4",
        )
        proj = Project(folder, cfg)
        proj.save()
        serve(proj, port=a.port, open_browser=not a.no_browser)
    elif a.cmd == "open":
        serve(Project.open(a.folder), port=a.port, open_browser=not a.no_browser)
    elif a.cmd == "export":
        from .export import Exporter
        proj = Project.open(a.folder)
        proj.refresh()
        print(Exporter(proj).export())


if __name__ == "__main__":
    main()
