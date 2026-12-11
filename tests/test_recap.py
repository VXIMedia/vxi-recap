import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import make_fixture  # noqa: E402
from recap.feed import parse_game  # noqa: E402
from recap.moments import find_moments, inning_label  # noqa: E402
from recap.project import Project, ProjectConfig  # noqa: E402


def game():
    feed, _ = make_fixture.build()
    return parse_game(feed)


def test_parse_counts_and_score():
    g = game()
    assert len(g.plays) == len(make_fixture.SCRIPT)
    assert (g.final_away, g.final_home) == (2, 5)
    assert g.is_final


def test_home_runs_are_kept_and_walks_are_not():
    from recap.moments import Settings
    ms = find_moments(game(), Settings(style="packages"))
    hrs = [m for m in ms if m.play.event_type == "home_run"]
    assert hrs and all(m.keep for m in hrs)
    assert not any(m.keep for m in ms if m.play.event_type in ("walk", "flyout", "groundout"))
    assert "walk-off" in hrs[-1].reasons


def test_clip_covers_replays_and_stops_before_next_pitch():
    from recap.moments import Settings
    g = game()
    ms = find_moments(g, Settings(style="packages"))
    i = next(i for i, m in enumerate(ms) if m.play.event_type == "home_run")
    m, nxt = ms[i], g.plays[i + 1]
    assert m.clip_start < m.play.decisive_time
    assert m.clip_end < nxt.first_pitch_time
    assert (m.clip_end - m.play.decisive_time).total_seconds() > 20  # replays included


def test_sync_lines_up_video(tmp_path):
    feed, _ = make_fixture.build()
    import json
    f = tmp_path / "feed.json"
    f.write_text(json.dumps(feed))
    p = Project(tmp_path, ProjectConfig(video="x.mp4", feed_file=str(f)))
    p.refresh()
    hr = next(m for m in p.moments if m.play.event_type == "home_run")
    p.sync_to(hr.key, 1000.0)
    assert abs(p.video_time(hr.play.decisive_time) - 1000.0) < 1e-6
    p.decide(hr.key, keep=False, trim_out=5)
    p2 = Project.open(tmp_path)
    p2.refresh()
    hr2 = next(m for m in p2.moments if m.key == hr.key)
    assert hr2.keep is False and hr2.trim_out == 5 and p2.config.synced


def test_inning_labels():
    assert [inning_label(n) for n in (1, 2, 3, 4, 11, 12)] == [
        "1st Inning", "2nd Inning", "3rd Inning", "4th Inning", "11th Inning", "12th Inning"]


def test_schedule_puts_bees_first():
    from recap.feed import parse_schedule
    data = {"dates": [{"games": [
        {"gamePk": 1, "gameDate": "2026-07-04T01:00:00Z", "status": {"detailedState": "Final"},
         "teams": {"away": {"team": {"name": "Reno Aces"}}, "home": {"team": {"name": "Tacoma Rainiers"}}}},
        {"gamePk": 2, "gameDate": "2026-07-04T02:05:00Z", "status": {"detailedState": "Final"},
         "teams": {"away": {"team": {"name": "Las Vegas Aviators"}}, "home": {"team": {"name": "Salt Lake Bees"}}}},
    ]}]}
    games = parse_schedule(data)
    assert [g["game_pk"] for g in games] == [2, 1]


def test_library_lists_new_games(tmp_path, monkeypatch):
    import json
    monkeypatch.setenv("VXI_RECAP_HOME", str(tmp_path))
    from recap import library
    from recap.server import App
    feed, _ = make_fixture.build()
    f = tmp_path / "feed.json"
    f.write_text(json.dumps(feed))
    v = tmp_path / "game.mp4"
    v.write_bytes(b"x")
    app = App()
    app.new_project({"video": str(v), "feed_file": str(f), "title": "Aces @ Bees: Jul 3"})
    games = library.list_games()
    assert len(games) == 1 and games[0]["title"] == "Aces @ Bees: Jul 3"
    assert ":" not in Path(games[0]["folder"]).name  # safe on Windows
    assert app.state()["mode"] == "game"
    app.close_project()
    assert app.state()["mode"] == "home"


def test_every_run_and_final_out_are_always_in():
    from recap.moments import Settings
    for target in (0, 60, 270):
        ms = find_moments(game(), Settings(style="highlights", target_seconds=target))
        assert all(m.keep for m in ms if m.play.is_scoring)
        assert ms[-1].keep


def test_big_two_out_strikeout_beats_early_double():
    from recap.winprob import home_win_probability as wp
    k = wp(7, "top", 3, 0, 1) - wp(7, "top", 2, 7, 1)      # bases loaded, 2 out, up 1, strikeout
    dbl = wp(1, "bottom", 0, 2, 0) - wp(1, "bottom", 0, 0, 0)  # leadoff double, 0-0
    assert k > 2 * dbl


def test_highlights_end_on_last_play_and_cap_half_innings():
    from recap.moments import Settings, half_key, HALF_INNING_MAX
    ms = find_moments(game(), Settings(style="highlights", target_seconds=600))
    assert ms[-1].keep  # walk-off / final out always makes it
    per_half = {}
    for m in ms:
        if m.keep:
            per_half.setdefault(half_key(m), []).append((m.clip_end - m.clip_start).total_seconds())
    for clips in per_half.values():
        assert len(clips) == 1 or sum(clips) <= HALF_INNING_MAX


def test_low_stakes_runs_get_quick_clips():
    from recap.moments import Settings, quick_clip_seconds
    ms = find_moments(game(), Settings(style="highlights"))
    for m in ms:
        if m.keep and "quick clip" in m.reasons:
            assert (m.clip_end - m.clip_start).total_seconds() <= quick_clip_seconds(m.play) + 0.01
            if m.play.event_type == "home_run":
                assert m.skip


def test_captions():
    from recap.captions import caption_for, last_name
    from recap.feed import Play
    hr = Play(index=1, inning=8, half="bottom", event="Home Run", event_type="home_run", description="",
              batter="Kyren Teodosio", pitcher="A. B", start=None, end=None, away_score=8, home_score=12, rbi=2,
              is_scoring=True)
    assert caption_for(hr, ["2 RBI"]) == "TEODOSIO · 2-RUN HOME RUN"
    assert caption_for(hr, ["2 RBI", "takes the lead"]) == "TEODOSIO · GO-AHEAD 2-RUN HOME RUN"
    assert last_name("Samy Natera Jr.") == "NATERA JR."
    k = Play(index=2, inning=8, half="top", event="Strikeout", event_type="strikeout", description="",
             batter="Ben Smith", pitcher="Jake Windish", start=None, end=None, away_score=8, home_score=8,
             outs_after=3, bases_before=3)
    assert caption_for(k, []) == "WINDISH · STRIKES OUT SMITH TO END THE THREAT"


def test_replay_found_where_the_bug_goes_away(tmp_path):
    import shutil
    import subprocess
    import pytest
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    from recap.replays import find_replay
    v = tmp_path / "rp.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=70", "-vf",
                    "drawbox=x=0:y=0:w=640:h=360:color=red:t=fill:enable='between(t,32,38)',"
                    "drawbox=x=0:y=0:w=640:h=360:color=blue:t=fill:enable='between(t,38,44)',"
                    "drawbox=x=26:y=22:w=148:h=33:color=white:t=fill:enable='not(between(t,30,45))',"
                    "drawbox=x=40:y=30:w=60:h=15:color=black:t=fill:enable='not(between(t,30,45))'",
                    "-c:v", "libx264", "-preset", "ultrafast", str(v)], check=True)
    r = find_replay(str(v), 10, 68, 640, 360)
    assert r and abs(r.start - 30) <= 0.5 and abs(r.end - 45) <= 0.5
    assert abs(r.angle1[0] - 32) <= 0.5 and abs(r.angle1[1] - 38) <= 0.5


def test_commentator_sheet(tmp_path):
    import json
    from recap import rundown
    feed, _ = make_fixture.build()
    f = tmp_path / "feed.json"
    f.write_text(json.dumps(feed))
    proj = Project(tmp_path / "g", ProjectConfig(video="x.mp4", feed_file=str(f)))
    proj.refresh()
    rows = rundown.estimate(proj)
    assert rows and all(rows[i].at < rows[i + 1].at for i in range(len(rows) - 1))
    out = rundown.write(proj, rows, tmp_path / "out", exact=False)
    text = (tmp_path / "out" / "rundown.txt").read_text()
    assert "estimates" in text and ("TOP" in text or "BOTTOM" in text)
    assert out.read_text().count("<tr>") == len(rows)
