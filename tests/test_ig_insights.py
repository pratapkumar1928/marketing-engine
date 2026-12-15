import logging
from datetime import date

from engine import ig_insights

APP = {"slug": "a", "meta": {"token_secret": "T", "ig_user_id_secret": "IG"},
       "platforms": {"instagram": {"enabled": True}}}
DAY = date(2026, 12, 20)  # Sunday


def pub(mid, ts, platform="instagram"):
    return {"ts": ts, "event": "published", "platform": platform, "post_id": mid, "url": f"https://ig/{mid}"}


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            err = RuntimeError(f"HTTP {self.status_code} secret-token")
            err.response = self
            raise err

    def json(self):
        return self.payload


class Http:
    def __init__(self, data):
        self.data, self.urls = data, []

    def request(self, method, url, headers=None, timeout=None, params=None, **kw):
        assert headers["Authorization"] == "OAuth tok" and method == "GET"
        self.urls.append((url, params))
        mid = url.split("/")[-2]
        if mid not in self.data:
            return Resp({}, 400)
        return Resp({"data": [{"name": k, "values": [{"value": v}]} for k, v in self.data[mid].items()]})


def m(views, reach, watch_ms, likes=0, shares=0, saved=0):
    return {"views": views, "reach": reach, "ig_reels_avg_watch_time": watch_ms, "likes": likes, "shares": shares,
            "saved": saved}


def secrets(monkeypatch):
    monkeypatch.setattr(ig_insights, "secret", lambda n: {"T": "tok", "IG": "1"}[n])


def test_week_summary_and_best_reel(monkeypatch):
    secrets(monkeypatch)
    events = [pub("r1", "2026-12-15T13:00:00+00:00"), pub("r2", "2026-12-19T23:00:00+00:00"),
              pub("old", "2026-12-10T13:00:00+00:00"), pub("yt", "2026-12-16T13:00:00+00:00", "youtube")]
    http = Http({"r1": m(300, 250, 6000, likes=4, shares=1, saved=2), "r2": m(100, 50, 3000, likes=1)})
    s = ig_insights.weekly_reels(APP, events, DAY, http=http)
    assert s == {"reels": 2, "views": 200.0, "reach": 150.0, "watch_s": 4.5, "likes": 5, "shares": 1, "saved": 2,
                 "best": ("https://ig/r1", 300)}
    assert {u.split("/")[-2] for u, _ in http.urls} == {"r1", "r2"}


def test_deleted_reel_skipped(monkeypatch):
    secrets(monkeypatch)
    s = ig_insights.weekly_reels(APP, [pub("gone", "2026-12-16T13:00:00+00:00"), pub("r1", "2026-12-16T14:00:00+00:00")],
                                 DAY, http=Http({"r1": m(10, 10, 1000)}))
    assert s["reels"] == 1 and s["views"] == 10.0


def test_no_reels_this_week(monkeypatch):
    secrets(monkeypatch)
    assert ig_insights.weekly_reels(APP, [], DAY, http=Http({}))["reels"] == 0


def test_token_failure_is_none_without_secrets(monkeypatch, caplog):
    def boom(n):
        raise KeyError(n)
    monkeypatch.setattr(ig_insights, "secret", boom)
    caplog.set_level(logging.WARNING)
    assert ig_insights.weekly_reels(APP, [pub("r1", "2026-12-16T13:00:00+00:00")], DAY, http=Http({})) is None
    assert "tok" not in caplog.text


def test_app_without_instagram_is_none():
    assert ig_insights.weekly_reels({"slug": "a"}, [], DAY) is None
