# Video reviewer: design (approved by Pratap 2026-12-22)

**Why.** Nothing in the engine looks at the finished video. On 2026-12-22 that had let through the same background in ~1 in 5
videos, an impact sound burying the music, and (caught by hand) dated "2023" candles.

**Goal.** Gemini watches each rendered video before it posts, and a bad one is fixed or skipped.
**Non-goals.** Judging whether a joke is funny, rewriting hooks, judging music, several agents.
**Anti-goal.** Good videos skipped, or posting blocked because the reviewer is down.

**Approaches.** (1) Watch the whole video, sent inline: sees what viewers see. **Picked.** (2) Check only the background clip:
cheaper, misses unreadable text and broken screens. (3) Several agents that debate: more calls, no clear gain.

**Behaviour**
- Runs after render, before the `publishing` line. Checks: background dated / off-putting / shows a brand; text hard to read;
  screen blank or broken; text cut off; picture clashes with the joke (noted only, never blocks).
- Blocking problem → swap the b-roll (never the same clip), render again, review once more. Still bad, or no b-roll to swap →
  the slot is dropped with the reason (Telegram report). Skipping after two failures was approved explicitly.
- Reviewer error or malformed reply → post as today.
- Modes in `config.yaml`: `off`, `watch` (verdict in the ledger and report, changes nothing), `act`.

**Rollout.** 1. Trial on ~10 videos incl. deliberately bad ones; stop if it misses them or flags good ones. 2. `watch` for a week.
3. `act` only when Pratap says so.

**Limits.** ~1 frame per second is sampled, so quick glitches can be missed. One call per video, two after a swap.
