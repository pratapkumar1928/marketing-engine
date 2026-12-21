"""Pick a recipe and a content item for one slot."""
import logging
import math
import random
from datetime import date, datetime, timedelta

from engine.ingredients import choose, persona_of
from engine.recipes import pool
from engine.types import Plan, Slot


def _planned(events: list[dict], app: str) -> list[dict]:
    return [e for e in events if e.get("event") == "planned" and e.get("app") == app]


FACTOR_WINDOW_DAYS = 14  # only recent videos steer the weights: an old hit mustn't boost a format that died since


def recipe_factors(stats: list[dict], min_total: int = 5, min_each: int = 3,
                   since: date | None = None) -> dict[str, float]:
    """Weight multiplier per recipe: its mean score over the overall mean, clamped to [0.5, 2.0].
    since: only videos posted on/after that day (by slot_id) count.
    Too little data (or all zeros) -> {} so the planner behaves exactly as without analytics."""
    scored = []
    for s in stats:  # a malformed line must never stop posting: skip it
        try:
            v = float(s.get("score") or 0)
            if s.get("views") is not None:  # loops push avg % watched past 100 (one Short: 1088%): cap it at 100
                v = min(v, float(s["views"]))
            if since and date.fromisoformat(str(s.get("slot_id"))[:10]) < since:
                continue
        except (AttributeError, TypeError, ValueError):
            continue
        if math.isfinite(v) and v >= 0:
            scored.append((str(s.get("recipe")), v))
    if len(scored) < min_total:
        return {}
    mean = sum(v for _, v in scored) / len(scored)
    if mean <= 0:
        return {}
    by: dict[str, list[float]] = {}
    for r, v in scored:
        by.setdefault(r, []).append(v)
    return {r: min(2.0, max(0.5, sum(v) / len(v) / mean)) for r, v in by.items() if len(v) >= min_each}


DEAD_WINDOW_DAYS, DEAD_LAST, DEAD_VIEWS, ALIVE_VIEWS = 21, 3, 5, 30


def dead_recipes(stats: list[dict], now: datetime) -> dict[str, list[int]]:
    """{recipe: its last 3 view counts} for formats YouTube isn't showing: each of the recipe's last 3 measured
    videos got <= 5 views while the other formats' median is >= 30 (so it's the format, not a quiet channel).
    Only the last 21 days count: once a paused format's videos age out it gets tried again."""
    by: dict[str, list[tuple[str, int]]] = {}
    for s in stats:
        try:
            ts = datetime.fromisoformat(s["ts"])
            if now - ts <= timedelta(days=DEAD_WINDOW_DAYS):
                by.setdefault(str(s["recipe"]), []).append((s["ts"], int(s.get("views") or 0)))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # a malformed line must never stop posting
    out = {}
    for r, rows in by.items():
        last = [v for _t, v in sorted(rows)[-DEAD_LAST:]]
        others = sorted(v for o, rs in by.items() if o != r for _t, v in rs)
        if (len(last) == DEAD_LAST and max(last) <= DEAD_VIEWS and others
                and others[len(others) // 2] >= ALIVE_VIEWS):
            out[r] = last
    return out


def _platform_weight(recipe: dict, platforms: list[str]) -> float:
    """A recipe's weight for a slot that posts to one of its `platform_weights` platforms (0 = none apply)."""
    return max([float(recipe.get("platform_weights", {}).get(p, 0)) for p in platforms] or [0.0])


def posts_on(recipe: dict, platform: str) -> bool:
    """A recipe with weight 0 still posts on a platform it has a platform weight for, and only there."""
    return recipe["weight"] > 0 or recipe.get("platform_weights", {}).get(platform, 0) > 0


def plan_slot(slot: Slot, app: dict, recipes: list[dict], events: list[dict], rng: random.Random,
              cooldown_days: int = 14, stats: list[dict] = (), prior_stats: list[dict] = ()) -> Plan:
    """prior_stats: other apps' YouTube stats. Their format factors apply at half strength (square root) to formats
    this app has too little data on; their ingredient results set starting guesses. Never their dead formats."""
    history = _planned(events, app["slug"])
    dead = dead_recipes(list(stats), slot.at)  # YouTube stats: a platform weight overrides them
    recipes = [r for r in recipes if r["id"] not in dead or _platform_weight(r, slot.platforms)] or recipes
    choices = recipes
    if len(recipes) > 1 and history:
        choices = [r for r in recipes if r["id"] != history[-1].get("recipe")] or recipes
    recent = (slot.at - timedelta(days=FACTOR_WINDOW_DAYS)).date()
    factors = {r: math.sqrt(f) for r, f in recipe_factors(list(prior_stats), since=recent).items()}
    factors.update(recipe_factors(list(stats), since=recent))
    recipe = rng.choices(choices, weights=[_platform_weight(r, slot.platforms) or r["weight"] * factors.get(r["id"], 1.0)
                                           for r in choices])[0]

    try:
        ingredients = choose(app, recipe, list(stats), slot.at, rng, prior=list(prior_stats))
    except Exception as e:  # noqa: BLE001 - learning must never block posting
        logging.getLogger(__name__).warning("ingredients: %s", type(e).__name__)
        ingredients = {}
    items = pool(app, recipe["content"])
    if ingredients.get("persona"):
        items = [i for i in items if persona_of(str(i["id"])) == ingredients["persona"]] or items
    last_used: dict[str, datetime] = {}
    for e in history:
        last_used[e["combo"]] = datetime.fromisoformat(e["ts"])
    since = slot.at - timedelta(days=cooldown_days)

    def combo(item):
        return f"{recipe['id']}:{item['id']}"

    fresh = [i for i in items if last_used.get(combo(i), since - timedelta(seconds=1)) < since]
    if fresh:
        item = rng.choice(fresh)
    else:  # every item used inside the cooldown: least recently used, never stall
        item = min(items, key=lambda i: last_used[combo(i)])
    return Plan(slot=slot, recipe_id=recipe["id"], content_id=str(item["id"]), combo=combo(item),
                ingredients=ingredients)
