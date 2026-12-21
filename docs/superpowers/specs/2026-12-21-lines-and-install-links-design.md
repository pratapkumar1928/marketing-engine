# Shared line formats + per-platform install links

Date: 2026-12-21. Status: approved direction (Pratap picked "lines pool" + "tagged links"), design for review.

## Why
The engine is meant to be repeated for future apps, not only to market ScrollSmack. Two things block that:

1. **A new app gets only the weakest formats.** Every format that earned views (roast_card, roast_cutaway,
   riddle_countdown) lives in `apps/scrollsmack/recipes/` and needs the ScrollSmack-only `roast` pool. A new app
   gets `fact_card` and `problem_app` only.
2. **Nobody can tell which platform brings installs.** All profile links are the bare Play URL (YouTube channel
   link, Instagram bio), so Play Console can't split installs by platform. `app.yaml: bio_link` exists but no code
   reads it. Without this, "the engine works" can't be judged for ScrollSmack or any later app.

Success: app #2 launches with the proven formats and with tagged links from day one, and Pratap can read
installs per platform in Play Console and put them next to views on the dashboard.

## Goals
- A generic **lines** content pool any app can fill; the three line-based formats become shared recipes.
- A better default card for apps without their own `app_overlay.html` (headline + subtitle, not headline only).
- One tagged Play link per platform, printed by a command, set once in each profile.
- Dashboard shows installs per platform (typed in by hand from Play Console).

## Non-goals
- Per-video install attribution. Shorts, Reels and TikTok captions have no clickable links; only profile links
  can be tapped, so attribution is per platform at best.
- Reading installs automatically. Pratap declined putting a Play service-account key in GitHub (2026-12-16);
  don't re-propose. The Sunday Telegram report keeps "installs: unavailable".
- Cross-app learning priors (a later design).
- Renaming recipe ids (see "Calls made").

## Anti-goals (a failure even if it works)
- ScrollSmack's posting changes: same formats, same weights, same roast text, same learning history.
- Lines get AI-written or edited. Lines are shown verbatim and are **not** claim-checked, so they must come
  verbatim from the app (ScrollSmack: `tools/sync_roasts.py`) or be approved by Pratap with `facts.yaml`.
- Tracking ScrollSmack users in the app. ScrollSmack is offline by design; attribution stays in Play's referrer.

## Approaches considered
- **A. Generic `lines` pool + shared recipes (picked).** One content kind every app can fill; fixes and learning
  reach every app; `load_recipes` already skips a recipe whose pool is empty, so apps without lines are unaffected.
- **B. Copy ScrollSmack's recipe files into each new app at onboarding.** Cheapest now, but copies drift and
  fixes don't propagate. Rejected because the point is a repeatable engine.

## Design

### 1. Lines pool
- `engine/recipes.py: POOLS`: kind `roast` → kind `line`, file `copy/lines.yaml`. Item shape is unchanged:
  `id` (`<speaker>-<n>` when there's a speaker, else any safe id), `headline`, `subtitle` (optional),
  `persona` (optional: who says it).
- ScrollSmack: `git mv apps/scrollsmack/copy/roasts.yaml apps/scrollsmack/copy/lines.yaml`;
  `tools/sync_roasts.py` writes `lines.yaml` (name of the tool stays; it syncs ScrollSmack's roasts).
- Every `"roast"` kind check becomes `"line"`: `copywriter.describe_content` (text: "App line (shown verbatim,
  do not repeat it): …", persona part only if present), `ingredients.py` (persona ingredient only for `line`
  recipes, and only when the pool has personas), `trend_recipes.py` content enum, tests and fixtures.
- Persona learning stays as is (ingredient name `persona`), so existing stats keep counting.

### 2. Shared recipes
- `git mv` `roast_card.json`, `roast_cutaway.json`, `riddle_countdown.json` from `apps/scrollsmack/recipes/` to
  `recipes/`, with `"content": "line"`. Weights stay exactly as today (2, 1, 1), so ScrollSmack's mix is unchanged.
  An app that wants other weights overrides by id in its own folder (already supported: app folder wins).
- `clip_remix.json` stays in the ScrollSmack folder: its Instagram-only weighting is a ScrollSmack data decision.
- `riddle_countdown`'s line keys (`riddle_question`, `riddle_reveal_its_you`) are generic enough; keep them.

### 3. Default line card
- New `engine/renderer/blocks/app_overlay.html` (the builder can pick the path) using the same placeholder contract
  as ScrollSmack's partial (`{{persona}} {{headline}} {{subtitle}} {{headline_size}} {{t}}`): brand-colored card,
  persona chip only if set, headline, subtitle, punch-in. Inside `SAFE_BOX`.
- `block_app_overlay` uses the app's partial if present, else this default (replaces today's fact-card fallback).
  Brand colors come from `app.yaml: brand.colors` the same way other blocks get them.

### 4. Tagged install links
- Link format (Google Play referrer):
  `{store_url}&referrer=utm_source%3D{platform}%26utm_medium%3Dprofile%26utm_campaign%3Dmarketing-engine`.
  The builder must check Google's current Play Console docs that `utm_source` + `utm_campaign` are what the
  acquisition report needs, and adjust the format if not.
- New command `python -m engine.main links <app>`: prints one link per **enabled** platform. Pure function
  `install_link(app, platform)` with a test.
- Remove the unused `bio_link` from `app.yaml`, the newapp fixture and the add-app skill (superseded).
- One-time manual profile updates for ScrollSmack, listed in the PR:
  YouTube channel link (Studio, Claude can do it in the browser), Instagram bio links (phone app only, Pratap),
  TikTok bio link (TikTok only allows a website link on business accounts or ~1k followers; if unavailable,
  TikTok installs show as untagged, and that's accepted).

### 5. Dashboard installs per platform
- `tools/dashboard_data.py --installs` also accepts `youtube=1,instagram=0,tiktok=0,other=3` (plain `N` keeps
  working as the total). Stored per platform in the dashboard data; the template shows installs next to each
  platform's views, plus installs per 1,000 views. Pratap reads the numbers from Play Console
  (acquisition report filtered by UTM source) when he asks for a dashboard refresh.

### 6. Onboarding
- `.claude/skills/add-app/SKILL.md` and `docs/add-an-app.md`: draft `copy/lines.yaml` from the app's own strings
  (verbatim, with the source file in a YAML comment), show it to Pratap with `facts.yaml` for approval; run
  `links <app>` and set profile links before going live.
- `check-app`: if `lines.yaml` exists, every item needs `id` + `headline` (headline ≤ ~40 chars so the card fits);
  previews should include one line-card video.

### Docs
- `CLAUDE.md`: the "Roast lines are verbatim" rule names `copy/lines.yaml`; add the lines rule (verbatim or
  approved, never generated) and the `links` command.

## Calls made (Claude's, not Pratap's: check these)
- **Recipe ids stay** (`roast_card` etc.) even though they're now generic: stats, ledger combos and the 14-day
  learning window all key on them; renaming would reset ScrollSmack's learning. Cosmetic only.
- `persona` keeps its name (not `speaker`) for the same reason.
- `clip_remix` stays ScrollSmack-only.
- Installs are typed in by hand; no Telegram input, no automatic read.
- `utm_medium=profile`, `utm_campaign=marketing-engine`.

## Left to the builder
- Exact default card styling (follow ScrollSmack's overlay structure, brand colors, safe zone).
- Where the default partial lives and how `headline_size` steps are shared.
- Verifying the Play referrer format against current docs.

## Testing
- Existing suite passes with the rename (fixtures updated). A ScrollSmack check: the loaded recipe set, weights
  and pools are identical to before (`test_app_scrollsmack.py`).
- `install_link` test (encoding, one per enabled platform).
- A newapp fixture with `copy/lines.yaml` and no overlay loads the three shared recipes and renders the default
  card (slow test: one real render).
- `dashboard_data` parses both `--installs` forms.
