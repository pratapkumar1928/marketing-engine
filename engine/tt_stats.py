"""TikTok numbers for the Sunday report: our public videos posted in the last 7 days, read live (nothing stored).
Uses scope video.list (added 2026-12-16). Report only: not used by the learning.
Never refreshes the token: TikTok refresh tokens rotate and report.yml can't push the new one, so a refresh here
would break posting. An access token that has expired (or expires within 10 min) -> None ("unavailable").
Any failure -> None; errors are logged by type only (tokens must never leak)."""
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from engine.config import secret
from engine.publishers.tiktok import load_token, token_path

log = logging.getLogger(__name__)
TZ = ZoneInfo("America/New_York")
URL = "https://open.tiktokapis.com/v2/video/list/"
FIELDS = "id,create_time,view_count,like_count,comment_count,share_count,share_url"
MAX_PAGES = 5  # 100 videos: far more than a week of posts


def _videos(tok: str, since: datetime, http, fields: str = FIELDS) -> list[dict]:
    out, cursor = [], None
    for _ in range(MAX_PAGES):
        r = http.post(URL, params={"fields": fields}, timeout=30,
                      headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                      json={"max_count": 20, **({"cursor": cursor} if cursor else {})})
        body = r.json()
        if r.status_code >= 400 or (body.get("error") or {}).get("code") not in (None, "ok"):
            raise RuntimeError(f"video.list {r.status_code}")
        data = body.get("data") or {}
        page = data.get("videos") or []
        out += page
        # newest first: stop once a page reaches past the window
        if not data.get("has_more") or not page or min(int(v["create_time"]) for v in page) < since.timestamp():
            break
        cursor = data.get("cursor")
    return out


def weekly_videos(app: dict, day: date, *, http=requests, now=lambda: datetime.now(timezone.utc)) -> dict | None:
    """{videos, views (average), likes, comments, shares (sums), best: (url, views) | None}."""
    if not (app.get("tiktok") and (app.get("platforms") or {}).get("tiktok", {}).get("enabled")):
        return None
    try:
        tok = load_token(token_path(app), secret(app["tiktok"]["token_key_secret"]))
        if datetime.fromisoformat(tok["access_expires_at"]) - now() <= timedelta(minutes=10):
            log.warning("%s: tiktok stats unavailable: access token expired (not refreshed here)", app.get("slug"))
            return None
        start = datetime.combine(day - timedelta(days=6), datetime.min.time(), TZ)
        end = start + timedelta(days=7)
        vids = [v for v in _videos(tok["access_token"], start, http)
                if start.timestamp() <= int(v.get("create_time", 0)) < end.timestamp()]
    except Exception as e:  # noqa: BLE001 - messages may hold tokens: type only
        log.warning("%s: tiktok stats unavailable: %s", app.get("slug"), type(e).__name__)
        return None
    n = len(vids)

    def total(k):
        return sum(int(v.get(k) or 0) for v in vids)
    best = max(vids, key=lambda v: int(v.get("view_count") or 0), default=None)
    return {"videos": n, "views": total("view_count") / n if n else 0.0, "likes": total("like_count"),
            "comments": total("comment_count"), "shares": total("share_count"),
            "best": (best.get("share_url"), int(best.get("view_count") or 0)) if best else None}
