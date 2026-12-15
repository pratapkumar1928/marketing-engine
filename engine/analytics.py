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


def public_views(video_ids: list[str], *, http=requests) -> dict[str, int]:
    """{video_id: public view count} from the Data API (research key; our own videos). Analytics leaves a video
    with no views out of its report, so this is how a 0-view Short is seen at 3 days instead of 7.
    Any error -> {} (callers then just wait for Analytics)."""
    from engine.config import secret
    out = {}
    try:
        key = secret("YOUTUBE_RESEARCH_API_KEY")
        for i in range(0, len(video_ids), CHUNK):
            r = http.request("GET", "https://www.googleapis.com/youtube/v3/videos", timeout=30,
                             headers={"x-goog-api-key": key},
                             params={"part": "statistics", "id": ",".join(video_ids[i:i + CHUNK])})
            r.raise_for_status()
            for item in r.json().get("items") or []:
                out[str(item["id"])] = int((item.get("statistics") or {}).get("viewCount") or 0)
    except Exception:  # noqa: BLE001 - the key may be in the error: say nothing, fall back to waiting
        return {}
    return out
