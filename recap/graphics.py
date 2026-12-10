"""Broadcast graphics for the highlights, in the same MiLB package look as the vxi-graphics app.

  * Score box: the package's Score Rollout (team color chips, ghost logos, big runs, inning)
    laid over the Bally score bug, top left. It shows the score before the play and flips
    after the run scores.
  * Play graphic: a lower third with the team's color block and the caption
    ("TEODOSIO · 2-RUN HOME RUN"), on screen for about 4 seconds.

Everything is drawn from Brady's graphics package folder (the same one vxi-graphics uses:
MiLB Logos/Scoreboard Rollout.png, MiLB Logos/Logos/<level>/<team>/, MiLB Logos/Fonts/).
Positions are the vxi-graphics template positions on the 1920x1080 canvas.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .export import ff_path, ffmpeg_bin, run

DEFAULT_FOLDERS = [
    "~/Desktop/SLB/2025/Graphics",
    "~/Documents/VXI Recap/Graphics",
    "C:/VXI/Graphics",
]

ROLLOUT_BOX = (76, 886, 450, 162)  # where the rollout sits in its package frame
BUG_SPOT = (76, 65)                # where it goes: over the score bug, top left
INK = "0x1a1a1a"


def find_graphics_folder(configured: str | None) -> Path | None:
    for c in ([configured] if configured else []) + DEFAULT_FOLDERS:
        p = Path(os.path.expanduser(c))
        if (p / "MiLB Logos" / "Scoreboard Rollout.png").exists():
            return p
    return None


class Kit:
    def __init__(self, folder: Path):
        self.f = folder
        self.fonts = folder / "MiLB Logos" / "Fonts"

    def font(self, name: str) -> str:
        p = self.fonts / name
        return f"fontfile='{ff_path(p)}'" if p.exists() else "font='Sans'"

    def width_factor(self, font: str) -> float:
        """Rough average glyph width / font size (condensed MiLB fonts are narrow; fallback is not)."""
        if not (self.fonts / font).exists():
            return 0.66
        return 0.47 if "Condensed" in font else 0.62

    def fit(self, text: str, font: str, size: int, max_w: int) -> int:
        est = len(text) * size * self.width_factor(font)
        return size if est <= max_w else max(12, int(size * max_w / est))

    def team_dir(self, abbr: str) -> Path | None:
        base = self.f / "MiLB Logos" / "Logos"
        if not abbr or not base.exists():
            return None
        for level in sorted(base.iterdir()):
            d = level / abbr
            if d.is_dir():
                return d
        return None

    def _team_inputs(self, abbr: str) -> tuple[str | None, str | None]:
        d = self.team_dir(abbr)
        if not d:
            return None, None
        color = d / "Color.png"
        logo = d / "Logo.png" if (d / "Logo.png").exists() else (d / "Mini.png")
        return (str(color) if color.exists() else None, str(logo) if logo.exists() else None)

    # ------------------------------------------------------------------ score box
    def score_box(self, dest: Path, tmp: Path, away: str, home: str, away_abbr: str, home_abbr: str,
                  away_runs: int, home_runs: int, inning: str) -> Path:
        """A transparent 450x162 PNG of the score rollout."""
        x0, y0, w0, h0 = ROLLOUT_BOX
        inputs = ["-f", "lavfi", "-i", "color=c=black@0.0:s=1920x1080,format=rgba"]
        chain, last, n = [], "0:v", 1

        def add_input(path: str) -> int:
            nonlocal n
            inputs.extend(["-i", path])
            n += 1
            return n - 1

        for abbr, cx in ((away_abbr, 83), (home_abbr, 381)):
            color, logo = self._team_inputs(abbr)
            if color:
                k = add_input(color)
                chain.append(f"[{k}:v]scale=139:138,format=rgba[c{k}]")
                chain.append(f"[{last}][c{k}]overlay={cx}:893[o{k}]")
                last = f"o{k}"
            if logo:  # see-through logo behind the runs, like the app's ghost-logo
                k = add_input(logo)
                chain.append(f"[{k}:v]scale=189:188:force_original_aspect_ratio=decrease,format=rgba,"
                             f"colorchannelmixer=aa=0.3,crop=139:135:25:0[g{k}]")
                chain.append(f"[{last}][g{k}]overlay={cx}:896[o{k}]")
                last = f"o{k}"
        k = add_input(str(self.f / "MiLB Logos" / "Scoreboard Rollout.png"))
        chain.append(f"[{last}][{k}:v]overlay=0:0[fr]")
        last = "fr"

        def text(label: str, value: str, font: str, size: int, color: str, box: tuple[int, int, int, int]) -> None:
            nonlocal last
            tf = tmp / f"{dest.stem}_{label}.txt"
            tf.write_text(value, encoding="utf-8")
            bx, by, bw, bh = box
            size = self.fit(value, font, size, bw - 8)
            chain.append(f"[{last}]drawtext={self.font(font)}:textfile='{ff_path(tf)}':fontsize={size}:"
                         f"fontcolor={color}:x={bx}+({bw}-text_w)/2:y={by}+({bh}-text_h)/2[{label}]")
            last = label

        text("ta", away.upper(), "HEXFranklinMLBCondensed-Semibold.otf", 38, "white", (86, 896, 133, 44))
        text("th", home.upper(), "HEXFranklinMLBCondensed-Semibold.otf", 38, "white", (384, 896, 133, 44))
        text("ra", str(away_runs), "HEXFranklinMLBNormal-Bold.otf", 104, "white", (83, 935, 139, 96))
        text("rh", str(home_runs), "HEXFranklinMLBNormal-Bold.otf", 104, "white", (381, 935, 139, 96))
        text("inn", inning.upper(), "HEXFranklinMLBCondensed-Bold.otf", 34, INK, (226, 997, 152, 36))
        chain.append(f"[{last}]crop={w0}:{h0}:{x0}:{y0}[out]")
        run([ffmpeg_bin(), "-y", "-v", "error", *inputs, "-filter_complex", ";".join(chain),
             "-map", "[out]", "-frames:v", "1", str(dest)])
        return dest

    # ------------------------------------------------------------------ play graphic
    def lower_third(self, dest: Path, tmp: Path, caption: str, abbr: str) -> tuple[Path, int, int]:
        """A transparent PNG lower third: team color block + white bar with the caption.
        Returns (png, x, y) where it goes on the 1920x1080 frame."""
        size = 52
        text_w = int(len(caption) * size * self.width_factor("HEXFranklinMLBCondensed-Bold.otf")) + 60
        size = self.fit(caption, "HEXFranklinMLBCondensed-Bold.otf", size, 1500 - 60)
        bar_w, bar_h, block = max(420, min(1500, text_w)), 104, 112
        w, h = block + bar_w, bar_h
        x, y = (1920 - w) // 2, 1036 - h
        color, logo = self._team_inputs(abbr)
        inputs = ["-f", "lavfi", "-i", f"color=c=black@0.0:s={w}x{h},format=rgba"]
        chain = [f"[0:v]drawbox=x={block}:y=0:w={bar_w}:h={h}:color=white@0.96:t=fill,"
                 f"drawbox=x={block}:y={h - 6}:w={bar_w}:h=6:color=0x9aa3b4:t=fill[b]"]
        last, n = "b", 1
        if color:
            inputs += ["-i", color]
            chain.append(f"[{n}:v]scale={block}:{h},format=rgba[c]")
            chain.append(f"[{last}][c]overlay=0:0[o1]")
            last, n = "o1", n + 1
        if logo:
            inputs += ["-i", logo]
            chain.append(f"[{n}:v]scale={block - 16}:{h - 16}:force_original_aspect_ratio=decrease,format=rgba[l]")
            chain.append(f"[{last}][l]overlay=({block}-overlay_w)/2:({h}-overlay_h)/2[o2]")
            last, n = "o2", n + 1
        tf = tmp / f"{dest.stem}_cap.txt"
        tf.write_text(caption.upper(), encoding="utf-8")
        chain.append(f"[{last}]drawtext={self.font('HEXFranklinMLBCondensed-Bold.otf')}:textfile='{ff_path(tf)}':"
                     f"fontsize={size}:fontcolor={INK}:x={block}+({bar_w}-text_w)/2:y=({h}-text_h)/2[out]")
        run([ffmpeg_bin(), "-y", "-v", "error", *inputs, "-filter_complex", ";".join(chain),
             "-map", "[out]", "-frames:v", "1", str(dest)])
        return dest, x, y
