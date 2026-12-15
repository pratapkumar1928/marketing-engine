# Per-element learning (Thompson sampling): design

Date: 2026-12-15. Status: approved in conversation; ready for a plan.

## Intent

The goal is **app installs**. Views only count as the step towards them. Today the engine learns one thing,
which format to post (`planner.recipe_factors`, 0.5–2×, plus `dead_recipes` auto-pause). It learns nothing
about what goes *inside* a video. This adds learning for the ingredients of each video: which roast persona,
hook type, music style and ending work. The engine leans towards winners and keeps trying the rest, with no
hand tuning.

Installs can't be traced to one video: Shorts and Reels captions have no clickable links, and Play reports
installs per day. Follows are too rare to learn from (16 measured Shorts → 2 subscribers). So the engine learns
from a **stand-in score** that favours being watched to the end, where the install message sits, plus engagement
bonuses. **Weekly installs from Google Play** in the Sunday report show whether the stand-in tracks the real goal.

Success, about 4 weeks after launch: the weekly install count trends up, and the stand-in score per video
trends up.

## Goals

- Learn per ingredient from every measured YouTube Short, starting from the first measured video.
- Pick each ingredient for each video independently, with Thompson sampling: winners get picked more, untested
  options still get tried.
- Make the ending (the install message) a tested ingredient.
- Sunday report: per-ingredient results, results by posting time (watch only), and weekly Play installs.

## Non-goals

- Changing posting times automatically. Times are reported only (see Posting time).
- Learning from TikTok or Instagram stats. TikTok inbox drafts have no stats, and Instagram needs
  `instagram_manage_insights` on the token. The chosen ingredients still apply to every platform's copy.
- Interactions between ingredients (e.g. "Grandma works only with lofi"). There's too little data for that.
- Generating new ending texts or new personas automatically.
- Replacing format learning (`recipe_factors`, `dead_recipes`). Both stay as they are.

## Anti-goals (failures even if the code works)

- **Learning ever blocks or breaks posting.** Any error in the learning path means a uniform random pick, logged.
- **It stops exploring.** One lucky video (the Dec 7 Short with 475 views) must not lock in a choice.
- **It weakens a safety rule.** The claim checker, roast lines verbatim from `strings.xml`, no real people's
  names, the originality gate and the safe zone all stay unchanged. Ending texts are fixed, human-approved
  copy that must stay true to `facts.yaml`.
- **It stores third-party YouTube data.** Only our own videos' stats, as today.

## Constraints

- ~35 measured YouTube Shorts a week (5/day), about 100 views each with big swings. Measured once at ≥ 3 days.
- Public repo, $0, stdlib-only maths (no numpy). GitHub Actions secrets only.
- Existing rules in `CLAUDE.md` hold: a slot is planned at most once, ledger order before posting, etc.

## Approaches considered

1. **A score per ingredient** (the `recipe_factors` rule per ingredient: mean score over overall mean, clamped
   0.5–2×, after a minimum count). Simple, but does nothing for weeks at this data volume, and can't tell bad
   from unlucky.
2. **Thompson sampling per ingredient** (chosen by Pratap). Each option keeps an estimate plus its uncertainty,
   and each video samples from those. It learns from day one, explores in proportion to uncertainty, and is
   about the same amount of code.
3. **Gemini as strategist** (weekly weights from a results table). Flexible, but overreacts to small noisy
   numbers and can't be tested deterministically.

All ingredients are randomised independently on every video (a factorial design), so every video teaches the
engine about every ingredient at once. The alternative, testing one ingredient for two weeks at a time, wastes
data.

## Ingredients

| Ingredient | Options | Applies to | Source of options |
|---|---|---|---|
| `persona` | the 8 roast personas (`bestie, court_partner, ex, grandma, gym_bro, mom, narrator, standard`) | recipes with `content: roast` | prefix of the roast id (`grandma-3` → `grandma`) |
| `hook_type` | 5 fixed types (below) | every recipe | `copy/hook_types.yaml` (new, per app) |
| `music` | the 6 synth styles | every recipe | `engine.music.synth.STYLES` |
| `ending` | 3–4 fixed endings (below) | every recipe (all end in `end_card`) | `copy/endings.yaml` (new, per app) |

The cutaway clip follows the persona (already built), so it is not an ingredient. The format stays chosen by
`plan_slot` as today, before the ingredients.

**Hook types** (id: instruction given to the copywriter):
- `habit_callout`: call out a specific phone habit ("you tapped ignore limit again")
- `late_night`: a specific late-night moment ("it's 1am and you're still swiping")
- `excuse`: confront the viewer's excuse ("you said five more minutes")
- `number`: lead with a concrete number ("reel #400. at 2am.")
- `question`: a direct question to the viewer

**Endings** (id: badge text, duration):
- `free_play`: "Free on Google Play", 1.6 s (today's ending; `app.tagline`)
- `search_play`: "Search ScrollSmack on Google Play", 1.6 s
- `roasted_tonight`: "Get roasted tonight · Free on Google Play", 1.6 s
- `icon_hold`: "Free on Google Play", 2.5 s with the app icon held large

## How a slot is planned

1. `plan_slot` picks the format exactly as today (weights × `recipe_factors`, minus `dead_recipes`, no repeat).
2. For each ingredient that applies, Thompson-sample one option (below).
3. `persona`: the roast line is picked from that persona's lines with today's 14-day cooldown and LRU fallback.
   If the persona has no usable line, fall back to today's pick over all lines.
4. `hook_type` goes into the copywriter prompt as one extra instruction ("Write the hook as: <instruction>").
   It is style guidance, never facts, and all checks are unchanged. The engine does not verify that Gemini
   followed the type: it's recorded as *requested*.
5. `music` is passed to the music provider: the contract gains an optional `style` keyword (synth already
   accepts it; other providers ignore it).
6. `ending` is passed to the renderer: `end_card` uses the ending's text and duration (the recipe's own
   `end_card` duration is replaced by the ending's).
7. The chosen values are recorded on the `planned` event and copied to every `published` event as an
   `ingredients` object, e.g. `{"persona": "grandma", "hook_type": "excuse", "music": "lofi", "ending": "search_play"}`.
   `learn.measure` copies `ingredients` into each `stats.jsonl` line.

## Thompson sampling

Per ingredient, per option, using stats lines from the **last 60 days** that carry that ingredient:

- `y = log1p(stand_in_score)` for each video.
- Pooled spread `s` = standard deviation of all `y` for that ingredient, floored at 0.5 (with < 2 videos,
  `s` = 1.0).
- Prior: mean `m0` = mean of all `y` for that ingredient (0 if none), worth `n0 = 2` videos.
- Option with `n` videos and mean `ȳ`: posterior mean `(n0·m0 + n·ȳ) / (n0 + n)`, sd `s / sqrt(n0 + n)`.
- Draw one sample per option from `Normal(posterior mean, sd)` with `deps.rng.gauss`. Pick the highest.
- With probability 0.1, pick uniformly at random instead (keeps every option alive if tastes drift).

An option with no data samples from the prior, so new options get tried naturally. Any exception → uniform
pick, logged.

**Stand-in score** (computed when read, not stored; the stored `score` field stays as is for `recipe_factors`):

    stand_in = views × avp / 100 + 5 × (likes + shares) + 20 × subs

`log1p` keeps the 475-view outlier from dominating.

**Old stats** (before this ships) have no `ingredients`. For `persona` the value is backfilled from `combo` when
the recipe content is roast (`roast_card:grandma-1` → `grandma`). Other ingredients ignore old lines.

## Posting time (watch only)

The 5 daily times come from `_spread` over `post_times` (today 08:00, 12:00, 15:00, 18:30, 20:30). The Sunday
report groups the last 4 weeks of stats by local posting time (from the ledger `ts` of the `published` event)
and shows the average stand-in score and count per time. Nothing changes the schedule.

## Sunday report additions

Inside the existing weekly section (`report._weekly`):

- Per ingredient: each option with the count of videos and average stand-in score over the last 60 days, best
  first, e.g. `music: lofi 9 videos, avg 71 | trap 6, avg 52 | ...`.
- Posting time: as above.
- **Google Play installs** for the last 7 days and the 7 before (daily user installs, summed), e.g.
  `installs: 41 this week (prev 33)`. If the data can't be read, the line says `installs: unavailable` and
  nothing else breaks.

**Install data source.** Play Console exports daily stats as CSV to its Cloud Storage bucket
(`gs://pubsite_prod_<developer id>/stats/installs/installs_<package>_<YYYYMM>_overview.csv`, column
"Daily User Installs"). Read it with a Google service account. **Pratap's one-time setup:** in Play Console →
Users and permissions, give the existing ScrollSmack Play service account (or a new one) "View app information
and download bulk reports (read-only)", then add its JSON key as a GitHub secret `PLAY_REPORTS_SA_JSON` and the
bucket id as `PLAY_REPORTS_BUCKET`. The report job's other secrets are unchanged.

## Testing

- Thompson sampler: deterministic with a seeded rng. Unknown options get picked; a clearly better option
  wins most picks after enough data; the 10% uniform pick fires; an exception gives a uniform pick.
- Stand-in score and the `log1p`; backfill of persona from `combo`; malformed stats lines skipped.
- Planning: persona restricts the roast line pool and keeps the cooldown; no usable line → today's pick.
- Copywriter prompt contains the hook-type instruction; all existing copy tests still pass.
- Renderer: `end_card` shows the chosen ending text and duration; total length still passes `validate_recipe`
  (7–30 s) for every recipe with every ending.
- `ingredients` flows planned → published → stats.
- Report: ingredient lines, time lines, installs line, and "unavailable" when the reader fails.
- One real HyperFrames render per ending (slow test) to check the badge fits the safe zone.

## Left to the builder

- File layout for the sampler (one new module, e.g. `engine/ingredients.py`, is the expected shape).
- Exact wording of the hook-type instructions in the prompt, within the meanings above.
- How the report lays out long ingredient lines within Telegram's 4096-character limit (warnings keep priority).
- The CSV reader's handling of Play's UTF-16 encoding.

## Calls made by Claude (check these)

- Learning window 60 days; prior worth 2 videos; spread floor 0.5; 10% uniform exploration.
- Bonus weights: +5 per like or share, +20 per subscriber.
- The 5 hook types and 4 endings listed above (endings must stay true to `facts.yaml`).
- `hook_type` is recorded as requested, not verified.
- Posting time is reported only, never acted on.
- Install numbers are read from Play's Cloud Storage export (the only per-day install source with an API).
