"""Research recipes: proposed from the week's breakdowns, built only from existing blocks, gated, rotated.

At most 3 unpromoted research recipes are active; together they get ~10% of slots. One that analytics measures
(>= 3 videos) at or above the median seed recipe is promoted (normal weight, outside the cap). Retired files move
to apps/<app>/recipes/retired/ (not loaded, kept for history)."""
import json
import logging
import statistics
from datetime import date, datetime
from pathlib import Path

from engine import learn
from engine.copywriter import PROMPTS
from engine.ledger import read
from engine.recipes import load_recipes, validate_recipe
from engine.trends import MAPPABLE
from engine.types import Slot

log = logging.getLogger(__name__)
MAX_ACTIVE, SHARE, MAX_NEW_LINES, MIN_MEASURED = 3, 0.10, 2, 3
_SCHEMA = json.loads((Path(__file__).parent / "recipe.schema.json").read_text())
_BEAT = _SCHEMA["properties"]["beats"]["items"]["properties"]
PROPOSAL_SCHEMA = {"type": "object", "properties": {"recipes": {"type": "array", "items": {
    "type": "object", "properties": {
        "content": {"type": "string", "enum": ["roast", "fact", "clip"]},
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
    n: dict[str, int] = {}
    for e in events:
        if e.get("event") == "dropped" and e.get("recipe") in recipe_ids and str(e.get("error", "")).startswith("render failed"):
            n[e["recipe"]] = n.get(e["recipe"], 0) + 1
    return {r for r, k in n.items() if k >= 2}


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


def rotate(root: Path, app: dict, new: list[dict], now: datetime) -> dict:
    d = Path(app["dir"]) / "recipes"
    for r in new:
        _write(d / f"{r['id']}.json", r)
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
    result = {"added": [r["id"] for r in new], "retired": [], "promoted": []}
    for f, r in list(active.items()):
        if r["id"] in bad:
            continue
        if bar is not None and r["id"] in means and means[r["id"]] >= bar:
            r.update(source="research-promoted", weight=1)
            _write(f, r)
            result["promoted"].append(r["id"])
            del active[f]
    keep = sorted((f for f, r in active.items() if r["id"] not in bad), key=lambda f: active[f]["id"],
                  reverse=True)[:MAX_ACTIVE]
    for f in sorted(set(files) - set(keep)):
        r = files[f]
        if r.get("source") == "research-promoted" and r["id"] not in bad:
            continue
        f.replace(_retired(f))
        result["retired"].append(r["id"])
    if keep:
        base = sum(r["weight"] for r in load_recipes(root, app) if r.get("source") != "research")
        w = round(base * SHARE / (1 - SHARE) / len(keep), 3)
        for f in keep:
            _write(f, {**active[f], "weight": w})
    result["retired"].sort()
    return result


def _retired(f: Path) -> Path:
    (f.parent / "retired").mkdir(exist_ok=True)
    return f.parent / "retired" / f.name
