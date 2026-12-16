from datetime import date

import pytest
import requests

from engine.report import build_report, send

TOKEN = "123456:telegram-secret"
DAY = date(2026, 12, 5)


def ev(event, platform="instagram", slot="2026-12-05#0", ts="2026-12-05T08:05:00-05:00", **kw):
    return {"ts": ts, "app": "scrollsmack", "slot_id": slot, "platform": platform, "event": event, **kw}


def test_report_counts_and_flags_unknown():
    events = [ev("published", url="https://ig/1"), ev("published", "facebook", url="https://fb/1"),
              ev("dropped", slot="2026-12-05#1", error="unsupported claim: x"),
              ev("failed", "facebook", slot="2026-12-05#2", error="fb finish failed: HTTPError 500"),
              ev("unknown", slot="2026-12-05#3"),
              ev("published", ts="2026-12-04T20:00:00-05:00", url="https://ig/old")]
    text = build_report({"scrollsmack": {"events": events, "paused": {"facebook"}}}, DAY)
    assert "scrollsmack" in text and "instagram: 1 posted" in text and "facebook: 1 posted" in text
    assert "https://ig/1" in text and "https://ig/old" not in text
    assert "unsupported claim" in text and "HTTPError 500" in text
    assert "CHECK MANUALLY" in text and "AUTO-PAUSED: facebook" in text


def test_report_dry_run_counted():
    text = build_report({"a": {"events": [ev("dry_run")], "paused": set()}}, DAY)
    assert "instagram: 1 dry-run" in text


def test_report_truncates_to_4096():
    events = [ev("dropped", slot=f"2026-12-05#{i}", error="x" * 300) for i in range(40)]
    assert len(build_report({"a": {"events": events, "paused": set()}}, DAY)) <= 4096


def test_warnings_survive_truncation():
    events = [ev("published", slot=f"2026-12-05#{i}", url="https://ig/" + "x" * 200) for i in range(40)]
    events += [ev("unknown", slot="2026-12-05#99")]
    text = build_report({"a": {"events": events, "paused": {"facebook"}}}, DAY)
    assert len(text) <= 4096 and "CHECK MANUALLY" in text and "AUTO-PAUSED" in text and "omitted" in text


def test_never_over_limit_near_boundary():
    base = build_report({"a": {"events": [ev("dropped", error="")], "paused": set()}}, DAY)
    for pad in range(4096 - len(base) - 30, 4096 - len(base) + 5):
        events = [ev("dropped", error="e" * max(pad, 0)), ev("published", url="https://ig/1"),
                  ev("published", url="https://ig/2")]
        assert len(build_report({"a": {"events": events, "paused": set()}}, DAY)) <= 4096, pad


def test_malformed_events_do_not_break_report():
    events = [{"ts": None}, {"event": "published"}, {"ts": "nonsense", "event": "failed"},
              ev("published", url="https://ig/1"), "not a dict"]
    text = build_report({"a": {"events": events, "paused": set()}}, DAY)
    assert "instagram: 1 posted" in text


def test_default_day_covers_cron_in_winter_and_summer():
    from datetime import datetime, timezone

    from engine.report import default_day
    assert default_day(datetime(2026, 12, 6, 4, 30, tzinfo=timezone.utc)) == date(2026, 12, 5)  # 23:30 EST
    assert default_day(datetime(2027, 7, 6, 4, 30, tzinfo=timezone.utc)) == date(2027, 7, 5)  # 00:30 EDT


class FakeHTTP:
    def __init__(self, exc=None):
        self.exc, self.calls = exc, []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        if self.exc:
            raise self.exc

        class R:
            def raise_for_status(self):
                pass
        return R()


@pytest.fixture(autouse=True)
def tg(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")


def test_send_posts_to_chat():
    http = FakeHTTP()
    send("hello", http=http)
    url, kw = http.calls[0]
    assert url.endswith("/sendMessage") and kw["json"] == {"chat_id": "42", "text": "hello",
                                                            "disable_web_page_preview": True}


def test_send_error_hides_token():
    with pytest.raises(RuntimeError) as e:
        send("x", http=FakeHTTP(exc=requests.ConnectionError(f"https://api.telegram.org/bot{TOKEN}/sendMessage")))
    assert TOKEN not in str(e.value) and e.value.__suppress_context__


def stat(vid, score, ts="2026-12-04T15:00:00+00:00"):
    return {"ts": ts, "post_id": vid, "views": 300, "avp": 41.5, "score": score}


def test_report_best_this_week():
    stats = [stat("aaa", 50), stat("bbb", 90), stat("old", 999, ts="2026-11-20T15:00:00+00:00"), stat("junk", "abc"), "x"]
    text = build_report({"a": {"events": [ev("dry_run")], "paused": set(), "stats": stats}}, DAY)
    assert "best this week: https://www.youtube.com/shorts/bbb (300 views, 41.5% watched)" in text
    assert "old" not in text


def test_report_no_stats_no_line():
    text = build_report({"a": {"events": [ev("dry_run")], "paused": set()}}, DAY)
    assert "best this week" not in text


def test_report_flags_paused_format_and_weekly_summary_on_sunday():
    def s(recipe, views, ts="2026-12-05T15:00:00+00:00"):
        return {"ts": ts, "post_id": f"{recipe}{views}", "recipe": recipe, "views": views, "avp": 50.0,
                "score": views / 2 if isinstance(views, int) else views}
    stats = [s("clip", 0), s("clip", 2), s("clip", 1), s("roast", 120), s("roast", 80), s("fact", "junk")]
    lessons = [{"text": "old"}, {"text": "Hooks about ignoring limits win."}]
    sat = build_report({"a": {"events": [], "paused": set(), "stats": stats, "lessons": lessons}}, DAY)
    assert "FORMAT PAUSED: clip (last 3 videos: 0, 1, 2 views)" in sat and "This week by format" not in sat
    sun = build_report({"a": {"events": [], "paused": set(), "stats": stats, "lessons": lessons}}, date(2026, 12, 6))
    assert "roast: 2 videos, avg 100 views, 50% watched" in sun and "clip: 3 videos, avg 1 views" in sun
    assert sun.index("roast:") < sun.index("clip:") and "Latest lesson: Hooks about ignoring limits win." in sun


def test_sunday_report_ingredient_and_time_lines():
    def s(vid, music, views):
        return {"ts": "2026-12-05T15:00:00+00:00", "post_id": vid, "recipe": "roast", "views": views, "avp": 100.0,
                "score": views, "ingredients": {"music": music}}
    stats = [s("a", "lofi", 100), s("b", "lofi", 100), s("c", "trap", 10)]
    events = [ev("published", platform="youtube", post_id=v, ts=t) for v, t in
              (("a", "2026-12-03T08:00:00-05:00"), ("b", "2026-12-04T08:00:00-05:00"), ("c", "2026-12-04T20:30:00-05:00"))]
    data = {"a": {"events": events, "paused": set(), "stats": stats, "lessons": []}}
    sun = build_report(data, date(2026, 12, 6))
    assert "  music: lofi 2 videos, avg 100 | trap 1, avg 10" in sun
    times = next(line for line in sun.splitlines() if line.startswith("  posting time:"))
    assert times.index("08:00") < times.index("20:30")
    sat = build_report(data, DAY)
    assert "  music:" not in sat and "posting time" not in sat


def test_report_installs_line_on_sundays():
    base = {"events": [], "paused": set(), "stats": [], "lessons": []}
    assert "  installs: 41 this week (prev 33)" in build_report({"a": {**base, "installs": (41, 33)}}, date(2026, 12, 6))
    assert "  installs: unavailable" in build_report({"a": {**base, "installs": None}}, date(2026, 12, 6))
    assert "installs" not in build_report({"a": {**base, "installs": (41, 33)}}, DAY)


def test_no_installs_line_for_app_without_play_reports(monkeypatch, tmp_path):
    from engine import report
    monkeypatch.setattr(report, "list_apps", lambda root: ["a"])
    monkeypatch.setattr(report, "load_app", lambda root, slug: {"slug": "a", "dir": tmp_path})
    monkeypatch.setattr(report, "send", lambda text: None)
    monkeypatch.setattr(report, "weekly_installs", lambda app, day: (_ for _ in ()).throw(AssertionError("called")))
    out = []
    monkeypatch.setattr("builtins.print", lambda t: out.append(t))
    report.main(tmp_path, "2026-12-06")
    assert "installs" not in out[0]


def test_posting_time_window_uses_publish_date():
    def s(vid, views):  # measured recently, but published long ago
        return {"ts": "2026-12-05T15:00:00+00:00", "post_id": vid, "recipe": "r", "views": views, "avp": 100.0,
                "score": views, "ingredients": {"music": "lofi"}}
    events = [ev("published", platform="youtube", post_id="old", ts="2026-10-20T08:00:00-04:00"),
              ev("published", platform="youtube", post_id="new", ts="2026-12-03T20:30:00-05:00")]
    sun = build_report({"a": {"events": events, "paused": set(), "stats": [s("old", 50), s("new", 40)],
                              "lessons": []}}, date(2026, 12, 6))
    times = next(line for line in sun.splitlines() if line.startswith("  posting time:"))
    assert "20:30" in times and "08:00" not in times


def test_weekly_section_uses_first_measurements():
    old3 = {"ts": "2026-11-12T15:00:00+00:00", "post_id": "old", "recipe": "roast", "views": 50, "avp": 50.0,
            "score": 25, "at": 3}
    old28 = {**old3, "ts": "2026-12-05T15:00:00+00:00", "views": 999, "score": 999, "at": 28}
    new3 = {**old3, "ts": "2026-12-05T15:00:00+00:00", "post_id": "new", "views": 80, "score": 40}
    data = {"events": [], "paused": set(), "stats": [old28, new3], "first_stats": [old3, new3], "lessons": []}
    sun = build_report({"a": data}, date(2026, 12, 6))
    assert "roast: 1 videos, avg 80 views" in sun and "shorts/new" in sun and "shorts/old" not in sun


def test_sunday_report_instagram_lines():
    base = {"events": [], "paused": set(), "stats": [], "lessons": []}
    ig = {"reels": 2, "views": 200.0, "reach": 150.0, "watch_s": 4.5, "likes": 5, "shares": 1, "saved": 2,
          "best": ("https://ig/r1", 300)}
    sun = build_report({"a": {**base, "instagram": ig}}, date(2026, 12, 6))
    assert ("  instagram: 2 reels this week, avg 200 views, 150 reach, 4.5 s watched; "
            "5 likes, 1 shares, 2 saves") in sun
    assert "  best reel: https://ig/r1 (300 views)" in sun
    assert "  instagram: unavailable" in build_report({"a": {**base, "instagram": None}}, date(2026, 12, 6))
    assert "  instagram: no reels this week" in build_report(
        {"a": {**base, "instagram": {**ig, "reels": 0, "best": None}}}, date(2026, 12, 6))
    assert "reels this week" not in build_report({"a": {**base, "instagram": ig}}, DAY)


def test_sunday_report_tiktok_lines():
    base = {"events": [], "paused": set(), "stats": [], "lessons": []}
    tt = {"videos": 3, "views": 40.0, "likes": 4, "comments": 1, "shares": 0, "best": ("https://tt/1", 102)}
    sun = build_report({"a": {**base, "tiktok": tt}}, date(2026, 12, 6))
    assert "  tiktok: 3 videos this week, avg 40 views; 4 likes, 1 comments, 0 shares" in sun
    assert "  best tiktok: https://tt/1 (102 views)" in sun
    assert "  tiktok: unavailable" in build_report({"a": {**base, "tiktok": None}}, date(2026, 12, 6))
