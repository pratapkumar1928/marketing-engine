import json
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from engine import trend_recipes as tr
from engine.config import load_app
from engine.ledger import append
from engine.recipes import load_recipes

ROOT = Path(__file__).parent.parent
NOW = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
DAY = date(2026, 12, 7)
SEED = {"id": "seed_big", "content": "fact", "weight": 3, "source": "seed",
        "beats": [{"block": "hook_text", "dur": 3, "bg": "broll", "text": "hook"},
                  {"block": "fact", "dur": 3, "text": "content"}, {"block": "end_card", "dur": 2}]}


@pytest.fixture
def root(tmp_path):
    shutil.copytree(ROOT / "recipes", tmp_path / "recipes")  # fact_card (1) + problem_app (1)
    d = tmp_path / "apps" / "demo"
    (d / "recipes").mkdir(parents=True)
    (d / "app.yaml").write_text(yaml.safe_dump({"name": "Demo"}))
    (d / "facts.yaml").write_text(yaml.safe_dump([{"id": f"f{i}", "text": f"fact {i}"} for i in range(5)]))
    (d / "recipes" / "seed_big.json").write_text(json.dumps(SEED))  # seeds now weigh 1 + 1 + 3 = 5
    return tmp_path


def bd(fmt="text_over_broll"):
    return {"video_id": "v", "url": "u", "hook_text": "h", "hook_pattern": "p", "first_frame": "f", "idea": "i",
            "payoff_at_s": 3, "length_s": 9, "beats": [{"kind": "text", "dur_s": 2, "text_style": "big"}],
            "format": fmt}


def proposal(beats, content="fact"):
    return {"recipes": [{"content": content, "beats": beats}]}


GOOD_BEATS = [{"block": "hook_text", "dur": 2.0, "bg": "broll", "text": "hook"},
              {"block": "fact", "dur": 2.5, "bg": "dark", "text": "content", "transition": "slide_up"},
              {"block": "text_beat", "dur": 2.0, "bg": "dark", "text": "line:setup", "transition": "punch"},
              {"block": "end_card", "dur": 1.6}]


def existing(root):
    return load_recipes(root, load_app(root, "demo"))


def test_propose_good_candidate(root):
    cands, reasons = tr.propose([bd(), bd()], existing(root), lambda p, s: proposal(GOOD_BEATS), DAY)
    assert reasons == [] and len(cands) == 1
    c = cands[0]
    assert c["id"] == "research_20261207_1" and c["source"] == "research" and c["content"] == "fact"
    assert c["beats"][0] == GOOD_BEATS[0]


def test_propose_drops_unknown_block(root):
    beats = [{"block": "green_screen", "dur": 3}] + GOOD_BEATS
    cands, reasons = tr.propose([bd(), bd()], existing(root), lambda p, s: proposal(beats), DAY)
    assert cands == [] and len(reasons) == 1


def test_propose_drops_three_new_lines(root):
    beats = [GOOD_BEATS[0]] + [{"block": "text_beat", "dur": 1.0, "text": f"line:l_{c}"} for c in "abc"] + GOOD_BEATS[1:2] + GOOD_BEATS[3:]
    cands, reasons = tr.propose([bd(), bd()], existing(root), lambda p, s: proposal(beats), DAY)
    assert cands == [] and "new text lines" in reasons[0]


def test_propose_drops_duplicate_sequence(root):
    dup = [{**b} for b in SEED["beats"]]
    cands, reasons = tr.propose([bd(), bd()], existing(root), lambda p, s: proposal(dup), DAY)
    assert cands == [] and "duplicate" in reasons[0]


def test_propose_needs_recurring_mappable_format(root):
    called = []
    cands, reasons = tr.propose([bd(), bd("pov_skit"), bd("pov_skit")], existing(root),
                                lambda p, s: called.append(p) or proposal(GOOD_BEATS), DAY)
    assert cands == [] and called == [] and reasons


def test_propose_malformed_llm_reply_gives_reason(root):
    cands, reasons = tr.propose([bd(), bd()], existing(root), lambda p, s: {"recipes": "nope"}, DAY)
    assert cands == [] and reasons

    def boom(p, s):
        raise RuntimeError("gemini call failed")
    assert tr.propose([bd(), bd()], existing(root), boom, DAY)[0] == []


def test_propose_caps_three(root):
    H, F, T, E = GOOD_BEATS
    B = {"block": "broll", "dur": 2.5, "bg": "broll", "text": "line:setup"}
    seqs = [[H, F, T, E], [H, B, F, E], [H, T, B, F, E], [B, H, F, E], [H, F, B, E]]
    many = {"recipes": [{"content": "fact", "beats": s} for s in seqs]}
    cands, _ = tr.propose([bd(), bd()], existing(root), lambda p, s: many, DAY)
    assert len(cands) == 3


def test_gate_returns_reason_on_render_failure(root):
    app = load_app(root, "demo")

    def bad(c):
        raise RuntimeError("hyperframes check failed:\nlong log")
    assert tr.gate(root, app, {"id": "x"}, bad) == "render failed: RuntimeError: hyperframes check failed:"
    assert tr.gate(root, app, {"id": "x"}, lambda c: None) is None


def research(i, day="20261207"):
    return {"id": f"research_{day}_{i}", "content": "fact", "weight": 0.1, "source": "research",
            "beats": GOOD_BEATS[:1] + [{**GOOD_BEATS[1], "dur": 3.5 + i}] + GOOD_BEATS[3:]}


def test_rotate_new_recipes_only_fill_free_places(root):
    app = load_app(root, "demo")
    tr.rotate(root, app, [research(1, "20261130"), research(2, "20261130")], NOW)
    res = tr.rotate(root, app, [research(1), research(2)], NOW)
    assert res["added"] == ["research_20261207_1"] and res["no_room"] == ["research_20261207_2"]
    assert res["retired"] == []
    ids = {r["id"] for r in existing(root)}
    assert {"research_20261130_1", "research_20261130_2", "research_20261207_1"} <= ids
    assert "research_20261207_2" not in ids


def test_rotate_retires_measured_losers_and_expired(root):
    app = load_app(root, "demo")
    tr.rotate(root, app, [research(1, "20261102"), research(2, "20261130"), research(3, "20261130")], NOW)
    for s in stat("fact_card", 10, 3) + stat("seed_big", 20, 3) + stat("research_20261130_2", 1, 3):
        append(root / "state" / "demo" / "stats.jsonl", s)
    res = tr.rotate(root, app, [], NOW)
    assert res["retired"] == ["research_20261102_1", "research_20261130_2"]  # 35 days old; measured below the bar
    assert (root / "apps" / "demo" / "recipes" / "retired" / "research_20261102_1.json").is_file()


def test_rotate_never_overwrites_an_existing_id(root):
    app = load_app(root, "demo")
    tr.rotate(root, app, [research(1)], NOW)
    first = (root / "apps" / "demo" / "recipes" / "research_20261207_1.json").read_text()
    res = tr.rotate(root, app, [{**research(1), "content": "line"}], NOW)
    assert res["added"] == [] and (root / "apps" / "demo" / "recipes" / "research_20261207_1.json").read_text() == first


def test_rotate_weight_gives_ten_percent(root):
    app = load_app(root, "demo")
    tr.rotate(root, app, [research(1), research(2), research(3)], NOW)
    rs = existing(root)
    w = [r["weight"] for r in rs if r.get("source") == "research"]
    assert w == [0.185, 0.185, 0.185]
    total = sum(r["weight"] for r in rs)
    assert abs(sum(w) / total - 0.1) < 0.005


def stat(recipe, score, n):
    return [{"post_id": f"{recipe}{i}", "recipe": recipe, "score": score} for i in range(n)]


def test_rotate_promotes_winner(root):
    app = load_app(root, "demo")
    tr.rotate(root, app, [research(1)], NOW)
    for s in stat("fact_card", 10, 3) + stat("seed_big", 20, 3) + stat("research_20261207_1", 18, 3):
        append(root / "state" / "demo" / "stats.jsonl", s)
    res = tr.rotate(root, app, [], NOW)
    assert res["promoted"] == ["research_20261207_1"]
    r = next(r for r in existing(root) if r["id"] == "research_20261207_1")
    assert r["source"] == "research-promoted" and r["weight"] == 1


def drop(recipe, slot):
    return {"event": "dropped", "recipe": recipe, "slot_id": slot, "error": "render failed: RuntimeError"}


def test_failing_needs_two_render_drops():
    ev = [drop("research_x", "s1")]
    assert tr.failing(ev, {"research_x"}) == set()
    ev += [drop("research_x", "s2"), drop("fact_card", "s1"), drop("fact_card", "s2")]
    assert tr.failing(ev, {"research_x"}) == {"research_x"}


def test_one_failed_render_on_three_platforms_counts_once():
    ev = [drop("research_x", "s1")] * 3
    assert tr.failing(ev, {"research_x"}) == set()


def test_rotate_retires_failing(root):
    app = load_app(root, "demo")
    tr.rotate(root, app, [research(1)], NOW)
    for slot in ("s1", "s2"):
        append(root / "state" / "demo" / "ledger.jsonl", {"ts": NOW.isoformat(), "event": "dropped", "slot_id": slot,
                                                          "recipe": "research_20261207_1", "error": "render failed: X"})
    assert tr.rotate(root, app, [], NOW)["retired"] == ["research_20261207_1"]


def test_gate_rejects_content_the_app_lacks(root):
    app = load_app(root, "demo")  # facts only, no copy/lines.yaml
    assert tr.gate(root, app, {"id": "x", "content": "line"}, lambda c: None) == "app has no line content"
    assert tr.gate(root, app, {"id": "x", "content": "fact"}, lambda c: None) is None
