# Marketing Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A private claude.ai page that shows which formats and platforms work best, built from one local data file.

**Architecture:** `tools/dashboard_data.py` collects YouTube (saved stats), Instagram and TikTok (live, read-only) into
`cache/dashboard_<app>.json`, with a login-health block and a stale fallback to the previous file. Claude publishes
a single-file HTML artifact with that JSON embedded and charts drawn in inline SVG (no chart library).

**Tech Stack:** Python 3 stdlib + `requests` (already installed); plain HTML/CSS/SVG/JS for the page.

**Spec:** `docs/superpowers/specs/2026-12-16-dashboard-design.md`

## Global Constraints
- Nothing from the collector is committed: output goes to `cache/` (git-ignored). The repo is public.
- Copy only named number/text fields into the JSON; never a whole API response; never a token.
- TikTok token is **never refreshed** here (rotating refresh tokens): expired or < 10 min left = source stale.
- Counts only; never comment text.
- A failed source keeps its previous numbers, marked `status: "stale"` with `as_of` = their original date.
- Expiry warning threshold: 14 days. Instagram data access ≈ 2027-03-15 (read live via `debug_token` when possible).
- Installs are typed in: `--installs N --installs-date YYYY-MM-DD` (otherwise carried over from the previous file).

## Review Focus
1. First run (no previous JSON) with a failing source → that source is `failed`, its platform block is empty, no crash.
2. A deleted Instagram Reel (insights 400) → skipped, the rest still counted.
3. TikTok post without caption / caption edited by hand → `format: "unmatched"`, never mis-attributed.
4. Same video measured at 3/7/28 days in stats.jsonl → counted once (newest line), via `learn.read_stats`.
5. Instagram token whose `debug_token` call fails → expiry `null`, status still `ok` if insights worked.

---

### Task 1: Pure aggregation (YouTube, matching, summaries)

**Files:**
- Create: `tools/dashboard_data.py`
- Test: `tests/test_dashboard_data.py`

**Interfaces:**
- Produces:
  - `Video = dict` with keys `platform, format, hook, posted (YYYY-MM-DD, America/New_York), views, likes, comments, shares, watch (float|None), url`
  - `youtube_videos(stats: list[dict], events: list[dict]) -> list[Video]` (stats = `learn.read_stats(...)`; url/posted from the ledger `published` youtube event with the same `post_id`; `comments` = None)
  - `match_format(caption: str, events: list[dict]) -> tuple[str, str]` → `(recipe, hook)`; ledger `caption_text` that is a prefix-insensitive match (normalized via `copywriter.normalize`, `SequenceMatcher` ratio ≥ 0.8 on the first 120 chars) else `("unmatched", "")`
  - `summarize(videos: list[Video]) -> dict` → `{"platforms": {p: {videos, avg_views, likes, comments, shares, avg_watch}}, "daily": [{date, platform, views}], "formats": [{format, platform, videos, avg_views}], "top": [Video×10 by views]}`
  - `ingredients(stats: list[dict]) -> list[dict]` → `[{kind, option, videos, avg_views}]` for kinds `persona, hook_type, music, ending`

- [ ] **Step 1: Write failing tests**
  - `test_youtube_videos_newest_stage_once`: two lines same post_id (`at` 3 and 7, views 10 and 40) → one Video with views 40, url from ledger.
  - `test_match_format_by_caption`: caption equal to a ledger caption_text plus trailing hashtags → that event's recipe and hook; `""` → `("unmatched", "")`; unrelated text → unmatched.
  - `test_summarize`: 3 videos (2 youtube, 1 tiktok) → platform avg_views, daily sums by `posted`, formats grouping, top sorted desc, comments None treated as missing (avg/sum over non-None).
  - `test_ingredients`: stats with `ingredients: {"music": "lofi"}` ×2 → `{kind: "music", option: "lofi", videos: 2, avg_views: ...}`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_dashboard_data.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement** the four functions in `tools/dashboard_data.py` (import from `engine.copywriter`, `engine.ledger`).
- [ ] **Step 4: Run** the same command → PASS; full suite `.venv/Scripts/python -m pytest -q` → all pass.
- [ ] **Step 5: Commit** `feat(dashboard): aggregation for youtube, caption matching, summaries`.

### Task 2: Live sources, login health, stale fallback, CLI

**Files:**
- Modify: `tools/dashboard_data.py`
- Test: `tests/test_dashboard_data.py`

**Interfaces:**
- Consumes: Task 1 functions.
- Produces:
  - `instagram_videos(app, events, *, http) -> tuple[list[Video], dict]` (health dict `{status, as_of, note, expires}`); insights metrics `views,reach,likes,comments,shares,saved,ig_reels_avg_watch_time` per ledger-published IG post; per-Reel failure skipped; expiry from `GET {GRAPH}/debug_token?input_token=<tok>` → `data.data_access_expires_at` (unix) else None.
  - `tiktok_videos(app, events, *, http, now) -> tuple[list[Video], dict]`: reuse `engine.tt_stats._videos` (all pages up to `MAX_PAGES`, `since` = epoch 0 is fine: pass a datetime 90 days back); token check as in `tt_stats.weekly_videos`; `expires` = `access_expires_at`.
  - `youtube_health(stats, now) -> dict`: `ok` if newest stats `ts` < 2 days old, else `stale` with note "no new YouTube measurements since <date>".
  - `collect(root, slug, *, http, now, installs: tuple[int,str]|None) -> dict` → `{generated_at, sources: {youtube, instagram, tiktok}, warnings: [str], **summarize(...), ingredients, installs: {total, as_of}|None}`; merges with previous `cache/dashboard_<slug>.json`: a non-ok source reuses previous videos for that platform and sets `status: "stale"`, `as_of` = previous `as_of`; warning text for any source not ok and any `expires` within 14 days: `"<Source> login expires <date>: re-mint before then"`.
  - CLI: `python tools/dashboard_data.py <app> [--installs N --installs-date D]` writes the JSON, prints its path and the warnings.

- [ ] **Step 1: Write failing tests** (fake `http` objects as in `tests/test_ig_insights.py` / `tests/test_tt_stats.py`)
  - `test_tiktok_expired_token_never_refreshed_and_stale`: expired token + previous JSON with 1 TikTok video → no HTTP call, tiktok status `stale`, previous video kept, warning mentions TikTok.
  - `test_first_run_failing_source_is_failed`: no previous JSON, IG http raises → instagram `{status: "failed"}`, no IG videos, collect still returns YouTube.
  - `test_deleted_reel_skipped`: one Reel insights 400, one 200 → one IG video, status ok.
  - `test_expiry_warning_within_14_days`: debug_token expires in 10 days → warning present; in 30 days → none; debug_token error → `expires: None`, status ok.
  - `test_output_has_no_token`: run `collect` with token `"SECRET123"` → `"SECRET123" not in json.dumps(result)`.
  - `test_installs_carry_over`: no `installs` arg, previous file has `{total: 30, as_of: "2026-12-14"}` → kept.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the functions and `main(argv)`; errors logged by exception type only.
- [ ] **Step 4: Run** tests → PASS; full suite → all pass. Then real run: `.venv/Scripts/python tools/dashboard_data.py scrollsmack --installs 30 --installs-date 2026-12-14` → JSON written, all three sources `ok`.
- [ ] **Step 5: Commit** `feat(dashboard): live instagram/tiktok, login health, stale fallback, CLI`; add the run command to `CLAUDE.md` under "Run".

### Task 3: The page

**Files:**
- Create (not committed, private): scratchpad `dashboard.html`, published as a claude.ai artifact (title "ScrollSmack marketing dashboard", icon `chart`).

**Interfaces:**
- Consumes: the JSON from Task 2, embedded as `<script type="application/json" id="data">`.

- [ ] **Step 1:** Read the artifacts `guide` topics `pages` and `design` (and the `dataviz` skill) before writing the page.
- [ ] **Step 2:** Build the page, in order: login-health strip (✅/⚠/❌ per source, `as_of`, expiry, warnings; stale platform tiles greyed with "as of <date>"); KPI tiles per platform + installs; views-by-posting-day line chart (one line per platform); avg views by format × platform grouped bars; top-10 table (hook, format, platform, views, link); YouTube "what's working" bars per ingredient kind. Inline SVG, light/dark aware, readable on a phone.
- [ ] **Step 3:** Publish privately; open it and check every section renders with the real data (and with one source forced stale by editing the embedded JSON locally).
- [ ] **Step 4:** Record the artifact slug in memory; "refresh the dashboard" = Task 2 CLI + `publish_version` on that slug.
