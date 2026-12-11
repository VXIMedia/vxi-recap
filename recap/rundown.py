"""Commentator sheet: the plays in the highlights video, in order, with the time each one
appears, so the post-game announcer can prepare the voice-over.

Written as rundown.html (prints cleanly on one or two pages) and rundown.txt (to paste into
a text or email) in the game's output folder. Before the video is built the times are
estimates from the picks; the export writes the sheet again with the exact times.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .moments import CARD_SECONDS, clip_len, half_label


@dataclass
class Row:
    at: float           # seconds into the video where the play starts
    length: float
    half: str           # "TOP 3RD INNING"
    headline: str
    description: str
    score: str          # score after the play
    notes: list[str] = field(default_factory=list)


def tc(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60}:{sec % 60:02d}"


def _headline(m) -> str:
    if m.caption:
        return m.caption
    return f"{m.play.batter.split()[-1].upper() if m.play.batter else ''} · {m.play.event.upper()}".strip(" ·")


def _score(game, play) -> str:
    a = game.away_abbr or game.away
    h = game.home_abbr or game.home
    return f"{a} {play.away_score}, {h} {play.home_score}"


def row_for(game, m, at: float, length: float, replay_shown: bool | None = None) -> Row:
    notes = []
    if replay_shown if replay_shown is not None else m.replay_on:
        notes.append("replay" if m.play.event_type != "home_run" else "swing replay, then home plate")
    if m.star:
        notes.append("producer pick")
    if m.note:
        notes.append(m.note)
    if "milestone" in " ".join(m.reasons).lower():
        notes += [r for r in m.reasons if "milestone" in r.lower()]
    return Row(at=at, length=length, half=half_label(m.play.inning, m.play.half), headline=_headline(m),
               description=m.play.description, score=_score(game, m.play), notes=notes)


def estimate(project) -> list[Row]:
    """Rows from the current picks, with times estimated from the clip lengths."""
    game = project.game
    kept = [m for m in project.moments if m.keep and project.clip_times(m)]
    kept.sort(key=lambda m: m.play.index)
    rows, t, last = [], 0.0, None
    for m in kept:
        h = (m.play.inning, m.play.half)
        if h != last:
            t += CARD_SECONDS
            last = h
        n = clip_len(m)
        rows.append(row_for(game, m, t, n))
        t += n
    return rows


def write(project, rows: list[Row], out_dir: Path, exact: bool, total: float | None = None) -> Path:
    game = project.game
    out_dir.mkdir(parents=True, exist_ok=True)
    total = total if total is not None else (rows[-1].at + rows[-1].length if rows else 0.0)
    title = f"{game.away} {game.final_away}, {game.home} {game.final_home}"
    status = "FINAL" if game.is_final else "IN PROGRESS"
    made = datetime.now().strftime("%b %d, %Y %I:%M %p").replace(" 0", " ")
    timing = ("Times are exact for the built video." if exact
              else "Times are estimates. They become exact once the video is built.")

    # ---- plain text
    lines = [f"HIGHLIGHTS: {title} ({status})", f"{game.date}  |  {len(rows)} plays  |  runs {tc(total)}", timing, ""]
    last_half = None
    for i, r in enumerate(rows, 1):
        if r.half != last_half:
            lines.append(r.half)
            last_half = r.half
        extra = f"  [{'; '.join(r.notes)}]" if r.notes else ""
        lines.append(f"  {tc(r.at):>5}  {i:>2}. {r.headline}  ({r.score}){extra}")
        if r.description:
            lines.append(f"         {r.description}")
    (out_dir / "rundown.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ---- printable page
    e = html.escape
    body = []
    last_half = None
    for i, r in enumerate(rows, 1):
        if r.half != last_half:
            body.append(f'<tr class="half"><td colspan="4">{e(r.half)}</td></tr>')
            last_half = r.half
        notes = "".join(f'<span class="tag">{e(n)}</span>' for n in r.notes)
        body.append(
            f'<tr><td class="t">{tc(r.at)}<small>{tc(r.length)}</small></td>'
            f'<td class="n">{i}</td>'
            f'<td><b>{e(r.headline)}</b>{notes}<div class="d">{e(r.description)}</div></td>'
            f'<td class="s">{e(r.score)}</td></tr>')
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Commentator sheet: {e(title)}</title>
<style>
  body {{ font: 15px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; color: #131313; margin: 32px; }}
  h1 {{ font-size: 24px; margin: 0 0 4px; }}
  .meta {{ color: #555; margin-bottom: 4px; }}
  .timing {{ color: #af571c; font-size: 13px; margin-bottom: 18px; }}
  table {{ border-collapse: collapse; width: 100%; }}
  td {{ padding: 8px 10px; border-bottom: 1px solid #ddd; vertical-align: top; }}
  tr.half td {{ background: #232a35; color: #fff; font-weight: 700; letter-spacing: .06em; font-size: 13px; padding: 6px 10px; }}
  .t {{ width: 56px; font: 700 17px ui-monospace, Menlo, Consolas, monospace; }}
  .t small {{ display: block; font-weight: 400; font-size: 11px; color: #777; }}
  .n {{ width: 22px; color: #999; }}
  .s {{ width: 120px; text-align: right; white-space: nowrap; font-weight: 600; }}
  .d {{ color: #444; margin-top: 2px; }}
  .tag {{ display: inline-block; margin-left: 8px; padding: 1px 7px; border-radius: 9px; background: #f1e7d8;
          color: #7a5a2c; font-size: 11px; font-weight: 600; }}
  .print {{ float: right; padding: 8px 14px; border: 0; border-radius: 6px; background: #a67d45; color: #fff;
            font-weight: 600; cursor: pointer; }}
  @media print {{ .print {{ display: none; }} body {{ margin: 0; }} tr {{ break-inside: avoid; }} }}
</style></head><body>
<button class="print" onclick="window.print()">Print / Save PDF</button>
<h1>Highlights: {e(title)} <small style="font-weight:400;color:#777">{status}</small></h1>
<div class="meta">{e(str(game.date))} · {len(rows)} plays · video runs {tc(total)} · made {e(made)}</div>
<div class="timing">{timing} Each time is when the play starts in the highlights video; the small number is how long it runs.</div>
<table>{"".join(body)}</table>
</body></html>
"""
    dest = out_dir / "rundown.html"
    dest.write_text(page, encoding="utf-8")
    return dest
