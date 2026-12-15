# Per-element Learning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pick each video's roast persona, hook type, music style and ending by Thompson sampling on a stand-in score, record them, and report results plus weekly Play installs on Sundays.

**Architecture:** A new `engine/ingredients.py` owns options, the stand-in score and the sampler. `plan_slot` calls it after picking the format and stores the picks on `Plan.ingredients`. `render_slot` passes them on (copywriter prompt, music `style=`, an `ending` on the `end_card` beat), `_run_app` writes them to the ledger, `learn` copies them into stats, and `report` summarises them. `engine/installs.py` reads Play's install CSV for the Sunday report.

**Tech Stack:** Python 3.12 stdlib, PyYAML, requests, cryptography (already deps), pytest, HyperFrames renderer.

**Spec:** `docs/superpowers/specs/2026-12-15-per-element-learning-design.md`

## Global Constraints

- Learning never blocks posting: any exception in choosing ingredients → uniform random pick per ingredient, logged with `log.warning` (type name only).
- Stdlib maths only (no numpy). Randomness only from the `rng` passed in (`deps.rng`), so tests are deterministic.
- Stand-in score: `views × avp / 100 + 5 × (likes + shares) + 20 × subs`; sampler uses `log1p(stand_in)`.
- Sampler constants: window 60 days, prior worth `n0 = 2` videos, spread floor 0.5 (1.0 with < 2 videos), 10% uniform exploration.
- Claim checker, verbatim roast lines, no real names, originality gate, safe zone (`SAFE_BOX` x 80–950, y 220–1536): unchanged.
- Hook type is style guidance in the prompt, recorded as requested, never verified.
- Posting time: reported only, never changes the schedule.
- Every recipe must still pass `validate_recipe` (7–30 s) with every ending.
- Secrets only via `engine.config.secret`; no secret in any log, error or exception (re-raise `type(e).__name__` only).
- Tests: `.venv/Scripts/python -m pytest -q` (fast). Update `CLAUDE.md` in the same task as the behaviour it documents.

## Review Focus

1. **A persona whose lines are all in the 14-day cooldown** → LRU inside that persona, never an off-persona line (owner: Task 2).
2. **`hook_types.yaml` / `endings.yaml` missing, empty or malformed** → that ingredient is skipped, the video still posts with today's behaviour (owner: Task 1).
3. **Stats carrying an option that no longer exists** (an ending removed from `endings.yaml`) → ignored, no crash, other options unaffected (owner: Task 1).
4. **An ending text too long for the badge** → rejected when loading endings (max 42 characters) so it never renders outside the safe zone (owner: Task 1; real render in Task 7).
5. **Research recipes** (generated JSON, any content kind) → get ingredients like seed recipes, and every ending keeps them inside 7–30 s (owner: Task 4).

---

### Task 1: `engine/ingredients.py`: options, stand-in score, sampler

**Files:**
- Create: `engine/ingredients.py`, `apps/scrollsmack/copy/hook_types.yaml`, `apps/scrollsmack/copy/endings.yaml`
- Test: `tests/test_ingredients.py`

**Interfaces:**
- Produces:
  - `NAMES = ("persona", "hook_type", "music", "ending")`
  - `persona_of(roast_id: str) -> str` (`"grandma-3"` → `"grandma"`; text before the last `-`)
  - `stand_in(s: dict) -> float` (malformed numbers count as 0)
  - `value_of(s: dict, name: str) -> str | None`: `s["ingredients"][name]`; for `persona` with no `ingredients`, backfill from `combo` when the recipe is a roast one (`combo` `"<recipe>:<roast id>"` and the roast id has a `-<digit>` suffix) else `None`
  - `hook_types(app: dict) -> dict[str, str]` (id → instruction) from `copy/hook_types.yaml`
  - `endings(app: dict) -> dict[str, dict]` (id → `{"text": str, "dur": float, "icon_hold": bool}`) from `copy/endings.yaml`; entries with text > 42 chars, dur outside 1.0–3.0 or a non-safe id are dropped
  - `options_for(name: str, app: dict, recipe: dict) -> list[str]`: persona → sorted personas from `pool(app, "roast")` only when `recipe["content"] == "roast"`; hook_type → `hook_types(app)` ids; music → `sorted(engine.music.synth.STYLES)`; ending → `endings(app)` ids. Missing/malformed file → `[]`.
  - `pick(name: str, options: list[str], stats: list[dict], now: datetime, rng: random.Random) -> str`
  - `choose(app: dict, recipe: dict, stats: list[dict], now: datetime, rng: random.Random) -> dict[str, str]`: one `pick` per name with non-empty options; any exception inside one ingredient → `rng.choice(options)` for it and `log.warning("ingredient %s: %s", name, type(e).__name__)`

- [ ] **Step 1: Write the content files**

`hook_types.yaml` (list of `{id, instruction}`):
- `habit_callout`: "Call out one specific phone habit, e.g. tapping ignore on a screen limit."
- `late_night`: "Name a specific late-night moment, e.g. it's 1am and they're still swiping."
- `excuse`: "Confront the viewer's excuse, e.g. 'five more minutes'."
- `number`: "Lead with a concrete number, e.g. 'reel #400. at 2am.'"
- `question`: "Ask the viewer one direct question."

`endings.yaml` (list of `{id, text, dur, icon_hold}`):
- `free_play`, "Free on Google Play", 1.6, false
- `search_play`, "Search ScrollSmack on Google Play", 1.6, false
- `roasted_tonight`, "Get roasted tonight · Free on Google Play", 1.6, false
- `icon_hold`, "Free on Google Play", 2.5, true

- [ ] **Step 2: Write the failing tests** in `tests/test_ingredients.py`

```python
NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)
def st(name, value, views, avp=100.0, days_ago=1, **kw):
    return {"ts": (NOW - timedelta(days=days_ago)).isoformat(), "views": views, "avp": avp,
            "likes": 0, "shares": 0, "subs": 0, "ingredients": {name: value}, **kw}

def test_stand_in_score():
    assert stand_in({"views": 100, "avp": 50, "likes": 2, "shares": 1, "subs": 1}) == 50 + 15 + 20
    assert stand_in({"views": "junk"}) == 0

def test_persona_backfilled_from_roast_combo_only():
    assert value_of({"combo": "roast_card:grandma-1"}, "persona") == "grandma"
    assert value_of({"combo": "fact_card:no_internet"}, "persona") is None
    assert value_of({"combo": "roast_card:grandma-1"}, "music") is None

def test_untested_option_still_gets_picked():
    stats = [st("music", "lofi", 100, days_ago=d) for d in range(1, 6)]
    picks = {pick("music", ["lofi", "trap"], stats, NOW, random.Random(i)) for i in range(50)}
    assert picks == {"lofi", "trap"}

def test_clear_winner_wins_most_picks():
    stats = [st("music", "lofi", 300) for _ in range(10)] + [st("music", "trap", 5) for _ in range(10)]
    picks = [pick("music", ["lofi", "trap"], stats, NOW, random.Random(i)) for i in range(200)]
    assert 0.85 < picks.count("lofi") / 200 < 0.99   # winner dominates; the 10% uniform keeps trap alive

def test_stats_older_than_60_days_and_unknown_options_ignored():
    stats = [st("music", "lofi", 1, days_ago=90) for _ in range(20)] + [st("music", "gone", 999)]
    picks = {pick("music", ["lofi", "trap"], stats, NOW, random.Random(i)) for i in range(50)}
    assert picks == {"lofi", "trap"}

def test_endings_drop_bad_entries(tmp_path): ...   # >42 chars, dur 5.0, id "a b" dropped; good one kept
def test_missing_or_malformed_files_give_no_options(tmp_path): ...  # hook_type/ending -> []
def test_persona_only_for_roast_recipes(): ...      # options_for("persona", APP, fact recipe) == []
def test_choose_falls_back_to_uniform_on_error(monkeypatch): ...  # pick raises -> value still in options
def test_scrollsmack_files_load():                  # real app: 5 hook types, 4 endings, 8 personas
```

- [ ] **Step 3: Run** `.venv/Scripts/python -m pytest -q tests/test_ingredients.py` → FAIL (module missing).

- [ ] **Step 4: Implement `engine/ingredients.py`.** `pick` is the only non-obvious body:

```python
def pick(name, options, stats, now, rng):
    if rng.random() < EXPLORE:                      # 0.1
        return rng.choice(options)
    ys: dict[str, list[float]] = {o: [] for o in options}
    for s in stats:
        try:
            if now - datetime.fromisoformat(s["ts"]) > timedelta(days=WINDOW_DAYS):  # 60
                continue
            v = value_of(s, name)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if v in ys:
            ys[v].append(math.log1p(stand_in(s)))
    every = [y for vals in ys.values() for y in vals]
    m0 = sum(every) / len(every) if every else 0.0
    sd = max(SPREAD_FLOOR, statistics.pstdev(every)) if len(every) >= 2 else 1.0
    def draw(o):
        n = len(ys[o])
        mean = (N0 * m0 + sum(ys[o])) / (N0 + n)
        return rng.gauss(mean, sd / math.sqrt(N0 + n))
    return max(options, key=draw)
```

- [ ] **Step 5: Run** the tests → PASS; then the full suite → all pass.
- [ ] **Step 6: Commit** `feat: ingredients module (stand-in score, Thompson sampler, hook types, endings)`.

---

### Task 2: Planner picks ingredients and restricts roasts to the persona

**Files:**
- Modify: `engine/types.py` (`Plan`), `engine/planner.py` (`plan_slot`)
- Test: `tests/test_planner.py`

**Interfaces:**
- Consumes: `ingredients.choose`, `ingredients.persona_of`
- Produces: `Plan.ingredients: dict[str, str] = field(default_factory=dict)`; `plan_slot(...)` unchanged signature, now sets `ingredients`

- [ ] **Step 1: Failing tests** in `tests/test_planner.py` (roast pool with personas `mom-0..2`, `ex-0..2`):
  - `test_plan_carries_ingredients`: `set(plan.ingredients) >= {"hook_type", "music", "ending"}` for an app with both yaml files; `"persona"` present only for a roast recipe.
  - `test_roast_line_matches_persona`: over 30 seeds, `persona_of(plan.content_id) == plan.ingredients["persona"]`.
  - `test_persona_cooldown_falls_back_within_persona`: every `mom-*` combo planned 1 day ago, persona forced to `mom` (monkeypatch `ingredients.choose`) → content is the least recently used `mom-*`, never `ex-*`.
  - `test_choose_crash_never_blocks_planning`: monkeypatch `ingredients.choose` to raise → plan still returned with `ingredients == {}`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** After the recipe is chosen: `ingredients = choose(app, recipe, list(stats), slot.at, rng)` inside `try/except Exception` (→ `{}`, `log.warning`). If `"persona"` is set, `items = [i for i in items if persona_of(str(i["id"])) == persona] or items` before the cooldown logic.
- [ ] **Step 4: Run** planner tests and full suite → PASS.
- [ ] **Step 5: Commit** `feat: planner picks ingredients; roast line follows the persona`.

---

### Task 3: Copywriter writes the requested hook type

**Files:**
- Modify: `engine/copywriter.py` (`write_copy`), `prompts/copywriter.md`
- Test: `tests/test_copywriter.py`

**Interfaces:**
- Consumes: `Plan.ingredients["hook_type"]`, `ingredients.hook_types(app)`
- Produces: prompt placeholder `{hook_type}`

- [ ] **Step 1: Failing tests:**
  - `test_prompt_includes_hook_type_instruction`: plan with `ingredients={"hook_type": "excuse"}` and an app whose `hook_types.yaml` has `excuse` → the prompt the fake llm receives contains `"Write the hook this way: Confront the viewer's excuse"`.
  - `test_prompt_without_hook_type_says_any`: empty ingredients → prompt contains `"Write the hook this way: any style that fits"`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** `base["hook_type"]` = the instruction, or `"any style that fits"` when missing or unknown. In `prompts/copywriter.md`, right after the `hook` bullet, add the line `  Write the hook this way: {hook_type}`. Rule checks and claim checker untouched.
- [ ] **Step 4: Run** copywriter tests and full suite → PASS.
- [ ] **Step 5: Commit** `feat: copywriter writes the planned hook type`.

---

### Task 4: Music style and ending reach the video

**Files:**
- Modify: `engine/ingredients.py` (add `with_ending`), `engine/main.py` (`render_slot`), `engine/music/__init__.py` (contract docstring), `engine/renderer/hyperframes.py` (`block_end_card`, CSS for `icon_hold`), `README.md` (music provider contract), test fakes in `tests/test_main.py`, `tests/test_checkapp.py`
- Test: `tests/test_main.py`, `tests/test_renderer.py`

**Interfaces:**
- Consumes: `Plan.ingredients["music"]`, `["ending"]`, `ingredients.endings(app)`
- Produces: music contract `make_track(seconds, out, *, seed, style=None) -> Path`; `ingredients.with_ending(recipe: dict, ending: dict | None) -> dict` (copy of the recipe whose last `end_card` beat has `dur = ending["dur"]` and `"ending": ending`; `None` → recipe unchanged); `block_end_card` reads `beat.get("ending")`

- [ ] **Step 1: Failing tests:**
  - `test_render_slot_passes_music_style_and_ending` (test_main): fake music records `style`, fake render records the recipe → `style == plan.ingredients["music"]` and the last beat's `ending["text"]` equals the chosen ending's text and its `dur` equals the ending's dur.
  - `test_end_card_shows_ending_text` (test_renderer): beat with `ending={"text": "Search ScrollSmack on Google Play", "dur": 1.6, "icon_hold": False}` → HTML contains `SEARCH SCROLLSMACK ON GOOGLE PLAY`; without `ending` → `FREE ON GOOGLE PLAY` (today's behaviour).
  - `test_icon_hold_ending_enlarges_icon` (test_renderer): `icon_hold: True` → icon element has class `end-icon-hold`.
  - `test_every_recipe_valid_with_every_ending` (test_renderer): for each recipe in `recipes/` and `apps/scrollsmack/recipes/` and each ending in `endings(APP)`, `validate_recipe(with_ending(r, e)) == []` (strip the `ending` key before validating, since the schema forbids extra keys).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** In `render_slot`: `recipe = with_ending(recipe, endings(app).get(plan.ingredients.get("ending")))` before copy is written; call `deps.music(..., seed=..., **({"style": s} if (s := plan.ingredients.get("music")) else {}))`. Synth already accepts `style`. `block_end_card`: badge text = `ending["text"]` if present else `app.tagline`; `icon_hold` adds class `end-icon-hold` (CSS: icon 1.5× size, no change to text positions inside `SAFE_BOX`). Update test fakes to accept `**kw` where they take music args.
- [ ] **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat: planned music style and ending reach the render`.

---

### Task 5: Record ingredients in the ledger and stats

**Files:**
- Modify: `engine/main.py` (`on_planned`, per-platform `base`), `engine/learn.py` (`measure`)
- Test: `tests/test_main.py`, `tests/test_learn.py`

**Interfaces:**
- Consumes: `Plan.ingredients`
- Produces: ledger `planned`/`dry_run`/`publishing`/`published`/`failed` events carry `"ingredients": {...}`; `stats.jsonl` lines carry `"ingredients"` when the published event had them

- [ ] **Step 1: Failing tests:**
  - `test_events_carry_ingredients` (test_main): after a dry run, every `planned` and `dry_run` event has the same non-empty `ingredients` dict.
  - `test_measure_copies_ingredients` (test_learn): a published event with `ingredients={"music": "lofi"}` → its stats line has the same; an old event without it → no `ingredients` key.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** (add `ingredients=plan.ingredients` to the `planned` event and to `base`; in `measure`, `**({"ingredients": e["ingredients"]} if isinstance(e.get("ingredients"), dict) else {})`).
- [ ] **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat: record ingredients in ledger and stats`.

---

### Task 6: Sunday report: per-ingredient and posting-time results

**Files:**
- Modify: `engine/report.py` (`_weekly`, `build_report`, `main`)
- Test: `tests/test_report.py`

**Interfaces:**
- Consumes: `ingredients.NAMES`, `ingredients.value_of`, `ingredients.stand_in`
- Produces: `_weekly(week, lessons, recent, post_times) -> list[str]` where `recent` = stats from the last 60 days and `post_times: dict[str, str]` maps `post_id` → local `"HH:MM"` of its YouTube `published` event (built in `build_report` from `events`)

- [ ] **Step 1: Failing test** `test_sunday_report_ingredient_and_time_lines`: stats with `music` lofi (2 videos, stand-in 100 each) and trap (1, stand-in 10), published at 08:00 and 20:30 → Sunday text contains `"  music: lofi 2 videos, avg 100 | trap 1, avg 10"` and a line starting `"  posting time:"` listing `08:00` before `20:30` when 08:00 scores higher. Saturday text has neither.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** One line per ingredient with data, options best first by average stand-in (`{option} {n} videos, avg {x:.0f}` for the first, `{option} {n}, avg {x:.0f}` after, joined by ` | `); posting time over the last 28 days the same way. Malformed lines skipped. Existing truncation rules apply (warnings first).
- [ ] **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat: Sunday report shows ingredient and posting-time results`.

---

### Task 7: Weekly Play installs, docs, real-render check

**Files:**
- Create: `engine/installs.py`
- Modify: `engine/report.py`, `apps/scrollsmack/app.yaml`, `docs/setup.md`, `CLAUDE.md`
- Test: `tests/test_installs.py`, `tests/test_report.py`, `tests/test_renderer.py` (slow)

**Interfaces:**
- Produces: `weekly_installs(app: dict, day: date, *, http=requests) -> tuple[int, int] | None` = (sum of "Daily User Installs" for `day-6..day`, the same for the 7 days before); `None` when `app` has no `play_reports` block or anything fails (no message, type name only in a `log.warning`)
- `app.yaml` gains `play_reports: {bucket_secret: PLAY_REPORTS_BUCKET, sa_secret: PLAY_REPORTS_SA_JSON}`; the package comes from the `id=` of `store_url`

- [ ] **Step 1: Failing tests** (`tests/test_installs.py`, fake `http`):
  - `test_sums_two_weeks_across_month_files`: two monthly CSVs (UTF-16 with BOM, columns `Date,Package Name,...,Daily User Installs,...`) spanning a month boundary → exact `(this, prev)` sums.
  - `test_failure_returns_none_and_hides_secrets`: token exchange raises with the key text in the message → `None`, and `caplog.text` contains no part of the key.
  - `test_report_installs_line` (test_report): Sunday with `installs=(41, 33)` → `"  installs: 41 this week (prev 33)"`; `None` → `"  installs: unavailable"`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement `engine/installs.py`.** Service-account access token: RS256 JWT signed with `cryptography` (`iss` = `client_email`, `scope` = `https://www.googleapis.com/auth/devstorage.read_only`, `aud` = `https://oauth2.googleapis.com/token`, 1 h), exchanged at the token URL; then `GET https://storage.googleapis.com/storage/v1/b/{bucket}/o/{quote("stats/installs/installs_<package>_<YYYYMM>_overview.csv", safe="")}?alt=media` with `Authorization: Bearer`. Decode `utf-16`, parse with `csv.DictReader`. `report.main` calls it on Sundays only and passes the result into `build_report`.
- [ ] **Step 4: Docs.** `docs/setup.md` gets a section on giving the Play service account "View app information and download bulk reports (read-only)" in Play Console and setting the two secrets. `CLAUDE.md` gets a "Per-element learning" bullet: ingredients, the sampler constants, `ingredients` in ledger/stats, hook type recorded as requested, posting time reported only, installs via Play's bucket.
- [ ] **Step 5: Slow render check.** Add `test_real_render_each_ending` (marked `slow`): render `roast_card` with each ending; `ffprobe` succeeds and duration ≈ recipe length. Run `HYPERFRAMES_BROWSER_PATH=<Chrome> .venv/Scripts/python -m pytest -m slow -k each_ending`, then look at a last-frame screenshot of each to confirm the badge sits inside the safe zone.
- [ ] **Step 6: Run** the full fast suite → PASS.
- [ ] **Step 7: Commit** `feat: weekly Play installs in the Sunday report; docs`.
