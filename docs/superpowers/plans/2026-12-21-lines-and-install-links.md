# Shared Line Formats + Install Links Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Any new app gets ScrollSmack's proven line-card formats and per-platform tagged Play links, with ScrollSmack's posting unchanged.

**Architecture:** Content kind `roast` becomes the generic kind `line` (`copy/lines.yaml`); the three line recipes move to shared `recipes/` (the loader already skips recipes whose pool is empty). A default overlay partial renders lines for apps without their own. A pure `install_link()` builds Play referrer links; a `links` CLI prints them; the dashboard takes per-platform installs typed in by hand.

**Tech Stack:** Python 3 (stdlib + PyYAML), pytest, HyperFrames HTML partials.

**Spec:** `docs/superpowers/specs/2026-12-21-lines-and-install-links-design.md`

## Global Constraints
- ScrollSmack unchanged: same recipe ids, same weights (roast_card 2, roast_cutaway 1, riddle_countdown 1, clip_remix 0 + `{"instagram": 3}`), same 40 lines, same persona ingredient values, same rendered roast overlay.
- Recipe ids and the ingredient name `persona` are **not** renamed (stats/ledger key on them).
- Lines are verbatim (ScrollSmack: `tools/sync_roasts.py`), never AI-generated, never claim-checked.
- All burned-in text inside `SAFE_BOX` (x 80–950, y 220–1536).
- Link format: `{store_url}&referrer=` + URL-encoded `utm_source={platform}&utm_medium=profile&utm_campaign=marketing-engine`
  (Google Play referrer; Play Console filters acquisitions by UTM source; UTM campaign shows only under "ads and referrals").
- No Play service-account automation; installs are typed in.
- Commits: no `Co-Authored-By` trailer (Pratap's rule). Branch `design/lines-and-links`, never push `main`.
- Tests: `.venv/Scripts/python -m pytest` (fast); `-m slow` for real renders (`HYPERFRAMES_BROWSER_PATH` = system Chrome).

## Review Focus
1. Lines without a `persona` field (a new app's tips) → no persona ingredient, no "None" chip, cutaway gets a random clip. Test: Task 1 step 1, Task 3 step 1.
2. A line with no `subtitle` → default card has no empty/`None` subtitle. Test: Task 3 step 1.
3. `&`, `<`, quotes in a line → escaped in the default card. Test: Task 3 step 1.
4. `--installs` typo (`youtube=-1`, `yt=2`, `youtube=x`) → argparse error, nothing written; an old cache `{"total": 30}` still carries over and renders. Test: Task 5 step 1.
5. A leftover recipe file with `"content": "roast"` → silently drops a format. Test: Task 2 step 1 (no repo recipe uses `roast`; schema rejects it with a logged warning).

---

### Task 1: Rename content kind `roast` → `line`

**Files:**
- Modify: `engine/recipes.py:16` (`POOLS`), `engine/recipe.schema.json:8`, `engine/trend_recipes.py:26`, `engine/copywriter.py:64-70`, `engine/ingredients.py:81-85`, `tools/sync_roasts.py:4,13`, `apps/scrollsmack/recipes/{roast_card,roast_cutaway,riddle_countdown}.json` (`"content": "line"`)
- Move: `git mv apps/scrollsmack/copy/roasts.yaml apps/scrollsmack/copy/lines.yaml` (keep its header comment; update the filename in it)
- Test: `tests/test_ingredients.py`, `tests/test_planner.py`, `tests/test_main.py`, `tests/test_trend_recipes.py`, `tests/test_app_scrollsmack.py`, `tests/test_copywriter.py`, `tests/test_sync_roasts.py` (every `"roast"` kind / `roasts.yaml` fixture → `"line"` / `lines.yaml`)

**Interfaces:**
- Produces: `POOLS["line"] == "copy/lines.yaml"`; no `"roast"` key. `describe_content("line", item) -> str`. `options_for("persona", app, recipe)` returns persona keys only from items that have a non-empty `persona` field.

- [ ] **Step 1: Write the failing tests**
  - `test_app_scrollsmack.py::test_scrollsmack_app_loads_and_recipes_valid`: `len(pool(app, "line")) == 40`; ids set unchanged; add `weights == {"fact_card": 1, "problem_app": 1, "roast_card": 2, "clip_remix": 0, "roast_cutaway": 1, "riddle_countdown": 1}`.
  - `test_ingredients.py::test_persona_only_when_lines_have_personas`: app with `copy/lines.yaml` `[{"id": "tip-1", "headline": "Save first"}, {"id": "tip-2", "headline": "Then spend"}]` → `options_for("persona", app, LINE_RECIPE) == []`; ScrollSmack-style items with `persona` → `["grandma", ...]` as today.
  - `test_copywriter.py::test_describe_line`: `describe_content("line", {"id": "t-1", "headline": "H", "subtitle": "S"})` contains `"App line"`, `"H"`, `"S"` and not `"persona"`; with `persona: "The Grandma"` it contains `"The Grandma"`.
  - Update existing fixtures/tests that use `"roast"` kind or write `roasts.yaml`.

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest -q` → the new/updated tests FAIL (`KeyError: 'line'` / assertion).

- [ ] **Step 3: Implement** the renames listed under Files. `describe_content("line")` text: `App line (shown verbatim, do not repeat it): [persona X, ]headline "…"[, subtitle "…"]`. `sync_roasts.py` writes `lines.yaml`.

- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest -q` → all PASS. `grep -rn "\"roast\"\|roasts.yaml" engine tools tests apps recipes` → no hits except `test_sync_roasts` names.

- [ ] **Step 5: Commit** `refactor: generic line content kind (was roast)`

### Task 2: Shared line recipes + check-app lines rules

**Files:**
- Move: `git mv apps/scrollsmack/recipes/{roast_card,roast_cutaway,riddle_countdown}.json recipes/` (unchanged content)
- Create: `tests/fixtures/apps/newapp/copy/lines.yaml` (3 lines, no persona, one without subtitle)
- Modify: `engine/checkapp.py` (after the facts check), `tests/test_recipes.py:13`, `tests/test_renderer.py:27` (recipe() path lookup still works)
- Test: `tests/test_recipes.py`, `tests/test_checkapp.py`

**Interfaces:**
- Consumes: Task 1's `pool(app, "line")`.
- Produces: shared `recipes/roast_card.json`, `roast_cutaway.json`, `riddle_countdown.json`.

- [ ] **Step 1: Write the failing tests**
  - `test_recipes.py::test_no_recipe_uses_roast_kind`: every JSON in `recipes/` and `apps/*/recipes/` has `content != "roast"`; and `validate_recipe({..., "content": "roast"})` is non-empty.
  - `test_recipes.py::test_newapp_gets_line_formats`: `load_recipes(ROOT, load_app(<newapp fixture root>, "newapp"))` ids ⊇ `{"roast_card", "roast_cutaway", "riddle_countdown", "fact_card"}`; without `lines.yaml` those three are absent.
  - `test_checkapp.py::test_lines_need_id_and_short_headline`: a line missing `headline` → problem `"copy/lines.yaml: line <id> needs a headline"`; headline 41 chars → `"copy/lines.yaml: line <id> headline over 40 chars"`; no `lines.yaml` → no lines problem.
  - Task 1's ScrollSmack ids/weights test still passes (app folder no longer has the three files).

- [ ] **Step 2: Run** the tests → FAIL.

- [ ] **Step 3: Implement** the moves; in `check_app`, for each item of `_list(d / "copy" / "lines.yaml")`: require a safe `id` and a non-empty `headline` ≤ 40 chars. (Items without a safe id are already dropped by `pool`; report them too: `"copy/lines.yaml: every line needs a safe id"`.)

- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest -q` → PASS; `python -m engine.main check-app scrollsmack` → `ready`.

- [ ] **Step 5: Commit** `feat: line formats are shared recipes; check-app validates lines`

### Task 3: Default line card

**Files:**
- Create: `renderer/app_overlay.html` (same placeholder contract as `apps/scrollsmack/blocks/app_overlay.html`: `{{persona}} {{headline}} {{subtitle}} {{headline_size}} {{t}}`)
- Modify: `engine/renderer/hyperframes.py:101-105` (`block_app_overlay`)
- Test: `tests/test_renderer.py`, one slow test in the existing slow render tests

**Interfaces:**
- Consumes: Task 2's newapp fixture lines.
- Produces: `block_app_overlay` uses `apps/<app>/blocks/app_overlay.html` if present, else `renderer/app_overlay.html`. Never the fact-card fallback.

- [ ] **Step 1: Write the failing tests** (`test_renderer.py`, newapp-style app dict without `blocks/`):
  - `test_default_card_shows_headline_and_subtitle`: `build_html(recipe("roast_card"), COPY, {"id": "t-1", "headline": "Save first", "subtitle": "Then spend"}, NEWAPP, SRCS)` contains both strings, `"{{" not in h`, and no `"None"`.
  - `test_default_card_without_subtitle_or_persona`: line `{"id": "t-2", "headline": "Only this"}` → no `"None"`, no `"PERSONA"`, no empty subtitle element (`id="ov-s"` absent or the partial hides empty text — pick one and assert it).
  - `test_default_card_escapes`: headline `Tom & <b>"Jerry"</b>` → `htmllib.escape(...)` present, raw `<b>` absent.
  - `test_scrollsmack_overlay_unchanged`: existing `test_roast_text_verbatim_in_html` still passes (`PERSONA: The Grandma`).
  - Slow: render one `roast_card` for the newapp fixture; frame at the card's midpoint is not blank and text stays inside `SAFE_BOX`.

- [ ] **Step 2: Run** → FAIL (today's fallback is the fact card: subtitle missing).

- [ ] **Step 3: Implement** the partial: brand CSS vars from `base.html.tpl` (`--bg --accent --accent2 --text --muted`), a card ~870 px wide at x ≥ 80, persona chip and subtitle omitted when empty (empty placeholder must leave no visible element: e.g. hide with `:empty { display: none }`), punch-in + small shake like ScrollSmack's. `block_app_overlay` picks the partial path, everything else unchanged.

- [ ] **Step 4: Run** fast tests and `-m slow -k default_card` → PASS. Pull a frame sheet (`ffmpeg ... tile=9x1`) and look at it.

- [ ] **Step 5: Commit** `feat: default line card for apps without their own overlay`

### Task 4: Install links + `links` command

**Files:**
- Create: `engine/links.py`
- Modify: `engine/main.py:247-276` (subcommand `links <name>`), `apps/scrollsmack/app.yaml:3` and `tests/fixtures/apps/newapp/app.yaml:4` (remove `bio_link`)
- Test: `tests/test_links.py`

**Interfaces:**
- Produces: `install_link(app: dict, platform: str) -> str`; `main(root: Path, name: str) -> int` prints `"<platform>: <link>"` per **enabled** platform, returns 0.

- [ ] **Step 1: Write the failing tests** (`tests/test_links.py`):
  - `test_install_link_format`: `install_link({"store_url": "https://play.google.com/store/apps/details?id=com.demo.app"}, "youtube") == "https://play.google.com/store/apps/details?id=com.demo.app&referrer=utm_source%3Dyoutube%26utm_medium%3Dprofile%26utm_campaign%3Dmarketing-engine"`.
  - `test_link_roundtrip`: `parse_qs(urlparse(link).query)` gives `id == ["com.demo.app"]` and `parse_qs(referrer)["utm_source"] == ["instagram"]`.
  - `test_links_only_enabled_platforms` (capsys): newapp-like app with youtube enabled, tiktok disabled → output has `youtube:` and not `tiktok:`.

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_links.py -q` → FAIL (no module).

- [ ] **Step 3: Implement** with `urllib.parse.urlencode` for the referrer value, appended with `&` (Play URLs always carry `?id=`; raise `ValueError` if `store_url` has no `id=`). Wire `links` in `main.py` like `check-app`.

- [ ] **Step 4: Run** tests → PASS; `.venv/Scripts/python -m engine.main links scrollsmack` prints 3 links (youtube, tiktok, instagram).

- [ ] **Step 5: Commit** `feat: per-platform tagged Play links (links command); drop unused bio_link`

### Task 5: Dashboard installs per platform

**Files:**
- Modify: `tools/dashboard_data.py` (`--installs` parsing, `collect`, `summarize` adds per-platform `views` total), `tools/dashboard.html:118-124`
- Test: `tests/test_dashboard_data.py`

**Interfaces:**
- Produces: `parse_installs(text: str) -> dict` → `"31"` → `{"total": 31}`; `"youtube=1,instagram=0,tiktok=0,other=3"` → `{"total": 4, "by_platform": {"youtube": 1, "instagram": 0, "tiktok": 0, "other": 3}}`. Keys allowed: `youtube instagram tiktok facebook other`; values ints ≥ 0; else `ValueError`. `collect(..., installs: tuple[dict, str] | None)` stores `{**parsed, "as_of": date}`.

- [ ] **Step 1: Write the failing tests**
  - `test_parse_installs_forms`: the two examples above.
  - `test_parse_installs_rejects`: `"youtube=-1"`, `"yt=2"`, `"youtube=x"`, `""` → `ValueError`.
  - `test_main_bad_installs_writes_nothing` (tmp cache dir): `main(["a", "--installs", "yt=2", "--installs-date", "2026-12-21"])` raises `SystemExit` and no `cache/dashboard_a.json` is created.
  - `test_installs_carry_over`: update to `installs=({"total": 31}, "2026-12-16")`; old cache `{"total": 30, "as_of": ...}` still carries over unchanged.
  - `test_page_shows_platform_installs`: `render_page` of data with `by_platform` contains the per-platform numbers' JSON (template logic is checked by eye in Step 4).

- [ ] **Step 2: Run** → FAIL.

- [ ] **Step 3: Implement**: argparse `--installs` as string, parsed with `parse_installs` (on `ValueError` → `ap.error(...)`). `summarize` platforms gain `"views": sum`. Template: the total KPI stays; each platform KPI gets `installs N · X per 1,000 views` when `D.installs.by_platform[p]` exists (`X = N / views * 1000`, 1 decimal, "—" when views is 0); `other` shows on the installs KPI as "untagged".

- [ ] **Step 4: Run** tests → PASS; `python tools/dashboard_data.py scrollsmack --installs youtube=0,instagram=0,tiktok=0,other=1 --installs-date 2026-12-21`, open `cache/dashboard_scrollsmack.html` and check the cards. (Don't republish the claude.ai page unless Pratap asks.)

- [ ] **Step 5: Commit** `feat: dashboard installs per platform`

### Task 6: Onboarding docs + CLAUDE.md

**Files:**
- Modify: `.claude/skills/add-app/SKILL.md` (§2: draft `copy/lines.yaml` verbatim from the app's own strings, source file in a YAML comment, no bio_link; §4: Pratap approves lines with facts; §5: run `links <slug>`, set each profile link before going live), `docs/add-an-app.md` (same), `CLAUDE.md` (roast rule → `copy/lines.yaml`; new rule: lines verbatim or approved, never generated; shared line recipes; `links` command and dashboard `--installs` form under Run)

- [ ] **Step 1:** Edit the three files. **Step 2:** `.venv/Scripts/python -m pytest -q` → PASS (docs-only).
- [ ] **Step 3: Commit** `docs: lines + install links in onboarding and CLAUDE.md`

### After merge (manual, listed in the PR)
- YouTube channel link → `links scrollsmack` youtube link (Claude via Studio, verify on the public channel header).
- Instagram bio Play link → instagram link (Pratap, phone app).
- TikTok bio link → tiktok link if TikTok allows it on this account; otherwise accept untagged.
- About a week later: Play Console → acquisition → filter by UTM source and confirm `youtube`/`instagram` appear.
