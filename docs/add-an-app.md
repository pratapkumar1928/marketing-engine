# Adding an app

The quick way: open Claude Code in this repo and type `/add-app <repo path or store URL>`. Claude drafts the
folder, renders previews and asks you to approve the facts. By hand it's the same steps:

1. Copy `tests/fixtures/apps/newapp/` to `apps/<slug>/`.
2. Fill in:
   - `facts.yaml`: true statements only. **Every claim the AI makes must come from here**, so this is the one
     file to read carefully. The first fact is shown on every end card.
   - `copy/style.md` (voice), `copy/hashtags.yaml` (allowed tags), `copy/keywords.yaml` (`broll:` b-roll searches, `research:` trend-research searches).
   - `copy/lines.yaml` (optional, recommended): short lines the app itself shows, **verbatim** from its strings
     (`id`, `headline` ≤ 40 chars, optional `subtitle`, optional `persona`). They unlock the shared line formats
     and are shown as-is, so read them as carefully as the facts.
   - `app.yaml`: name, store link, brand colors, `brand/icon.png`, schedule, and the secret names under `youtube` (and `meta` if it uses Instagram/Facebook).
   - Optional: `footage/` + `footage/clips.yaml` for clip remixes, `blocks/app_overlay.html` for an app-specific visual.
3. Check and preview:
   ```
   python -m engine.main check-app <slug> --preview 3
   ```
   It must print `ready`. Previews are in `out/preview/<slug>/`; nothing is logged or posted.
4. Accounts: give the app its own YouTube channel (`docs/setup.md` §1 step 5 with the same OAuth client, then add
   `<SLUG>_YOUTUBE_REFRESH_TOKEN`), or share a channel by pointing `youtube` at that app's secret names.
5. Go live: set each platform to `enabled: true` with `enabled_on` = tomorrow and commit. Posting ramps from
   2 a day to the `target`.
6. Profile links: `python -m engine.main links <slug>` prints one tagged Play link per enabled platform. Put each in
   that platform's profile so Play Console can split installs by platform.

What a new app gets without writing any code: the shared formats in `recipes/` drawn in its own colors (the line
formats need `copy/lines.yaml`; without `blocks/app_overlay.html` lines show on a default branded card), AI
copy checked against its facts, its own schedule and ledger, and its own lines in the daily report.
