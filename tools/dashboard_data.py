"""Collect the marketing numbers for the private dashboard page into cache/dashboard_<app>.json (git-ignored).
Usage: python tools/dashboard_data.py <app> [--installs N|youtube=N,instagram=N,tiktok=N,other=N --installs-date YYYY-MM-DD]
Spec: docs/superpowers/specs/2026-12-16-dashboard-design.md. Only named number/text fields are copied; never a token."""
import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import requests  # noqa: E402

from engine.config import REPO_ROOT, load_app, secret  # noqa: E402
from engine.copywriter import normalize  # noqa: E402
from engine.learn import read_stats  # noqa: E402
from engine.ledger import read  # noqa: E402
from engine.publishers.meta_http import GRAPH, call  # noqa: E402
from engine.publishers.tiktok import load_token, token_path  # noqa: E402
from engine.tt_stats import FIELDS, _videos  # noqa: E402

TZ = ZoneInfo("America/New_York")
KINDS = ("persona", "hook_type", "music", "ending")
IG_METRICS = "views,reach,likes,comments,shares,saved,ig_reels_avg_watch_time"
WARN_DAYS = 14
NAMES = {"youtube": "YouTube", "instagram": "Instagram", "tiktok": "TikTok"}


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
                    "posted": _day(e.get("ts") or s.get("ts")) if (e.get("ts") or s.get("ts")) else None, "views": int(s.get("views") or 0),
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
        if not cand:
            continue
        prefix = min(len(text), len(cand)) >= 20 and (text.startswith(cand) or cand.startswith(text))
        r = 1.0 if prefix else SequenceMatcher(None, text, cand).ratio()
        if r > best_r:
            best, best_r = e, r
    return (best.get("recipe", "unknown"), best.get("hook", "")) if best and best_r >= 0.8 else ("unmatched", "")


def summarize(videos: list[dict]) -> dict:
    by_p, daily, fmts = defaultdict(list), defaultdict(int), defaultdict(list)
    for x in videos:
        by_p[x["platform"]].append(x)
        if x["posted"]:
            daily[(x["posted"], x["platform"])] += x["views"]
        fmts[(x["format"], x["platform"])].append(x["views"])
    platforms = {p: {"videos": len(vs), "views": _sum([x["views"] for x in vs]), "avg_views": _avg([x["views"] for x in vs]),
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


def _health(status, as_of, note="", expires=None) -> dict:
    return {"status": status, "as_of": as_of, "note": note, "expires": expires}


def instagram_videos(app: dict, events: list[dict], *, http, now: datetime) -> tuple[list[dict], dict]:
    today = now.astimezone(TZ).date().isoformat()
    try:
        tok = secret(app["meta"]["token_secret"])
        expires = None
        try:  # the token's data-access lapse date (re-mint before it)
            d = call(http, "GET", f"{GRAPH}/debug_token", token=tok, creates_post=False, step="debug token",
                     params={"input_token": tok})
            ts = (d.get("data") or {}).get("data_access_expires_at")
            expires = _day(int(ts)) if ts else None
        except Exception:  # noqa: BLE001 - expiry is optional
            pass
        out, pubs = [], list(_published(events, "instagram").values())
        for e in pubs:
            try:
                body = call(http, "GET", f"{GRAPH}/{e['post_id']}/insights", token=tok, creates_post=False,
                            step="ig insights", params={"metric": IG_METRICS})
            except Exception:  # noqa: BLE001 - a deleted (or briefly refused) Reel is skipped, and counted
                continue
            m = {x["name"]: x["values"][0]["value"] for x in body.get("data", []) if x.get("values")}
            watch = m.get("ig_reels_avg_watch_time")
            out.append({"platform": "instagram", "format": e.get("recipe", "unknown"), "hook": e.get("hook", ""),
                        "posted": _day(e["ts"]), "views": int(m.get("views") or 0), "likes": int(m.get("likes") or 0),
                        "comments": int(m.get("comments") or 0), "shares": int(m.get("shares") or 0),
                        "watch": round(watch / 1000, 1) if watch is not None else None, "url": e.get("url", "")})
        if pubs and not out:
            raise RuntimeError("no Reel insights readable")
        skipped = len(pubs) - len(out)
    except Exception as e:  # noqa: BLE001 - messages may hold tokens: type only
        return [], _health("failed", today, f"Instagram read failed: {type(e).__name__}")
    note = f"{skipped} of {len(pubs)} Reels unreadable (deleted, or refused for now)" if skipped else ""
    return out, _health("ok", today, note, expires)


def tiktok_videos(app: dict, events: list[dict], *, http, now: datetime) -> tuple[list[dict], dict]:
    """Never refreshes the token (rotating refresh tokens; only run.yml may refresh and push)."""
    today = now.astimezone(TZ).date().isoformat()
    try:
        tok = load_token(token_path(app), secret(app["tiktok"]["token_key_secret"]))
        if datetime.fromisoformat(tok["access_expires_at"]) - now <= timedelta(minutes=10):
            return [], _health("failed", today, "TikTok login expired (renews on the next posting run)")
        vids = _videos(tok["access_token"], now - timedelta(days=90), http, FIELDS + ",video_description")
    except Exception as e:  # noqa: BLE001
        return [], _health("failed", today, f"TikTok read failed: {type(e).__name__}")
    out = []
    for v in vids:
        if not str(v.get("create_time", "")).isdigit():  # malformed item: skip it, keep the rest
            continue
        fmt, hook = match_format(v.get("video_description", ""), events)
        out.append({"platform": "tiktok", "format": fmt, "hook": hook, "posted": _day(int(v["create_time"])),
                    "views": int(v.get("view_count") or 0), "likes": int(v.get("like_count") or 0),
                    "comments": int(v.get("comment_count") or 0), "shares": int(v.get("share_count") or 0),
                    "watch": None, "url": str(v.get("share_url", "")).split("?")[0]})
    return out, _health("ok", today)


def youtube_health(stats: list[dict], now: datetime) -> dict:
    newest = max((datetime.fromisoformat(s["ts"]) for s in stats if s.get("ts")), default=None)
    if newest is None:
        return _health("failed", now.astimezone(TZ).date().isoformat(), "no YouTube measurements yet")
    day = newest.astimezone(TZ).date().isoformat()
    if now - newest > timedelta(days=2):
        return _health("stale", day, f"no new YouTube measurements since {day}")
    return _health("ok", day)


def collect(root: Path, slug: str, *, http, now: datetime, installs: tuple[dict, str] | None) -> dict:
    root = Path(root)
    app = load_app(root, slug)
    events = [e for e in read(root / "state" / slug / "ledger.jsonl") if isinstance(e, dict)]
    stats = read_stats(root, slug)
    prev_path = root / "cache" / f"dashboard_{slug}.json"
    try:
        prev = json.loads(prev_path.read_text(encoding="utf-8")) if prev_path.exists() else {}
    except ValueError:  # half-written or corrupt: start fresh rather than fail every run
        prev = {}
    on = {p for p, c in (app.get("platforms") or {}).items() if c.get("enabled")}

    videos, sources = youtube_videos(stats, events), {"youtube": youtube_health(stats, now)}
    for p, fn in (("instagram", instagram_videos), ("tiktok", tiktok_videos)):
        if p not in on:
            continue
        vids, h = fn(app, events, http=http, now=now)
        old = (prev.get("sources") or {}).get(p)
        if h["status"] != "ok" and old and old.get("status") in ("ok", "stale"):  # keep the last good numbers, dated
            vids = [x for x in prev.get("videos", []) if x.get("platform") == p]
            h = {**h, "status": "stale", "as_of": old.get("as_of"), "expires": h.get("expires") or old.get("expires")}
        videos += vids
        sources[p] = h

    warnings = []
    today = now.astimezone(TZ).date().isoformat()
    soon = (now + timedelta(days=WARN_DAYS)).astimezone(TZ).date().isoformat()
    for p, h in sources.items():
        if h["status"] != "ok":
            warnings.append(f"{NAMES[p]}: {h['note'] or h['status']} (numbers as of {h['as_of']})")
        elif h.get("note"):
            warnings.append(f"{NAMES[p]}: {h['note']}")
        if h.get("expires") and h["expires"] < today:
            warnings.append(f"{NAMES[p]} login expired {h['expires']}: re-mint now")
        elif h.get("expires") and h["expires"] <= soon:
            warnings.append(f"{NAMES[p]} login expires {h['expires']}: re-mint before then")
    inst = {**installs[0], "as_of": installs[1]} if installs else prev.get("installs")
    return {"generated_at": now.isoformat(timespec="minutes"), "app": slug, "app_name": app.get("name", slug),
            "sources": sources,
            "warnings": warnings, "videos": videos, **summarize(videos), "ingredients": ingredients(stats),
            "installs": inst}


INSTALL_KEYS = ("youtube", "instagram", "tiktok", "other")  # the dashboard's platforms + untagged


def parse_installs(text: str) -> dict:
    """"31" -> {"total": 31}; "youtube=1,other=3" -> {"total": 4, "by_platform": {...}} (read from Play Console)."""
    text = text.strip()
    if "=" not in text:
        if not text.isdigit():
            raise ValueError("installs must be a whole number or platform=N pairs")
        return {"total": int(text)}
    by = {}
    for part in text.split(","):
        k, _, v = part.strip().partition("=")
        if k not in INSTALL_KEYS or k in by or not v.isdigit():
            raise ValueError(f"bad installs entry {part!r}: use {', '.join(INSTALL_KEYS)} = whole numbers")
        by[k] = int(v)
    return {"total": sum(by.values()), "by_platform": by}


def render_page(data: dict) -> str:
    """tools/dashboard.html with the data embedded; every "<" escaped so no value can end or nest the script tag."""
    blob = json.dumps(data).replace("<", "\\u003c")
    return (Path(__file__).with_name("dashboard.html")).read_text(encoding="utf-8").replace("__DATA__", blob)


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("app")
    ap.add_argument("--installs", help='total ("31") or per platform ("youtube=1,instagram=0,tiktok=0,other=3")')
    ap.add_argument("--installs-date")
    a = ap.parse_args(argv)
    if (a.installs is None) != (a.installs_date is None):
        ap.error("--installs and --installs-date go together")
    try:
        inst = parse_installs(a.installs) if a.installs is not None else None
    except ValueError as e:
        ap.error(str(e))
    data = collect(REPO_ROOT, a.app, http=requests, now=datetime.now(timezone.utc),
                   installs=(inst, a.installs_date) if inst is not None else None)
    out = REPO_ROOT / "cache" / f"dashboard_{a.app}.json"
    out.parent.mkdir(exist_ok=True)
    write_atomic(out, json.dumps(data, indent=1))
    page = out.with_suffix(".html")
    write_atomic(page, render_page(data))
    print(out)
    print(page)
    for w in data["warnings"]:
        print("WARNING:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
