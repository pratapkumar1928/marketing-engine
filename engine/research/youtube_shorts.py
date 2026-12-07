"""Top recent YouTube Shorts for search terms (Data API v3, API key from a separate Google Cloud project, so
research searches never use the uploader's quota). Titles and view counts are for this run only: never commit them."""
import re
from datetime import datetime, timezone

import requests

from engine.config import secret
from engine.research import ResearchError

API = "https://www.googleapis.com/youtube/v3"
MAX_SECONDS = 60
_DUR = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def parse_duration(iso: str) -> float:
    m = _DUR.match(iso or "")
    if not m:
        return float("inf")
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return float(((d * 24 + h) * 60 + mi) * 60 + s)


def _get(http, path: str, params: dict, step: str) -> dict:
    try:
        r = http.get(f"{API}/{path}", params=params, headers={"x-goog-api-key": secret("YOUTUBE_RESEARCH_API_KEY")},
                     timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001 - message may embed the URL / key: report the type and status only
        status = getattr(getattr(e, "response", None), "status_code", None)
        raise ResearchError(f"{step} failed: {type(e).__name__}{f' {status}' if status else ''}") from None


def fetch(terms: list[str], since: datetime, *, exclude: set[str], n: int = 10, http=requests) -> list[dict]:
    after = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: list[str] = []
    for term in terms:
        res = _get(http, "search", {"part": "snippet", "type": "video", "videoDuration": "short", "order": "viewCount",
                                    "publishedAfter": after, "maxResults": 25, "relevanceLanguage": "en", "q": term},
                   "yt search")
        for item in res.get("items", []):
            vid = str((item.get("id") or {}).get("videoId") or "")
            if vid and vid not in exclude and vid not in ids:
                ids.append(vid)
    out = []
    for i in range(0, len(ids), 50):
        res = _get(http, "videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50])},
                   "yt videos")
        for v in res.get("items", []):
            secs = parse_duration((v.get("contentDetails") or {}).get("duration", ""))
            if secs <= MAX_SECONDS:
                out.append({"video_id": str(v["id"]), "url": f"https://www.youtube.com/shorts/{v['id']}",
                            "title": str((v.get("snippet") or {}).get("title", "")),
                            "views": int((v.get("statistics") or {}).get("viewCount", 0)), "duration_s": secs})
    return sorted(out, key=lambda c: c["views"], reverse=True)[:n]
