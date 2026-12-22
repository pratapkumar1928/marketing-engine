import json
import random
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

from engine.ledger import append, read
from engine.main import Deps, run
from engine.types import CopyRejected, PublishError, Published

ROOT = Path(__file__).parent.parent
NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 5, 8, 5, tzinfo=NY)
TAGS = ["#screentime", "#doomscrolling", "#androidapp"]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    shutil.copytree(ROOT / "recipes", tmp_path / "recipes")
    shutil.copy(ROOT / "config.yaml", tmp_path / "config.yaml")
    d = tmp_path / "apps" / "demo"
    (d / "copy").mkdir(parents=True)
    (d / "app.yaml").write_text(yaml.safe_dump({
        "name": "Demo", "timezone": "America/New_York",
        "post_times": ["08:00", "12:00", "18:00"],
        "platforms": {"instagram": {"enabled": True, "enabled_on": date(2026, 1, 1), "target": 2},
                      "facebook": {"enabled": True, "enabled_on": date(2026, 1, 1), "target": 2}}}))
    (d / "facts.yaml").write_text(yaml.safe_dump([{"id": f"f{i}", "text": f"fact {i}"} for i in range(5)]))
    (d / "copy" / "hashtags.yaml").write_text(yaml.safe_dump(TAGS))
    (d / "copy" / "keywords.yaml").write_text(yaml.safe_dump(["phone at night"]))
    (d / "copy" / "style.md").write_text("deadpan")
    return tmp_path


def ledger(root):
    return read(root / "state" / "demo" / "ledger.jsonl")


class Calls:
    def __init__(self):
        self.published, self.rendered = [], []


def fake_deps(root, calls, *, copy_fail=0, render_fail=False, publish=None):
    from engine.types import Copy
    state = {"copy_fail": copy_fail}

    def llm(prompt, schema):
        raise AssertionError("copywriter is faked in these tests")

    def render(recipe, copy, content, app, *, broll, music, clip, out):
        if render_fail:
            raise RuntimeError("check failed")
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"mp4")
        calls.rendered.append(recipe["id"])
        return Path(out)

    def default_publish(platform):
        def pub(video, caption, app, **kw):
            events = read(root / "state" / "demo" / "ledger.jsonl")
            assert events[-1]["event"] == "publishing" and events[-1]["platform"] == platform
            calls.published.append(platform)
            return Published(platform, f"{platform}-id", f"https://{platform}/x")
        return pub

    def writer(plan, recipe, app, content, llm_, recent, recent_hooks=()):
        if state["copy_fail"] > 0:
            state["copy_fail"] -= 1
            raise CopyRejected("unsupported claim: x")
        return Copy(hook="h", texts={"hook": "h", "problem": "p"}, caption=f"cap {plan.slot.slot_id}", hashtags=TAGS)

    pubs = publish or {"instagram": default_publish("instagram"), "facebook": default_publish("facebook")}
    return Deps(llm=llm, broll=lambda q, d, **kw: None, music=lambda s, out, seed, **kw: None, render=render,
                publishers=pubs, rng=random.Random(1), write_copy=writer)


def test_dry_run_default_never_calls_publish(root):
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c))
    assert c.published == [] and c.rendered
    assert {e["platform"] for e in ledger(root) if e["event"] == "dry_run"} == {"instagram", "facebook"}


def test_publishing_logged_before_publish_call(root):
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c), dry_run=False)  # fake publisher asserts the ledger order
    assert sorted(c.published) == ["facebook", "instagram"]
    assert [e["event"] for e in ledger(root) if e.get("platform") == "instagram"] == ["publishing", "published"]


def test_caption_includes_hashtags(root):
    run(root, NOW, deps=fake_deps(root, Calls()), dry_run=False)
    pub = [e for e in ledger(root) if e["event"] == "publishing"][0]
    assert pub["caption"].startswith("cap ") and pub["caption"].endswith(" ".join(TAGS))


def test_second_run_same_slot_does_not_publish(root):
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c), dry_run=False)
    run(root, NOW + timedelta(minutes=30), deps=fake_deps(root, c), dry_run=False)
    assert sorted(c.published) == ["facebook", "instagram"] and len(c.rendered) == 1


def test_stale_publishing_becomes_unknown_not_retried(root):
    p = root / "state" / "demo" / "ledger.jsonl"
    old = (NOW - timedelta(minutes=45)).astimezone(timezone.utc).isoformat()
    for plat in ("instagram", "facebook"):
        append(p, {"app": "demo", "slot_id": "2026-12-05#0", "platform": plat, "event": "publishing"})
    events = read(p)
    p.write_text("".join(__import__("json").dumps({**e, "ts": old}) + "\n" for e in events))
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c), dry_run=False)
    assert c.published == []
    assert [e["event"] for e in ledger(root) if e.get("platform") == "instagram"] == ["publishing", "unknown"]


def test_copy_rejected_drops_slot_continues(root):
    later = datetime(2026, 12, 5, 12, 5, tzinfo=NY)
    p = root / "state" / "demo" / "ledger.jsonl"
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c, copy_fail=1), dry_run=False)
    run(root, later, deps=fake_deps(root, c), dry_run=False)
    dropped = [e for e in read(p) if e["event"] == "dropped"]
    assert {e["slot_id"] for e in dropped} == {"2026-12-05#0"} and "unsupported claim" in dropped[0]["error"]
    assert {e["slot_id"] for e in read(p) if e["event"] == "published"} == {"2026-12-05#1"}


def test_render_failure_drops_slot(root):
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c, render_fail=True), dry_run=False)
    assert c.published == [] and {e["event"] for e in ledger(root)} >= {"planned", "dropped"}


def failing(platform, n, calls):
    def pub(video, caption, app, **kw):
        calls.published.append(platform)
        raise PublishError("ig publish failed: ReadTimeout; may have posted", retryable=False)
    return pub


def test_two_failures_auto_pause_platform(root):
    c = Calls()
    deps = lambda: fake_deps(root, c, publish={"instagram": failing("instagram", 0, c),
                                               "facebook": fake_deps(root, c).publishers["facebook"]})
    run(root, NOW, deps=deps(), dry_run=False)
    run(root, datetime(2026, 12, 5, 12, 5, tzinfo=NY), deps=deps(), dry_run=False)
    assert c.published.count("instagram") == 2
    run(root, datetime(2026, 12, 6, 8, 5, tzinfo=NY), deps=deps(), dry_run=False)
    assert c.published.count("instagram") == 2  # paused
    assert c.published.count("facebook") == 3


def test_resume_after_clears_pause(root):
    c = Calls()
    deps = lambda pubs=None: fake_deps(root, c, publish=pubs)
    bad = {"instagram": failing("instagram", 0, c), "facebook": fake_deps(root, c).publishers["facebook"]}
    run(root, NOW, deps=deps(bad), dry_run=False)
    run(root, datetime(2026, 12, 5, 12, 5, tzinfo=NY), deps=deps(bad), dry_run=False)
    cfg = root / "apps" / "demo" / "app.yaml"
    a = yaml.safe_load(cfg.read_text())
    a["platforms"]["instagram"]["resume_after"] = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc).isoformat()
    cfg.write_text(yaml.safe_dump(a))
    run(root, datetime(2026, 12, 6, 8, 5, tzinfo=NY), deps=deps(), dry_run=False)
    assert [e["event"] for e in ledger(root) if e.get("platform") == "instagram"][-1] == "published"


def test_pause_recomputed_between_slots_in_one_run(root):
    """Two due slots in one run: after the platform fails twice, a third slot must not try it."""
    c = Calls()
    a = yaml.safe_load((root / "apps/demo/app.yaml").read_text())
    a["post_times"] = ["08:00", "08:20", "08:40"]
    a["platforms"]["instagram"]["target"] = 3
    a["platforms"]["facebook"]["target"] = 3
    (root / "apps/demo/app.yaml").write_text(yaml.safe_dump(a))
    pubs = {"instagram": failing("instagram", 0, c), "facebook": fake_deps(root, c).publishers["facebook"]}
    run(root, datetime(2026, 12, 5, 8, 45, tzinfo=NY), deps=fake_deps(root, c, publish=pubs), dry_run=False)
    assert c.published.count("instagram") == 2 and c.published.count("facebook") == 3


def test_clip_path_outside_app_dir_dropped(root):
    d = root / "apps" / "demo"
    (d / "footage").mkdir()
    (d / "footage" / "clips.yaml").write_text(yaml.safe_dump([{"id": "evil", "file": "../../../config.yaml", "dur": 8}]))
    (d / "recipes").mkdir()
    for rid in ("fact_card", "problem_app"):  # every usable recipe is the clip one
        (d / "recipes" / f"{rid}.json").write_text((ROOT / "apps/scrollsmack/recipes/clip_remix.json").read_text()
                                                   .replace('"clip_remix"', f'"{rid}"').replace('"weight": 0', '"weight": 1'))
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c), dry_run=False)
    assert c.rendered == [] and any("outside" in e.get("error", "") for e in ledger(root) if e["event"] == "dropped")


def test_publishing_checkpoint_runs_before_publish_and_blocks_on_failure(root):
    c = Calls()
    order = []

    def checkpoint():
        events = ledger(root)
        order.append(("checkpoint", events[-1]["event"]))
        raise RuntimeError("push rejected")

    deps = fake_deps(root, c)
    deps.checkpoint = checkpoint
    run(root, NOW, deps=deps, dry_run=False)
    assert c.published == [] and order and all(ev == "publishing" for _, ev in order)
    finals = [e for e in ledger(root) if e.get("platform") == "instagram"]
    assert [e["event"] for e in finals] == ["publishing", "failed"] and "not saved" in finals[-1]["error"]


def test_exact_caption_repeat_is_seen_by_duplicate_check(root):
    seen = {}
    c = Calls()
    deps = fake_deps(root, c)
    inner = deps.write_copy

    def spy(plan, recipe, app, content, llm, recent_caps):
        seen.setdefault("recent", recent_caps)
        return inner(plan, recipe, app, content, llm, recent_caps)

    run(root, NOW, deps=deps, dry_run=False)
    deps2 = fake_deps(root, c)
    deps2.write_copy = lambda *a: (seen.update(recent=a[5]), inner(*a))[1]
    run(root, datetime(2026, 12, 5, 12, 5, tzinfo=NY), deps=deps2, dry_run=False)
    assert "cap 2026-12-05#0" in seen["recent"]  # bare caption, no hashtags appended


def test_naive_resume_after_is_treated_as_utc(root):
    c = Calls()
    cfg = root / "apps" / "demo" / "app.yaml"
    a = yaml.safe_load(cfg.read_text())
    a["platforms"]["instagram"]["resume_after"] = datetime(2026, 12, 1, 0, 0)  # naive, as YAML would give
    cfg.write_text(yaml.safe_dump(a))
    append(root / "state" / "demo" / "ledger.jsonl", {"ts": "2026-12-02T12:00:00+00:00", "app": "demo",
           "slot_id": "2026-12-02#0", "platform": "instagram", "event": "published"})
    run(root, NOW, deps=fake_deps(root, c), dry_run=False)
    assert "instagram" in c.published


def test_planner_error_drops_slot_and_later_slots_continue(root, monkeypatch):
    import engine.main as m
    real = m.plan_slot
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("empty pool")
        return real(*a, **k)

    monkeypatch.setattr(m, "plan_slot", flaky)
    a = yaml.safe_load((root / "apps/demo/app.yaml").read_text())
    a["post_times"] = ["08:00", "08:20", "08:40"]
    (root / "apps/demo/app.yaml").write_text(yaml.safe_dump(a))
    c = Calls()
    run(root, datetime(2026, 12, 5, 8, 45, tzinfo=NY), deps=fake_deps(root, c), dry_run=False)
    events = ledger(root)
    assert any(e["event"] == "dropped" and e["slot_id"] == "2026-12-05#0" for e in events)
    assert any(e["event"] == "published" and e["slot_id"] == "2026-12-05#1" for e in events)


def test_cli_now_forces_dry_run(monkeypatch):
    import engine.main as m
    seen = {}
    monkeypatch.setenv("DRY_RUN", "0")
    monkeypatch.setattr(m, "real_deps", lambda root: None)
    monkeypatch.setattr(m, "run", lambda root, now, *, deps, dry_run=None: seen.update(dry_run=dry_run) or [])
    m.main(["run", "--now", "2026-12-05T08:05:00-05:00"])
    assert seen["dry_run"] is True
    m.main(["run"])
    assert seen["dry_run"] is None  # normal runs follow DRY_RUN


def test_pause_file_stops_everything(root):
    (root / "PAUSE").write_text("")
    c = Calls()
    assert run(root, NOW, deps=fake_deps(root, c), dry_run=False) == []
    assert c.rendered == [] and ledger(root) == []


def test_nothing_due_does_nothing(root):
    c = Calls()
    run(root, datetime(2026, 12, 5, 7, 0, tzinfo=NY), deps=fake_deps(root, c), dry_run=False)
    assert c.rendered == [] and ledger(root) == []


def test_post_events_carry_hook(root):
    calls = Calls()
    run(root, NOW, deps=fake_deps(root, calls), dry_run=True)
    posts = [e for e in ledger(root) if e["event"] == "dry_run"]
    assert posts and all(e["hook"] == "h" for e in posts)


def test_run_app_skips_failing_research_recipe(root):
    import json
    beats = [{"block": "hook_text", "dur": 2.5, "bg": "broll", "text": "hook"},
             {"block": "fact", "dur": 3, "text": "content"}, {"block": "end_card", "dur": 2}]
    (root / "apps" / "demo" / "recipes").mkdir()
    (root / "apps" / "demo" / "recipes" / "research_x.json").write_text(json.dumps(
        {"id": "research_x", "content": "fact", "weight": 1000, "source": "research", "beats": beats}))
    from engine.ledger import append
    for slot in ("old#0", "old#1"):
        append(root / "state" / "demo" / "ledger.jsonl", {"ts": "2026-12-01T00:00:00+00:00", "app": "demo",
               "slot_id": slot, "platform": "instagram", "event": "dropped", "recipe": "research_x",
               "error": "render failed: RuntimeError"})
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c), dry_run=True)
    assert c.rendered and "research_x" not in c.rendered


def test_research_cli_wires_real_deps(monkeypatch):
    from engine import main as m
    from engine import trends
    seen = {}

    def fake_run(root, now, *, fetch, watch, llm, render_check_for, send, dry_run):
        seen.update(dry_run=dry_run, fetch=fetch, send=send, render_check_for=render_check_for)
        return 0
    monkeypatch.setattr(trends, "run_research", fake_run)
    monkeypatch.setattr(m, "real_deps", lambda root: "DEPS")
    assert m.main(["research", "--dry-run"]) == 0
    from engine.report import send
    from engine.research import youtube_shorts
    assert seen["dry_run"] is True and seen["fetch"] is youtube_shorts.fetch and seen["send"] is send
    assert callable(seen["render_check_for"])
    assert m.main(["research"]) == 0 and seen["dry_run"] is False


def test_cutaway_recipe_gets_a_clip_without_floor(root):
    d = root / "apps" / "demo"
    (d / "footage").mkdir()
    (d / "footage" / "ok.mp4").write_bytes(b"x")
    (d / "footage" / "clips.yaml").write_text(yaml.safe_dump([{"id": "ok", "file": "ok.mp4", "dur": 8},
                                                              {"id": "sub", "file": "sub.mp4", "dur": 8, "floor": True}]))
    (d / "recipes").mkdir()
    for f in (root / "recipes").glob("*.json"):
        f.unlink()
    (d / "recipes" / "cut.json").write_text(json.dumps({"id": "cut", "content": "fact", "weight": 1, "beats": [
        {"block": "hook_text", "dur": 2.2, "text": "hook"}, {"block": "app_clip", "dur": 1.8},
        {"block": "fact", "dur": 3.4, "text": "content"}, {"block": "end_card", "dur": 1.6}]}))
    seen = []
    deps = fake_deps(root, Calls())
    inner = deps.render
    deps.render = lambda *a, clip, **k: (seen.append(clip), inner(*a, clip=clip, **k))[1]
    run(root, NOW, deps=deps, dry_run=True)
    assert seen and all(c is not None and c.name == "ok.mp4" for c in seen)


def test_cutaway_prefers_clip_matching_roast_persona(root):
    d = root / "apps" / "demo"
    (d / "footage").mkdir()
    clips = [{"id": i, "file": f"{i}.mp4", "dur": 8} for i in ["persona_mom", "call_mom"] + [f"skit_{n}" for n in range(30)]]
    for c in clips:
        (d / "footage" / c["file"]).write_bytes(b"x")
    (d / "footage" / "clips.yaml").write_text(yaml.safe_dump(clips))
    (d / "copy" / "lines.yaml").write_text(yaml.safe_dump(
        [{"id": "mom-1", "persona": "Mom", "headline": "h", "subtitle": "s"}]))
    (d / "recipes").mkdir()
    for f in (root / "recipes").glob("*.json"):
        f.unlink()
    (d / "recipes" / "cut.json").write_text(json.dumps({"id": "cut", "content": "line", "weight": 1, "beats": [
        {"block": "hook_text", "dur": 2.2, "text": "hook"}, {"block": "app_clip", "dur": 1.8},
        {"block": "app_overlay", "dur": 3.4, "text": "content"}, {"block": "end_card", "dur": 1.6}]}))
    seen = []
    deps = fake_deps(root, Calls())
    inner = deps.render
    deps.render = lambda *a, clip, **k: (seen.append(clip.name), inner(*a, clip=clip, **k))[1]
    run(root, NOW, deps=deps, dry_run=True)
    assert seen and set(seen) <= {"persona_mom.mp4", "call_mom.mp4"}


def test_render_slot_passes_music_style_and_ending(root):
    d = root / "apps" / "demo"
    (d / "copy" / "endings.yaml").write_text(yaml.safe_dump(
        [{"id": "search_play", "text": "Search Demo on Google Play", "dur": 2.0}]))
    seen = {}
    deps = fake_deps(root, Calls())
    inner = deps.render

    def music(s, out, seed, **kw):
        seen.update(kw)

    def render(recipe, *a, **k):
        seen["end"] = recipe["beats"][-1]
        return inner(recipe, *a, **k)
    deps.music, deps.render = music, render
    run(root, NOW, deps=deps, dry_run=True)
    from engine.music.library import styles
    assert seen["style"] in styles() and seen["cut"] > 0 and seen["recent"] == []
    assert seen["end"]["dur"] == 2.0 and seen["end"]["ending"]["text"] == "Search Demo on Google Play"


def test_events_carry_ingredients(root):
    run(root, NOW, deps=fake_deps(root, Calls()), dry_run=True)
    evs = [e for e in ledger(root) if e["event"] in ("planned", "dry_run")]
    assert evs and all(isinstance(e.get("ingredients"), dict) and e["ingredients"].get("music") for e in evs)
    by_slot = {}
    for e in evs:
        by_slot.setdefault(e["slot_id"], []).append(e["ingredients"])
    assert all(all(x == v[0] for x in v) for v in by_slot.values())


def test_copywriter_gets_newest_distinct_hooks(root):
    path = root / "state" / "demo" / "ledger.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for i, h in enumerate(["a", "b", "a", "c"]):
            f.write(json.dumps({"ts": f"2020-01-0{i + 1}T00:00:00+00:00", "app": "demo", "slot_id": f"2020-01-0{i + 1}#0",
                                "platform": "instagram", "event": "failed", "hook": h}) + "\n")
    deps, seen = fake_deps(root, Calls()), []
    inner = deps.write_copy
    deps.write_copy = lambda *a: seen.append(a[6]) or inner(*a)
    run(root, NOW, deps=deps, dry_run=True)
    assert seen[0][:3] == ["c", "a", "b"]


def test_instagram_only_format_skips_other_platforms(root):
    (root / "recipes" / "ig_only.json").write_text(json.dumps({
        "id": "ig_only", "content": "fact", "weight": 0, "platform_weights": {"instagram": 1000}, "beats": [
            {"block": "fact", "dur": 6, "text": "content"}, {"block": "end_card", "dur": 2}]}))
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c), dry_run=False)
    evs = [e for e in ledger(root) if e.get("recipe") == "ig_only"]
    assert {(e["platform"], e["event"]) for e in evs if e["platform"]} == {
        ("instagram", "publishing"), ("instagram", "published"), ("facebook", "dropped")}
    assert c.published == ["instagram"]


def test_planner_gets_other_apps_stats(root, monkeypatch):
    import json
    from engine import main as m
    (root / "apps" / "other").mkdir()
    (root / "state" / "other").mkdir(parents=True)
    (root / "state" / "other" / "stats.jsonl").write_text(json.dumps({"post_id": "o1", "recipe": "fact_card"}) + "\n")
    seen = []
    real = m.plan_slot
    monkeypatch.setattr(m, "plan_slot", lambda *a, **k: seen.append(k.get("prior_stats")) or real(*a, **k))
    monkeypatch.setattr(m, "list_apps", lambda r: ["demo"])
    run(root, NOW, deps=fake_deps(root, Calls()))
    assert seen and all([s["post_id"] for s in p] == ["o1"] for p in seen)


def test_prior_read_error_never_blocks_planning(root, monkeypatch):
    from engine import main as m

    def boom(*a):
        raise OSError("disk")
    monkeypatch.setattr(m.learn, "other_apps_stats", boom)
    c = Calls()
    run(root, NOW, deps=fake_deps(root, c))
    assert c.rendered


def _broll_event(i, query, clip):
    return {"event": "published", "slot_id": f"2020-01-01#{i}", "broll": {"query": query, "clip": clip}}


def test_pick_broll_uses_the_least_recent_search_and_skips_recent_clips(tmp_path):
    from engine.main import pick_broll
    calls = []

    def fetch(q, d, *, rng, skip):
        calls.append((q, skip))
        return Path(d) / "pixabay_9_1920.mp4"
    events = [_broll_event(0, "cat", "1"), _broll_event(1, "owl", "2"), _broll_event(1, "owl", "2"), _broll_event(2, "cat", "3")]
    path, info = pick_broll(["cat", "owl", "sloth"], events, fetch, tmp_path, random.Random(0))
    assert info == {"query": "sloth", "clip": "9"} and path.name == "pixabay_9_1920.mp4"
    assert calls == [("sloth", {"1", "2", "3"})]
    pick_broll(["cat", "owl"], events, fetch, tmp_path, random.Random(0))
    assert calls[-1][0] == "owl"


def test_pick_broll_tries_other_searches_then_allows_a_repeat(tmp_path):
    from engine.main import pick_broll
    events = [_broll_event(0, "cat", "1")]
    only_owl = lambda q, d, *, rng, skip: Path("pixabay_5_1920.mp4") if q == "owl" else None
    assert pick_broll(["cat", "sloth", "owl"], events, only_owl, tmp_path, random.Random(0))[1]["query"] == "owl"
    repeat = lambda q, d, *, rng, skip: None if "1" in skip else Path("pixabay_1_1920.mp4")
    assert pick_broll(["cat"], events, repeat, tmp_path, random.Random(0))[1]["clip"] == "1"
    assert pick_broll(["cat"], events, lambda q, d, *, rng, skip: None, tmp_path, random.Random(0)) == (None, None)
    assert pick_broll([], events, repeat, tmp_path, random.Random(0)) == (None, None)


def test_post_events_record_the_broll(root):
    deps = fake_deps(root, Calls())
    deps.broll = lambda q, d, *, rng, skip: Path(d) / "pixabay_7_1920.mp4"
    run(root, NOW, deps=deps, dry_run=False)
    pub = [e for e in ledger(root) if e["event"] == "publishing"]
    assert pub and all(e["broll"] == {"query": "phone at night", "clip": "7"} for e in pub)
