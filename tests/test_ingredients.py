import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from engine import ingredients
from engine.config import load_app
from engine.ingredients import choose, endings, options_for, persona_of, pick, stand_in, value_of

ROOT = Path(__file__).parent.parent
NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)
BEATS = [{"block": "fact", "dur": 6, "text": "content"}, {"block": "end_card", "dur": 1.6}]
ROAST = {"id": "r", "content": "line", "weight": 1, "beats": BEATS}
FACT = {"id": "f", "content": "fact", "weight": 1, "beats": BEATS}


def st(name, value, views, avp=100.0, days_ago=1, **kw):
    return {"ts": (NOW - timedelta(days=days_ago)).isoformat(), "views": views, "avp": avp,
            "likes": 0, "shares": 0, "subs": 0, "ingredients": {name: value}, **kw}


def mk_app(tmp_path, files):
    d = tmp_path / "apps" / "a"
    (d / "copy").mkdir(parents=True)
    for name, text in files.items():
        (d / "copy" / name).write_text(text, encoding="utf-8")
    return {"slug": "a", "dir": d}


def test_stand_in_score():
    assert stand_in({"views": 100, "avp": 50, "likes": 2, "shares": 1, "subs": 1}) == 50 + 15 + 20
    assert stand_in({"views": "junk"}) == 0


def test_persona_of():
    assert persona_of("grandma-3") == "grandma" and persona_of("court_partner-4") == "court_partner"


def test_persona_backfilled_from_roast_combo_only():
    assert value_of({"combo": "roast_card:grandma-1"}, "persona") == "grandma"
    assert value_of({"combo": "fact_card:no_internet"}, "persona") is None
    assert value_of({"combo": "roast_card:grandma-1"}, "music") is None
    assert value_of({"ingredients": {"music": "lofi"}}, "music") == "lofi"


def test_untested_option_still_gets_picked():
    stats = [st("music", "lofi", 100, days_ago=d) for d in range(1, 6)]
    picks = {pick("music", ["lofi", "trap"], stats, NOW, random.Random(i)) for i in range(50)}
    assert picks == {"lofi", "trap"}


def test_clear_winner_wins_most_picks():
    stats = [st("music", "lofi", 300) for _ in range(10)] + [st("music", "trap", 5) for _ in range(10)]
    picks = [pick("music", ["lofi", "trap"], stats, NOW, random.Random(i)) for i in range(200)]
    assert 0.85 < picks.count("lofi") / 200 < 0.99  # winner dominates; the 10% uniform keeps trap alive


def test_stats_older_than_60_days_and_unknown_options_ignored():
    stats = [st("music", "lofi", 1, days_ago=90) for _ in range(20)] + [st("music", "gone", 999)]
    picks = {pick("music", ["lofi", "trap"], stats, NOW, random.Random(i)) for i in range(50)}
    assert picks == {"lofi", "trap"}


def test_malformed_stats_lines_skipped():
    stats = ["x", {"ts": "junk"}, {"ingredients": "nope", "ts": NOW.isoformat()}, st("music", "lofi", 50)]
    assert pick("music", ["lofi", "trap"], stats, NOW, random.Random(1)) in {"lofi", "trap"}


def test_endings_drop_bad_entries(tmp_path):
    app = mk_app(tmp_path, {"endings.yaml": yaml.safe_dump([
        {"id": "ok", "text": "Free on Google Play", "dur": 1.6},
        {"id": "long", "text": "x" * 43, "dur": 1.6},
        {"id": "slow", "text": "fine", "dur": 5.0},
        {"id": "a b", "text": "fine", "dur": 1.6}, "junk"])})
    assert endings(app) == {"ok": {"text": "Free on Google Play", "dur": 1.6, "icon_hold": False}}


def test_missing_or_malformed_files_give_no_options(tmp_path):
    assert options_for("hook_type", mk_app(tmp_path / "1", {}), FACT) == []
    assert options_for("ending", mk_app(tmp_path / "2", {"endings.yaml": "{not: [a list"}), FACT) == []
    assert options_for("hook_type", mk_app(tmp_path / "3", {"hook_types.yaml": "just text"}), FACT) == []


def test_persona_only_for_roast_recipes():
    app = load_app(ROOT, "scrollsmack")
    assert options_for("persona", app, FACT) == []
    assert len(options_for("persona", app, ROAST)) == 8


def test_persona_only_when_lines_have_personas(tmp_path):
    tips = mk_app(tmp_path / "t", {"lines.yaml": yaml.safe_dump(
        [{"id": "tip-1", "headline": "Save first"}, {"id": "tip-2", "headline": "Then spend"}])})
    assert options_for("persona", tips, ROAST) == []
    named = mk_app(tmp_path / "n", {"lines.yaml": yaml.safe_dump(
        [{"id": "grandma-1", "persona": "The Grandma", "headline": "h"}, {"id": "mom-1", "persona": "Mom", "headline": "h"}])})
    assert options_for("persona", named, ROAST) == ["grandma", "mom"]


def test_choose_falls_back_to_uniform_on_error(monkeypatch):
    app = load_app(ROOT, "scrollsmack")

    def boom(*a, **k):
        raise RuntimeError("bad maths")
    monkeypatch.setattr(ingredients, "pick", boom)
    got = choose(app, ROAST, [], NOW, random.Random(3))
    assert set(got) == {"persona", "hook_type", "music", "ending"}
    assert got["music"] in options_for("music", app, ROAST)


def test_scrollsmack_files_load():
    app = load_app(ROOT, "scrollsmack")
    assert len(options_for("hook_type", app, ROAST)) == 5 and len(options_for("ending", app, ROAST)) == 4
    assert set(choose(app, FACT, [], NOW, random.Random(1))) == {"hook_type", "music", "ending"}


def test_endings_that_break_recipe_length_are_not_offered():
    app = load_app(ROOT, "scrollsmack")
    long_r = {"id": "research_x", "content": "fact", "weight": 0.1, "beats": [
        {"block": "fact", "dur": 10, "text": "content"}, {"block": "text_beat", "dur": 19, "text": "hook"},
        {"block": "end_card", "dur": 0.5}]}  # 29.5 s: valid alone, > 30 s with any 1.6 s+ ending
    assert options_for("ending", app, long_r) == []
    short_r = {**long_r, "beats": [{"block": "fact", "dur": 5.0, "text": "content"}, {"block": "end_card", "dur": 2.0}]}
    assert options_for("ending", app, short_r) == ["icon_hold"]  # 5.0 + 1.6 < 7 s; only the 2.5 s ending fits


def test_non_utf8_yaml_skips_the_ingredient(tmp_path):
    app = mk_app(tmp_path, {})
    (app["dir"] / "copy" / "endings.yaml").write_bytes(b"\xff\xfe\x00bad")
    (app["dir"] / "copy" / "hook_types.yaml").write_bytes(b"\xff\xfe\x00bad")
    assert endings(app) == {} and options_for("hook_type", app, FACT) == []


def mus(value, views, n, days_ago=1):
    return [st("music", value, views, days_ago=days_ago, post_id=f"{value}{views}{i}") for i in range(n)]


def picks(prior=(), own=(), name="music", opts=("lofi", "trap"), n=400):
    return [pick(name, list(opts), list(own), NOW, random.Random(s), prior=list(prior)) for s in range(n)]


def test_prior_breaks_ties_for_a_new_app():
    got = picks(prior=mus("lofi", 400, 5) + mus("trap", 5, 5))
    assert got.count("lofi") / len(got) > 0.7


def test_own_data_outweighs_prior():
    own = mus("trap", 300, 8) + mus("lofi", 5, 8)
    got = picks(prior=mus("lofi", 400, 5) + mus("trap", 5, 5), own=own)
    assert got.count("trap") / len(got) > 0.7


def test_prior_needs_3_videos_per_option():
    assert picks(prior=mus("lofi", 400, 2) + mus("trap", 5, 2)) == picks()


def test_prior_carries_differences_not_view_levels():
    own = mus("lofi", 20, 3) + mus("trap", 20, 3)
    assert picks(prior=mus("lofi", 90000, 5) + mus("trap", 90000, 5), own=own) == picks(own=own)


def test_persona_never_borrowed():
    app = load_app(ROOT, "scrollsmack")
    prior = [st("persona", "grandma", 5000, post_id=f"g{i}") for i in range(10)]
    for s in range(50):
        a = choose(app, ROAST, [], NOW, random.Random(s))
        b = choose(app, ROAST, [], NOW, random.Random(s), prior=prior)
        assert a["persona"] == b["persona"]
