from datetime import datetime, timedelta, timezone

import pytest

from engine import learn
from engine.analytics import AnalyticsError
from engine.ledger import append

NOW = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def app(tmp_path):
    d = tmp_path / "apps" / "a"
    d.mkdir(parents=True)
    return {"slug": "a", "dir": d, "youtube": {}}


def post(root, vid, days_ago, platform="youtube", **extra):
    ts = (NOW - timedelta(days=days_ago)).isoformat()
    append(root / "state" / "a" / "ledger.jsonl",
           {"ts": ts, "app": "a", "slot_id": f"s-{vid}", "platform": platform, "recipe": "r1", "combo": f"r1:{vid}",
            "caption_text": f"cap {vid}", "hook": f"hook {vid}", "event": "published", "post_id": vid, **extra})


class Fetch:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result or {}, error, []

    def __call__(self, app, ids, start, end):
        self.calls.append((list(ids), start, end))
        if self.error:
            raise self.error
        return {i: s for i, s in self.result.items() if i in ids}


STATS = {"views": 200, "avp": 50.0, "likes": 4, "shares": 1, "subs": 2}


def test_measures_only_youtube_published_3_days_old(tmp_path, app):
    post(tmp_path, "young", 2)
    post(tmp_path, "old", 4)
    post(tmp_path, "tt", 5, platform="tiktok")
    f = Fetch({"old": STATS, "young": STATS, "tt": STATS})
    new = learn.measure(tmp_path, app, NOW, fetch=f)
    assert f.calls[0][0] == ["old"]
    assert [s["post_id"] for s in new] == ["old"]
    s = learn.read_stats(tmp_path, "a")[0]
    assert s["score"] == 100.0 and s["hook"] == "hook old" and s["recipe"] == "r1" and s["age_days"] == 4


def test_already_measured_not_refetched(tmp_path, app):
    post(tmp_path, "old", 4)
    learn.measure(tmp_path, app, NOW, fetch=Fetch({"old": STATS}))
    f = Fetch({"old": STATS})
    assert learn.measure(tmp_path, app, NOW, fetch=f) == [] and f.calls == []
    assert len(learn.read_stats(tmp_path, "a")) == 1


def test_missing_video_retried_before_7_days(tmp_path, app):
    post(tmp_path, "lag", 5)
    assert learn.measure(tmp_path, app, NOW, fetch=Fetch({})) == []
    assert learn.read_stats(tmp_path, "a") == []


def test_missing_video_zero_after_7_days(tmp_path, app):
    post(tmp_path, "gone", 8)
    learn.measure(tmp_path, app, NOW, fetch=Fetch({}))
    s = learn.read_stats(tmp_path, "a")[0]
    assert s["missing"] is True and s["views"] == 0 and s["score"] == 0


def test_fetch_error_writes_nothing(tmp_path, app):
    post(tmp_path, "old", 4)
    with pytest.raises(AnalyticsError):
        learn.measure(tmp_path, app, NOW, fetch=Fetch(error=AnalyticsError("analytics: HTTPError 403")))
    assert not learn.stats_path(tmp_path, "a").exists()


def test_duplicate_stats_lines_count_once(tmp_path, app):
    line = {"ts": NOW.isoformat(), "post_id": "x", "score": 1}
    append(learn.stats_path(tmp_path, "a"), line)
    append(learn.stats_path(tmp_path, "a"), {**line, "score": 9})
    assert learn.read_stats(tmp_path, "a") == [line]


def test_old_events_without_hook(tmp_path, app):
    append(tmp_path / "state" / "a" / "ledger.jsonl",
           {"ts": (NOW - timedelta(days=4)).isoformat(), "slot_id": "s", "platform": "youtube", "recipe": "r1",
            "combo": "r1:x", "event": "published", "post_id": "x"})
    learn.measure(tmp_path, app, NOW, fetch=Fetch({"x": STATS}))
    assert learn.read_stats(tmp_path, "a")[0]["hook"] == ""


class LessonLLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, prompt, schema):
        self.prompts.append(prompt)
        return {"lesson": self.replies.pop(0)}


def add_stats(root, n, start=0):
    for i in range(start, start + n):
        append(learn.stats_path(root, "a"), {"ts": NOW.isoformat(), "post_id": f"p{i}", "recipe": "r1",
                                              "hook": f"hook{i}", "caption_text": f"cap{i}", "score": i * 10})


def test_lesson_written_every_5_measurements(tmp_path, app):
    add_stats(tmp_path, 4)
    llm = LessonLLM("Question hooks beat list hooks", "Short hooks win")
    assert learn.maybe_lesson(tmp_path, app, NOW, llm) is None and llm.prompts == []
    add_stats(tmp_path, 1, start=4)
    assert learn.maybe_lesson(tmp_path, app, NOW, llm) == "Question hooks beat list hooks"
    assert learn.maybe_lesson(tmp_path, app, NOW, llm) is None and len(llm.prompts) == 1
    saved = learn.read(learn.lessons_path(tmp_path, "a"))
    assert [(x["text"], x["based_on"]) for x in saved] == [("Question hooks beat list hooks", 5)]


def test_lesson_prompt_has_best_and_worst(tmp_path, app):
    add_stats(tmp_path, 25)  # newest 20 = p5..p24
    append(learn.lessons_path(tmp_path, "a"), {"text": "old lesson", "based_on": 20})
    llm = LessonLLM("Shorter hooks keep viewers")
    learn.maybe_lesson(tmp_path, app, NOW, llm)
    p = llm.prompts[0]
    for i in (24, 23, 22, 5, 6, 7):
        assert f"hook{i} " in p or f"hook{i}<" in p or f"hook{i} /" in p
    assert "hook4 " not in p and "hook12 " not in p and "old lesson" in p


@pytest.mark.parametrize("bad", ["## Rule", "a <b> c", "x" * 161, "line1\nline2", "Short hооks win", "  "])
def test_bad_lesson_not_saved(tmp_path, app, bad):
    add_stats(tmp_path, 5)
    assert learn.maybe_lesson(tmp_path, app, NOW, LessonLLM(bad)) is None
    assert not learn.lessons_path(tmp_path, "a").exists()


def test_learn_main_survives_app_error(tmp_path, monkeypatch):
    for name in ("a", "b"):
        d = tmp_path / "apps" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "app.yaml").write_text("name: X\nyoutube: {}\n")
    (tmp_path / "apps" / "c").mkdir()
    (tmp_path / "apps" / "c" / "app.yaml").write_text("name: no youtube\n")
    seen = []

    def fake_measure(root, app, now, **kw):
        seen.append(app["slug"])
        if app["slug"] == "a":
            raise AnalyticsError("analytics: HTTPError 403")
        return []

    monkeypatch.setattr(learn, "measure", fake_measure)
    monkeypatch.setattr(learn, "maybe_lesson", lambda *a, **k: None)
    assert learn.main(tmp_path, NOW, llm=lambda p, s: {}) == 0
    assert seen == ["a", "b"]


def test_non_object_stats_lines_ignored(tmp_path, app):
    p = learn.stats_path(tmp_path, "a")
    p.parent.mkdir(parents=True)
    p.write_text('[]\n"x"\n7\n{"post_id": "ok", "score": 1}\n', encoding="utf-8")
    assert learn.read_stats(tmp_path, "a") == [{"post_id": "ok", "score": 1}]


@pytest.fixture(autouse=True)
def no_public_calls(monkeypatch):
    monkeypatch.setattr(learn, "public_views", lambda ids: {})  # tests never reach the Data API


def test_zero_view_video_recorded_at_3_days_from_public_count(tmp_path, app):
    post(tmp_path, "dead", 3)
    post(tmp_path, "lagging", 3)
    new = learn.measure(tmp_path, app, NOW, fetch=Fetch(), public=lambda ids: {"dead": 2, "lagging": 80})
    assert [(s["post_id"], s["views"], s["score"], s.get("public_only")) for s in new] == [("dead", 2, 0.0, True)]


def test_public_count_unavailable_keeps_waiting(tmp_path, app):
    post(tmp_path, "v", 3)
    assert learn.measure(tmp_path, app, NOW, fetch=Fetch(), public=lambda ids: {}) == []


def test_measure_copies_ingredients(tmp_path, app):
    post(tmp_path, "new", 4, ingredients={"music": "lofi"})
    post(tmp_path, "old", 4)
    new = {s["post_id"]: s for s in learn.measure(tmp_path, app, NOW, fetch=Fetch({"new": STATS, "old": STATS}))}
    assert new["new"]["ingredients"] == {"music": "lofi"} and "ingredients" not in new["old"]


BIG = {"views": 900, "avp": 80.0, "likes": 9, "shares": 2, "subs": 3}


def stat_line(root, vid, at=None, views=10, days_ago=0, **kw):
    line = {"ts": (NOW - timedelta(days=days_ago)).isoformat(), "post_id": vid, "recipe": "r1", "views": views,
            "avp": 50.0, "score": views / 2, **({"at": at} if at else {}), **kw}
    append(learn.stats_path(root, "a"), line)
    return line


def test_remeasured_at_7_days_and_newest_wins(tmp_path, app):
    post(tmp_path, "v", 8)
    stat_line(tmp_path, "v", at=3, days_ago=5)
    new = learn.measure(tmp_path, app, NOW, fetch=Fetch({"v": BIG}))
    assert [(s["post_id"], s["at"], s["views"]) for s in new] == [("v", 7, 900)]
    assert learn.read_stats(tmp_path, "a")[0]["views"] == 900
    assert learn.read_stats(tmp_path, "a", first=True)[0]["views"] == 10


def test_remeasured_at_28_days_once(tmp_path, app):
    post(tmp_path, "v", 29)
    stat_line(tmp_path, "v", at=3, days_ago=26)
    stat_line(tmp_path, "v", at=7, days_ago=22)
    assert [s["at"] for s in learn.measure(tmp_path, app, NOW, fetch=Fetch({"v": BIG}))] == [28]
    f = Fetch({"v": BIG})
    assert learn.measure(tmp_path, app, NOW, fetch=f) == [] and f.calls == []


def test_old_line_without_at_counts_as_3_days(tmp_path, app):
    post(tmp_path, "v", 8)
    stat_line(tmp_path, "v", days_ago=5, age_days=3)
    assert [s["at"] for s in learn.measure(tmp_path, app, NOW, fetch=Fetch({"v": BIG}))] == [7]


def test_late_first_measurement_records_only_the_highest_stage(tmp_path, app):
    post(tmp_path, "v", 30)
    new = learn.measure(tmp_path, app, NOW, fetch=Fetch({"v": BIG}))
    assert [s["at"] for s in new] == [28]
    assert learn.measure(tmp_path, app, NOW, fetch=Fetch({"v": BIG})) == []


def test_remeasure_missing_from_analytics_records_zero_without_waiting(tmp_path, app):
    post(tmp_path, "v", 8)
    stat_line(tmp_path, "v", at=3, views=0, days_ago=5)
    new = learn.measure(tmp_path, app, NOW, fetch=Fetch({}))
    assert [(s["at"], s["views"], s.get("missing")) for s in new] == [(7, 0, True)]


def test_lessons_count_videos_not_measurements(tmp_path, app):
    for i in range(5):
        stat_line(tmp_path, f"p{i}", at=3)
        stat_line(tmp_path, f"p{i}", at=7)
    assert len(learn.read_stats(tmp_path, "a")) == 5


def test_other_apps_stats_excludes_self(tmp_path):
    import json
    for slug, vid in (("a", "x1"), ("b", "y1"), ("c", None)):
        (tmp_path / "apps" / slug).mkdir(parents=True)
        if vid:
            d = tmp_path / "state" / slug
            d.mkdir(parents=True)
            (d / "stats.jsonl").write_text(json.dumps({"post_id": vid, "views": 1}) + "\n")
    assert [s["post_id"] for s in learn.other_apps_stats(tmp_path, "a")] == ["y1"]
    assert learn.other_apps_stats(tmp_path / "nowhere", "a") == []
