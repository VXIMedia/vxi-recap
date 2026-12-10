"""Open VXI Recap as a desktop app: its own window, and it shuts down when the window closes.

The window is Microsoft Edge (built into Windows) or Chrome in "app mode":
no tabs, no address bar, just the app.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from .library import home
from .server import App, start_server

WINDOWS_BROWSERS = [
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
]
MAC_BROWSERS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def find_browser() -> str | None:
    if os.name == "nt":
        for c in WINDOWS_BROWSERS:
            p = Path(os.path.expandvars(c))
            if p.exists():
                return str(p)
    elif sys.platform == "darwin":
        for c in MAC_BROWSERS:
            if Path(c).exists():
                return c
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def launch(port: int = 8765) -> None:
    app = App()
    httpd = start_server(app, port)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    browser = find_browser()
    if browser:
        profile = home() / ".window"
        proc = subprocess.Popen([
            browser, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1500,950",
            "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
        ])
        proc.wait()  # the window was closed
    else:
        # No Edge/Chrome found: use the normal browser and stop when the page stops checking in.
        webbrowser.open(url)
        if sys.stdout:
            print(f"VXI Recap is open at {url}. Close this window to quit.")
        while time.time() - app.last_ping < 90:
            time.sleep(5)
    httpd.shutdown()


def pick(kind: str, out_file: str | None = None) -> None:
    """Show an Open box and write the chosen path to out_file (used by the Browse buttons).
    A file is used rather than printing because the packaged Windows app has no console."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    if kind == "json":
        types = [("Play-by-play file", "*.json"), ("All files", "*.*")]
        title = "Pick the play-by-play file"
    else:
        types = [("Video", "*.mp4 *.mov *.mxf *.mkv *.m4v *.ts"), ("All files", "*.*")]
        title = "Pick the game recording"
    path = filedialog.askopenfilename(title=title, filetypes=types)
    root.destroy()
    if out_file:
        Path(out_file).write_text(path or "", encoding="utf-8")
    elif sys.stdout:
        print(path or "")
