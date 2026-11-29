"""YouTube Analytics API v2: per-video stats for our own channel. Needs the yt-analytics.readonly scope.

Errors carry the exception type and HTTP status only (the token must never reach a log)."""
from datetime import date

import requests

from engine.publishers.youtube import access_token

REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
METRICS = "views,averageViewPercentage,likes,shares,subscribersGained"
CHUNK = 50
FIELDS = {"views": ("views", int), "avp": ("averageViewPercentage", float), "likes": ("likes", int),
          "shares": ("shares", int), "subs": ("subscribersGained", int)}


class AnalyticsError(Exception):
    pass


def fetch_stats(app: dict, video_ids: list[str], start: date, end: date, *, http=requests) -> dict[str, dict]:
    """{video_id: {views, avp, likes, shares, subs}}. Ids the report doesn't have yet are left out."""
    if not video_ids:
        return {}
    out = {}
    try:
        auth = {"Authorization": f"Bearer {access_token(app, http=http)}"}
        for i in range(0, len(video_ids), CHUNK):
            r = http.request("GET", REPORTS_URL, timeout=60, headers=auth, params={
                "ids": "channel==MINE", "dimensions": "video", "filters": "video==" + ",".join(video_ids[i:i + CHUNK]),
                "startDate": start.isoformat(), "endDate": end.isoformat(), "metrics": METRICS,
                "sort": "-views", "maxResults": CHUNK})  # top-videos reports require both
            r.raise_for_status()
            body = r.json()
            names = [h["name"] for h in body.get("columnHeaders", [])]
            for row in body.get("rows") or []:
                rec = dict(zip(names, row))
                out[str(rec["video"])] = {k: cast(rec.get(col) or 0) for k, (col, cast) in FIELDS.items()}
    except Exception as e:  # noqa: BLE001 - message may embed tokens: report the type and status only
        status = getattr(getattr(e, "response", None), "status_code", None)
        raise AnalyticsError(f"analytics: {type(e).__name__}{f' {status}' if status else ''}") from None
    return out
