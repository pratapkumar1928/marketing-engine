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
