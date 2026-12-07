import json
from datetime import date, datetime, timedelta, timezone

from engine import trends

NOW = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)


def bd(fmt="text_over_broll", hook="you said one more video", vid="v1"):
    return {"video_id": vid, "url": f"https://www.youtube.com/shorts/{vid}", "hook_text": hook,
            "hook_pattern": "callout + time", "first_frame": "phone in bed", "idea": "late night scrolling",
            "payoff_at_s": 4.0, "length_s": 9.0, "beats": [{"kind": "text", "dur_s": 2.0, "text_style": "big"}],
            "format": fmt}


def cand(vid):
    return {"video_id": vid, "url": f"https://www.youtube.com/shorts/{vid}", "title": "secret title",
            "views": 123456, "duration_s": 20.0}


def test_analyse_skips_failing_video():
    def watch(url, prompt, schema):
        if url.endswith("bad"):
            raise RuntimeError("gemini call failed: HTTPError")
        return {k: v for k, v in bd().items() if k not in ("video_id", "url")}
    out = trends.analyse([cand("good"), cand("bad")], watch)
    assert [b["video_id"] for b in out] == ["good"] and out[0]["url"].endswith("good")


def test_analyse_skips_incomplete_reply():
    out = trends.analyse([cand("v1")], lambda u, p, s: {"format": "x"})
    assert out == []


def test_saved_file_has_no_title_views_or_hook_text(tmp_path):
    b = {**bd(), "title": "secret title", "views": 123456}
    p = trends.save_breakdowns(tmp_path, "app", date(2026, 12, 7), [b])
    assert p == tmp_path / "research" / "app" / "2026-12-07.json"
    text = p.read_text(encoding="utf-8")
    assert "secret title" not in text and "123456" not in text and "you said one more video" not in text
    assert json.loads(text)[0]["video_id"] == "v1"


def test_hook_texts_pruned_after_30_days(tmp_path):
    p = tmp_path / "state" / "app" / "research_hooks.json"
    p.parent.mkdir(parents=True)
    old = (NOW - timedelta(days=31)).isoformat()
    p.write_text(json.dumps([{"ts": old, "video_id": "old", "hook_text": "ancient hook"}]))
    trends.save_hook_texts(tmp_path, "app", NOW, [bd(hook="fresh hook")])
    assert trends.load_hook_texts(tmp_path, "app") == ["fresh hook"]


def test_load_hook_texts_missing_or_corrupt_is_empty(tmp_path):
    assert trends.load_hook_texts(tmp_path, "app") == []
    p = tmp_path / "state" / "app" / "research_hooks.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    assert trends.load_hook_texts(tmp_path, "app") == []


def test_seen_ids_reads_previous_weeks(tmp_path):
    trends.save_breakdowns(tmp_path, "app", date(2026, 11, 30), [bd(vid="a")])
    trends.save_breakdowns(tmp_path, "app", date(2026, 12, 7), [bd(vid="b")])
    assert trends.seen_ids(tmp_path, "app") == {"a", "b"}
