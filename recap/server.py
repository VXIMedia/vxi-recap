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
from .project import Project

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
    def __init__(self, project: Project, live_poll: float = 15.0):
        self.project = project
        self.job = ExportJob()
        self.live_poll = live_poll
        self.last_refresh_error: str | None = None

    def start_live_refresh(self):
        def loop():
            while True:
                time.sleep(self.live_poll)
                try:
                    self.project.refresh()
                    self.last_refresh_error = None
                    if self.project.game and self.project.game.is_final:
                        return
                except Exception as e:  # network hiccups during a game shouldn't kill the app
                    self.last_refresh_error = str(e)
        if self.project.config.game_pk and not self.project.config.feed_file:
            threading.Thread(target=loop, daemon=True).start()

    def state(self) -> dict:
        p = self.project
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
            "game": {"away": g.away, "home": g.home, "date": g.date, "final": g.is_final,
                     "away_score": g.final_away, "home_score": g.final_home} if g else None,
            "moments": items,
            "sync_offset": p.config.sync_offset,
            "synced": bool(p.config.recording_start) or p.config.synced,
            "keep_threshold": p.settings().keep_threshold,
            "live": bool(p.config.game_pk and not p.config.feed_file),
            "refresh_error": self.last_refresh_error,
            "container": p.config.container,
        }

    def export(self):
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
            if p in ("/", "/index.html"):
                return self.send_file(WEB / "index.html")
            if p.startswith("/static/"):
                f = (WEB / unquote(p[len("/static/"):])).resolve()
                if WEB in f.parents:
                    return self.send_file(f)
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
                if p == "/api/decide":
                    changes = {k: data[k] for k in ("keep", "trim_in", "trim_out", "note") if k in data}
                    app.project.decide(str(data["key"]), **changes)
                    return self.send_json(app.state())
                if p == "/api/sync":
                    app.project.sync_to(str(data["key"]), float(data["video_time"]))
                    return self.send_json(app.state())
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


def serve(project: Project, port: int = 8765, open_browser: bool = True):
    project.refresh()
    app = App(project)
    app.start_live_refresh()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    url = f"http://127.0.0.1:{port}/"
    print(f"VXI Recap is running. Open {url} (press Ctrl+C here to stop).")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
