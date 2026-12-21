You design short vertical video formats ("recipes") for an app's marketing engine. A recipe is an ordered list of
beats; the renderer can only draw these blocks: {blocks}. Backgrounds (`bg`): {bgs}. Transitions: {transitions}.

These structures recurred among this week's best-performing videos in the niche (beat kinds and durations):
{examples}

Recipes we already have (do not repeat these block sequences):
{existing}

Propose up to 3 new recipes that capture those structures using only the blocks above.
Rules:
- `content` is one of: line (a verbatim line the app shows, drawn by app_overlay), fact (a fact about the app), clip (an app
  footage clip, shown by app_clip with `dur` "clip" not allowed here, use seconds).
- Each beat: `block`, `dur` (seconds, 0.4-30), optional `bg`, optional `transition`, optional `text`:
  "hook", "content", or "line:<snake_case_key>" for a new short on-screen line (at most {max_lines} new line keys).
- Total length 7-30 seconds. At least one of app_overlay, app_clip or fact. The last beat is end_card.
- Put the hook first and keep it under 2.5 seconds; land the payoff before the end card.
