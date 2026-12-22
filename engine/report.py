"""Daily Telegram summary. Notification only: no buttons, nothing waits on a reply."""
import logging
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from engine.config import list_apps, load_app, secret
from engine.ig_insights import weekly_reels
from engine.tt_stats import weekly_videos
from engine.ingredients import NAMES, WINDOW_DAYS, stand_in, value_of
from engine.installs import weekly_installs
from engine.ledger import read
from engine.planner import DEAD_WINDOW_DAYS, dead_recipes
from engine.reviewer import text as review_text

log = logging.getLogger(__name__)
LIMIT = 4096
TZ = ZoneInfo("America/New_York")
TIME_DAYS = 28


def _on_day(e, day: date) -> bool:
    try:
        return datetime.fromisoformat(e["ts"]).astimezone(TZ).date() == day
    except (KeyError, TypeError, ValueError):
        return False


def _local_day(e) -> date:
    try:
        return datetime.fromisoformat(e["ts"]).astimezone(TZ).date()
    except (KeyError, TypeError, ValueError):
        return date.min


def _score(s) -> float:
    try:
        return float(s.get("score") or 0)
    except (TypeError, ValueError):
        return -1.0  # a malformed line never wins and never breaks the report


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0  # a malformed line never breaks the report


def _ranked(groups: dict[str, list[dict]]) -> str:
    """'a 2 videos, avg 100 | b 1, avg 10': options best first by average stand-in score."""
    avg = {k: sum(stand_in(s) for s in v) / len(v) for k, v in groups.items()}
    order = sorted(groups, key=lambda k: -avg[k])
    return " | ".join(f"{k} {len(groups[k])}{' videos' if i == 0 else ''}, avg {avg[k]:.0f}" for i, k in enumerate(order))


def _ingredient_lines(recent: list[dict], post_times: dict[str, datetime], day: date) -> list[str]:
    out = []
    for name in NAMES:
        groups: dict[str, list[dict]] = {}
        for s in recent:
            v = value_of(s, name)
            if v:
                groups.setdefault(v, []).append(s)
        if groups:
            out.append(f"  {name}: {_ranked(groups)}")
    times: dict[str, list[dict]] = {}
    for s in recent:
        t = post_times.get(str(s.get("post_id")))
        if t and t.date() >= day - timedelta(days=TIME_DAYS):
            times.setdefault(t.strftime("%H:%M"), []).append(s)
    if times:
        out.append(f"  posting time: {_ranked(times)}")
    return out


def _weekly(week: list[dict], lessons: list, recent: list[dict], post_times: dict[str, datetime]) -> list[str]:
    by: dict[str, list[dict]] = {}
    for s in week:
        by.setdefault(str(s.get("recipe")), []).append(s)
    out = ["  This week by format (YouTube, measured at 3 days):"]
    for r, rows in sorted(by.items(), key=lambda kv: -sum(_score(s) for s in kv[1]) / len(kv[1])):
        views = sum(_num(s.get("views")) for s in rows) / len(rows)
        avp = sum(_num(s.get("avp")) for s in rows) / len(rows)
        out.append(f"    {r}: {len(rows)} videos, avg {views:.0f} views, {avp:.0f}% watched")
    lesson = next((x.get("text") for x in reversed(lessons) if isinstance(x, dict) and x.get("text")), None)
    if lesson:
        out.append(f"  Latest lesson: {lesson}")
    day = max(_local_day(s) for s in week)
    return out + _ingredient_lines(recent, post_times, day)


def _post_times(events: list) -> dict[str, datetime]:
    """post_id -> local time of its YouTube publish (posting time is reported, never acted on)."""
    out = {}
    for e in events:
        if isinstance(e, dict) and e.get("event") == "published" and e.get("platform") == "youtube":
            try:
                out[str(e["post_id"])] = datetime.fromisoformat(e["ts"]).astimezone(TZ)
            except (KeyError, TypeError, ValueError):
                continue
    return out


def _instagram(ig: dict | None) -> list[str]:
    """Reels posted in the last 7 days, numbers so far (read live on Sundays; report only)."""
    if ig is None:
        return ["  instagram: unavailable"]
    if not ig.get("reels"):
        return ["  instagram: no reels this week"]
    out = [f"  instagram: {ig['reels']} reels this week, avg {ig['views']:.0f} views, {ig['reach']:.0f} reach, "
           f"{ig['watch_s']:.1f} s watched; {ig['likes']} likes, {ig['shares']} shares, {ig['saved']} saves"]
    if ig.get("best"):
        out.append(f"  best reel: {ig['best'][0]} ({ig['best'][1]} views)")
    return out


def _tiktok(tt: dict | None) -> list[str]:
    """Our public TikTok videos posted in the last 7 days, numbers so far (read live on Sundays; report only)."""
    if tt is None:
        return ["  tiktok: unavailable"]
    if not tt.get("videos"):
        return ["  tiktok: no videos this week"]
    out = [f"  tiktok: {tt['videos']} videos this week, avg {tt['views']:.0f} views; "
           f"{tt['likes']} likes, {tt['comments']} comments, {tt['shares']} shares"]
    if tt.get("best"):
        out.append(f"  best tiktok: {tt['best'][0]} ({tt['best'][1]} views)")
    return out


def build_report(per_app: dict[str, dict], day: date) -> str:
    """per_app: {slug: {"events": [...], "paused": {platform, ...}}}

    Warnings and counts always come first and are never dropped for space; post links are the
    lowest priority and are trimmed (with a count) when the message would pass Telegram's limit.
    """
    lines, links = [f"Marketing engine, {day.isoformat()}"], []
    for slug, data in per_app.items():
        today = [e for e in data.get("events", []) if isinstance(e, dict) and _on_day(e, day)]
        section = []
        if data.get("paused"):
            section.append(f"  AUTO-PAUSED: {', '.join(sorted(data['paused']))} (set resume_after in app.yaml)")
        for e in today:
            p, s, err, kind = e.get("platform", "?"), e.get("slot_id", "?"), e.get("error", ""), e.get("event")
            if kind == "unknown":
                section.append(f"  ! CHECK MANUALLY {p} {s}: may or may not have posted")
            elif kind == "failed":
                section.append(f"  x failed {p} {s}: {err}")
            elif kind == "dropped":
                section.append(f"  - dropped {p} {s}: {err}")
        seen = {e.get("slot_id"): e["review"] for e in today
                if e.get("event") in ("publishing", "dry_run") and isinstance(e.get("review"), list)}
        if seen:
            section.append(f"  reviewer: {len(seen)} watched, {sum(not r for r in seen.values())} fine")
            section += [f"  reviewer {s}: {review_text(r)}" for s, r in seen.items() if r]
        posted = Counter(e.get("platform", "?") for e in today if e.get("event") == "published")
        dry = Counter(e.get("platform", "?") for e in today if e.get("event") == "dry_run")
        for p in sorted(set(posted) | set(dry)):
            bits = [f"{posted[p]} posted"] if posted[p] else []
            bits += [f"{dry[p]} dry-run"] if dry[p] else []
            section.insert(0, f"  {p}: {', '.join(bits)}")
        stats = [s for s in data.get("stats", []) if isinstance(s, dict)]
        end = datetime.combine(day, datetime.max.time(), TZ)
        for r, views in sorted(dead_recipes(stats, end).items()):
            section.append(f"  FORMAT PAUSED: {r} (last 3 videos: {', '.join(map(str, views))} views). "
                           f"Retried automatically once these are {DEAD_WINDOW_DAYS} days old")
        first = [s for s in data.get("first_stats", stats) if isinstance(s, dict)]  # 3-day lines: no re-measured repeats
        week = [s for s in first if day - timedelta(days=6) <= _local_day(s) <= day]
        if day.weekday() == 6 and "installs" in data:  # Sunday: the real goal, next to the stand-in score
            inst = data["installs"]
            section.append(f"  installs: {inst[0]} this week (prev {inst[1]})" if inst else "  installs: unavailable")
        if day.weekday() == 6 and "instagram" in data:
            section += _instagram(data["instagram"])
        if day.weekday() == 6 and "tiktok" in data:
            section += _tiktok(data["tiktok"])
        if day.weekday() == 6 and week:  # Sunday: what the engine learned this week
            recent = [s for s in stats if day - timedelta(days=WINDOW_DAYS) <= _local_day(s) <= day]
            section += _weekly(week, data.get("lessons", []), recent, _post_times(data.get("events", [])))
        if week:
            b = max(week, key=_score)
            section.append(f"  best this week: https://www.youtube.com/shorts/{b.get('post_id')} "
                           f"({b.get('views', 0)} views, {b.get('avp', 0)}% watched)")
        lines += [f"\n{slug}"] + (section or ["  nothing today"])
        links += [f"  + {slug} {e.get('platform', '?')} {e.get('url', '')}" for e in today if e.get("event") == "published"]
    text = "\n".join(lines)
    if len(text) > LIMIT:
        return text[: LIMIT - 20] + "\n...(truncated)"
    if not links:
        return text
    body = text
    text += "\n\nPosts"
    for i, link in enumerate(links):
        note = f"\n  ({len(links) - i} post links omitted)"
        last = i == len(links) - 1
        if len(text) + 1 + len(link) + (0 if last else len(note)) > LIMIT:
            if i == 0:  # not even one link fits: drop the header too
                text = body
            text += note
            break
        text += "\n" + link
    return text[:LIMIT]  # hard ceiling: warnings above are never displaced by links


def send(text: str, *, http=requests) -> None:
    try:
        r = http.post(f"https://api.telegram.org/bot{secret('TELEGRAM_BOT_TOKEN')}/sendMessage",
                      json={"chat_id": secret("TELEGRAM_CHAT_ID"), "text": text, "disable_web_page_preview": True},
                      timeout=30)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001 - the token is in the URL path: never echo the message
        raise RuntimeError(f"telegram send failed: {type(e).__name__}") from None


def default_day(now: datetime) -> date:
    """The cron fires 04:30 UTC: 23:30 EST or 00:30 EDT. An hour back is always the day being reported."""
    return (now.astimezone(TZ) - timedelta(hours=1)).date()


def main(root, day_iso: str | None) -> int:
    from engine import learn
    from engine.main import ledger_path, paused_platforms
    day = date.fromisoformat(day_iso) if day_iso else default_day(datetime.now(TZ))
    per_app = {}
    for slug in list_apps(root):
        app = load_app(root, slug)
        events = read(ledger_path(root, slug))
        per_app[slug] = {"events": events, "paused": paused_platforms(app, events),
                         "stats": learn.read_stats(root, slug), "first_stats": learn.read_stats(root, slug, first=True),
                         "lessons": read(learn.lessons_path(root, slug))}
        if day.weekday() == 6 and (app.get("platforms") or {}).get("instagram", {}).get("enabled"):
            per_app[slug]["instagram"] = weekly_reels(app, events, day)
        if day.weekday() == 6 and (app.get("platforms") or {}).get("tiktok", {}).get("enabled"):
            per_app[slug]["tiktok"] = weekly_videos(app, day)
        if day.weekday() == 6 and app.get("play_reports"):
            per_app[slug]["installs"] = weekly_installs(app, day)
    text = build_report(per_app, day)
    print(text)
    send(text)
    return 0
