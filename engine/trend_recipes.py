"""Research recipes: proposed from the week's breakdowns, built only from existing blocks, gated, rotated.

At most 3 unpromoted research recipes are active; together they get ~10% of slots. New ones only fill free places.
One that analytics measures (>= 3 videos) at or above the median seed recipe is promoted (normal weight, outside the
cap); measured below it, failing to render in 2 live slots, or older than 4 weeks = retired to
apps/<app>/recipes/retired/ (not loaded, kept for history)."""
import json
import logging
import statistics
from datetime import date, datetime
from pathlib import Path

from engine import learn
from engine.copywriter import PROMPTS
from engine.ledger import read
from engine.recipes import load_recipes, pool, validate_recipe
from engine.trends import MAPPABLE
from engine.types import Slot

log = logging.getLogger(__name__)
MAX_ACTIVE, SHARE, MAX_NEW_LINES, MIN_MEASURED, MAX_AGE_DAYS = 3, 0.10, 2, 3, 28
_SCHEMA = json.loads((Path(__file__).parent / "recipe.schema.json").read_text())
_BEAT = _SCHEMA["properties"]["beats"]["items"]["properties"]
PROPOSAL_SCHEMA = {"type": "object", "properties": {"recipes": {"type": "array", "items": {
    "type": "object", "properties": {
        "content": {"type": "string", "enum": ["line", "fact", "clip"]},
        "beats": {"type": "array", "items": {"type": "object", "properties": {
            "block": {"type": "string"}, "dur": {"type": "number"}, "bg": {"type": "string"},
            "text": {"type": "string"}, "transition": {"type": "string"}}, "required": ["block", "dur"]}}},
    "required": ["content", "beats"]}}}, "required": ["recipes"]}


def _sequence(r: dict) -> tuple:
    return tuple(b["block"] for b in r["beats"])


def _line_keys(r: dict) -> set[str]:
    return {b["text"] for b in r["beats"] if str(b.get("text", "")).startswith("line:")}


def propose(breakdowns: list[dict], existing: list[dict], llm, day: date) -> tuple[list[dict], list[str]]:
    counts: dict[str, int] = {}
    for b in breakdowns:
        if b["format"] in MAPPABLE:
            counts[b["format"]] = counts.get(b["format"], 0) + 1
    recurring = sorted(f for f, n in counts.items() if n >= 2)
    if not recurring:
        return [], ["no mappable format recurred in 2+ videos this week"]
    examples = "\n".join(f"- {b['format']}: " + ", ".join(f"{x['kind']} {x['dur_s']}s" for x in b["beats"])
                         for b in breakdowns if b["format"] in recurring)
    prompt = (PROMPTS / "trend_recipes.md").read_text(encoding="utf-8").format_map({
        "examples": examples, "blocks": ", ".join(_BEAT["block"]["enum"]),
        "bgs": ", ".join(_BEAT["bg"]["enum"]), "transitions": ", ".join(_BEAT["transition"]["enum"]),
        "existing": "\n".join(f"- {r['id']}: " + " > ".join(_sequence(r)) for r in existing),
        "max_lines": MAX_NEW_LINES})
    try:
        raw = llm(prompt, PROPOSAL_SCHEMA)
        items = raw["recipes"]
        if not isinstance(items, list):
            raise TypeError("recipes is not a list")
    except Exception as e:  # noqa: BLE001 - no proposals this week
        return [], [f"proposal reply unusable: {type(e).__name__}"]
    known_lines = set().union(*(_line_keys(r) for r in existing)) if existing else set()
    seen = {_sequence(r) for r in existing}
    out, reasons = [], []
    for item in items:
        if len(out) == MAX_ACTIVE:
            break
        n = len(out) + 1
        try:
            beats = [{k: v for k, v in b.items() if v not in (None, "")} for b in item["beats"]]
            r = {"id": f"research_{day:%Y%m%d}_{n}", "content": item["content"], "weight": 0.1,
                 "source": "research", "beats": beats}
        except (KeyError, TypeError, AttributeError) as e:
            reasons.append(f"proposal {n}: malformed ({type(e).__name__})")
            continue
        errs = validate_recipe(r)
        if errs:
            reasons.append(f"proposal {n}: {'; '.join(errs)[:200]}")
        elif len(_line_keys(r) - known_lines) > MAX_NEW_LINES:
            reasons.append(f"proposal {n}: more than {MAX_NEW_LINES} new text lines")
        elif _sequence(r) in seen:
            reasons.append(f"proposal {n}: duplicate of an existing block sequence")
        else:
            seen.add(_sequence(r))
            out.append(r)
    return out, reasons


def gate(root: Path, app: dict, candidate: dict, render_check) -> str | None:
    """A real render (hyperframes check + render) must pass. -> failure reason, or None."""
    content = candidate.get("content")
    if content and not pool(app, content):  # load_recipes would skip it: it would hold a research place unmeasured
        return f"app has no {content} content"
    try:
        render_check(candidate)
    except Exception as e:  # noqa: BLE001 - any failure keeps the recipe out
        first = str(e).splitlines()[0][:200] if str(e) else ""
        return f"render failed: {type(e).__name__}" + (f": {first}" if first else "")
    return None


def default_render_check(root: Path, app: dict, deps, now: datetime):
    from engine.main import render_slot

    def check(candidate: dict) -> None:
        slot = Slot(app=app["slug"], slot_id="research#0", at=now, platforms=[])
        render_slot(root, app, slot, [candidate], [], deps,
                    Path(root) / "cache" / "research" / f"{candidate['id']}.mp4")
    return check


def failing(events: list[dict], recipe_ids: set[str]) -> set[str]:
    """Research recipes with 2+ live 'render failed' drops: kept out of rotation."""
    slots: dict[str, set] = {}  # one failed render logs a drop per platform: count slots, not events
    for e in events:
        if e.get("event") == "dropped" and e.get("recipe") in recipe_ids and str(e.get("error", "")).startswith("render failed"):
            slots.setdefault(e["recipe"], set()).add(e.get("slot_id"))
    return {r for r, k in slots.items() if len(k) >= 2}


def _write(path: Path, r: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")


def _mean_scores(stats: list[dict]) -> dict[str, float]:
    by: dict[str, list[float]] = {}
    for s in stats:
        try:
            by.setdefault(str(s.get("recipe")), []).append(float(s.get("score") or 0))
        except (TypeError, ValueError):
            continue
    return {r: sum(v) / len(v) for r, v in by.items() if len(v) >= MIN_MEASURED}


def _age_days(recipe_id: str, now: datetime) -> int:
    try:
        return (now.date() - datetime.strptime(recipe_id.split("_")[1], "%Y%m%d").date()).days
    except (IndexError, ValueError):
        return 0


def rotate(root: Path, app: dict, new: list[dict], now: datetime) -> dict:
    """Promote winners, retire failing / measured losers / expired (> 4 weeks), then let new recipes fill free
    places only, so each research recipe lives long enough for analytics to measure it."""
    d = Path(app["dir"]) / "recipes"
    files = {}
    for f in sorted(d.glob("research_*.json")):
        try:
            files[f] = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
    active = {f: r for f, r in files.items() if r.get("source") == "research"}
    means = _mean_scores(learn.read_stats(root, app["slug"]))
    seeds = [r for r in load_recipes(root, app) if not str(r.get("source", "")).startswith("research")]
    seed_means = [means[r["id"]] for r in seeds if r["id"] in means]
    bar = statistics.median(seed_means) if seed_means else None
    events = read(Path(root) / "state" / app["slug"] / "ledger.jsonl")
    bad = failing(events, {r["id"] for r in files.values()})
    result = {"added": [], "retired": [], "promoted": [], "no_room": []}
    for f, r in sorted(files.items()):
        rid = r["id"]
        if rid in bad:
            pass
        elif r.get("source") != "research":
            continue  # promoted recipes stay
        elif bar is not None and rid in means and means[rid] >= bar:
            r.update(source="research-promoted", weight=1)
            _write(f, r)
            result["promoted"].append(rid)
            del active[f]
            continue
        elif not ((bar is not None and rid in means) or _age_days(rid, now) > MAX_AGE_DAYS):
            continue  # not measured yet and not expired: keep it
        f.replace(_retired(f))
        active.pop(f, None)
        result["retired"].append(rid)
    taken = {f.name for f in d.glob("*.json")} | {f.name for f in (d / "retired").glob("*.json")}
    for r in new:
        if f"{r['id']}.json" in taken:
            continue  # never reuse an id: ledger and stats lines already point at the old recipe
        if len(active) >= MAX_ACTIVE:
            result["no_room"].append(r["id"])
            continue
        f = d / f"{r['id']}.json"
        _write(f, r)
        active[f] = r
        result["added"].append(r["id"])
    if active:
        base = sum(r["weight"] for r in load_recipes(root, app) if r.get("source") != "research")
        w = round(base * SHARE / (1 - SHARE) / len(active), 3)
        for f, r in active.items():
            _write(f, {**r, "weight": w})
    result["retired"].sort()
    return result


def _retired(f: Path) -> Path:
    (f.parent / "retired").mkdir(exist_ok=True)
    return f.parent / "retired" / f.name
