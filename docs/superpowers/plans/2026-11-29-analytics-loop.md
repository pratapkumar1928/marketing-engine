# Analytics Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the engine learn from its own results. Three days after a YouTube Short posts, pull its stats. Then use
the scores to steer which recipe gets picked, and to write short lessons that the copywriter reads.

**Architecture:** A new `learn` command runs as one more step of every `run.yml` job. The step is
`continue-on-error`, so analytics can never block a post. It measures each published YouTube video once, when it
is at least 3 days old. It uses the YouTube Analytics API and writes one line per video to `state/<app>/stats.jsonl`.
The planner multiplies recipe weights by a bounded factor taken from those scores. After every 5 new
measurements, Gemini writes one lesson into `state/<app>/lessons.jsonl`. The newest 8 lessons go into the
copywriter prompt as style guidance. The claim checker is unchanged, and the lessons are never treated as facts.

**Tech Stack:** Python 3.12, `requests`, YouTube Analytics API v2 (`youtubeAnalytics.googleapis.com/v2/reports`),
the existing Gemini LLM slot, pytest.

**Spec:** this plan is its own spec (feature agreed in chat on 2026-11-29). The base design is
`docs/superpowers/specs/2026-11-24-marketing-engine-design.md`.

## Global Constraints

- $0/month: free APIs only. The Analytics API is free, and its quota is far above one call per run.
- YouTube only. TikTok inbox drafts have no stats API we can use (`post_id` is an inbox file id).
- Secrets rule from `CLAUDE.md`: no token in any URL, log or exception. Errors re-raise `type(e).__name__` only,
  `from None`.
- `learn` must never change `ledger.jsonl`. Stats and lessons live in their own files under `state/<app>/`.
- Nothing about posting changes: slot counts, ramp-up (`2 + weeks`), dry-run and safety rules all stay as they are.
- One measurement per video, taken at age ≥ 3 days (age = now − the `published` event's `ts`).
- Score = `views * averageViewPercentage / 100` ("watched views").
- Planner factor per recipe = `clamp(mean_score(recipe) / mean_score(all), 0.5, 2.0)`. It is used only when the app
  has ≥ 5 measured videos and the recipe has ≥ 3. Otherwise the factor is 1.0.
- A lesson is ≤ 160 characters on one line. It passes the copywriter's formatting and non-Latin checks.
- New OAuth scope: `https://www.googleapis.com/auth/yt-analytics.readonly`, added next to `youtube.upload`. This
  needs a new refresh token (a manual step for Pratap, documented in Task 6).

## Review Focus

1. **Old refresh token without the analytics scope**: the API returns 403. `learn` logs `analytics: 403`, writes
   nothing and exits 0, and posting goes on as before. (Task 3 test `test_fetch_error_writes_nothing`.)
2. **Analytics lag**: a video at 3 days may not be in the report yet. Skip it, and try again on the next run. Once
   it is ≥ 7 days old, record zeros with `"missing": true`, so it never stays pending forever.
   (Task 3 tests `test_missing_video_retried_before_7_days` and `test_missing_video_zero_after_7_days`.)
3. **Too little data** (now: one real post): the planner must behave exactly as it does today.
   (Task 4 test `test_no_bias_below_min_samples`.)
4. **Bad lesson from the model** (markdown, `<`/`>`, too long, more than one line, look-alike letters): reject it,
   save nothing, and try again after the next measurement. (Task 5 test `test_bad_lesson_not_saved`.)
5. **Two runs commit `stats.jsonl` at once**: union merge, the same as the ledger. Duplicate `post_id` lines are
   harmless because the reader keeps the first. (Task 3 test `test_duplicate_stats_lines_count_once`, plus the
   `.gitattributes` line.)

---

### Task 1: Record the hook in post events

The ledger stores the recipe, the combo and the caption, but not the hook. Lessons need the hook.

**Files:**
- Modify: `engine/main.py` (the `base = {...}` dict in `_run_app`)
- Test: `tests/test_main.py`

**Interfaces:**
- Produces: every `dry_run` / `publishing` / `published` / `failed` event carries `"hook": copy.hook`.

- [ ] **Step 1: Write the failing test**

```python
def test_post_events_carry_hook(root):
    calls = Calls()
    run(root, NOW, deps=fake_deps(root, calls), dry_run=True)
    posts = [e for e in ledger(root) if e["event"] == "dry_run"]
    assert posts and all(e["hook"] == "h" for e in posts)
```

- [ ] **Step 2: Run it to verify it fails.** Run `pytest tests/test_main.py::test_post_events_carry_hook -v`. Expected: FAIL with `KeyError: 'hook'`.
- [ ] **Step 3: Add `"hook": copy.hook` to `base` in `_run_app`.**
- [ ] **Step 4: Run `pytest -q`.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: record the hook in post events`.

---

### Task 2: Analytics client

**Files:**
- Modify: `engine/publishers/youtube.py` (pull the token refresh out of `publish`)
- Create: `engine/analytics.py`
- Test: `tests/test_analytics.py`, and `tests/test_publishers_youtube.py` must still pass unchanged

**Interfaces:**
- Produces: `youtube.access_token(app: dict, *, http=requests) -> str`. The step name stays `"yt token"`, and
  `publish` now calls it.
- Produces: `analytics.fetch_stats(app: dict, video_ids: list[str], start: date, end: date, *, http=requests) -> dict[str, dict]`.
  It maps each video id to `{"views": int, "avp": float, "likes": int, "shares": int, "subs": int}`. Ids missing from
  the report are missing from the dict. Any HTTP or parse error raises `AnalyticsError(f"analytics: {type} {status}")`
  `from None`.

- [ ] **Step 1: Write the failing tests** with a fake `http` whose `request(method, url, **kw)` records its calls:

```python
def test_fetch_parses_rows(): ...
    # fake returns columnHeaders [video, views, averageViewPercentage, likes, shares, subscribersGained]
    # and rows [["abc", 120, 45.5, 3, 1, 0]]
    assert fetch_stats(APP, ["abc", "zzz"], D0, D1, http=fake) == {
        "abc": {"views": 120, "avp": 45.5, "likes": 3, "shares": 1, "subs": 0}}

def test_request_shape():
    # GET https://youtubeanalytics.googleapis.com/v2/reports, the token in the Authorization header only, and params:
    # ids=channel==MINE, dimensions=video, filters=video==abc,zzz, startDate/endDate as ISO,
    # metrics=views,averageViewPercentage,likes,shares,subscribersGained
    assert "access_token" not in recorded_url and "Bearer" in recorded_headers["Authorization"]

def test_chunks_of_50_ids(): ...      # 120 ids -> 3 report calls
def test_error_hides_token(): ...      # a 403 whose body echoes the token -> AnalyticsError, message has no token
```

- [ ] **Step 2: Run** `pytest tests/test_analytics.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement.** Read headers by name (`columnHeaders[i]["name"]`), not by position. Each chunk is one
  `GET` with `params=`.
- [ ] **Step 4: Run** `pytest tests/test_analytics.py tests/test_publishers_youtube.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: YouTube Analytics client`.

---

### Task 3: Measure published videos (`learn` part 1)

**Files:**
- Create: `engine/learn.py`
- Modify: `.gitattributes` (add `state/**/stats.jsonl merge=union`)
- Test: `tests/test_learn.py`

**Interfaces:**
- Consumes: `fetch_stats` (Task 2), `ledger.read` / `ledger.append`.
- Produces: `learn.stats_path(root, slug) -> Path` (`state/<slug>/stats.jsonl`).
- Produces: `learn.read_stats(root, slug) -> list[dict]`, de-duplicated by `post_id`, keeping the first line.
- Produces: `learn.measure(root: Path, app: dict, now: datetime, *, fetch=fetch_stats) -> list[dict]`. It returns
  the new stats lines.
- A stats line is `{ts, slot_id, post_id, recipe, combo, hook, caption_text, age_days, views, avp, likes, shares,
  subs, score, missing?}`. Old events without `hook` store `hook: ""`.

- [ ] **Step 1: Write the failing tests**:
  - `test_measures_only_youtube_published_3_days_old`: the ledger holds YouTube `published` events at 2 and 4 days
    old, plus a TikTok one. The fake fetch is called with exactly the 4-day id, and one line is written with
    `score == views*avp/100`.
  - `test_already_measured_not_refetched`: a second `measure` the same day makes no fetch call and writes no line.
  - `test_missing_video_retried_before_7_days`: 5 days old and absent from the fetch result, so nothing is written.
  - `test_missing_video_zero_after_7_days`: 8 days old and absent, so a line with zeros and `missing: True` is written.
  - `test_fetch_error_writes_nothing`: fetch raises `AnalyticsError`, so `measure` raises it and the file is unchanged.
  - `test_duplicate_stats_lines_count_once`: two lines with the same `post_id` give one entry from `read_stats`.
- [ ] **Step 2: Run** `pytest tests/test_learn.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `measure`.** Use `start = oldest pending published date` and `end = now.date()`, both in
  UTC. Make one `fetch` call for all pending ids.
- [ ] **Step 4: Run** `pytest tests/test_learn.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: measure published Shorts at 3 days`.

---

### Task 4: Planner bias toward winners

**Files:**
- Modify: `engine/planner.py`, and `engine/main.py` (`render_slot` passes the stats)
- Test: `tests/test_planner.py`

**Interfaces:**
- Consumes: `learn.read_stats` (Task 3).
- Produces: `planner.recipe_factors(stats: list[dict], min_total=5, min_each=3) -> dict[str, float]`. It returns
  `{}` below `min_total`. Recipes below `min_each` are left out, so their factor is 1.0.
- Changes: `plan_slot(..., stats: list[dict] = ())`. The weights become
  `r["weight"] * factors.get(r["id"], 1.0)`. The rule against the same recipe twice in a row and the 14-day
  cooldown are unchanged.

- [ ] **Step 1: Write the failing tests**:
  - `test_no_bias_below_min_samples`: with 4 stats lines, `recipe_factors` returns `{}`, and `plan_slot` picks
    exactly what it picks today for seeds 0–19.
  - `test_factor_is_ratio_to_mean_and_clamped`: r1 scores 300 ×3 and r2 scores 100 ×3, so the overall mean is 200,
    giving r1 = 1.5 and r2 = 0.5. Scores of 1000 vs 0 clamp to 2.0 and 0.5.
  - `test_all_zero_scores_no_bias`: 6 lines all scoring 0 give `{}` (no division by zero).
  - `test_bias_shifts_picks`: r1 has factor 2.0 and r2 has 0.5. Over 400 seeds with no `planned` history, r1 is
    picked more than 70% of the time.
  - `test_unknown_recipe_in_stats_ignored`: a stats line for a deleted recipe causes no error.
- [ ] **Step 2: Run** `pytest tests/test_planner.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** In `render_slot`, call `plan_slot(..., stats=learn.read_stats(root, app["slug"]))`.
- [ ] **Step 4: Run** `pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: planner leans toward recipes that score well`.

---

### Task 5: Lessons the copywriter reads

**Files:**
- Modify: `engine/learn.py`, `engine/copywriter.py`, `prompts/copywriter.md`
- Create: `prompts/lessons.md`
- Test: `tests/test_learn.py`, `tests/test_copywriter.py`

**Interfaces:**
- Produces: `learn.lessons_path(root, slug) -> Path` (`state/<slug>/lessons.jsonl`; each line is
  `{ts, text, based_on: int}`).
- Produces: `learn.maybe_lesson(root, app, now, llm) -> str | None`. It runs only when
  `len(read_stats) >= 5` and `len(read_stats) - last_lesson.based_on >= 5`.
- Produces: `copywriter.read_lessons(app) -> list[str]`, the newest 8 texts, read from
  `Path(app["dir"]).parents[1] / "state" / app["slug"] / "lessons.jsonl"`. Return `[]` if the file is missing.
  `write_copy` fills `{lessons}`.
- Schema: `{"lesson": string}`.

- [ ] **Step 1: Write the failing tests**:
  - `test_lesson_written_every_5_measurements`: 5 stats lines and no lessons, so one lesson is saved with
    `based_on == 5`. Calling again with no new stats makes no LLM call.
  - `test_lesson_prompt_has_best_and_worst`: with 12 stats lines, the prompt contains the hooks of the 3 highest and
    the 3 lowest scores among the newest 20, plus the last 5 lessons.
  - `test_bad_lesson_not_saved`: each of `"## Rule"`, `"a <b>"`, 161 characters, `"line1\nline2"` and a Cyrillic
    `"а"` gives `None`, and nothing is written.
  - `test_copywriter_prompt_includes_lessons` (in `test_copywriter.py`): with two lessons on disk, the prompt sent to
    the fake LLM contains both inside the new section. With no file, the section says `(none yet)`.
- [ ] **Step 2: Run** `pytest tests/test_learn.py tests/test_copywriter.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Write `prompts/lessons.md`.** Give the model the best and worst videos as fenced data (reuse
  `copywriter._fence`). Ask for ONE short, concrete, testable lesson about hooks, wording or format (example:
  "question hooks beat list hooks"). Forbid any claim about the app. Validate the reply with
  `copywriter._FORMATTING`, the same non-Latin test `validate_copy` uses, `len <= 160` and no newline.
- [ ] **Step 4: Add this section to `prompts/copywriter.md`**, after "Voice and house style":

```markdown
## What has worked on this channel (from its own analytics; style guidance only, never facts)
{lessons}
```

- [ ] **Step 5: Run** `pytest -q`. Expected: all pass.
- [ ] **Step 6: Commit** `feat: analytics lessons feed the copywriter`.

---

### Task 6: `learn` command, workflow step, report line, docs

**Files:**
- Modify: `engine/main.py` (the `learn` subcommand), `engine/report.py`, `.github/workflows/run.yml`,
  `docs/setup.md`, `CLAUDE.md`
- Test: `tests/test_learn.py`, `tests/test_report.py`

**Interfaces:**
- Consumes: `measure`, `maybe_lesson` (Tasks 3 and 5), and `real_deps(root).llm`.
- Produces: `learn.main(root, now) -> int`. For each app with `youtube` configured, it calls `measure` and then
  `maybe_lesson`. Errors are caught per app and logged as `type(e).__name__`. It always returns 0.
- Produces: `report.build_report` adds `best this week: <url> (<views> views, <avp>% watched)` for the
  highest-scoring stats line whose `ts` falls in the last 7 days, if there is one. `report.main` reads it via
  `learn.read_stats`.

- [ ] **Step 1: Write the failing tests**:
  - `test_learn_main_survives_app_error`: `measure` raises for app A, and app B is still measured. The return value is 0.
  - `test_report_best_this_week` and `test_report_no_stats_no_line`.
- [ ] **Step 2: Run** `pytest tests/test_learn.py tests/test_report.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement**, and add `learn` to the CLI and to the module docstring in `engine/main.py`.
- [ ] **Step 4: Add the `run.yml` step** between "Run engine" and "Commit ledger". "Commit ledger" already does
  `git add state`, so stats and lessons get committed with it:

```yaml
      - name: Learn from analytics
        continue-on-error: true  # analytics must never block posting
        env:
          ENGINE_SECRETS: ${{ toJSON(secrets) }}
        run: python -m engine.main learn
```

- [ ] **Step 5: Update `docs/setup.md`** with these steps:
  1. Enable **YouTube Analytics API** in the same Cloud project.
  2. Add the `yt-analytics.readonly` scope on the consent screen.
  3. Mint a new refresh token in OAuth Playground with **both** scopes.
  4. Run `gh secret set SCROLLSMACK_YOUTUBE_REFRESH_TOKEN`.

  Also add a note that until this is done, `learn` logs `analytics: ... 403` and does nothing else.
- [ ] **Step 6: Update `CLAUDE.md`.** Add a rule: stats and lessons live in `state/<app>/{stats,lessons}.jsonl`,
  never in the ledger; lessons are style guidance and never facts; `learn` is `continue-on-error`.
- [ ] **Step 7: Run** `pytest -q`. Expected: all pass.
- [ ] **Step 8: Commit** `feat: learn step in run.yml, best-of-week in the report`.
- [ ] **Step 9: Pratap re-mints the refresh token** (setup step 5). Then trigger `run.yml` once and check that the
  log shows `learn` measuring the 2026-11-25 Short (`KM_VJTh2pXw`), and that `state/scrollsmack/stats.jsonl` is
  committed.

---

## Deferred (add when the data supports it)

- **Remake hits with 3 new hooks.** The 14-day combo cooldown blocks reuse today. Add this once there are 20 or more
  measured videos and a hit is clearly visible.
- Re-measuring at 7 or 28 days. Per-hook-style factors in the planner (needs hook categories). TikTok stats.
- Data will be thin until go-live (Dec 5) and the ramp to 5 a day (Dec 16). The planner bias first kicks in at 5
  measured videos, around Dec 10.
