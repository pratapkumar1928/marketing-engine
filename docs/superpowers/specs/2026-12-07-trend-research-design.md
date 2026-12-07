# Trend research ("plan 2") — design

Date: 2026-12-07. Status: draft for Pratap's approval. Replaces the "Trend research → recipes" section of
`2026-11-24-marketing-engine-design.md` where the two differ.

## Why

The first live video (2026-12-07) was weak, and every video so far comes from three hand-written recipes plus
Gemini's own idea of a good hook. Nothing looks at what is actually working in the niche. Pratap wants
research to improve, in order:

1. **Hooks and ideas** (main goal): the first line and the angle of each video.
2. **The kind of video** (secondary): formats beyond what the renderer draws today.

Success = hooks and captions that read like the niche's best performers (specific, scroll-stopping), and
a short, evidence-backed list of formats worth adding, instead of guessing.

## Goals, non-goals, anti-goals

Goals
- Once a week, find the best-performing recent YouTube Shorts in each app's niche and break them down.
- Feed the patterns into the copywriter automatically (hook bank + idea bank).
- Turn recurring structures into 1–3 new recipes built from the existing blocks, gated automatically.
- Report formats we can't render yet, with evidence, so Pratap can choose which block to build by hand.

Non-goals
- TikTok research: no trend API; scraping breaks its terms.
- Instagram research: the hashtag endpoint needs Meta app review ("Instagram Public Content Access").
  Verified 2026-12-07: error `#10` with our token. Can become a second source later if Pratap ever
  submits that review; the source slot keeps that a one-file addition.
- AI-generated templates or blocks (option C, rejected twice: generated layout code fails in ways checks miss).
- Building new blocks automatically. New blocks are hand-built, reviewed, tested.

Anti-goals (failure even if it "works")
- Copying a creator's wording, footage, audio, captions or name. Only patterns and structure are borrowed.
- Anything reaching a post without the existing gates (claim checker, rule checks, recipe validation, render).
- Eating the YouTube **upload** quota, or any secret appearing in logs, errors or committed files.
- Research making posting less reliable: research failing must never stop `run.yml`.

## Approaches considered

- **A. Research feeds the writer + recipes.** Hook/idea bank into the copywriter prompt; new recipes from
  existing blocks. Smallest; formats capped at 7 blocks.
- **B. A + a weekly "can't make yet" report — chosen by Pratap.** Same as A, plus formats that keep showing
  up in top videos but need a block we lack are listed with examples and counts. Hooks/ideas improve
  automatically; the kind of video grows deliberately with evidence.
- **C. AI writes new templates per trend.** Rejected (see anti-goals).

## The design

### Flow (weekly, new workflow `research.yml`)

```
search (YouTube Data API) → pick top N Shorts → Gemini watches each → breakdowns
   → research/<app>/<date>.json (committed, public, diffable)
   → hook bank + idea bank     → copywriter prompt (style guidance, never facts)
   → 1–3 candidate recipes     → gates → apps/<app>/recipes/research_<date>_<n>.json (low weight)
   → format gaps               → weekly Telegram message
```

### 1. Source: `youtube_shorts` (slot `engine/research/youtube_shorts.py`)

- YouTube Data API v3 `search.list`: `type=video`, `videoDuration=short`, `publishedAfter` = 14 days ago,
  `order=viewCount`, one search per research term. Then one `videos.list` (statistics, contentDetails) for
  the candidates. Keep videos ≤ 60 s, rank by views, take the top **N = 10** per app, skipping any video
  analysed in an earlier week.
- Research terms: a new `research:` list in `apps/<app>/copy/keywords.yaml` (separate from the b-roll terms),
  e.g. "doomscrolling", "screen time", "phone addiction", "scrolling at night".
- Auth: an **API key** from a **separate Google Cloud project** (`YOUTUBE_RESEARCH_API_KEY`), restricted to the
  YouTube Data API, so searches (100 units each) never touch the uploader project's quota. Sent in the
  `x-goog-api-key` header. Cost ≈ 5 searches × 100 + 1 = ~500 units/week of a free 10,000/day.
- Contract (same pattern as other slots): `fetch(app, terms, since, *, http) -> list[Candidate]` with
  `video_id, url, title, views, duration_s, published_at`.

### 2. Analysis: `video_understanding` slot (Gemini)

- Gemini reads a public YouTube URL directly (`file_data.file_uri`). Add this as a separate function in the
  Gemini provider (`watch(url, prompt, schema, *, model)`), model chosen in `config.yaml`
  (`video_understanding: {provider: gemini, model: ...}`), prompt in `prompts/video_breakdown.md`.
- Output per video (JSON schema enforced):
  - `hook_text` (what is said/shown in the first ~2 s), `hook_pattern` (abstract, e.g. "callout + exact time",
    "fake confession", "POV: you…"), `first_frame` (what the viewer sees at 0 s)
  - `idea` (the angle, one line, abstract), `payoff_at_s`, `length_s`
  - `beats`: list of `{kind, dur_s, on_screen_text_style}`
  - `format`: one label from a fixed list that maps to our blocks (`text_over_broll`, `app_demo`,
    `overlay_reveal`, `fact_list`) **or** a free label when nothing fits (`pov_skit`, `talking_head`,
    `split_screen`, `meme_template`, …)
- One failed or refused video is skipped, never fatal.
- **What is committed (YouTube API policy: API data such as titles and view counts may not be stored > 30 days):**
  `research/<app>/<date>.json` holds only video ids + Gemini's abstract fields (patterns, beats, format, idea).
  Titles and view counts are used inside the run (ranking, Telegram message) and never committed. The short
  `hook_text` lives in `state/<app>/research_hooks.json`, pruned to the last 30 days on every research run;
  it exists only for the originality gate. "Already analysed" = video id seen in `research/` (ids may be kept).

### 3. Outputs

**Hook bank + idea bank** (`state/<app>/hooks.json`, rewritten weekly)
- Gemini (llm slot) condenses the week's breakdowns into ≤ 12 **hook patterns** and ≤ 8 **ideas/angles**,
  each ≤ 120 chars, phrased abstractly (patterns, not lines).
- Copywriter prompt gets a new section "What's working in the niche right now (patterns to adapt, never copy
  wording)" with them, next to the existing analytics lessons. Style guidance only, never facts: the claim
  checker and all rule checks are unchanged.
- Originality gate: a new copy check rejects a hook whose similarity to any researched `hook_text` is
  ≥ 0.6 (difflib, normalized), so patterns are adapted, not lifted.

**Candidate recipes** (1–3 per week)
- The llm slot proposes recipes only from the existing block/transition lists, for structures that recur in
  ≥ 2 of the week's videos with a mappable `format`.
- Gates (all automatic, as in the original spec): schema valid, 7–30 s, at least one block shows the app,
  safe zone respected, a test render passes `hyperframes check` and renders. Fail any gate = dropped and
  listed in the weekly message.
- Content and text: a proposal picks its content kind from the existing three (`roast`, `fact`, `clip`) and may
  add at most 2 new `line:<key>` text beats (the copywriter writes them; claim checker and rule checks apply).
  A proposal whose block sequence matches an existing recipe is dropped as a duplicate.
- Passing recipes are committed as `apps/<app>/recipes/research_<yyyymmdd>_<n>.json` with `source:
  "research"`. **At most 3 research recipes are active at once and together get ~10% of slots** (equal split),
  so they don't dilute faster than analytics can measure them. Each week, new ones replace the oldest active
  ones; a research recipe that analytics has measured (≥ 3 videos) with a score at or above the median seed
  recipe is **promoted** (keeps its slot outside the cap, normal weight). Replaced/retired files stay in the
  repo with weight removed from rotation, for history. A research recipe whose render fails twice in live
  runs is retired.

**Format gaps** (in the weekly Telegram message)
- Any non-mappable `format` seen in ≥ 3 of the top videos: label, count, 2–3 example links, one line on what
  block it would need. Pratap picks; Claude builds the block by hand in a normal PR.

**Weekly Telegram message**: videos analysed, top 3 hook patterns, recipes added/dropped (with reason),
format gaps. Sent by the research workflow itself.

### 4. Workflow `research.yml`

- `schedule` weekly (Monday morning ET) + `workflow_dispatch` with a `dry_run` input: runs the full pipeline
  (search, analysis, test renders) but commits nothing, and the Telegram message is headed "DRY RUN". The
  message goes to the existing engine chat (the same one that carries TikTok captions). Same hardening as the others: actions pinned to SHAs, no `${{ }}` in shell
  lines, never `pull_request_target`, `ENGINE_SECRETS: toJSON(secrets)`.
- Needs `contents: write` to commit `research/`, `state/<app>/hooks.json` and new recipe files. This makes
  it the second workflow with write access; CLAUDE.md's "only run.yml" rule is updated to name both.
  Uses the same `gitsync` pull-rebase-push (with retry) as the ledger, in its **own** concurrency group
  (`engine-research`), not `engine-run`: GitHub cancels older pending runs in a shared group, so sharing it
  would let research cancel or delay posting runs. The two never touch the same files (research writes
  `research/`, `state/<app>/hooks.json`, `state/<app>/research_hooks.json`, recipe files; `run.yml` writes the
  ledger/stats), so a rebase never conflicts.
- Separate from `run.yml`: a research failure never affects posting.

### 5. Setup Pratap does (≈ 5 min)

Create a new Google Cloud project → enable YouTube Data API v3 → create an API key restricted to that API →
add it as GitHub secret `YOUTUBE_RESEARCH_API_KEY` and in local `.env`. Documented in `docs/setup.md`.

## Decided vs left to the builder

Decided (by Pratap): option B; hooks/ideas first, formats second; TikTok excluded; no generated templates.
Decided (Claude's calls, correctable): YouTube-only v1 (Instagram blocked by Meta review); N = 10 videos/week;
14-day window; ≤ 60 s; hook bank ≤ 12 patterns + ≤ 8 ideas; originality threshold 0.6; gap threshold
≥ 3 videos; ≤ 3 active research recipes sharing ~10% of slots, promoted when they beat the median seed;
research recipes may pick content kind and add ≤ 2 text lines; titles/views never committed, `hook_text`
pruned at 30 days; own concurrency group; dry run = full pipeline, no commits; weekly on Monday.

Left to the builder: exact prompts, JSON schemas, file/function names beyond the slot contracts, test
fixtures, how the "retire after 2 failures" counter is stored, exact cron time.
