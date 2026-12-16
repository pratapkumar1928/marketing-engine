"""Collect the marketing numbers for the private dashboard page into cache/dashboard_<app>.json (git-ignored).
Usage: python tools/dashboard_data.py <app> [--installs N --installs-date YYYY-MM-DD]
Spec: docs/superpowers/specs/2026-12-16-dashboard-design.md. Only named number/text fields are copied; never a token."""
import sys
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.copywriter import normalize  # noqa: E402

TZ = ZoneInfo("America/New_York")
KINDS = ("persona", "hook_type", "music", "ending")


def _day(ts) -> str:
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, TZ).date().isoformat()
    return datetime.fromisoformat(ts).astimezone(TZ).date().isoformat()


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _sum(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) if xs else None


def _published(events, platform):
    return {e["post_id"]: e for e in events
            if e.get("event") == "published" and e.get("platform") == platform and e.get("post_id")}


def youtube_videos(stats: list[dict], events: list[dict]) -> list[dict]:
    """stats: newest line per video. Measured videos only (unmeasured ones have no numbers yet)."""
    newest = {}
    for s in stats:  # keep the highest stage per post_id even if not pre-reduced
        cur = newest.get(s.get("post_id"))
        if cur is None or s.get("at", 0) > cur.get("at", 0):
            newest[s.get("post_id")] = s
    pub = _published(events, "youtube")
    out = []
    for pid, s in newest.items():
        e = pub.get(pid, {})
        out.append({"platform": "youtube", "format": s.get("recipe") or e.get("recipe", "unknown"),
                    "hook": s.get("hook") or e.get("hook", ""),
                    "posted": _day(e.get("ts") or s.get("ts")), "views": int(s.get("views") or 0),
                    "likes": int(s.get("likes") or 0), "comments": None, "shares": int(s.get("shares") or 0),
                    "watch": s.get("avp"), "url": e.get("url") or f"https://youtube.com/shorts/{pid}"})
    return out


def match_format(caption: str, events: list[dict]) -> tuple[str, str]:
    """TikTok drafts are posted by hand: match by caption text against our published captions."""
    text = normalize(caption or "")[:120].strip()
    if not text:
        return ("unmatched", "")
    best, best_r = None, 0.0
    for e in events:
        ct = e.get("caption_text")
        if e.get("event") != "published" or not ct:
            continue
        cand = normalize(ct)[:120].strip()
        r = 1.0 if text.startswith(cand) or cand.startswith(text) else SequenceMatcher(None, text, cand).ratio()
        if r > best_r:
            best, best_r = e, r
    return (best.get("recipe", "unknown"), best.get("hook", "")) if best and best_r >= 0.8 else ("unmatched", "")


def summarize(videos: list[dict]) -> dict:
    by_p, daily, fmts = defaultdict(list), defaultdict(int), defaultdict(list)
    for x in videos:
        by_p[x["platform"]].append(x)
        daily[(x["posted"], x["platform"])] += x["views"]
        fmts[(x["format"], x["platform"])].append(x["views"])
    platforms = {p: {"videos": len(vs), "avg_views": _avg([x["views"] for x in vs]),
                     "likes": _sum([x["likes"] for x in vs]), "comments": _sum([x["comments"] for x in vs]),
                     "shares": _sum([x["shares"] for x in vs]), "avg_watch": _avg([x["watch"] for x in vs])}
                 for p, vs in by_p.items()}
    return {"platforms": platforms,
            "daily": [{"date": d, "platform": p, "views": n} for (d, p), n in sorted(daily.items())],
            "formats": [{"format": f, "platform": p, "videos": len(vs), "avg_views": _avg(vs)}
                        for (f, p), vs in sorted(fmts.items())],
            "top": sorted(videos, key=lambda x: x["views"], reverse=True)[:10]}


def ingredients(stats: list[dict]) -> list[dict]:
    """YouTube only: avg views per persona / hook type / music / ending."""
    groups = defaultdict(list)
    for s in stats:
        for k in KINDS:
            opt = (s.get("ingredients") or {}).get(k)
            if opt:
                groups[(k, opt)].append(int(s.get("views") or 0))
    return [{"kind": k, "option": o, "videos": len(vs), "avg_views": _avg(vs)} for (k, o), vs in sorted(groups.items())]
