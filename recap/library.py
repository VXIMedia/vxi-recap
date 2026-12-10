"""Where games are kept: Documents/VXI Recap/Games/<game name>/project.json"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path


def home() -> Path:
    base = Path(os.environ.get("VXI_RECAP_HOME") or (Path.home() / "Documents" / "VXI Recap"))
    (base / "Games").mkdir(parents=True, exist_ok=True)
    return base


def games_dir() -> Path:
    return home() / "Games"


def safe_name(title: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip().rstrip(".")
    return name[:80] or datetime.now().strftime("Game %Y-%m-%d %H%M")


def new_folder(title: str) -> Path:
    base = games_dir() / safe_name(title)
    folder, n = base, 2
    while folder.exists():
        folder = base.with_name(f"{base.name} ({n})")
        n += 1
    return folder


def list_games() -> list[dict]:
    out = []
    for f in games_dir().iterdir():
        pj = f / "project.json"
        if not pj.is_file():
            continue
        try:
            cfg = json.loads(pj.read_text(encoding="utf-8"))
        except Exception:
            continue
        kept = sum(1 for k, d in cfg.get("decisions", {}).items() if isinstance(d, dict) and d.get("keep"))
        out.append({
            "folder": str(f),
            "title": cfg.get("title") or f.name,
            "modified": datetime.fromtimestamp(pj.stat().st_mtime).isoformat(timespec="minutes"),
            "video": cfg.get("video", ""),
            "has_output": (f / cfg.get("output_dir", "output") / "recap_full.mp4").exists()
                          or (f / cfg.get("output_dir", "output") / "recap_full.mov").exists(),
        })
    out.sort(key=lambda g: g["modified"], reverse=True)
    return out
