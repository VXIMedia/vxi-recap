"""The Producer screen: a small local web server the app opens in the browser.

Nothing leaves the PC. Only Python's standard library is used, so there is
nothing extra to install besides Python and ffmpeg.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import threading
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .moments import inning_label
from .project import Project, ProjectConfig

WEB = Path(__file__).resolve().parent / "web"


class ExportJob:
    def __init__(self):
        self.running = False
        self.log: list[str] = []
        self.result: dict | None = None
        self.error: str | None = None
        self.started = 0.0

    def to_json(self):
        return {"running": self.running, "log": self.log[-200:], "result": self.result,
                "error": self.error, "elapsed": round(time.time() - self.started, 1) if self.started else 0}


class App:
    def __init__(self, project: Project | None = None, live_poll: float = 15.0):
        self.project = project
        self.job = ExportJob()
        self.live_poll = live_poll
        self.last_refresh_error: str | None = None
        self.last_ping = time.time()
        self.generation = 0  # bumps when a different game is opened

    # ----- games -----
    def open_project(self, folder: str):
        proj = Project.open(folder)
        proj.refresh()
        self.project = proj
        self.job = ExportJob()
        self.last_refresh_error = None
        self.generation += 1
        self.start_live_refresh()

    def new_project(self, data: dict) -> str:
        from datetime import datetime
        from .library import new_folder
        video = (data.get("video") or "").strip().strip('"')
        if not video or not Path(video).is_file():
            raise ValueError("Pick the game recording file first")
        feed_file = (data.get("feed_file") or "").strip().strip('"') or None
        game_pk = int(data["game_pk"]) if data.get("game_pk") else None
        if not feed_file and not game_pk:
            raise ValueError("Pick the game from the list, or a play-by-play file")
        if feed_file and not Path(feed_file).is_file():
            raise ValueError("That play-by-play file wasn't found")
        title = (data.get("title") or "").strip() or Path(video).stem
        rec_start = (data.get("recording_start") or "").strip() or None
        auto_start = False
        if not rec_start:
            try:
                from .export import recording_start_from_file
                rec_start = recording_start_from_file(Path(video))
                auto_start = bool(rec_start)
            except Exception:
                rec_start = None
        folder = new_folder(title)
        cfg = ProjectConfig(
            video=video, title=title, created=datetime.now().isoformat(timespec="minutes"),
            feed_file=feed_file, game_pk=game_pk,
            recording_start=rec_start,
            start_from_file=auto_start,
            container="mov" if data.get("container") == "mov" else "mp4",
        )
        proj = Project(folder, cfg)
        proj.refresh()  # fail early if the play-by-play can't be read
        proj.save()
        self.project = proj
        self.job = ExportJob()
        self.generation += 1
        self.start_live_refresh()
        return str(folder)

    def close_project(self):
        self.project = None
        self.generation += 1

    def start_live_refresh(self):
        gen, proj = self.generation, self.project

        def loop():
            while self.generation == gen:
                time.sleep(self.live_poll)
                if self.generation != gen:
                    return
                try:
                    proj.refresh()
                    self.last_refresh_error = None
                    if proj.game and proj.game.is_final:
                        return
                except Exception as e:  # network hiccups during a game shouldn't kill the app
                    self.last_refresh_error = str(e)
        if proj and proj.config.game_pk and not proj.config.feed_file:
            threading.Thread(target=loop, daemon=True).start()

    def state(self) -> dict:
        p = self.project
        if p is None:
            from .library import home, list_games
            return {"mode": "home", "games": list_games(), "library": str(home())}
        g = p.game
        items = []
        for m in p.moments:
            d = m.to_json()
            ct = p.clip_times(m)
            d["video_in"], d["video_out"] = (ct if ct else (None, None))
            d["pitch_at"] = p.video_time(m.play.decisive_time)
            d["inning_label"] = inning_label(m.play.inning)
            items.append(d)
        return {
            "mode": "game",
            "title": p.config.title or p.folder.name,
            "folder": str(p.folder),
            "output_dir": str(p.resolve(p.config.output_dir)),
            "game": {"away": g.away, "home": g.home, "date": g.date, "final": g.is_final,
                     "away_score": g.final_away, "home_score": g.final_home} if g else None,
            "moments": items,
            "sync_offset": p.config.sync_offset,
            "synced": bool(p.config.recording_start) or p.config.synced,
            "start_from_file": p.config.start_from_file,
            "keep_threshold": p.settings().keep_threshold,
            "style": p.settings().style,
            "target_seconds": p.settings().target_seconds,
            "live": bool(p.config.game_pk and not p.config.feed_file),
            "refresh_error": self.last_refresh_error,
            "container": p.config.container,
        }

    def export(self):
        if self.project is None:
            raise ValueError("No game is open")
        if self.job.running:
            return
        job = self.job = ExportJob()
        job.running, job.started = True, time.time()

        def work():
            try:
                from .export import Exporter
                job.result = Exporter(self.project, log=job.log.append).export()
            except Exception as e:
                job.error = str(e)
                job.log.append("ERROR: " + str(e))
                traceback.print_exc()
            finally:
                job.running = False
        threading.Thread(target=work, daemon=True).start()


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        # ----- helpers -----
        def send_json(self, obj, status=200):
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def body_json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def send_file(self, path: Path):
            if not path.is_file():
                return self.send_error(HTTPStatus.NOT_FOUND)
            size = path.stat().st_size
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            if rng:
                m = re.match(r"bytes=(\d*)-(\d*)", rng)
                if m:
                    if m.group(1):
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else end
                    elif m.group(2):
                        start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            try:
                with open(path, "rb") as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = f.read(min(1 << 20, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

        # ----- routes -----
        def do_GET(self):
            url = urlparse(self.path)
            p = url.path
            if p == "/favicon.ico":
                return self.send_file(WEB / "icon.svg")
            if p in ("/", "/index.html"):
                return self.send_file(WEB / "index.html")
            if p.startswith("/static/"):
                f = (WEB / unquote(p[len("/static/"):])).resolve()
                if WEB in f.parents:
                    return self.send_file(f)
                return self.send_error(HTTPStatus.NOT_FOUND)
            if p == "/api/ping":
                app.last_ping = time.time()
                return self.send_json({"ok": True})
            if p.startswith("/api/schedule"):
                from urllib.parse import parse_qs
                from .feed import fetch_schedule
                q = parse_qs(url.query)
                try:
                    return self.send_json({"games": fetch_schedule(q.get("date", [""])[0], q.get("sports", ["1,11"])[0])})
                except Exception as e:
                    return self.send_json({"error": f"Couldn't load the schedule ({e}). Check the internet connection, or use a play-by-play file."}, 400)
            if app.project is None and (p in ("/video",) or p.startswith("/output/")):
                return self.send_error(HTTPStatus.NOT_FOUND)
            if p == "/video":
                return self.send_file(app.project.resolve(app.project.config.video))
            if p.startswith("/output/"):
                out = app.project.resolve(app.project.config.output_dir).resolve()
                f = (out / unquote(p[len("/output/"):])).resolve()
                if out in f.parents:
                    return self.send_file(f)
                return self.send_error(HTTPStatus.NOT_FOUND)
            if p == "/api/state":
                return self.send_json(app.state())
            if p == "/api/export":
                return self.send_json(app.job.to_json())
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self):
            p = urlparse(self.path).path
            try:
                data = self.body_json()
                if p == "/api/pick":
                    return self.send_json({"path": pick_file(data.get("kind", "video"))})
                if p == "/api/new":
                    app.new_project(data)
                    return self.send_json(app.state())
                if p == "/api/open":
                    app.open_project(data["folder"])
                    return self.send_json(app.state())
                if p == "/api/close":
                    app.close_project()
                    return self.send_json(app.state())
                if p == "/api/reveal":
                    reveal(data.get("path") or (str(app.project.folder) if app.project else ""))
                    return self.send_json({"ok": True})
                if app.project is None:
                    return self.send_json({"error": "No game is open"}, status=400)
                if p == "/api/decide":
                    changes = {k: data[k] for k in ("keep", "trim_in", "trim_out", "note", "star", "caption", "caption_on", "replay_on") if k in data}
                    app.project.decide(str(data["key"]), **changes)
                    return self.send_json(app.state())
                if p == "/api/sync":
                    app.project.sync_to(str(data["key"]), float(data["video_time"]))
                    return self.send_json(app.state())
                if p == "/api/settings":
                    cfg = app.project.config
                    if data.get("style") in ("highlights", "packages"):
                        cfg.settings["style"] = data["style"]
                    if "target_seconds" in data:
                        cfg.settings["target_seconds"] = float(data["target_seconds"])
                    if data.get("reset_choices"):
                        cfg.decisions = {}
                    app.project.save()
                    app.project.refresh()
                    return self.send_json(app.state())
                if p == "/api/rundown":
                    from . import rundown
                    out = app.project.resolve(app.project.config.output_dir)
                    if app.project.game is None:
                        app.project.refresh()
                    rows = rundown.estimate(app.project)
                    if not rows:
                        return self.send_json({"error": "No plays are picked yet"}, status=400)
                    dest = rundown.write(app.project, rows, out, exact=False)
                    return self.send_json({"url": "/output/" + dest.name, "path": str(dest)})
                if p == "/api/refresh":
                    app.project.refresh()
                    return self.send_json(app.state())
                if p == "/api/export":
                    app.export()
                    return self.send_json(app.job.to_json())
            except Exception as e:
                return self.send_json({"error": str(e)}, status=400)
            self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


def pick_file(kind: str) -> str:
    """Show the normal Windows/Mac 'Open file' box. Runs in its own process so it can't freeze the app."""
    import subprocess
    import sys
    import tempfile
    cmd = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "recap"]
    fd, out = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    try:
        r = subprocess.run([*cmd, "pick", kind, out], timeout=600)
        if r.returncode != 0:
            raise RuntimeError("The file picker couldn't open")
        return Path(out).read_text(encoding="utf-8").strip()
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def reveal(path: str):
    """Open a folder (or the folder holding a file) in Explorer/Finder."""
    import subprocess
    import sys
    if not path:
        return
    q = Path(path)
    if os.name == "nt":
        if q.is_file():
            subprocess.Popen(["explorer", "/select,", str(q)])
        else:
            os.startfile(str(q))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(q)] if q.is_file() else ["open", str(q)])
    else:
        subprocess.Popen(["xdg-open", str(q if q.is_dir() else q.parent)])


def start_server(app: App, port: int = 8765) -> ThreadingHTTPServer:
    for p in (port, 0):
        try:
            return ThreadingHTTPServer(("127.0.0.1", p), make_handler(app))
        except OSError:
            continue
    raise RuntimeError("Couldn't start the app's local server")


def serve(project: Project | None, port: int = 8765, open_browser: bool = True):
    if project is not None:
        project.refresh()
    app = App(project)
    app.start_live_refresh()
    httpd = start_server(app, port)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"VXI Recap is running. Open {url} (press Ctrl+C here to stop).")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
