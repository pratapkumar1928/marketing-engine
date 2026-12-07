"""Weekly trend research: top niche Shorts -> breakdowns -> hook/idea bank, research recipes, format gaps.

What may be committed (YouTube API policy: titles / view counts not stored > 30 days): research/<app>/<date>.json
holds video ids + Gemini's abstract fields only. The short hook_text lives in state/<app>/research_hooks.json,
pruned to 30 days, for the copywriter's originality gate."""
import json
import logging
from datetime import date, datetime, timedelta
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


def analyse(candidates: list[dict], watch) -> list[dict]:
    """Gemini breaks each video down. A video that errors or comes back incomplete is skipped."""
    prompt = (PROMPTS / "video_breakdown.md").read_text(encoding="utf-8").format_map(
        {"mappable": ", ".join(sorted(MAPPABLE))})
    out = []
    for c in candidates:
        try:
            b = watch(c["url"], prompt, BREAKDOWN_SCHEMA)
            if not isinstance(b, dict) or any(k not in b for k in BREAKDOWN_SCHEMA["required"]):
                raise ValueError("incomplete breakdown")
        except Exception as e:  # noqa: BLE001 - one video must not stop the week
            log.warning("breakdown %s skipped: %s", c["video_id"], type(e).__name__)
            continue
        out.append({**b, "hook_text": str(b["hook_text"])[:120], "format": str(b["format"]).strip().lower(),
                    "video_id": c["video_id"], "url": c["url"]})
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
    p.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def _hooks_path(root: Path, slug: str) -> Path:
    return Path(root) / "state" / slug / "research_hooks.json"


def _read_hooks(root: Path, slug: str) -> list[dict]:
    try:
        data = json.loads(_hooks_path(root, slug).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [h for h in data if isinstance(h, dict) and h.get("hook_text")] if isinstance(data, list) else []


def save_hook_texts(root: Path, slug: str, now: datetime, breakdowns: list[dict]) -> None:
    keep = [h for h in _read_hooks(root, slug) if now - datetime.fromisoformat(h["ts"]) <= HOOK_TTL]
    keep += [{"ts": now.isoformat(), "video_id": b["video_id"], "hook_text": b["hook_text"]} for b in breakdowns]
    p = _hooks_path(root, slug)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(keep, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def load_hook_texts(root: Path, slug: str) -> list[str]:
    return [str(h["hook_text"]) for h in _read_hooks(root, slug)]


BANK_MAX = {"patterns": 12, "ideas": 8}
ENTRY_MAX = 120
BANK_SCHEMA = {"type": "object", "properties": {"patterns": {"type": "array", "items": {"type": "string"}},
                                                "ideas": {"type": "array", "items": {"type": "string"}}},
               "required": ["patterns", "ideas"]}


def _valid_entry(text: str) -> bool:
    from engine import copywriter
    return (bool(text) and "\n" not in text and len(text) <= ENTRY_MAX
            and not copywriter._FORMATTING.search(text) and not copywriter.has_non_latin(text))


def build_bank(breakdowns: list[dict], llm) -> dict:
    """Condense the week into abstract hook patterns + ideas. Style guidance for the copywriter, never facts."""
    from engine.copywriter import _fence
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
        bank[key] = [t.strip() for t in items if isinstance(t, str) and _valid_entry(t.strip())][:cap]
    return bank


def save_bank(root: Path, slug: str, now: datetime, bank: dict) -> None:
    p = Path(root) / "state" / slug / "hooks.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"ts": now.isoformat(), **bank}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
