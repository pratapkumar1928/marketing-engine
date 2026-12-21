"""Per-element learning: each video's persona, hook type, music style and ending, picked by Thompson sampling on a
stand-in score (YouTube stats). Spec: docs/superpowers/specs/2026-12-15-per-element-learning-design.md.

Learning never blocks posting: any error -> a uniform random pick for that ingredient."""
import logging
import math
import random
import re
import statistics
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from engine.recipes import pool, validate_recipe

log = logging.getLogger(__name__)
NAMES = ("persona", "hook_type", "music", "ending")
WINDOW_DAYS, N0, SPREAD_FLOOR, EXPLORE = 60, 2, 0.5, 0.1
PRIOR_MIN = 3  # another app's videos per option before its result counts
APP_SPECIFIC = {"persona"}  # never borrowed from other apps
ENDING_MAX_CHARS, ENDING_DUR = 42, (1.0, 3.0)
_ID = re.compile(r"^[a-z0-9_]+$")
_ROAST_ID = re.compile(r"^([A-Za-z0-9_]+)-\d+$")


def persona_of(roast_id: str) -> str:
    return str(roast_id).rsplit("-", 1)[0]


def _num(v) -> float:
    try:
        x = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    return x if math.isfinite(x) else 0.0


def stand_in(s: dict) -> float:
    """views x % watched + 5 per like or share + 20 per new subscriber."""
    return (_num(s.get("views")) * _num(s.get("avp")) / 100 + 5 * (_num(s.get("likes")) + _num(s.get("shares")))
            + 20 * _num(s.get("subs")))


def value_of(s: dict, name: str) -> str | None:
    ing = s.get("ingredients")
    if isinstance(ing, dict):
        v = ing.get(name)
        return str(v) if v is not None else None
    if name == "persona":  # stats from before ingredients were recorded: roast id is in the combo
        m = _ROAST_ID.match(str(s.get("combo", "")).split(":", 1)[-1])
        return m.group(1) if m else None
    return None


def _yaml_list(app: dict, rel: str) -> list[dict]:
    try:
        data = yaml.safe_load((Path(app["dir"]) / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):  # ValueError: not UTF-8
        return []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def hook_types(app: dict) -> dict[str, str]:
    return {str(x["id"]): str(x["instruction"]) for x in _yaml_list(app, "copy/hook_types.yaml")
            if _ID.match(str(x.get("id", ""))) and x.get("instruction")}


def endings(app: dict) -> dict[str, dict]:
    out = {}
    for x in _yaml_list(app, "copy/endings.yaml"):
        text, dur = str(x.get("text") or ""), _num(x.get("dur"))
        if _ID.match(str(x.get("id", ""))) and 0 < len(text) <= ENDING_MAX_CHARS and ENDING_DUR[0] <= dur <= ENDING_DUR[1]:
            out[str(x["id"])] = {"text": text, "dur": dur, "icon_hold": bool(x.get("icon_hold"))}
    return out


def _fits(recipe: dict, ending: dict) -> bool:
    r = with_ending(recipe, ending)
    return not validate_recipe({**r, "beats": [{k: v for k, v in b.items() if k != "ending"} for b in r["beats"]]})


def options_for(name: str, app: dict, recipe: dict) -> list[str]:
    if name == "persona":
        if recipe.get("content") != "line":
            return []
        return sorted({persona_of(str(i["id"])) for i in pool(app, "line") if i.get("persona")})
    if name == "hook_type":
        return list(hook_types(app))
    if name == "music":
        from engine.music.synth import STYLES
        return sorted(STYLES)
    if name == "ending":  # only endings that keep this recipe inside 7-30 s (research recipes too)
        return [k for k, e in endings(app).items() if _fits(recipe, e)]
    return []


def _scores(name: str, options: list[str], stats: list[dict], now: datetime) -> dict[str, list[float]]:
    ys: dict[str, list[float]] = {o: [] for o in options}
    for s in stats:
        try:
            if now - datetime.fromisoformat(s["ts"]) > timedelta(days=WINDOW_DAYS):
                continue
            v = value_of(s, name)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # a malformed line must never stop posting
        if v in ys:
            ys[v].append(math.log1p(stand_in(s)))
    return ys


def prior_offsets(name: str, options: list[str], prior: list[dict], now: datetime) -> dict[str, float]:
    """Other apps' result per option, as its distance from their average (log scale): which option did better,
    never how many views (apps' audiences differ in size). Options with < PRIOR_MIN videos get none."""
    ys = {o: v for o, v in _scores(name, options, prior, now).items() if len(v) >= PRIOR_MIN}
    if len(ys) < 2:
        return {}
    means = {o: sum(v) / len(v) for o, v in ys.items()}
    avg = sum(means.values()) / len(means)
    return {o: m - avg for o, m in means.items()}


def pick(name: str, options: list[str], stats: list[dict], now: datetime, rng: random.Random,
         prior: list[dict] = ()) -> str:
    """Thompson sampling. prior = other apps' stats: shifts each option's starting guess (worth N0 videos) by how
    it did there; this app's own videos take over as they come in."""
    if rng.random() < EXPLORE:
        return rng.choice(options)
    ys = _scores(name, options, stats, now)
    off = prior_offsets(name, options, list(prior), now) if prior and name not in APP_SPECIFIC else {}
    every = [y for vals in ys.values() for y in vals]
    m0 = sum(every) / len(every) if every else 0.0
    sd = max(SPREAD_FLOOR, statistics.pstdev(every)) if len(every) >= 2 else 1.0

    def draw(o):
        n = len(ys[o])
        return rng.gauss((N0 * (m0 + off.get(o, 0.0)) + sum(ys[o])) / (N0 + n), sd / math.sqrt(N0 + n))
    return max(options, key=draw)


def choose(app: dict, recipe: dict, stats: list[dict], now: datetime, rng: random.Random,
           prior: list[dict] = ()) -> dict[str, str]:
    out = {}
    for name in NAMES:
        opts = options_for(name, app, recipe)
        if not opts:
            continue
        try:
            out[name] = pick(name, opts, stats, now, rng, prior=prior)
        except Exception as e:  # noqa: BLE001 - learning must never block posting
            log.warning("ingredient %s: %s", name, type(e).__name__)
            out[name] = rng.choice(opts)
    return out


def with_ending(recipe: dict, ending: dict | None) -> dict:
    """A copy of the recipe whose last end_card beat shows this ending for its duration. None -> unchanged."""
    if not ending:
        return recipe
    beats = list(recipe["beats"])
    for i in range(len(beats) - 1, -1, -1):
        if beats[i].get("block") == "end_card":
            beats[i] = {**beats[i], "dur": ending["dur"], "ending": ending}
            break
    return {**recipe, "beats": beats}
