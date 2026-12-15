"""Learn from our own results: measure each published Short once at 3+ days old, keep the numbers in
state/<app>/stats.jsonl (never in the ledger)."""
from datetime import datetime
from pathlib import Path

from engine import copywriter
from engine.analytics import AnalyticsError, fetch_stats, public_views
from engine.ledger import append, read

MIN_AGE_DAYS, GIVE_UP_DAYS = 3, 7  # analytics lags a few days; after 7 a video still missing is recorded as zero
DEAD_VIEWS = 5  # missing from Analytics and at most this many public views = the feed never showed it: record now
ZERO = {"views": 0, "avp": 0.0, "likes": 0, "shares": 0, "subs": 0}


def stats_path(root: Path, slug: str) -> Path:
    return Path(root) / "state" / slug / "stats.jsonl"


def read_stats(root: Path, slug: str) -> list[dict]:
    """One entry per post_id (the first line wins: union merges can duplicate lines)."""
    seen, out = set(), []
    for s in read(stats_path(root, slug)):
        if isinstance(s, dict) and s.get("post_id") not in seen:
            seen.add(s.get("post_id"))
            out.append(s)
    return out


def measure(root: Path, app: dict, now: datetime, *, fetch=fetch_stats, public=None) -> list[dict]:
    slug = app["slug"]
    done = {s.get("post_id") for s in read_stats(root, slug)}
    pending = {}
    for e in read(Path(root) / "state" / slug / "ledger.jsonl"):
        if e.get("event") == "published" and e.get("platform") == "youtube" and e.get("post_id") not in done:
            age = (now - datetime.fromisoformat(e["ts"])).days
            if age >= MIN_AGE_DAYS:
                pending[str(e["post_id"])] = (e, age)
    if not pending:
        return []
    start = min(datetime.fromisoformat(e["ts"]) for e, _ in pending.values()).date()
    got = fetch(app, list(pending), start, now.date())  # raises AnalyticsError: nothing is written
    waiting = [v for v, (_e, age) in pending.items() if v not in got and age < GIVE_UP_DAYS]
    seen = {v: n for v, n in ((public or public_views)(waiting) if waiting else {}).items() if n <= DEAD_VIEWS}
    new = []
    for vid, (e, age) in pending.items():
        if vid not in got and age < GIVE_UP_DAYS and vid not in seen:
            continue  # not in the report yet: try again next run
        st = got.get(vid) or ({**ZERO, "views": seen[vid]} if vid in seen else ZERO)
        line = {"ts": now.isoformat(), "slot_id": e.get("slot_id"), "post_id": vid, "recipe": e.get("recipe"),
                "combo": e.get("combo"), "hook": e.get("hook", ""), "caption_text": e.get("caption_text", ""),
                "age_days": age, **st, "score": round(st["views"] * st["avp"] / 100, 2),
                **({"ingredients": e["ingredients"]} if isinstance(e.get("ingredients"), dict) else {})}
        if vid not in got:
            line["missing"] = True
            if vid in seen:
                line["public_only"] = True  # views from the public count; % watched unknown (0)
        append(stats_path(root, slug), line)
        new.append(line)
    return new


LESSON_EVERY, LESSON_MAX, WINDOW = 5, 160, 20
LESSON_SCHEMA = {"type": "object", "properties": {"lesson": {"type": "string"}}, "required": ["lesson"]}


def lessons_path(root: Path, slug: str) -> Path:
    return Path(root) / "state" / slug / "lessons.jsonl"


def _video(s: dict) -> str:
    text = f"{s.get('hook') or ''} / {s.get('caption_text') or ''}"
    return f"- score {s.get('score', 0)}: {copywriter._fence(text)}"


def _valid_lesson(text: str) -> bool:
    return (bool(text) and "\n" not in text and len(text) <= LESSON_MAX
            and not copywriter._FORMATTING.search(text) and not copywriter.has_non_latin(text))


def maybe_lesson(root: Path, app: dict, now: datetime, llm) -> str | None:
    """After every 5 new measurements, ask the LLM for one lesson. A bad reply saves nothing (retried later)."""
    slug = app["slug"]
    stats = read_stats(root, slug)
    lessons = read(lessons_path(root, slug))
    last = int(lessons[-1].get("based_on", 0)) if lessons else 0
    if len(stats) < LESSON_EVERY or len(stats) - last < LESSON_EVERY:
        return None
    ranked = sorted(stats[-WINDOW:], key=lambda s: float(s.get("score") or 0), reverse=True)
    prompt = (copywriter.PROMPTS / "lessons.md").read_text(encoding="utf-8").format_map({
        "app_name": app.get("name", slug),
        "best": "\n".join(_video(s) for s in ranked[:3]),
        "worst": "\n".join(_video(s) for s in ranked[-3:]),
        "lessons": "\n".join(f"- {x.get('text')}" for x in lessons[-5:]) or "(none yet)"})
    raw = llm(prompt, LESSON_SCHEMA).get("lesson")
    text = raw.strip() if isinstance(raw, str) else ""
    if not _valid_lesson(text):
        return None
    append(lessons_path(root, slug), {"ts": now.isoformat(), "text": text, "based_on": len(stats)})
    return text


def main(root: Path, now: datetime, llm=None) -> int:
    """Measure + maybe a lesson, per app with YouTube set up. Never fails the job: errors are logged per app."""
    import logging

    from engine.config import list_apps, load_app, load_config
    log = logging.getLogger("engine.learn")
    if llm is None:
        from engine import llm as llm_slot
        llm = llm_slot.get(load_config(root)["llm"])
    for slug in list_apps(root):
        try:
            app = load_app(root, slug)
            if "youtube" not in app:
                continue
            new = measure(root, app, now)
            lesson = maybe_lesson(root, app, now, llm)
            log.info("%s: %d measured%s", slug, len(new), f", lesson: {lesson}" if lesson else "")
        except Exception as e:  # noqa: BLE001 - analytics must never block anything; no message (may hold tokens)
            log.error("%s: learn failed: %s", slug, str(e) if isinstance(e, AnalyticsError) else type(e).__name__)
    return 0
