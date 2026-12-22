# marketing-engine

Zero-touch short-video marketing for Pratap's apps (ScrollSmack first). Public repo, GitHub Actions, $0/month.
Publishing: **YouTube Shorts + TikTok inbox drafts + Instagram Reels**. Meta disabled the ScrollSmack Instagram on 2026-11-21 and
reinstated it 2026-11-30; never create a replacement account if it's disabled again. The facebook publisher stays but is off.
Spec: `docs/superpowers/specs/2026-11-24-marketing-engine-design.md`. Plan 1 (core):
`docs/superpowers/plans/2026-11-24-marketing-engine-core.md`. Plan 3 (YouTube + TikTok + audits) is not built yet.
Trend research (plan 2): `docs/superpowers/specs/2026-12-07-trend-research-design.md`, plan `docs/superpowers/plans/2026-12-07-trend-research.md` (built). Analytics loop: `docs/superpowers/plans/2026-11-29-analytics-loop.md` (built).

## Rules that are easy to break
- **The `publishing` ledger line is written (fsync'd) before any post-creating network call.** Never reorder it.
- **A `publishing` line older than 30 min with no outcome becomes `unknown` and is never re-posted.** The
  daily report says "CHECK MANUALLY". Don't add auto-retry for post-creating calls (`creates_post=True` in
  `publishers/meta_http.call`): only `ConnectTimeout` / 429 count as retryable there, and even those are
  not retried in the same run.
- **In CI the `publishing` line is also pushed before the post** (`Deps.checkpoint` → `engine/gitsync.py`,
  on when `LEDGER_PUSH=1`). If the push fails, the post is skipped and logged `failed`: a post the remote
  ledger doesn't know about would be re-posted by the next run, whose checkout comes from the remote.
- `run.yml` checks out `ref: github.ref_name` (the branch tip), not the queued `github.sha`: a run that waited
  in the concurrency queue must see the previous run's ledger. `state/**/ledger.jsonl` merges by `union`.
- `run --now <ISO>` is always a dry run (pretend slot ids are never posted). A manual dispatch with `now`, or one
  forcing `dry_run=1` while the repo is live, does not commit the ledger, so tests never use up real slots.
  A `dry_run=0` dispatch does commit: real posts are always recorded.
- Shell lines in workflows never contain `${{ }}`: pass values through `env:` (script-injection rule).
- Duplicate-caption checks compare `caption_text` (no hashtags), not `caption`.
- The renderer's `npx` subprocess gets an **allowlisted** environment (`_ENV_ALLOW` + `HYPERFRAMES_/NODE_/NPM_CONFIG_/
  XDG_/PUPPETEER_` prefixes in `renderer/hyperframes.py`): it runs third-party npm code. If a render breaks on a new
  machine, add the missing variable there, never pass `os.environ` wholesale.
- **A slot is planned, dropped or posted at most once.** A dropped slot (copy rejected, render failed) is
  logged per platform so later runs don't retry it.
- **Missed slots are skipped, never burst-posted** (`late_skip_minutes`, 120).
- **ScrollSmack posts 3/day** (`target: 3` per platform, 2026-12-21): views per video fell as volume went 2 → 4 → 5/day
  (~170 → ~31 → ~11 YouTube views each). One-week test; raise `target` again only if views per video recover.
- **The repo is public.** Secrets only in GitHub Actions secrets (`ENGINE_SECRETS` = `toJSON(secrets)`).
  No secret in any log, error or exception: every client re-raises `type(e).__name__` only, `from None`.
  Tokens go in headers (`x-goog-api-key`, `Authorization: OAuth …`), never URLs, except Telegram's (path) and
  Pixabay's (query param, the only way it accepts one), whose errors are swallowed the same way.
- **Footage clips are made by hand in Google Flow** (Pratap's subscription; no API cost), dropped in
  `apps/<app>/footage/inbox/` (git-ignored locally via `.git/info/exclude`), then checked (no on-screen text,
  generic characters, speech as prompted), re-encoded (`libx264 -crf 23`, 720x1280, 24 fps, AAC 96k,
  `+faststart`, ~1 MB) and listed in `footage/clips.yaml`. Every run checks out the whole library: move
  footage to release assets once it passes ~500 MB.
- B-roll is **Pixabay** (Pexels paused new API keys, Nov 2026). Pixabay has few portrait clips: it prefers them,
  else takes the sharpest landscape one, which `object-fit: cover` crops to 9:16. `.env` is read only from the repo root and never on Actions.
- **B-roll variety** (`main.pick_broll`, 2026-12-22): each post's ledger lines carry `broll: {query, clip}`. The next video uses
  the least recently used `broll:` term and never a clip from the last ~3 weeks (`BROLL_MEMORY`); it tries 4 terms, then allows a
  repeat. Before this, 7 near-synonym phone terms reached only 14 clips and one woman in bed was ~21% of picks. Keep the terms
  on different subjects.
- Workflows: `schedule` + `workflow_dispatch` only. GitHub drops most `*/30` crons, so the gridbot VM's `me-tick.timer`
  dispatches `run.yml` with `dry_run=auto` every 30 min (`deploy/vm-tick/`; token = Actions-only PAT, never Contents). **Never `pull_request_target`.** Every `uses:` is pinned to a
  full SHA. Only `run.yml` (ledger) and `research.yml` (research files, hook bank, research recipes) have
  `contents: write`. `research.yml` uses its own concurrency group `engine-research`: sharing `engine-run` would let
  GitHub cancel queued posting runs.
- **Lines are verbatim** (`copy/lines.yaml`, content kind `line`, 2026-12-21; was `roast`/`roasts.yaml`). ScrollSmack's
  are its roasts, synced from `strings.xml` by `tools/sync_roasts.py`. Other apps' lines are copied verbatim from
  their strings and approved by Pratap with `facts.yaml`. Never generated, never edited by hand, never claim-checked;
  the renderer reads them from the content item, not from AI copy. check-app: safe unique `id`, text `headline` ≤ 40 chars.
  check-app also reports app recipes the loader would skip as invalid, and a `store_url` without a Play `?id=`.
- **Line formats are shared** (`recipes/roast_card|roast_cutaway|riddle_countdown.json`; ids kept for stats/learning
  history): any app with `copy/lines.yaml` gets them. An app without `blocks/app_overlay.html` gets
  `renderer/app_overlay.html` (brand colors; empty persona/subtitle hidden by `:empty`). The `persona` ingredient
  only exists when lines have a `persona` field.
- **Install links** (`engine/links.py`, `python -m engine.main links <app>`): one Play link per enabled platform,
  `referrer=utm_source=<platform>&utm_medium=profile&utm_campaign=marketing-engine`, set by hand in each profile
  (captions can't carry clickable links, so attribution is per platform). Installs are read in Play Console
  (acquisition, filter UTM source) and typed into the dashboard; never automated (no Play key in GitHub).
- **AI copy may only claim what `facts.yaml` says.** `copywriter.check_claims` fails closed on any malformed
  checker reply. Copy with non-Latin letters, markdown headings, `<`/`>` or banned phrases is rejected.
  **No real people's names** (publicity-rights risk): banned in `prompts/copywriter.md`, and the claim checker
  counts any real person, even in a joke, as an unsupported claim (2026-12-09 caption named David Attenborough).
- **Hook variety:** the copywriter sees our 15 newest distinct hooks (`main.RECENT_HOOKS`, `<copy>`-fenced) and a hook
  with `too_close` ratio >= 0.6 to any of them is rejected. The copywriter gets 3 tries per slot (2 until 2026-12-22,
  when 3 of 34 slots were dropped for a too-similar 2nd hook); every gate runs on each try. Without the similarity check, an analytics lesson ("bypassing limits beats
  generic") made ~14 of 18 hooks "tapping ignore limit..." (2026-12-12..15), and Instagram reach then fell to 0.
- **Safe zone:** all burned-in text inside `SAFE_BOX` (x 80–950, y 220–1536). App overlay partials must
  respect it too (ScrollSmack's panel is 870 px wide for this reason).
- **YouTube** (`publishers/youtube.py`): refresh token → resumable upload. Unverified Google projects upload public
  (Google changed this; the spec's "private until audit" is outdated). The OAuth app must be *In production* or
  refresh tokens die in 7 days. `containsSyntheticMedia: true` on every upload (clip remixes are AI footage).
  Instagram sets `is_ai_generated: "true"` on every Reel container (Meta "AI info" label; only settable at
  container creation, unknown params are silently ignored, so confirm the label on a real post).
- **TikTok** (`publishers/tiktok.py`) uploads **inbox drafts** (scope `video.upload`); Pratap taps to post and pastes
  the caption from a Telegram message (inbox uploads can't carry one). Max 5 pending drafts per 24 h. Direct Post
  is out: TikTok's audit excludes tools for your own accounts, and unaudited posts are private-only.
- **TikTok refresh tokens rotate** (the old one dies on use), so they live Fernet-encrypted in
  `state/<app>/tiktok_token.enc` (key: `TIKTOK_TOKEN_KEY` secret), not in a GitHub secret. Refresh only near
  expiry; save to disk and push (`gitsync`) **before** using the new token. Never refresh from a local run.
  First token / re-auth: `tools/tiktok_auth.py <app>`.
- **Analytics loop** (`engine/learn.py`, `run.yml` step "Learn from analytics", `continue-on-error`): each published
  YouTube Short is measured at ≥ 3 days, then again at 7 and 28 (`learn.STAGES`; one line per stage with `at`;
  a late first measurement records only the highest stage due; a re-measure missing from Analytics = zeros at once).
  `read_stats` gives each video's newest line (learning, auto-pause); `read_stats(first=True)` the earliest (the Sunday
  per-format summary and "best this week", so re-measured videos don't repeat). Measured (YouTube Analytics API, scope `yt-analytics.readonly`; still missing
  at 7 days = recorded as zeros). Numbers live in `state/<app>/stats.jsonl` (union merge), **never in the ledger**.
  Score = views × avg % watched. The planner multiplies recipe weights by a factor clamped to 0.5–2.0, only once
  there are ≥ 5 measured videos and ≥ 3 for that recipe. The factor counts only videos posted in the last 14 days
  (`FACTOR_WINDOW_DAYS`) and caps each score at its views (avg % watched > 100 from loops: one 38-view Short scored
  413 at 1088% and boosted roast_card 1.77x until 2026-12-21). Every 5 measurements Gemini writes one lesson
  (≤ 160 chars) to `state/<app>/lessons.jsonl`; the newest 8 go into the copywriter prompt as **style guidance,
  never facts** (the claim checker is unchanged). TikTok isn't measured (inbox drafts have no stats).
  **0-view Shorts:** Analytics omits them, so `learn` also asks the Data API (`analytics.public_views`, research key)
  and records a video at 3 days if it has ≤ 5 public views (`public_only: true`, avp 0); more views = wait for Analytics.
  **Auto-pause** (`planner.dead_recipes`): a recipe whose last 3 measured videos (last 21 days) all got ≤ 5 views while the
  other recipes' median is ≥ 30 is skipped; the daily report says FORMAT PAUSED. It's retried once those stats are 21 days
  old. Sunday reports add a per-format weekly summary and the latest lesson.
- **Trend research** (`engine/trends.py`, `engine/trend_recipes.py`, `research.yml`, weekly): YouTube Shorts only
  (TikTok has no trend API; Instagram hashtag search needs Meta's "Instagram Public Content Access" review: error #10).
  **YouTube API data (titles, view counts) is never committed** (policy: no storage > 30 days): `research/<app>/*.json`
  holds video ids + Gemini's abstract fields only; `hook_text` lives in `state/<app>/research_hooks.json`, pruned to
  30 days, only for the copywriter's originality gate (hook ratio ≥ 0.6 vs a researched hook = rejected).
  The bank (`state/<app>/hooks.json`) is third-party-derived: `copywriter.valid_trend_entry` re-validates it on read
  (no formatting, links, @handles) and it's `<copy>`-fenced in the prompt. Style guidance, never facts.
  Research recipes: only existing blocks, ≤ 2 new `line:` keys, ≤ 3 active sharing ~10% of slots, and new ones only
  fill free places (so each lives long enough to be measured), and a proposal for content the app has none of (e.g. `line`
  without `copy/lines.yaml`) is dropped at the gate; promoted (`source: research-promoted`, weight 1) when
  ≥ 3 measured videos score ≥ the median seed; retired to `recipes/retired/` (not loaded) when measured below it,
  older than 4 weeks, or "render failed" in 2 distinct live slots (`_run_app` skips those at once). Ids are never
  reused. Gemini gets `watch?v=` URLs (its documented YouTube input), Telegram the `/shorts/` links. Key: `YOUTUBE_RESEARCH_API_KEY`
  from a **separate** Google Cloud project.
- **clip_remix is paused (weight 0, 2026-12-15):** since Dec 9 YouTube gave Flow-clip remixes 0-4 views each (roast/fact
  cards 36-112). Likely Shorts suppressing mostly-AI footage (unconfirmed). Weight 0 is allowed by the schema = never picked.
  The test is `roast_cutaway` (weight 1): hook, 1.8 s silent random clip (never a `floor:` clip), roast overlay, end
  card. Any non-clip recipe with an `app_clip` beat gets a clip whose id ends `_<persona>` (roast `grandma-3` →
  `persona_grandma`/`call_grandma`), else a random one; a fixed-dur `app_clip` has no clip audio. Zero-view Shorts get no Analytics row, so `learn`
  only records them as zeros at 7 days.
- **clip_remix is back on Instagram only (2026-12-16):** `platform_weights: {"instagram": 3}` on a weight-0 recipe. On
  Instagram it was the best format (4 of the top 6 Reels, 118-159 views) while YouTube gave it 0-4. A platform weight
  applies to slots that post to that platform, skips the YouTube-stats learning factor and auto-pause, and the video
  posts only where `planner.posts_on` allows: the slot's other platforms get a `dropped` event ("format X is not
  posted on Y"), so they aren't retried and don't count toward platform pausing. `_run_app` sets `slot.platforms` to
  the unpaused publishable platforms before planning.
- **Style clips** (`style_<persona>`, 2026-12-21): 8 s three-shot stories cut from `scrollsmack/store/promo-styles`
  (claymation, 90s anime, telenovela, film noir, felt puppets, pixel art, papercraft): scroll → persona says a line → payoff,
  with audio. Clip-library entries only, no code: clip_remix (Instagram) plays them whole, and roast_cutaway's `_<persona>` match
  shows their first 1.8 s. Re-encode new clips with `-g 24`: sparse keyframes make HyperFrames freeze frames.
- **riddle_countdown** (weight 1, 2026-12-16, from the 2026-12-15 trend research "which one is procrastinating?" riddle):
  hook, `line:riddle_question`, `countdown` block (3-2-1, fixed text, no copy), `line:riddle_reveal_its_you`, roast overlay,
  end card. The line keys' names are the copywriter's only brief for those beats. Compare vs roast_card after ~3 measured.
- **Per-element learning** (`engine/ingredients.py`, spec `docs/superpowers/specs/2026-12-15-per-element-learning-design.md`):
  after the format, `plan_slot` Thompson-samples each video's `persona` (line recipes with personas only; the line then comes
  from that persona), `hook_type` (`copy/hook_types.yaml`), `music` (synth styles) and `ending` (`copy/endings.yaml`,
  text ≤ 42 chars, 1–3 s, replaces the `end_card` duration). Score = `views × avp/100 + 5 × (likes+shares) + 20 × subs`,
  sampled on `log1p`; last 60 days, prior worth 2 videos, spread floor 0.5, 10% uniform picks. Any error → random pick,
  never a blocked post. Picks are on `Plan.ingredients`, in every ledger event (`ingredients`) and copied into stats.
  Hook type is a prompt instruction, recorded as requested, never verified. Posting time is reported, never acted on.
  Sunday report: per-ingredient and per-time lines + weekly Play installs (`engine/installs.py`, Play's Cloud Storage
  CSV via service account; secrets `PLAY_REPORTS_BUCKET`, `PLAY_REPORTS_SA_JSON`; JWT must be RS256, Google requires it).
- **Cross-app priors** (2026-12-21): `learn.other_apps_stats` gives the planner every *other* app's stats
  (`plan_slot(prior_stats=)`), so a new app doesn't start from zero. Ingredients: another app's result per option
  shifts that option's starting guess (worth `N0` = 2 videos) by its distance from that app's average on a log scale
  (which option won, never view levels); options need ≥ 3 videos there (`PRIOR_MIN`). Personas are never borrowed
  (`APP_SPECIFIC`), nor lessons or dead formats. Formats: other apps' factors at half strength (square root) for
  formats this app has no factor of its own for; its own factor replaces them. With one app the prior is empty.
  Any error reading them = no prior, never a blocked post.
- **Instagram insights** (`engine/ig_insights.py`, report only): on Sundays the report reads live insights (views, reach,
  avg watch time, likes, shares, saves) for Reels published in the last 7 days and adds an `instagram:` line plus the
  best Reel. Nothing is stored and learning ignores it. Needs `instagram_manage_insights` on the Page token (added
  2026-12-15; the token's data access lapses ~2027-03-15, then re-mint). Any failure = "instagram: unavailable".
- **TikTok numbers** (`engine/tt_stats.py`, report only, scope `video.list` added to the sandbox app 2026-12-16):
  on Sundays the report reads our public videos posted in the last 7 days (`/v2/video/list/`, views, likes, comments,
  shares) and adds a `tiktok:` line plus the best video. Nothing stored, no slot matching (drafts are posted by hand,
  so TikTok ids aren't in the ledger). **Never refreshes the token** (rotating refresh tokens; `report.yml` can't push):
  an expired access token = "tiktok: unavailable" that week.
- **Music library** (`engine/music/library.py`, `music/tracks.yaml`, 2026-12-22): real CC0 excerpts by HoliznaCC0 in 8 styles;
  the style is still a learned ingredient, then the least recently used track of that style plays, started so its `drop` lands on
  the video's first cut. Ledger lines carry `track`. The repo is public, so a track must be CC0 (redistribution allowed), checked
  on its own page. Style names differ from the synth's so old synth results don't steer them. ffmpeg failure = synth fallback.
- **Reviewer** (`engine/reviewer.py`, `prompts/reviewer.md`, spec `docs/superpowers/specs/2026-12-22-video-reviewer-design.md`):
  Gemini watches each rendered video before the `publishing` line. `config.yaml` `review.mode`: `watch` (now: verdict in the
  ledger's `review` and the daily report, changes nothing), `act` (blocking problem = swap the b-roll and re-render once, then
  drop the slot; `mismatch` never blocks), `off`. Switch to `act` only when Pratap says so. Fails open: an error = post anyway.
  Previews and research renders aren't reviewed.
- **Mix** (2026-12-22): music 0.8 (0.12 under a clip that speaks), impact sound 0.25. At 0.8 the 2 s impact was ~10x louder than
  the music and buried the beat drop.
- **Synth music** (`engine/music/synth.py`, stdlib only, now the fallback): the slot's seed picks one of 6 styles (lofi, trap, synthwave,
  chiptune, house, pop_pluck), then progression, key, tempo and a generated melody. Before 2026-12-15 every video
  had the same bassline and kit (only tempo/key varied) and sounded identical. New style = one function in `STYLES`.
- GSAP comes from jsDelivr with an SRI hash in `renderer/base.html.tpl`; bumping GSAP means recomputing it.
- The renderer retries once with `--experimental-fast-capture=false` (known HyperFrames + system Chrome fix).
- GitHub disables scheduled workflows in public repos after 60 days without activity. The bot's ledger
  commits keep it alive, but after a long `PAUSE`, check the Actions tab for "workflow disabled".

## Adding things
- Provider: one file in the slot's folder + its name in `config.yaml` (contracts in README).
- App: `/add-app` skill or `docs/add-an-app.md`; validate with `python -m engine.main check-app <name> --preview 3`.
- Recipe: JSON in `recipes/` (shared) or `apps/<app>/recipes/`; must pass `engine.recipes.validate_recipe`.

## Run
- Tests: `.venv/Scripts/python -m pytest` (fast), `-m slow` (real HyperFrames renders, ~4 min; set
  `HYPERFRAMES_BROWSER_PATH` to system Chrome on Windows).
- Dashboard data (private page, never committed): `python tools/dashboard_data.py <app> [--installs N|youtube=N,instagram=N,tiktok=N,other=N --installs-date D]`
  (the cache carries installs between refreshes: never run it with made-up installs)
  → `cache/dashboard_<app>.json` (YouTube stats + live Instagram/TikTok, read-only, TikTok token never refreshed).
  and `cache/dashboard_<app>.html` (template `tools/dashboard.html`, data embedded). Claude uploads that HTML to the
  private claude.ai page 7c13bb83-b491-4c5d-a94e-04c5185960b8; "refresh the dashboard" = rerun + republish.
- Local dry run: `DRY_RUN=1 python -m engine.main run --now <ISO>`. Delete `state/` afterwards: it's real ledger data.
