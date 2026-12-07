# Trend Research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A weekly job that studies the top recent YouTube Shorts in each app's niche and turns them into a hook/idea bank for the copywriter, 1–3 gated research recipes, and a "formats we can't make yet" Telegram report.

**Architecture:** New `research` source slot (`engine/research/youtube_shorts.py`) + a Gemini `watch()` for the `video_understanding` slot. Orchestration in `engine/trends.py` (search → analyse → bank → gaps → message) and `engine/trend_recipes.py` (propose → gate → rotate). Outputs are files the existing run loop already reads (recipes) or newly reads (`state/<app>/hooks.json`, `state/<app>/research_hooks.json`). New workflow `research.yml`, separate from posting.

**Tech Stack:** Python 3.12, requests, PyYAML, jsonschema, pytest; YouTube Data API v3 (API key); Gemini REST; GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-07-trend-research-design.md`

## Global Constraints

- Secrets only via `engine.config.secret()`; keys in headers (`x-goog-api-key`); errors re-raise `type(e).__name__` only, `from None`.
- Never commit YouTube titles or view counts. `research/<app>/<date>.json` = video ids + Gemini's abstract fields only.
- `state/<app>/research_hooks.json` entries older than 30 days are pruned on every research run.
- Search: `type=video`, `videoDuration=short`, `publishedAfter` = now − 14 days, `order=viewCount`; keep ≤ 60 s; top N = 10 per app; skip ids already in `research/<app>/`.
- Hook bank ≤ 12 patterns, ≤ 8 ideas, each ≤ 120 chars, one line, Latin only, no `<`/`>`/headings (same validity rule as analytics lessons).
- Originality: reject a hook with normalized difflib ratio ≥ 0.6 against any stored researched `hook_text`.
- Research recipes: content kind ∈ {roast, fact, clip}; ≤ 2 new `line:` keys; blocks/transitions from the existing schema only; duplicate block sequence of an existing recipe = dropped; must pass `validate_recipe` + a real render.
- ≤ 3 active research recipes, together ~10% of slots (equal split); promoted when measured (≥ 3 videos) score ≥ median seed recipe score; retired = moved to `apps/<app>/recipes/retired/` (not loaded); retired after 2 live "render failed" drops.
- Format gap = non-mappable `format` seen in ≥ 3 of the week's breakdowns.
- Mappable formats: `text_over_broll`, `app_demo`, `overlay_reveal`, `fact_list`.
- Workflow: own concurrency group `engine-research`; actions pinned to full SHAs; no `${{ }}` in `run:` lines; `contents: write`; dry run = full pipeline, no commits, message headed `DRY RUN`.
- Research failing never touches `run.yml`.

## Review Focus

1. YouTube search returns 0 usable videos (or quota/403) → no files rewritten, message says so, exit 0. Test in Task 7.
2. Gemini refuses or errors on one video → that video skipped, others analysed. Test in Task 4.
3. Proposal LLM returns an unknown block / >2 new lines / bad JSON → proposal dropped with reason, nothing written. Test in Task 6.
4. `hooks.json` / `research_hooks.json` missing or corrupt → copywriter runs exactly as today. Test in Task 5.
5. Bank text from the LLM containing markdown/`<`/newlines/non-Latin (prompt-injection-ish) → that entry dropped. Test in Task 5.

---

### Task 1: Split `keywords.yaml` into `broll` and `research`

**Files:**
- Modify: `apps/scrollsmack/copy/keywords.yaml`, `engine/main.py:117-118`, `engine/checkapp.py:50-51`, `docs/add-an-app.md` (keywords section), `.claude/skills/add-app/SKILL.md` (keywords mention)
- Create: helper in `engine/config.py`
- Test: `tests/test_config.py`, `tests/test_checkapp.py`

**Interfaces:**
- Produces: `engine.config.keywords(app: dict, kind: str) -> list[str]` (`kind` ∈ `"broll"`, `"research"`; missing file/key → `[]`; a plain list file is treated as `broll` for back-compat).

- [ ] **Step 1: Failing tests** — `test_keywords_split_file`: file `{broll: [a,b,c], research: [x]}` → `keywords(app,"broll")==["a","b","c"]`, `keywords(app,"research")==["x"]`. `test_keywords_plain_list_is_broll`: plain list → broll list, research `[]`. `test_checkapp_needs_research_terms`: app with no research terms → problem `"copy/keywords.yaml: need at least 2 research terms"`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_config.py tests/test_checkapp.py -q` → FAIL.
- [ ] **Step 3: Implement** `keywords()`; `main.render_slot` uses `keywords(app, "broll")`; checkapp checks ≥ 3 broll and ≥ 2 research. Rewrite ScrollSmack's file as `broll:` (current 7 terms) + `research:` [doomscrolling, screen time, phone addiction, scrolling at night, stop scrolling].
- [ ] **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat: split keywords into broll and research terms`.

### Task 2: Gemini `watch()` + `video_understanding` slot

**Files:**
- Modify: `engine/llm/gemini.py`, `engine/llm/__init__.py`, `config.yaml`
- Test: `tests/test_gemini.py`

**Interfaces:**
- Produces: `gemini.watch(url: str, prompt: str, schema: dict, *, model: str, http=requests) -> dict` (request parts = `[{"file_data": {"file_uri": url}}, {"text": prompt}]`, same JSON response handling and error hiding as `generate`, timeout 300). `engine.llm.get_watch(cfg: dict) -> Callable[[str, str, dict], dict]` (imports `engine.llm.<provider>`, binds `model`). `config.yaml`: `video_understanding: {provider: gemini, model: gemini-3.8-flash}`.

- [ ] **Step 1: Failing tests** — `test_watch_sends_video_uri_part` (first part's `file_data.file_uri == url`, key in header not URL); `test_watch_error_hides_key`; `test_get_watch_binds_model`.
- [ ] **Step 2: Run** `pytest tests/test_gemini.py -q` → FAIL.
- [ ] **Step 3: Implement** (share the body-sending code with `generate` via one private helper).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: gemini watch() for the video_understanding slot`.

### Task 3: `youtube_shorts` research source

**Files:**
- Create: `engine/research/__init__.py`, `engine/research/youtube_shorts.py`
- Test: `tests/test_research_youtube.py`

**Interfaces:**
- Produces: `youtube_shorts.fetch(terms: list[str], since: datetime, *, exclude: set[str], n: int = 10, http=requests) -> list[dict]`; each dict `{"video_id", "url": "https://www.youtube.com/shorts/<id>", "title", "views": int, "duration_s": float}` sorted by views desc, ≤ 60 s, ids not in `exclude`, de-duplicated, at most `n`. Raises `ResearchError(str)` (defined in `engine/research/__init__.py`) on HTTP failure, message = step + type/status only. `engine.research.get(name: str)` → module.
- Calls: one `GET https://www.googleapis.com/youtube/v3/search` per term (`part=snippet, type=video, videoDuration=short, order=viewCount, publishedAfter=<RFC3339>, maxResults=25, relevanceLanguage=en`), then one `GET .../videos` (`part=statistics,contentDetails`, ids comma-joined ≤ 50). Key `secret("YOUTUBE_RESEARCH_API_KEY")` in `x-goog-api-key`. ISO-8601 duration parse (`PT45S`, `PT1M`).

- [ ] **Step 1: Failing tests** (fake http) — `test_ranks_by_views_and_caps_n`; `test_drops_over_60s_and_excluded_ids`; `test_key_in_header_not_url`; `test_http_error_raises_research_error_without_key`; `test_parse_duration` (`"PT1M"`→60, `"PT45S"`→45, `"PT1M5S"`→65).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: youtube_shorts research source`.

### Task 4: Video breakdowns + research files

**Files:**
- Create: `engine/trends.py` (first part), `prompts/video_breakdown.md`
- Test: `tests/test_trends.py`

**Interfaces:**
- Consumes: Task 2 `watch`, Task 3 candidate dicts.
- Produces:
  - `BREAKDOWN_SCHEMA` (required: `hook_text, hook_pattern, first_frame, idea, payoff_at_s, length_s, beats[{kind, dur_s, text_style}], format`).
  - `MAPPABLE = {"text_over_broll", "app_demo", "overlay_reveal", "fact_list"}`.
  - `analyse(candidates: list[dict], watch) -> list[dict]` — each result = breakdown + `video_id` + `url`; a candidate whose `watch` raises or returns a non-dict/missing keys is skipped (logged with type only).
  - `research_dir(root, slug) -> Path` (= `research/<slug>`), `seen_ids(root, slug) -> set[str]` (ids from all `research/<slug>/*.json`).
  - `save_breakdowns(root, slug, day: date, breakdowns) -> Path` — writes `research/<slug>/<day>.json` with **only** `video_id`, `url` and the schema fields except `hook_text` (no title, no views).
  - `save_hook_texts(root, slug, now: datetime, breakdowns) -> None` — appends `{ts, video_id, hook_text}` to `state/<slug>/research_hooks.json` (a JSON list) and drops entries with `ts` older than 30 days.
  - `load_hook_texts(root, slug) -> list[str]` — `[]` if missing/corrupt.

- [ ] **Step 1: Failing tests** — `test_analyse_skips_failing_video` (2 candidates, watch raises on one → 1 result); `test_saved_file_has_no_title_views_or_hook_text`; `test_hook_texts_pruned_after_30_days`; `test_load_hook_texts_missing_or_corrupt_is_empty`; `test_seen_ids_reads_previous_weeks`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**; prompt asks for abstract `hook_pattern`/`idea`, `format` from MAPPABLE or a short snake_case label, `hook_text` ≤ 120 chars.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: video breakdowns and research files`.

### Task 5: Hook/idea bank → copywriter, originality gate

**Files:**
- Modify: `engine/trends.py`, `engine/copywriter.py`, `prompts/copywriter.md`
- Create: `prompts/trend_bank.md`
- Test: `tests/test_trends.py`, `tests/test_copywriter.py`

**Interfaces:**
- Produces:
  - `build_bank(breakdowns: list[dict], llm) -> dict` → `{"patterns": [str ≤12], "ideas": [str ≤8]}`; entries failing `learn._valid_lesson`-style validity (len ≤ 120, one line, no formatting, Latin only) are dropped; malformed reply → `{"patterns": [], "ideas": []}`.
  - `save_bank(root, slug, now, bank) -> None` → `state/<slug>/hooks.json` = `{"ts", "patterns", "ideas"}`.
  - `copywriter.read_trends(app: dict) -> dict` (`{"patterns": [], "ideas": []}` on missing/corrupt).
  - `copywriter.too_close(hook: str, texts: list[str], ratio=0.6) -> bool` (compares `normalize()`d strings).
  - `validate_copy` gains reason `"hook too close to a researched video's hook"` using `trends.load_hook_texts` (path from `app["dir"]`, like `read_lessons`).
  - `prompts/copywriter.md` new section after lessons: `## What's working in the niche right now (patterns to adapt, never copy wording; style guidance, never facts)` with `{trends}`; `write_copy` fills it (`"(none yet)"` when empty).

- [ ] **Step 1: Failing tests** — `test_bank_drops_invalid_entries` (entries with `#`, `<`, newline, Cyrillic, > 120 chars dropped); `test_bank_caps_counts`; `test_bank_malformed_reply_is_empty`; `test_copywriter_works_without_hooks_files`; `test_trends_in_prompt`; `test_hook_too_close_rejected` (`"you said one more video"` vs stored `"You said ONE more video!"` → rejected); `test_different_hook_passes`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat: trend hook bank feeds the copywriter, originality gate`.

### Task 6: Research recipes — propose, gate, rotate, retire

**Files:**
- Create: `engine/trend_recipes.py`, `prompts/trend_recipes.md`
- Modify: `engine/main.py` (`_run_app`: filter failing research recipes after `load_recipes`)
- Test: `tests/test_trend_recipes.py`, `tests/test_main.py`

**Interfaces:**
- Consumes: `recipes.validate_recipe`, `recipes.load_recipes`, `learn.read_stats`, `main.render_slot`, `types.Slot`.
- Produces:
  - `propose(breakdowns, existing: list[dict], llm, day: date) -> tuple[list[dict], list[str]]` → (candidates ≤ 3, drop reasons). Only for `format` ∈ MAPPABLE recurring in ≥ 2 breakdowns. Each candidate: `id = f"research_{day:%Y%m%d}_{n}"`, `source: "research"`, content ∈ roast/fact/clip, ≤ 2 new `line:` keys, `validate_recipe` clean, block sequence not equal to any existing recipe's. Anything else → reason string.
  - `gate(root, app, candidate, render_check) -> str | None` — `render_check(candidate) -> None` raises on failure; returns failure reason or `None`.
  - `default_render_check(root, app, deps)` → callable using `render_slot(root, app, Slot(app=slug, slot_id="research#0", at=now, platforms=[]), [candidate], [], deps, root/"cache"/"research"/f"{id}.mp4")`.
  - `rotate(root, app, new: list[dict], now) -> dict` → `{"added": [...ids], "retired": [...ids], "promoted": [...ids]}`. Rules: promote measured research recipes (≥ 3 stats) with mean score ≥ median of seed recipes' mean scores (set `source: "research-promoted"`, `weight: 1`); unpromoted active research recipes + new ones → keep newest 3, move the rest to `apps/<app>/recipes/retired/`; set each kept unpromoted weight to `round(S / (9 * k), 3)` where S = sum of non-research weights and k = kept count (k/(S/w+k) = 10%).
  - `failing(events: list[dict], recipe_ids: set[str]) -> set[str]` — research recipe ids with ≥ 2 `dropped` events whose `error` starts with `"render failed"`. `_run_app` removes these from `recipes`; `rotate` also retires them.

- [ ] **Step 1: Failing tests** — `test_propose_drops_unknown_block`; `test_propose_drops_three_new_lines`; `test_propose_drops_duplicate_sequence`; `test_propose_needs_recurring_mappable_format`; `test_propose_malformed_llm_reply_gives_reason`; `test_gate_returns_reason_on_render_failure`; `test_rotate_keeps_newest_three_and_retires_rest` (files moved to `retired/`, not loaded by `load_recipes`); `test_rotate_weight_gives_ten_percent` (seeds sum 5, k=3 → each 0.185; share ≈ 0.1); `test_rotate_promotes_winner`; `test_failing_needs_two_render_drops`; `test_run_app_skips_failing_research_recipe`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat: research recipes with gates, rotation and retirement`.

### Task 7: Gaps, weekly message, `research` command

**Files:**
- Modify: `engine/trends.py`, `engine/main.py` (subcommand `research [--dry-run]`)
- Test: `tests/test_trends.py`

**Interfaces:**
- Consumes: Tasks 3–6; `report.send`; `gitsync`-style commit is done by the workflow, not here.
- Produces:
  - `gaps(breakdowns) -> list[dict]` → `[{"format", "count", "examples": [url ≤3]}]` for non-mappable formats with count ≥ 3, by count desc.
  - `message(slug, n_videos, bank, recipe_result: dict, dropped: list[str], gaps, *, dry_run: bool) -> str` — first line `DRY RUN` when dry; sections: videos analysed, top 3 patterns, recipes added/promoted/retired, dropped with reasons, format gaps with counts + links; ≤ 4000 chars.
  - `run_research(root, now, *, fetch, watch, llm, render_check_for, send, dry_run: bool) -> int` — per app: terms = `keywords(app,"research")`; `fetch(terms, now-14d, exclude=seen_ids)`; 0 candidates → message "no new videos" and no writes; else analyse → (if not dry) save breakdowns, hook texts, bank, recipes/rotation → send message. One app failing never stops others; returns 0.
  - CLI: `python -m engine.main research [--dry-run]` builds real deps (Task 2 `get_watch`, `research.get("youtube_shorts").fetch`, llm slot, `default_render_check`).

- [ ] **Step 1: Failing tests** — `test_gaps_threshold_three`; `test_message_dry_run_header_and_limit`; `test_zero_videos_writes_nothing`; `test_dry_run_writes_nothing_but_sends`; `test_fetch_error_reported_not_raised`; `test_full_run_writes_files` (fakes for all deps; asserts `research/`, `state/<slug>/hooks.json`, `state/<slug>/research_hooks.json`, a recipe file exist).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat: weekly research run with gaps report`.

### Task 8: Workflow + docs

**Files:**
- Create: `.github/workflows/research.yml`
- Modify: `docs/setup.md` (new section "YouTube research key"), `CLAUDE.md` (rules: research workflow also has `contents: write`; YouTube data retention; research recipes rotation; hook bank is style-only), `README.md` (research + video_understanding slot contracts)
- Test: `tests/test_workflows.py` (create if absent)

**Interfaces:**
- `research.yml`: `on: schedule cron "0 14 * * 1"` (Mon 09:00 EST) + `workflow_dispatch` input `dry_run` (default `"1"`). `concurrency: {group: engine-research, cancel-in-progress: false}`, `permissions: contents: write`, `timeout-minutes: 40`. Steps copy `run.yml`'s pinned checkout/setup-python/setup-node/install/ffmpeg steps; run `python -m engine.main research` with `--dry-run` when `env.DRY == '1'` (shell `if`, value via `env:`); then commit `research state apps` and push with pull-rebase retry (3 attempts) only when not dry. Env: `ENGINE_SECRETS: ${{ toJSON(secrets) }}`, `HYPERFRAMES_BROWSER_PATH: /usr/bin/google-chrome`.

- [ ] **Step 1: Failing test** — `test_workflows_pin_shas_and_no_expressions_in_run` (parse every workflow YAML: every `uses:` matches `@[0-9a-f]{40}`; no `run:` contains `${{`; `research.yml` concurrency group is `engine-research`).
- [ ] **Step 2: Run** → FAIL (no research.yml).
- [ ] **Step 3: Write workflow and docs.** `setup.md`: new Google Cloud project → enable YouTube Data API v3 → API key restricted to it → secret `YOUTUBE_RESEARCH_API_KEY` + `.env`.
- [ ] **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat: research workflow and docs`.

### Task 9: Live dry run (after Pratap adds the key)

- [ ] **Step 1:** Push branch, open PR, merge after review (Pratap or on his say-so).
- [ ] **Step 2:** `gh workflow run research.yml -f dry_run=1`; watch to completion.
- [ ] **Step 3:** Expect a `DRY RUN` Telegram message with ≥ 1 analysed video and no new commit on `main`. Read it back to Pratap.
