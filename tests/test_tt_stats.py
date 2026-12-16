from datetime import date, datetime, timedelta, timezone

from engine import tt_stats

DAY = date(2026, 12, 20)  # Sunday
NOW = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)
APP = {"slug": "a", "dir": "apps/a", "tiktok": {"token_key_secret": "K"}, "platforms": {"tiktok": {"enabled": True}}}


def ts(y, mo, d, h=17):
    return int(datetime(y, mo, d, h, tzinfo=timezone.utc).timestamp())


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload


class Http:
    def __init__(self, *pages, status=200):
        self.pages, self.status, self.calls = list(pages), status, []

    def post(self, url, params=None, headers=None, json=None, timeout=None):
        assert headers["Authorization"] == "Bearer acc" and "view_count" in params["fields"]
        self.calls.append(json)
        return Resp(self.pages.pop(0), self.status)


def vid(i, created, views, likes=0, comments=0, shares=0):
    return {"id": str(i), "create_time": created, "view_count": views, "like_count": likes,
            "comment_count": comments, "share_count": shares, "share_url": f"https://tt/{i}"}


def page(videos, more=False, cursor=None):
    return {"data": {"videos": videos, "has_more": more, "cursor": cursor}, "error": {"code": "ok"}}


def setup(monkeypatch, expires=NOW + timedelta(hours=5)):
    monkeypatch.setattr(tt_stats, "secret", lambda n: "key")
    monkeypatch.setattr(tt_stats, "load_token", lambda p, k: {"access_token": "acc", "refresh_token": "r",
                                                               "access_expires_at": expires.isoformat()})


def test_week_totals_and_best(monkeypatch):
    setup(monkeypatch)
    http = Http(page([vid(1, ts(2026, 12, 19), 100, likes=3, shares=1), vid(2, ts(2026, 12, 15), 20, comments=2)],
                     more=True, cursor=5),
                page([vid(3, ts(2026, 12, 13), 999)]))  # posted before the window: not counted
    s = tt_stats.weekly_videos(APP, DAY, http=http, now=lambda: NOW)
    assert s == {"videos": 2, "views": 60.0, "likes": 3, "comments": 2, "shares": 1, "best": ("https://tt/1", 100)}
    assert http.calls[1]["cursor"] == 5


def test_expired_token_is_never_refreshed(monkeypatch):
    setup(monkeypatch, expires=NOW + timedelta(minutes=5))
    http = Http()
    assert tt_stats.weekly_videos(APP, DAY, http=http, now=lambda: NOW) is None and http.calls == []


def test_api_error_is_unavailable(monkeypatch):
    setup(monkeypatch)
    http = Http({"error": {"code": "scope_not_authorized"}}, status=401)
    assert tt_stats.weekly_videos(APP, DAY, http=http, now=lambda: NOW) is None


def test_disabled_platform_is_none():
    assert tt_stats.weekly_videos({"slug": "a"}, DAY) is None
