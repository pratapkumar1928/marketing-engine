"""Instagram Reel insights for the Sunday report: Reels published in the last 7 days, read live (nothing stored).
Needs instagram_manage_insights on the Page token. Report only: not used by the learning (yet).
Any failure -> None (the report says "unavailable"); errors are logged by type only (tokens must never leak)."""
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from engine.config import secret
from engine.publishers.meta_http import GRAPH, call

log = logging.getLogger(__name__)
TZ = ZoneInfo("America/New_York")
METRICS = "views,reach,likes,shares,saved,ig_reels_avg_watch_time"


def _this_week(events: list, day: date) -> list[dict]:
    out = []
    for e in events:
        if not (isinstance(e, dict) and e.get("event") == "published" and e.get("platform") == "instagram"):
            continue
        try:
            d = datetime.fromisoformat(e["ts"]).astimezone(TZ).date()
        except (KeyError, TypeError, ValueError):
            continue
        if day - timedelta(days=6) <= d <= day and e.get("post_id"):
            out.append(e)
    return out


def weekly_reels(app: dict, events: list, day: date, *, http=requests) -> dict | None:
    """{reels, views, reach, watch_s (averages), likes, shares, saved (sums), best: (url, views) | None}."""
    if not (app.get("meta") and (app.get("platforms") or {}).get("instagram", {}).get("enabled")):
        return None
    try:
        tok = secret(app["meta"]["token_secret"])
        rows = []
        for e in _this_week(events, day):
            try:
                body = call(http, "GET", f"{GRAPH}/{e['post_id']}/insights", token=tok, creates_post=False,
                            step="ig insights", params={"metric": METRICS})
            except Exception:  # noqa: BLE001 - a deleted Reel (or one Meta won't report) is skipped
                continue
            vals = {m["name"]: m["values"][0]["value"] for m in body.get("data", []) if m.get("values")}
            rows.append((e, vals))
    except Exception as e:  # noqa: BLE001 - messages may hold tokens: type only
        log.warning("%s: instagram insights unavailable: %s", app.get("slug"), type(e).__name__)
        return None
    n = len(rows)

    def total(k):
        return sum(float(v.get(k) or 0) for _e, v in rows)
    best = max(rows, key=lambda r: float(r[1].get("views") or 0), default=None)
    return {"reels": n, "views": total("views") / n if n else 0.0, "reach": total("reach") / n if n else 0.0,
            "watch_s": total("ig_reels_avg_watch_time") / n / 1000 if n else 0.0,
            "likes": int(total("likes")), "shares": int(total("shares")), "saved": int(total("saved")),
            "best": (best[0].get("url"), int(best[1].get("views") or 0)) if best else None}
