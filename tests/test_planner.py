import random
from datetime import datetime, timedelta, timezone

import yaml

from engine.planner import plan_slot
from engine.types import Slot

AT = datetime(2026, 12, 10, 13, 0, tzinfo=timezone.utc)


def mk_app(tmp_path, n_facts=3):
    d = tmp_path / "apps" / "a"
    d.mkdir(parents=True)
    (d / "facts.yaml").write_text(yaml.safe_dump([{"id": f"f{i}", "text": f"fact {i}"} for i in range(n_facts)]))
    return {"slug": "a", "dir": d}


R1 = {"id": "r1", "content": "fact", "weight": 1, "beats": []}
R2 = {"id": "r2", "content": "fact", "weight": 1, "beats": []}
SLOT = Slot(app="a", slot_id="2026-12-10#0", at=AT, platforms=["instagram"])


def planned(recipe, content, days_ago):
    ts = (AT - timedelta(days=days_ago)).isoformat()
    return {"ts": ts, "app": "a", "event": "planned", "recipe": recipe, "combo": f"{recipe}:{content}", "content_id": content}


def test_no_same_recipe_twice_in_a_row(tmp_path):
    app = mk_app(tmp_path)
    for seed in range(20):
        p = plan_slot(SLOT, app, [R1, R2], [planned("r1", "f0", 1)], random.Random(seed))
        assert p.recipe_id == "r2"


def test_single_recipe_may_repeat(tmp_path):
    app = mk_app(tmp_path)
    assert plan_slot(SLOT, app, [R1], [planned("r1", "f0", 1)], random.Random(0)).recipe_id == "r1"


def test_respects_cooldown(tmp_path):
    app = mk_app(tmp_path)
    events = [planned("r1", "f0", 1), planned("r1", "f1", 13)]
    for seed in range(20):
        p = plan_slot(SLOT, app, [R1], events, random.Random(seed))
        assert p.content_id == "f2" and p.combo == "r1:f2"


def test_exhausted_pool_picks_lru(tmp_path):
    app = mk_app(tmp_path)
    events = [planned("r1", "f1", 5), planned("r1", "f0", 9), planned("r1", "f2", 2)]
    assert plan_slot(SLOT, app, [R1], events, random.Random(0)).content_id == "f0"


def test_cooldown_expired_item_is_available(tmp_path):
    app = mk_app(tmp_path, n_facts=1)
    p = plan_slot(SLOT, app, [R1], [planned("r1", "f0", 20)], random.Random(0))
    assert p.content_id == "f0"


def test_deterministic_with_seeded_rng(tmp_path):
    app = mk_app(tmp_path, n_facts=10)
    a = plan_slot(SLOT, app, [R1, R2], [], random.Random(42))
    b = plan_slot(SLOT, app, [R1, R2], [], random.Random(42))
    assert (a.recipe_id, a.content_id) == (b.recipe_id, b.content_id)


def st(recipe, score, n, slot_id="2026-12-10#0"):
    return [{"post_id": f"{recipe}{score}{i}", "recipe": recipe, "score": score, "slot_id": slot_id}
            for i in range(n)]


def test_no_bias_below_min_samples(tmp_path):
    from engine.planner import recipe_factors
    app = mk_app(tmp_path)
    stats = st("r1", 1000, 2) + st("r2", 0, 2)
    assert recipe_factors(stats) == {}
    for seed in range(20):
        a = plan_slot(SLOT, app, [R1, R2], [], random.Random(seed))
        b = plan_slot(SLOT, app, [R1, R2], [], random.Random(seed), stats=stats)
        assert (a.recipe_id, a.content_id) == (b.recipe_id, b.content_id)


def test_factor_is_ratio_to_mean_and_clamped():
    from engine.planner import recipe_factors
    assert recipe_factors(st("r1", 300, 3) + st("r2", 100, 3)) == {"r1": 1.5, "r2": 0.5}
    assert recipe_factors(st("r1", 1000, 3) + st("r2", 0, 3)) == {"r1": 2.0, "r2": 0.5}
    assert recipe_factors(st("r1", 900, 3) + st("r2", 100, 3) + st("r3", 50, 2)) == {"r1": 2.0, "r2": 0.5}


def test_all_zero_scores_no_bias():
    from engine.planner import recipe_factors
    assert recipe_factors(st("r1", 0, 3) + st("r2", 0, 3)) == {}


def test_bias_shifts_picks(tmp_path):
    app = mk_app(tmp_path)
    stats = st("r1", 1000, 3) + st("r2", 0, 3)
    picks = [plan_slot(SLOT, app, [R1, R2], [], random.Random(s), stats=stats).recipe_id for s in range(400)]
    assert picks.count("r1") / 400 > 0.7


def test_unknown_recipe_in_stats_ignored(tmp_path):
    app = mk_app(tmp_path)
    stats = st("gone", 500, 3) + st("r1", 100, 3)
    assert plan_slot(SLOT, app, [R1, R2], [], random.Random(0), stats=stats).recipe_id in ("r1", "r2")


def test_malformed_stats_lines_skipped():
    from engine.planner import recipe_factors
    junk = ["x", {"recipe": "r1", "score": "abc"}, {"recipe": "r1", "score": float("nan")},
            {"recipe": "r2", "score": float("inf")}, {"recipe": "r1", "score": [1]}]
    assert recipe_factors(junk + st("r1", 300, 3) + st("r2", 100, 3)) == {"r1": 1.5, "r2": 0.5}


def test_factors_use_only_recent_videos(tmp_path):
    from datetime import date
    from engine.planner import recipe_factors
    old = st("r1", 1000, 3, slot_id="2026-11-20#0")  # an old hit
    recent = st("r1", 0, 3) + st("r2", 100, 3)
    assert recipe_factors(old + recent)["r1"] > 1  # all-time: r1 still looks good
    assert recipe_factors(old + recent, since=date(2026, 11, 26)) == {"r1": 0.5, "r2": 2.0}
    assert recipe_factors([{"recipe": "r1", "score": 5, "slot_id": "junk"}] + recent, since=date(2026, 11, 26)) \
        == {"r1": 0.5, "r2": 2.0}  # unparseable slot_id: skipped
    app = mk_app(tmp_path)
    picks = [plan_slot(SLOT, app, [R1, R2], [], random.Random(s), stats=old + recent).recipe_id for s in range(400)]
    assert picks.count("r2") / 400 > 0.7  # plan_slot applies the 14-day window


def test_factor_caps_watch_percent_at_100():
    from engine.planner import recipe_factors
    loop = [dict(r, views=38) for r in st("r1", 413, 3)]  # 38 views at 1088% watched
    assert recipe_factors(loop + st("r2", 38, 3)) == {"r1": 1.0, "r2": 1.0}  # capped: r1 scores 38 too
    assert recipe_factors(loop + st("r2", 38, 3)) != recipe_factors(st("r1", 413, 3) + st("r2", 38, 3))


def stat(recipe, views, days_ago=1):
    return {"ts": (AT - timedelta(days=days_ago)).isoformat(), "recipe": recipe, "views": views, "score": views / 2}


def test_dead_recipe_paused_only_when_others_are_seen():
    from engine.planner import dead_recipes
    alive = [stat("r2", 80), stat("r2", 120), stat("r2", 40)]
    assert dead_recipes([stat("r1", 0, 3), stat("r1", 4, 2), stat("r1", 1, 1)] + alive, AT) == {"r1": [0, 4, 1]}
    assert dead_recipes([stat("r1", 0), stat("r1", 4), stat("r1", 9)] + alive, AT) == {}  # one got seen
    assert dead_recipes([stat("r1", 0), stat("r1", 4)] + alive, AT) == {}  # too few
    assert dead_recipes([stat("r1", 0), stat("r1", 1), stat("r1", 2), stat("r2", 3), stat("r2", 6)], AT) == {}  # quiet channel
    old = [stat("r1", 0, 30), stat("r1", 1, 30), stat("r1", 2, 30)]
    assert dead_recipes(old + alive, AT) == {}  # aged out: tried again
    assert dead_recipes([{"ts": "junk", "recipe": "r1"}, "x"] + alive, AT) == {}


def test_planner_skips_dead_recipe(tmp_path):
    app = mk_app(tmp_path)
    stats = [stat("r1", 0), stat("r1", 0), stat("r1", 0), stat("r2", 90), stat("r2", 60), stat("r2", 70)]
    picks = {plan_slot(SLOT, app, [R1, R2], [], random.Random(i), stats=stats).recipe_id for i in range(30)}
    assert picks == {"r2"}


def mk_roast_app(tmp_path):
    from pathlib import Path as _P
    app = mk_app(tmp_path)
    d = app["dir"]
    (d / "copy").mkdir()
    (d / "copy" / "lines.yaml").write_text(yaml.safe_dump(
        [{"id": f"{p}-{i}", "persona": p, "headline": "h", "subtitle": "s"} for p in ("mom", "ex") for i in range(3)]))
    root = _P(__file__).parent.parent / "apps" / "scrollsmack" / "copy"
    for f in ("hook_types.yaml", "endings.yaml"):
        (d / "copy" / f).write_text((root / f).read_text(encoding="utf-8"), encoding="utf-8")
    return app


RR = {"id": "rr", "content": "line", "weight": 1, "beats": [{"block": "fact", "dur": 6, "text": "content"}, {"block": "end_card", "dur": 1.6}]}


def test_plan_carries_ingredients(tmp_path):
    app = mk_roast_app(tmp_path)
    roast = plan_slot(SLOT, app, [RR], [], random.Random(1))
    fact = plan_slot(SLOT, app, [{**R1, "beats": RR["beats"]}], [], random.Random(1))
    assert set(roast.ingredients) == {"persona", "hook_type", "music", "ending"}
    assert set(fact.ingredients) == {"hook_type", "music", "ending"}


def test_roast_line_matches_persona(tmp_path):
    from engine.ingredients import persona_of
    app = mk_roast_app(tmp_path)
    for i in range(30):
        p = plan_slot(SLOT, app, [RR], [], random.Random(i))
        assert persona_of(p.content_id) == p.ingredients["persona"]


def test_persona_cooldown_falls_back_within_persona(tmp_path, monkeypatch):
    from engine import planner
    app = mk_roast_app(tmp_path)
    monkeypatch.setattr(planner, "choose", lambda *a, **k: {"persona": "mom"})
    events = [planned("rr", "mom-0", 1), planned("rr", "mom-1", 3), planned("rr", "mom-2", 2)]
    assert plan_slot(SLOT, app, [RR], events, random.Random(0)).content_id == "mom-1"


def test_choose_crash_never_blocks_planning(tmp_path, monkeypatch):
    from engine import planner

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(planner, "choose", boom)
    p = plan_slot(SLOT, mk_roast_app(tmp_path), [RR], [], random.Random(0))
    assert p.ingredients == {} and p.content_id


IG_ONLY = {"id": "ig", "content": "fact", "weight": 0, "platform_weights": {"instagram": 50}, "beats": []}


def test_platform_weight_only_applies_to_slots_posting_there(tmp_path):
    app = mk_app(tmp_path)
    yt = Slot(app="a", slot_id="2026-12-10#3", at=AT, platforms=["youtube"])
    assert {plan_slot(yt, app, [R1, IG_ONLY], [], random.Random(s)).recipe_id for s in range(30)} == {"r1"}
    assert "ig" in {plan_slot(SLOT, app, [R1, IG_ONLY], [], random.Random(s)).recipe_id for s in range(30)}


def test_platform_weight_ignores_youtube_auto_pause(tmp_path):
    app = mk_app(tmp_path)
    ts = (AT - timedelta(days=2)).isoformat()
    stats = ([{"ts": ts, "recipe": "ig", "post_id": f"i{n}", "views": 1, "avp": 10} for n in range(3)]
             + [{"ts": ts, "recipe": "r1", "post_id": f"r{n}", "views": 100, "avp": 50} for n in range(3)])
    assert "ig" in {plan_slot(SLOT, app, [R1, IG_ONLY], [], random.Random(s), stats=stats).recipe_id for s in range(30)}


def test_borrowed_factors_at_half_strength(tmp_path):
    app = mk_app(tmp_path)
    prior = st("r1", 1000, 3) + st("r2", 0, 3)  # another app: r1 2.0x, r2 0.5x -> borrowed 1.41x / 0.71x
    got = [plan_slot(SLOT, app, [R1, R2], [], random.Random(s), prior_stats=prior).recipe_id for s in range(600)]
    share = got.count("r1") / 600
    assert 0.55 < share < 0.75  # 1.41 / (1.41 + 0.71) = 0.67; full strength would be 0.8


def test_own_factors_replace_borrowed(tmp_path):
    app = mk_app(tmp_path)
    own, prior = st("r2", 1000, 3) + st("r1", 0, 3), st("r1", 1000, 3) + st("r2", 0, 3)
    got = [plan_slot(SLOT, app, [R1, R2], [], random.Random(s), stats=own, prior_stats=prior).recipe_id
           for s in range(400)]
    assert got.count("r2") / 400 > 0.7


def test_dead_recipes_not_borrowed(tmp_path):
    app = mk_app(tmp_path)
    prior = [{"post_id": f"d{i}", "recipe": "r1", "views": 0, "score": 0, "ts": AT.isoformat(), "slot_id": "2026-12-10#0"}
             for i in range(3)] + [{"post_id": f"a{i}", "recipe": "r2", "views": 100, "score": 0, "ts": AT.isoformat(),
                                    "slot_id": "2026-12-10#0"} for i in range(3)]
    got = {plan_slot(SLOT, app, [R1, R2], [], random.Random(s), prior_stats=prior).recipe_id for s in range(40)}
    assert "r1" in got
