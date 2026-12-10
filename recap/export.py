"""Cut the kept clips out of the recording and build the finished videos with ffmpeg.

Outputs (in the project's output folder):
  recap_full.mp4          opening card + every inning, back to back (the Game Recap)
  inning_01.mp4, ...      one package per inning, each starting with a "1st Inning" card
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .moments import inning_label
from .project import Project

Log = Callable[[str], None]

WINDOWS_FONTS = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arial.ttf"]


def ffmpeg_bin() -> str:
    """The ffmpeg bundled with the app first, then one installed on the PC."""
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    roots = [Path(getattr(sys, "_MEIPASS", "")), Path(__file__).resolve().parent.parent]
    for r in roots:
        if str(r) and (r / "ffmpeg" / "bin" / name).exists():
            return str(r / "ffmpeg" / "bin" / name)
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg was not found. Install it (see README) and try again.")
    return exe


def ffprobe_bin() -> str:
    ff = Path(ffmpeg_bin())
    probe = ff.with_name(ff.name.replace("ffmpeg", "ffprobe"))
    return str(probe) if probe.exists() else (shutil.which("ffprobe") or "ffprobe")


def run(cmd: list[str]) -> None:
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + p.stderr[-2000:])


@dataclass
class VideoInfo:
    width: int
    height: int
    fps: str
    interlaced: bool
    has_audio: bool
    duration: float


def probe(path: Path) -> VideoInfo:
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if out.returncode != 0:
        raise RuntimeError(f"Could not read the video file: {path}\n{out.stderr[-500:]}")
    data = json.loads(out.stdout)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        raise RuntimeError("The recording has no video track")
    fps = v.get("avg_frame_rate") or v.get("r_frame_rate") or "30000/1001"
    if fps in ("0/0", "0"):
        fps = v.get("r_frame_rate", "30000/1001")
    return VideoInfo(
        width=int(v["width"]), height=int(v["height"]), fps=fps,
        interlaced=v.get("field_order", "progressive") not in ("progressive", "unknown", ""),
        has_audio=any(s["codec_type"] == "audio" for s in data["streams"]),
        duration=float(data.get("format", {}).get("duration", 0) or 0),
    )


def pick_encoder(choice: str) -> list[str]:
    """Hardware encoding when it works (NVIDIA on the Windows PC, Apple on a Mac), otherwise the CPU."""
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
    nvenc = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p"]
    apple = ["-c:v", "h264_videotoolbox", "-b:v", "20M", "-pix_fmt", "yuv420p"]
    named = {"libx264": x264, "h264_nvenc": nvenc, "h264_videotoolbox": apple}
    if choice in named:
        return named[choice]
    for enc in ([apple] if sys.platform == "darwin" else []) + [nvenc]:
        test = subprocess.run(
            [ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.1", "-frames:v", "1", *enc, "-f", "null", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if test.returncode == 0:
            return enc
    return x264


def recording_start_from_file(path: Path) -> str | None:
    """When the recorder stamped the file with its start time (Blackmagic, HyperDeck, most
    cameras do), use it so the play-by-play lines up with no manual sync."""
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-show_entries", "format_tags=creation_time:stream_tags=creation_time",
         "-of", "json", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if out.returncode != 0:
        return None
    data = json.loads(out.stdout or "{}")
    tags = [data.get("format", {}).get("tags", {})] + [s.get("tags", {}) for s in data.get("streams", [])]
    for t in tags:
        v = t.get("creation_time")
        if v and not v.startswith("1970") and not v.startswith("1904"):
            return v
    return None


def ff_path(p: str | Path) -> str:
    """Escape a file path for use inside an ffmpeg filter (Windows drive colons)."""
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def font_option(project: Project) -> str:
    f = project.config.font_file
    if not f and os.name == "nt":
        f = next((x for x in WINDOWS_FONTS if Path(x).exists()), None)
    return f"fontfile='{ff_path(f)}'" if f else "font='Sans'"


class Exporter:
    def __init__(self, project: Project, log: Log | None = None):
        self.p = project
        self.log = log or (lambda m: print(m, file=sys.stderr))
        self.video = project.resolve(project.config.video)
        self.info = probe(self.video)
        self.enc = pick_encoder(project.config.encoder)
        self.out_dir = project.resolve(project.config.output_dir)
        self.ext = "mov" if project.config.container == "mov" else "mp4"

    # ----- pieces -----
    def _common_out(self) -> list[str]:
        i = self.info
        return [*self.enc, "-r", i.fps, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-video_track_timescale", "90000"]

    def title_card(self, lines: list[str], dest: Path, tmp: Path) -> None:
        i = self.info
        d = self.p.config.title_seconds
        font = font_option(self.p)
        filters = []
        n = len(lines)
        for k, line in enumerate(lines):
            tf = tmp / f"title_{dest.stem}_{k}.txt"
            tf.write_text(line, encoding="utf-8")
            size = int(i.height * (0.11 if k == 0 else 0.055))
            size = min(size, int(0.9 * i.width / (0.55 * max(1, len(line)))))  # long names must fit
            y = f"(h-text_h)/2+{int((k - (n - 1) / 2) * i.height * 0.16)}"
            filters.append(
                f"drawtext={font}:textfile='{ff_path(tf)}':fontcolor=white:fontsize={size}:x=(w-text_w)/2:y={y}"
            )
        vf = ",".join(filters + ["fade=t=in:st=0:d=0.3", f"fade=t=out:st={d - 0.3:.2f}:d=0.3"])
        run([ffmpeg_bin(), "-y", "-v", "error",
             "-f", "lavfi", "-i", f"color=c=0x131313:s={i.width}x{i.height}:r={i.fps}:d={d}",
             "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
             "-t", f"{d}", "-vf", vf, *self._common_out(), str(dest)])

    def cut(self, start: float, end: float, dest: Path) -> None:
        i = self.info
        vf = []
        if i.interlaced:
            vf.append("bwdif=mode=send_frame")
        vf += ["fade=t=in:st=0:d=0.15", f"fade=t=out:st={max(0, end - start - 0.2):.2f}:d=0.2"]
        cmd = [ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(self.video)]
        if not i.has_audio:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        cmd += ["-t", f"{end - start:.3f}", "-vf", ",".join(vf)]
        if i.has_audio:
            cmd += ["-af", f"afade=t=in:d=0.15,afade=t=out:st={max(0, end - start - 0.2):.2f}:d=0.2"]
        else:
            cmd += ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]
        cmd += [*self._common_out(), str(dest)]
        run(cmd)

    def concat(self, parts: list[Path], dest: Path, tmp: Path) -> None:
        lst = tmp / f"list_{dest.stem}.txt"
        lst.write_text("".join(f"file '{str(x).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n" for x in parts),
                       encoding="utf-8")
        extra = ["-movflags", "+faststart"] if self.ext == "mp4" else []
        run([ffmpeg_bin(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", *extra, str(dest)])

    # ----- whole job -----
    def export(self) -> dict:
        p = self.p
        if p.game is None:
            p.refresh()
        game = p.game
        kept = [m for m in p.moments if m.keep and p.clip_times(m)]
        if not kept:
            raise RuntimeError("No clips are marked Keep yet")
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.log(f"Encoder: {self.enc[1]}  |  {len(kept)} clips")

        by_inning: dict[int, list] = {}
        for m in kept:
            by_inning.setdefault(m.play.inning, []).append(m)

        results = {"innings": [], "full": None}
        with tempfile.TemporaryDirectory(prefix="vxi_recap_") as td:
            tmp = Path(td)
            full_parts: list[Path] = []
            final = "FINAL" if game.is_final else "THROUGH " + inning_label(max(by_inning)).upper()
            opener = tmp / f"opener.{self.ext}"
            self.title_card([f"{game.away}  {game.final_away}   -   {game.home}  {game.final_home}", final], opener, tmp)
            full_parts.append(opener)

            packages = p.settings().style == "packages"
            for inning in sorted(by_inning):
                parts = []
                if packages:
                    card = tmp / f"card_{inning:02d}.{self.ext}"
                    self.title_card([inning_label(inning)], card, tmp)
                    parts.append(card)
                for m in by_inning[inning]:
                    s, e = p.clip_times(m)
                    if self.info.duration and s >= self.info.duration:
                        self.log(f"  skip play {m.key}: not in the recording yet")
                        continue
                    if self.info.duration:
                        e = min(e, self.info.duration)
                    seg = tmp / f"clip_{int(m.key):04d}.{self.ext}"
                    self.log(f"  {inning_label(inning)}: {m.play.event} ({m.play.batter})  {s:.1f}s - {e:.1f}s")
                    self.cut(s, e, seg)
                    parts.append(seg)
                if len(parts) <= (1 if packages else 0):
                    continue
                if packages:
                    dest = self.out_dir / f"inning_{inning:02d}.{self.ext}"
                    self.concat(parts, dest, tmp)
                    results["innings"].append(str(dest))
                full_parts += parts

            name = "recap_full" if packages else "highlights"
            full = self.out_dir / f"{name}.{self.ext}"
            self.concat(full_parts, full, tmp)
            results["full"] = str(full)
        self.log("Done: " + results["full"])
        return results
