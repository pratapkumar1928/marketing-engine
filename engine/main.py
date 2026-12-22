"""Engine entry point.

  python -m engine.main run [--now ISO]     post every due slot (DRY_RUN=1 unless DRY_RUN=0)
  python -m engine.main report [--day ISO]  send the daily Telegram summary
  python -m engine.main learn               measure 3+ day old Shorts, maybe write a lesson
  python -m engine.main research [--dry-run] weekly trend research (dry run: full pipeline, no files written)
  python -m engine.main check-app <name> [--preview N]
  python -m engine.main links <name>         tagged Play link per enabled platform, for profile bios

Safety rules (do not reorder): the `publishing` line is on disk before any network call; a stale
`publishing` becomes `unknown` and is never re-posted; a slot is planned, dropped or posted at most once.
"""
import argparse
import logging
import os
import random
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from engine import copywriter, ingredients, learn, reviewer, trend_recipes
from engine.config import app_file, keywords, list_apps, load_app, load_config
from engine.ledger import append, read, recent
from engine.planner import plan_slot, posts_on
from engine.recipes import load_recipes, pool
from engine.schedule import due_slots
from engine.types import CopyRejected, PublishError

log = logging.getLogger("engine")
ROOT = Path(__file__).resolve().parent.parent
STALE_PUBLISHING = timedelta(minutes=30)
FINAL = {"published", "failed", "unknown"}
BROLL_MEMORY = 400  # newest ledger lines with b-roll (up to 6 per video, so 3+ weeks) whose clips are not reused
BROLL_TRIES = 4  # searches per video before a repeat is allowed: bounds the wait when the stock site is down
RECENT_HOOKS = 15  # newest distinct hooks shown to the copywriter and checked for repeats


@dataclass
class Deps:
    llm: Callable
    broll: Callable
    music: Callable
    render: Callable  # (recipe, copy, content, app, *, broll, music, clip, out) -> Path
    publishers: dict[str, Callable]
    rng: random.Random
    write_copy: Callable = field(default=copywriter.write_copy)
    review: Callable | None = None  # (video, hook) -> [{kind, note}] | None; None = reviewer off
    review_acts: bool = False  # False = watch only: the verdict is recorded and changes nothing
    # Called after each `publishing` line is written; in CI it commits + pushes the ledger. If it raises,
    # the post is NOT made: a post the ledger can't remember would be re-posted by the next run.
    checkpoint: Callable[[], None] = field(default=lambda: None)


def ledger_path(root: Path, slug: str) -> Path:
    return Path(root) / "state" / slug / "ledger.jsonl"


def _ts(e: dict) -> datetime:
    return datetime.fromisoformat(e["ts"])


def paused_platforms(app: dict, events: list[dict]) -> set[str]:
    """A platform pauses after its last two final outcomes both failed (or unknown) since resume_after."""
    out = set()
    for name, p in (app.get("platforms") or {}).items():
        since = p.get("resume_after")
        since = datetime.fromisoformat(str(since)) if since else None
        if since and since.tzinfo is None:  # unquoted YAML timestamps come back naive: read them as UTC
            since = since.replace(tzinfo=timezone.utc)
        finals = [e["event"] for e in events if e.get("platform") == name and e.get("event") in FINAL
                  and (since is None or _ts(e) > since)]
        if len(finals) >= 2 and all(f in ("failed", "unknown") for f in finals[-2:]):
            out.add(name)
    return out


def _mark_stale(path: Path, events: list[dict], now: datetime, slug: str) -> None:
    seen = set()
    for e in reversed(events):
        key = (e.get("slot_id"), e.get("platform"))
        if not key[1] or key in seen:
            continue
        seen.add(key)
        if e["event"] == "publishing" and now - _ts(e) > STALE_PUBLISHING:
            append(path, {"ts": now.isoformat(), "app": slug, "slot_id": key[0], "platform": key[1],
                          "event": "unknown", "error": "run ended mid-publish; check the platform, never re-posted"})


def _item(app: dict, kind: str, content_id: str) -> dict:
    return next(i for i in pool(app, kind) if str(i["id"]) == content_id)


def run(root: Path, now: datetime, *, deps: Deps, dry_run: bool | None = None) -> list[dict]:
    root = Path(root)
    if (root / "PAUSE").exists():
        log.info("PAUSE file present: nothing posted")
        return []
    if dry_run is None:
        dry_run = os.environ.get("DRY_RUN", "1") != "0"
    cfg = load_config(root)
    hard, late = int(cfg.get("hard_cap_per_platform", 10)), int(cfg.get("late_skip_minutes", 120))
    written: list[dict] = []
    for slug in list_apps(root):
        try:
            written += _run_app(root, load_app(root, slug), now, deps, dry_run, hard, late)
        except Exception as e:  # noqa: BLE001 - one broken app must not stop the others
            log.error("app %s failed: %s", slug, type(e).__name__)
    return written


def pick_broll(queries: list[str], events: list[dict], fetch, out_dir: Path, rng) -> tuple[Path | None, dict | None]:
    """A stock background unlike the recent ones: the least recently used search first, never a recent clip.
    A repeat only when no search tried has anything new. -> (file, {query, clip}) or (None, None)."""
    used = [b for b in recent(events, "broll", BROLL_MEMORY) if isinstance(b, dict)]
    last = {b.get("query"): i for i, b in enumerate(used)}
    order = sorted(rng.sample(queries, len(queries)), key=lambda q: last.get(q, -1))[:BROLL_TRIES]
    skip = {str(b.get("clip")) for b in used}
    for q, avoid in [(q, skip) for q in order] + [(q, set()) for q in order[:1]]:
        path = fetch(q, out_dir, rng=rng, skip=avoid)
        if path:
            return path, {"query": q, "clip": path.stem.split("_")[1]}  # <provider>_<id>_<height>.mp4
    return None, None


def render_slot(root, app, slot, recipes, events, deps, out, on_planned=lambda plan: None, review=None):
    """Plan, write, render and (given review) check one video. Raises CopyRejected (also when the reviewer rejects it
    twice) or a render error. -> (video, plan, copy)."""
    try:
        prior = learn.other_apps_stats(root, app["slug"])  # cross-app priors: a new app starts from others' results
    except Exception as e:  # noqa: BLE001 - learning must never block posting
        log.warning("other apps' stats: %s", type(e).__name__)
        prior = []
    plan = plan_slot(slot, app, recipes, events, deps.rng, stats=learn.read_stats(root, app["slug"]), prior_stats=prior)
    recipe = next(r for r in recipes if r["id"] == plan.recipe_id)
    on_planned(plan)
    recipe = ingredients.with_ending(recipe, ingredients.endings(app).get(plan.ingredients.get("ending", "")))
    content = _item(app, recipe["content"], plan.content_id)
    hooks = list(dict.fromkeys(reversed(recent(events, "hook", 200))))[:RECENT_HOOKS]
    copy = deps.write_copy(plan, recipe, app, content, deps.llm, recent(events, "caption_text", 200), hooks)
    broll = None
    if any(b.get("bg") == "broll" for b in recipe["beats"]):
        broll, plan.broll = pick_broll(keywords(app, "broll"), events, deps.broll, Path(root) / "cache" / "broll", deps.rng)
    seconds = sum(8.0 if b["dur"] == "clip" else float(b["dur"]) for b in recipe["beats"]) + 0.5
    music = deps.music(seconds, Path(root) / "cache" / "music" / f"{app['slug']}_{slot.slot_id.replace('#', '_')}.wav",
                       seed=deps.rng.randrange(1 << 30), recent=recent(events, "track", BROLL_MEMORY),
                       cut=8.0 if recipe["beats"][0]["dur"] == "clip" else float(recipe["beats"][0]["dur"]),
                       **({"style": plan.ingredients["music"]} if plan.ingredients.get("music") else {}))
    plan.track = (music.stem.partition(".")[2] or None) if music else None  # <slot>.<track id>.wav
    clip = None
    if recipe["content"] == "clip":
        clip = app_file(app, f"footage/{content['file']}")
    elif any(b["block"] == "app_clip" for b in recipe["beats"]):  # cutaway in another format
        clips = [c for c in pool(app, "clip") if not c.get("floor")]  # no fade there to hide fake subtitles
        who = "_" + str(content["id"]).rsplit("-", 1)[0]  # roast "grandma-3" -> persona_grandma, call_grandma
        clips = [c for c in clips if str(c["id"]).endswith(who)] or clips
        clip = app_file(app, f"footage/{deps.rng.choice(clips)['file']}") if clips else None
    video = deps.render(recipe, copy, content, app, broll=broll, music=music, clip=clip, out=out)
    plan.review = review(video, copy.hook) if review else None
    if deps.review_acts and reviewer.blocking(plan.review):
        first, old = plan.review, plan.broll
        if old:  # the background is the one thing worth swapping: same copy and music, another clip
            broll, plan.broll = pick_broll(keywords(app, "broll"), events + [{"broll": old}], deps.broll,
                                           Path(root) / "cache" / "broll", deps.rng)
            if plan.broll != old:
                video = deps.render(recipe, copy, content, app, broll=broll, music=music, clip=clip, out=out)
                plan.review = review(video, copy.hook)
        if reviewer.blocking(plan.review):
            raise CopyRejected(f"reviewer: {reviewer.text(reviewer.blocking(plan.review))}")
        log.info("reviewer: background swapped (%s)", reviewer.text(first))
    return video, plan, copy


def _run_app(root, app, now, deps, dry_run, hard, late) -> list[dict]:
    slug, path = app["slug"], ledger_path(root, app["slug"])
    written = []

    def log_event(**ev):
        ev = {"ts": now.isoformat(), "app": slug, **ev}
        append(path, ev)
        written.append(ev)

    _mark_stale(path, read(path), now, slug)
    for slot in due_slots(app, now, read(path), hard, late):
        events = read(path)
        paused = paused_platforms(app, events)  # recomputed per slot: failures earlier in this run count
        plats = [p for p in slot.platforms if p not in paused and p in deps.publishers]
        if not plats:
            continue
        slot.platforms = plats  # the planner sees only where this video will really go
        recipes = load_recipes(root, app)
        bad = trend_recipes.failing(events, {r["id"] for r in recipes if r.get("source") == "research"})
        recipes = [r for r in recipes if r["id"] not in bad]  # research recipes that keep failing to render
        if not recipes:
            log.warning("%s: no usable recipes", slug)
            return written
        planned = {}

        def on_planned(plan):
            planned["plan"] = plan
            log_event(slot_id=slot.slot_id, platform=None, event="planned", recipe=plan.recipe_id,
                      combo=plan.combo, content_id=plan.content_id, ingredients=plan.ingredients)

        def drop(reason: str):
            for p in plats:
                plan = planned.get("plan")
                log_event(slot_id=slot.slot_id, platform=p, event="dropped",
                          recipe=plan.recipe_id if plan else None, error=reason[:300])

        out = root / "out" / slug / f"{slot.slot_id.replace('#', '_')}.mp4"
        try:
            video, plan, copy = render_slot(root, app, slot, recipes, events, deps, out, on_planned, review=deps.review)
        except CopyRejected as e:
            drop(e.reason)
            continue
        except Exception as e:  # noqa: BLE001 - a failed render drops this slot only
            drop(f"render failed: {type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
            continue
        caption = f"{copy.caption}\n\n{' '.join(copywriter._tag(t) for t in copy.hashtags)}"
        recipe = next(r for r in recipes if r["id"] == plan.recipe_id)
        for p in [p for p in plats if not posts_on(recipe, p)]:
            log_event(slot_id=slot.slot_id, platform=p, event="dropped", recipe=plan.recipe_id,
                      error=f"format {plan.recipe_id} is not posted on {p}")
        for p in [p for p in plats if posts_on(recipe, p)]:
            base = {"slot_id": slot.slot_id, "platform": p, "recipe": plan.recipe_id, "combo": plan.combo,
                    "caption": caption, "caption_text": copy.caption, "hook": copy.hook,
                    "ingredients": plan.ingredients, "broll": plan.broll, "track": plan.track, "review": plan.review}
            if dry_run:
                log_event(**base, event="dry_run", video=str(video))
                continue
            log_event(**base, event="publishing")  # on disk before the network call
            try:
                deps.checkpoint()  # ...and pushed, so a later run can't miss it
            except Exception as e:  # noqa: BLE001
                log_event(**base, event="failed", retryable=False,
                          error=f"ledger not saved ({type(e).__name__}); post skipped to avoid a double post")
                continue
            try:
                res = deps.publishers[p](video, caption, app)
                log_event(**base, event="published", post_id=res.post_id, url=res.url)
            except PublishError as e:
                log_event(**base, event="failed", error=str(e), retryable=e.retryable)
            except Exception as e:  # noqa: BLE001
                log_event(**base, event="failed", error=f"unexpected {type(e).__name__}", retryable=False)
    return written


def real_deps(root: Path) -> Deps:
    from engine import broll, llm, music, publishers, renderer
    cfg = load_config(root)
    r = renderer.get(cfg["renderer"])

    def render(recipe, copy, content, app, *, broll, music, clip, out):
        icon = app_file(app, app.get("brand", {}).get("icon", "brand/icon.png"))
        srcs, files = r.stage_assets(broll=broll, music=music, clip=clip, icon=icon)
        html = r.build_html(recipe, copy, content, app, srcs)
        return r.render(html, files, Path(root) / "cache" / "render" / app["slug"], out, cfg["renderer"]["version"])

    rcfg = cfg.get("review") or {}
    mode = str(rcfg.get("mode"))
    watch = llm.get_watch_file(rcfg) if mode in ("watch", "act") else None
    review = (lambda video, hook: reviewer.review(video, hook, watch)) if watch else None

    from engine import gitsync
    checkpoint = (lambda: gitsync.checkpoint(root)) if os.environ.get("LEDGER_PUSH") == "1" else (lambda: None)
    return Deps(llm=llm.get(cfg["llm"]), broll=broll.get(cfg["broll"]), music=music.get(cfg["music"]),
                render=render, publishers={p: publishers.get(p) for p in cfg["publishers"]}, rng=random.Random(),
                checkpoint=checkpoint, review=review, review_acts=mode == "act")


def _research(dry_run: bool) -> int:
    from engine import llm, research, trend_recipes, trends
    from engine.report import send
    cfg = load_config(ROOT)
    now = datetime.now(timezone.utc)
    deps = real_deps(ROOT)
    return trends.run_research(
        ROOT, now, fetch=research.get("youtube_shorts").fetch, watch=llm.get_watch(cfg["video_understanding"]),
        llm=llm.get(cfg["llm"]), send=send, dry_run=dry_run,
        render_check_for=lambda app: trend_recipes.default_render_check(ROOT, app, deps, now))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # model output can be any script; never crash on a cp1252 console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--now")
    rep = sub.add_parser("report")
    rep.add_argument("--day")
    sub.add_parser("learn")
    rs = sub.add_parser("research")
    rs.add_argument("--dry-run", action="store_true")
    ca = sub.add_parser("check-app")
    ca.add_argument("name")
    ca.add_argument("--preview", type=int, default=0)
    sub.add_parser("links").add_argument("name")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        now = datetime.fromisoformat(a.now) if a.now else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        # a pretend time is for testing only: it never posts (its slot ids aren't real)
        events = run(ROOT, now, deps=real_deps(ROOT), dry_run=True if a.now else None)
        for e in events:
            log.info("%s %s %s %s", e.get("slot_id"), e.get("platform") or "-", e["event"], e.get("url") or e.get("error") or "")
        return 0
    if a.cmd == "report":
        from engine import report
        return report.main(ROOT, a.day)
    if a.cmd == "learn":
        return learn.main(ROOT, datetime.now(timezone.utc))
    if a.cmd == "research":
        return _research(a.dry_run)
    if a.cmd == "check-app":
        from engine import checkapp
        return checkapp.main(ROOT, a.name, a.preview)
    if a.cmd == "links":
        from engine import links
        return links.main(ROOT, a.name)
    return 2


if __name__ == "__main__":
    sys.exit(main())
