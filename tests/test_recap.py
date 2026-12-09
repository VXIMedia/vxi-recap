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
    ms = find_moments(game())
    hrs = [m for m in ms if m.play.event_type == "home_run"]
    assert hrs and all(m.keep for m in hrs)
    assert not any(m.keep for m in ms if m.play.event_type in ("walk", "flyout", "groundout"))
    assert "walk-off" in hrs[-1].reasons


def test_clip_covers_replays_and_stops_before_next_pitch():
    g = game()
    ms = find_moments(g)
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
