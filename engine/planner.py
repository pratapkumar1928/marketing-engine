"""Pick a recipe and a content item for one slot."""
import math
import random
from datetime import datetime, timedelta

from engine.recipes import pool
from engine.types import Plan, Slot


def _planned(events: list[dict], app: str) -> list[dict]:
    return [e for e in events if e.get("event") == "planned" and e.get("app") == app]


def recipe_factors(stats: list[dict], min_total: int = 5, min_each: int = 3) -> dict[str, float]:
    """Weight multiplier per recipe: its mean score over the overall mean, clamped to [0.5, 2.0].
    Too little data (or all zeros) -> {} so the planner behaves exactly as without analytics."""
    scored = []
    for s in stats:  # a malformed line must never stop posting: skip it
        try:
            v = float(s.get("score") or 0)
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


def plan_slot(slot: Slot, app: dict, recipes: list[dict], events: list[dict], rng: random.Random,
              cooldown_days: int = 14, stats: list[dict] = ()) -> Plan:
    history = _planned(events, app["slug"])
    choices = recipes
    if len(recipes) > 1 and history:
        choices = [r for r in recipes if r["id"] != history[-1].get("recipe")] or recipes
    factors = recipe_factors(list(stats))
    recipe = rng.choices(choices, weights=[r["weight"] * factors.get(r["id"], 1.0) for r in choices])[0]

    items = pool(app, recipe["content"])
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
    return Plan(slot=slot, recipe_id=recipe["id"], content_id=str(item["id"]), combo=combo(item))
