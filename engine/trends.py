"""Weekly trend research: top niche Shorts -> breakdowns -> hook/idea bank, research recipes, format gaps.

What may be committed (YouTube API policy: titles / view counts not stored > 30 days): research/<app>/<date>.json
holds video ids + Gemini's abstract fields only. The short hook_text lives in state/<app>/research_hooks.json,
pruned to 30 days, for the copywriter's originality gate."""
import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from engine.copywriter import PROMPTS

log = logging.getLogger(__name__)
MAPPABLE = {"text_over_broll", "app_demo", "overlay_reveal", "fact_list"}
HOOK_TTL = timedelta(days=30)
BREAKDOWN_SCHEMA = {
    "type": "object",
    "properties": {
        "hook_text": {"type": "string"}, "hook_pattern": {"type": "string"}, "first_frame": {"type": "string"},
        "idea": {"type": "string"}, "payoff_at_s": {"type": "number"}, "length_s": {"type": "number"},
        "beats": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string"}, "dur_s": {"type": "number"}, "text_style": {"type": "string"}},
            "required": ["kind", "dur_s", "text_style"]}},
        "format": {"type": "string"},
    },
    "required": ["hook_text", "hook_pattern", "first_frame", "idea", "payoff_at_s", "length_s", "beats", "format"],
}
_KEPT = ["hook_pattern", "first_frame", "idea", "payoff_at_s", "length_s", "beats", "format"]


def _check(b) -> None:
    """A breakdown later code can rely on, or ValueError (that video is skipped, the rest of the week isn't)."""
    if not isinstance(b, dict) or any(k not in b for k in BREAKDOWN_SCHEMA["required"]):
        raise ValueError("incomplete breakdown")
    beats = b["beats"]
    if not isinstance(beats, list) or not all(
            isinstance(x, dict) and isinstance(x.get("kind"), str) and isinstance(x.get("dur_s"), (int, float))
            and not isinstance(x.get("dur_s"), bool) for x in beats):
        raise ValueError("malformed beats")


def analyse(candidates: list[dict], watch) -> list[dict]:
    """Gemini breaks each video down. A video that errors or comes back incomplete is skipped."""
    prompt = (PROMPTS / "video_breakdown.md").read_text(encoding="utf-8").format_map(
        {"mappable": ", ".join(sorted(MAPPABLE))})
    out = []
    for c in candidates:
        try:
            # Gemini's documented YouTube input is the watch URL (the /shorts/ link stays for people)
            b = watch(f"https://www.youtube.com/watch?v={c['video_id']}", prompt, BREAKDOWN_SCHEMA)
            _check(b)
        except Exception as e:  # noqa: BLE001 - one video must not stop the week
            log.warning("breakdown %s skipped: %s", c["video_id"], type(e).__name__)
            continue
        out.append({**b, **{k: str(b[k])[:120] for k in ("hook_text", "hook_pattern", "first_frame", "idea")},
                    "format": str(b["format"]).strip().lower(), "video_id": c["video_id"], "url": c["url"]})
    return out


def research_dir(root: Path, slug: str) -> Path:
    return Path(root) / "research" / slug


def seen_ids(root: Path, slug: str) -> set[str]:
    ids = set()
    for f in sorted(research_dir(root, slug).glob("*.json")):
        try:
            ids |= {str(b["video_id"]) for b in json.loads(f.read_text(encoding="utf-8"))}
        except (ValueError, KeyError, TypeError) as e:
            log.warning("research file %s unreadable: %s", f.name, type(e).__name__)
    return ids


def save_breakdowns(root: Path, slug: str, day: date, breakdowns: list[dict]) -> Path:
    p = research_dir(root, slug) / f"{day.isoformat()}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"video_id": b["video_id"], "url": b["url"], **{k: b[k] for k in _KEPT}} for b in breakdowns]
    if p.is_file():  # a second run the same day adds to the file: earlier ids must stay "seen"
        try:
            new_ids = {r["video_id"] for r in rows}
            rows = [r for r in json.loads(p.read_text(encoding="utf-8")) if r.get("video_id") not in new_ids] + rows
        except (ValueError, AttributeError, TypeError):
            pass
    p.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def _hooks_path(root: Path, slug: str) -> Path:
    return Path(root) / "state" / slug / "research_hooks.json"


def _fresh(h, now: datetime) -> bool:
    try:
        ts = datetime.fromisoformat(h["ts"])
        return bool(h.get("hook_text")) and now - ts <= HOOK_TTL
    except (KeyError, TypeError, ValueError):  # no ts, naive ts, junk: drop the entry, never block the run
        return False


def _read_hooks(root: Path, slug: str, now: datetime | None = None) -> list[dict]:
    """Entries younger than 30 days. Corrupt files or entries are dropped, never raised."""
    try:
        data = json.loads(_hooks_path(root, slug).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    now = now or datetime.now(timezone.utc)
    return [h for h in data if isinstance(h, dict) and _fresh(h, now)] if isinstance(data, list) else []


def save_hook_texts(root: Path, slug: str, now: datetime, breakdowns: list[dict]) -> None:
    keep = _read_hooks(root, slug, now)
    keep += [{"ts": now.isoformat(), "video_id": b["video_id"], "hook_text": b["hook_text"]} for b in breakdowns]
    p = _hooks_path(root, slug)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(keep, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def load_hook_texts(root: Path, slug: str) -> list[str]:
    return [str(h["hook_text"]) for h in _read_hooks(root, slug)]


BANK_MAX = {"patterns": 12, "ideas": 8}
BANK_SCHEMA = {"type": "object", "properties": {"patterns": {"type": "array", "items": {"type": "string"}},
                                                "ideas": {"type": "array", "items": {"type": "string"}}},
               "required": ["patterns", "ideas"]}


def build_bank(breakdowns: list[dict], llm) -> dict:
    """Condense the week into abstract hook patterns + ideas. Style guidance for the copywriter, never facts."""
    from engine.copywriter import _fence, valid_trend_entry
    videos = "\n".join("- " + _fence(f"hook: {b['hook_text']} | pattern: {b['hook_pattern']} | idea: {b['idea']} | "
                                     f"opens on: {b['first_frame']}") for b in breakdowns)
    prompt = (PROMPTS / "trend_bank.md").read_text(encoding="utf-8").format_map({"videos": videos, **BANK_MAX})
    try:
        raw = llm(prompt, BANK_SCHEMA)
    except Exception as e:  # noqa: BLE001 - no bank this week; the copywriter keeps last week's
        log.warning("hook bank failed: %s", type(e).__name__)
        raw = {}
    bank = {}
    for key, cap in BANK_MAX.items():
        items = raw.get(key) if isinstance(raw, dict) else None
        items = items if isinstance(items, list) else []
        bank[key] = [t.strip() for t in items if isinstance(t, str) and valid_trend_entry(t.strip())][:cap]
    return bank


def save_bank(root: Path, slug: str, now: datetime, bank: dict) -> None:
    p = Path(root) / "state" / slug / "hooks.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"ts": now.isoformat(), **bank}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


GAP_MIN, WINDOW_DAYS, MSG_LIMIT = 3, 14, 4000


def gaps(breakdowns: list[dict]) -> list[dict]:
    """Formats we can't render yet that keep showing up: for Pratap to pick a block to build by hand."""
    by: dict[str, list[str]] = {}
    for b in breakdowns:
        if b["format"] not in MAPPABLE:
            by.setdefault(b["format"], []).append(b["url"])
    out = [{"format": f, "count": len(u), "examples": u[:3]} for f, u in by.items() if len(u) >= GAP_MIN]
    return sorted(out, key=lambda g: g["count"], reverse=True)


def message(slug: str, n_videos: int, bank: dict, recipe_result: dict, dropped: list[str], gap_list: list[dict],
            *, dry_run: bool) -> str:
    parts = [f"Trend research: {slug}", f"Videos analysed: {n_videos}"]
    if dry_run:
        parts.insert(0, "DRY RUN")
    if bank.get("patterns"):
        parts.append("Top hook patterns:\n" + "\n".join(f"- {p}" for p in bank["patterns"][:3]))
    for key, label in (("added", "Recipes added"), ("promoted", "Promoted"), ("retired", "Retired"),
                       ("no_room", "Passed but no free place (max 3 active)")):
        if recipe_result.get(key):
            parts.append(f"{label}: " + ", ".join(recipe_result[key]))
    if gap_list:
        parts.append("Formats we can't make yet:\n" + "\n".join(
            f"- {g['format']} ({g['count']} videos): " + " ".join(g["examples"]) for g in gap_list))
    if dropped:
        parts.append("Dropped:\n" + "\n".join(f"- {d[:200]}" for d in dropped))
    return "\n\n".join(parts)[:MSG_LIMIT]


def run_research(root: Path, now: datetime, *, fetch, watch, llm, render_check_for, send, dry_run: bool) -> int:
    """Weekly, per app. Never raises: an app's failure is reported and the next app runs."""
    from engine.config import keywords, list_apps, load_app
    from engine.recipes import load_recipes
    from engine.research import ResearchError
    from engine import trend_recipes as tr
    head = "DRY RUN\n\n" if dry_run else ""
    for slug in list_apps(root):
        try:
            app = load_app(root, slug)
            terms = keywords(app, "research")
            if not terms:
                continue
            try:
                cands = fetch(terms, now - timedelta(days=WINDOW_DAYS), exclude=seen_ids(root, slug))
            except ResearchError as e:
                send(f"{head}Trend research: {slug}\n\nSearch failed: {e}")
                continue
            breakdowns = analyse(cands, watch) if cands else []
            if not breakdowns:
                send(f"{head}Trend research: {slug}\n\nno new videos to analyse this week "
                     f"({len(cands)} found, 0 analysed)")
                continue
            bank = build_bank(breakdowns, llm)
            proposals, dropped = tr.propose(breakdowns, load_recipes(root, app), llm, now.date())
            check, passed = render_check_for(app), []
            for c in proposals:
                reason = tr.gate(root, app, c, check)
                (dropped.append(f"{c['id']}: {reason}") if reason else passed.append(c))
            result = {"added": [c["id"] for c in passed], "retired": [], "promoted": []}
            if not dry_run:
                save_breakdowns(root, slug, now.date(), breakdowns)
                save_hook_texts(root, slug, now, breakdowns)
                if bank["patterns"] or bank["ideas"]:  # an empty week keeps last week's bank
                    save_bank(root, slug, now, bank)
                result = tr.rotate(root, app, passed, now)
            send(message(slug, len(breakdowns), bank, result, dropped, gaps(breakdowns), dry_run=dry_run))
        except Exception as e:  # noqa: BLE001 - one app must not stop the others; type only (may hold secrets)
            log.error("research %s failed: %s", slug, type(e).__name__)
            try:
                send(f"{head}Trend research: {slug}\n\nfailed: {type(e).__name__}")
            except Exception:  # noqa: BLE001
                pass
    return 0
