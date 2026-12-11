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

from .moments import CARD_SECONDS, half_label, inning_label
from .project import Project

Log = Callable[[str], None]

BOLD_ITALIC_FONTS = [
    "C:/Windows/Fonts/arialbi.ttf", "C:/Windows/Fonts/segoeuiz.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf",
]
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
        # The end-of-game highlights get a voice-over in the post-game show, so they're silent
        # (a silent track is kept so playout gear still sees audio).
        self.kit = None
        if project.settings().style == "highlights" and project.config.graphics is not False:
            from .graphics import Kit, find_graphics_folder
            gf = find_graphics_folder(project.config.graphics_folder)
            self.kit = Kit(gf) if gf else None
        mute = project.config.mute_audio
        self.mute = (project.settings().style == "highlights") if mute is None else bool(mute)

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

    def inning_card(self, inning: int, half: str, dest: Path, tmp: Path) -> None:
        """Half-inning card ("TOP 1ST INNING"). Uses a ready-made card from the card folder when
        one exists (e.g. "TOP 1ST INNING.mov"), otherwise draws one."""
        label = half_label(inning, half)
        folder = self.p.config.card_folder
        if folder:
            for f in Path(self.p.resolve(folder)).glob("*"):
                if f.stem.strip().upper() == label and f.suffix.lower() in (".mov", ".mp4", ".mxf", ".m4v"):
                    return self.reencode(f, dest)
        i = self.info
        d = CARD_SECONDS
        bi = next((f for f in BOLD_ITALIC_FONTS if Path(f).exists()), None)
        font = f"fontfile='{ff_path(bi)}'" if bi else font_option(self.p)
        tl, tg = tmp / f"lbl_{dest.stem}.txt", tmp / f"ghost_{dest.stem}.txt"
        tl.write_text(label, encoding="utf-8")
        tg.write_text(inning_label(inning).split()[0].upper(), encoding="utf-8")
        big, size = int(i.height * 0.55), int(i.height * 0.085)
        vf = ",".join([
            # big outlined ghost number drifting slowly behind
            f"drawtext={font}:textfile='{ff_path(tg)}':fontsize={big}:fontcolor=white@0.0:borderw=4:"
            f"bordercolor=0x5fd3f3@0.28:x=(w-text_w)/2+60-40*t:y=(h-text_h)/2",
            # accent bar that wipes in
            f"drawbox=x=(iw-iw*0.42)/2:y=ih*0.60:w=iw*0.42*min(1\\,t/0.35):h=6:color=0x5fd3f3:t=fill",
            # label sliding in from the left
            f"drawtext={font}:textfile='{ff_path(tl)}':fontsize={size}:fontcolor=white:shadowcolor=0x1aa7d6:"
            f"shadowx=4:shadowy=4:x=(w-text_w)/2-max(0\\,0.3-t)*2400:y=(h-text_h)/2",
            f"fade=t=in:st=0:d=0.15", f"fade=t=out:st={d - 0.2:.2f}:d=0.2",
        ])
        run([ffmpeg_bin(), "-y", "-v", "error",
             "-f", "lavfi", "-i", f"gradients=s={i.width}x{i.height}:r={i.fps}:d={d}:c0=0x08122b:c1=0x0d3d66:c2=0x08122b:x0=0:y0=0:x1={i.width}:y1={i.height}:nb_colors=3:speed=0.01",
             "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
             "-t", f"{d}", "-vf", vf, *self._common_out(), str(dest)])

    def overlays_for(self, m, pieces: list[tuple[float, float]], tmp: Path) -> list[list]:
        """Score box over the bug (flips when the run scores) and the play graphic."""
        from .moments import half_label
        game = self.p.game
        idx = next((k for k, pl in enumerate(game.plays) if pl.index == m.play.index), 0)
        prev = game.plays[idx - 1] if idx > 0 else None
        before = (prev.away_score, prev.home_score) if prev else (0, 0)
        after = (m.play.away_score, m.play.home_score)
        inning = half_label(m.play.inning, m.play.half).replace("BOTTOM", "BOT")
        out: list[list] = [[] for _ in pieces]

        def box(score: tuple[int, int]) -> Path:
            name = f"score_{score[0]}_{score[1]}_{m.play.inning}{m.play.half[0]}.png"
            dest = tmp / name
            if not dest.exists():
                self.kit.score_box(dest, tmp, game.away_short, game.home_short, game.away_abbr, game.home_abbr,
                                   score[0], score[1], inning)
            return dest

        bx, by = 76, 65
        pitch = self.p.video_time(m.play.decisive_time) or pieces[0][0]
        hr_sequence = m.play.event_type == "home_run" and len(pieces) == 3
        if self.p.config.score_box is not False:
            if before == after:
                for n, (a, b) in enumerate(pieces):
                    out[n].append((box(after), bx, by, 0, b - a))
            elif hr_sequence:
                for n, (a, b) in enumerate(pieces):
                    out[n].append((box(before if n < 2 else after), bx, by, 0, b - a))
            else:
                from .moments import quick_clip_seconds
                flip = pitch + max(4.0, quick_clip_seconds(m.play) - 3.0)
                for n, (a, b) in enumerate(pieces):
                    if n == 0:
                        out[n].append((box(before), bx, by, 0, max(0, flip - a)))
                        out[n].append((box(after), bx, by, max(0, flip - a), b - a))
                    else:
                        out[n].append((box(after), bx, by, 0, b - a))
        if m.caption_on and m.caption:
            team = self.p.game.away_abbr if m.play.half == "top" else self.p.game.home_abbr
            if m.play.event_type in ("strikeout", "strikeout_double_play", "grounded_into_double_play", "double_play"):
                team = self.p.game.home_abbr if m.play.half == "top" else self.p.game.away_abbr  # the defense
            png, x, y = self.kit.lower_third(tmp / f"l3_{m.key}.png", tmp, m.caption, team)
            n = len(pieces) - 1 if hr_sequence else 0
            a, b = pieces[n]
            t0 = 0.5 if hr_sequence else max(0.0, pitch + 2.5 - a)
            out[n].append((png, x, y, t0, min(b - a - 0.3, t0 + 4.0)))
        return out

    def with_replay(self, m, s: float, e: float) -> list[tuple[float, float]] | None:
        """Live play + the replay that aired. Home runs: live swing and the ball leaving,
        the swing replay, then the batter reaching home and the high-fives."""
        from .replays import find_replay
        pitch = self.p.video_time(m.play.decisive_time)
        if pitch is None:
            return None
        try:
            rp = find_replay(str(self.video), pitch, pitch + 65, self.info.width, self.info.height,
                             tuple(self.p.config.bug_box) if self.p.config.bug_box else (77, 65, 444, 100))
        except Exception as ex:  # never let replay hunting break the export
            self.log(f"    replay search failed: {ex}")
            return None
        if rp is None:
            self.log("    no aired replay found, using the live play only")
            return None
        # Home-run swing replays run ~2.5-3 s before a soft dissolve to the wide angle (May 24).
        cap = 3.0 if m.play.event_type == "home_run" else 6.0
        a1 = (rp.angle1[0], min(rp.angle1[1], rp.angle1[0] + cap))
        self.log(f"    replay found {rp.start - pitch:+.1f}s to {rp.end - pitch:+.1f}s after the pitch; angle 1 {a1[0] - pitch:+.1f}s")
        if m.play.event_type == "home_run":
            trot_end = min(pitch + 28.0, rp.start - 0.3)
            return [(pitch - 3.0, pitch + 6.0), a1, (min(pitch + 16.0, trot_end - 6.0), trot_end)]
        return [(s, min(e, rp.start - 0.3)), a1]

    def reencode(self, src: Path, dest: Path) -> None:
        """Bring a ready-made card to the same size, frame rate and audio as the clips."""
        i = self.info
        has_audio = probe(src).has_audio
        cmd = [ffmpeg_bin(), "-y", "-v", "error", "-i", str(src)]
        if not has_audio:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v:0", "-map", "1:a:0", "-shortest"]
        cmd += ["-vf", f"scale={i.width}:{i.height}:force_original_aspect_ratio=decrease,pad={i.width}:{i.height}:(ow-iw)/2:(oh-ih)/2",
                *self._common_out(), str(dest)]
        run(cmd)

    def cut(self, start: float, end: float, dest: Path, overlays: list | None = None) -> None:
        """Cut start..end from the recording. overlays: [(png, x, y, t_from, t_to)] in 1920x1080
        canvas pixels and seconds from the start of this piece."""
        i = self.info
        vf = []
        if i.interlaced:
            vf.append("bwdif=mode=send_frame")
        vf += ["fade=t=in:st=0:d=0.15", f"fade=t=out:st={max(0, end - start - 0.2):.2f}:d=0.2"]
        cmd = [ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(self.video)]
        silent = not i.has_audio or self.mute
        if silent:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        overlays = [o for o in (overlays or []) if o[4] > o[3]]
        first_png = 2 if silent else 1
        for o in overlays:
            cmd += ["-i", str(o[0])]
        cmd += ["-t", f"{end - start:.3f}"]
        if overlays:
            sx, sy = i.width / 1920, i.height / 1080
            chain, last = [f"[0:v]{','.join(vf)}[v0]"], "v0"
            for k, (png, x, y, t0, t1) in enumerate(overlays):
                idx = first_png + k
                scale = f"scale=iw*{sx:.4f}:ih*{sy:.4f}," if (sx, sy) != (1, 1) else ""
                chain.append(f"[{idx}:v]{scale}format=rgba[p{k}]")
                chain.append(f"[{last}][p{k}]overlay={int(x * sx)}:{int(y * sy)}:"
                             f"enable='between(t,{t0:.2f},{t1:.2f})'[v{k + 1}]")
                last = f"v{k + 1}"
            cmd += ["-filter_complex", ";".join(chain), "-map", f"[{last}]"]
        else:
            cmd += ["-vf", ",".join(vf), "-map", "0:v:0"]
        if not silent:
            cmd += ["-map", "0:a:0", "-af", f"afade=t=in:d=0.15,afade=t=out:st={max(0, end - start - 0.2):.2f}:d=0.2"]
        else:
            cmd += ["-map", "1:a:0", "-shortest"]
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
            rows, t_at = [], 0.0  # commentator sheet (highlights)
            final = "FINAL" if game.is_final else "THROUGH " + inning_label(max(by_inning)).upper()
            packages = p.settings().style == "packages"
            if packages:
                opener = tmp / f"opener.{self.ext}"
                self.title_card([f"{game.away}  {game.final_away}   -   {game.home}  {game.final_home}", final], opener, tmp)
                full_parts.append(opener)

            for inning in sorted(by_inning):
                parts = []
                if packages:
                    card = tmp / f"card_{inning:02d}.{self.ext}"
                    self.title_card([inning_label(inning)], card, tmp)
                    parts.append(card)
                last_half = None
                for m in by_inning[inning]:
                    if not packages and m.play.half != last_half:
                        last_half = m.play.half
                        card = tmp / f"card_{inning:02d}_{m.play.half}.{self.ext}"
                        self.inning_card(inning, m.play.half, card, tmp)
                        parts.append(card)
                        try:
                            t_at += probe(card).duration or CARD_SECONDS
                        except Exception:
                            t_at += CARD_SECONDS
                    s, e = p.clip_times(m)
                    if self.info.duration and s >= self.info.duration:
                        self.log(f"  skip play {m.key}: not in the recording yet")
                        continue
                    if self.info.duration:
                        e = min(e, self.info.duration)
                    self.log(f"  {inning_label(inning)}: {m.play.event} ({m.play.batter})  {s:.1f}s - {e:.1f}s")
                    pieces = [(s, e)]
                    if m.skip and s + m.skip[1] < e:
                        pieces = [(s, s + m.skip[0]), (s + m.skip[1], e)]  # jump-cut the middle
                    replayed = None
                    if not packages and m.replay_on:
                        replayed = self.with_replay(m, s, e)
                        pieces = replayed or pieces
                    ovs = self.overlays_for(m, pieces, tmp) if (self.kit and not packages) else [[] for _ in pieces]
                    for n, (a, b) in enumerate(pieces):
                        seg = tmp / f"clip_{int(m.key):04d}_{n}.{self.ext}"
                        self.cut(a, b, seg, ovs[n])
                        parts.append(seg)
                    if not packages:
                        from .rundown import row_for
                        length = sum(b - a for a, b in pieces)
                        rows.append(row_for(game, m, t_at, length, replay_shown=bool(replayed)))
                        t_at += length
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
            if not packages and rows:
                from . import rundown
                try:
                    total = probe(full).duration or t_at
                except Exception:
                    total = t_at
                sheet = rundown.write(p, rows, self.out_dir, exact=True, total=total)
                results["rundown"] = str(sheet)
                self.log("Commentator sheet: " + str(sheet))
        self.log("Done: " + results["full"])
        return results
