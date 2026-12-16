# Marketing dashboard (private page) — short design, 2026-12-16

## Why
Pratap wants one place to see which formats and platforms work best: views, likes, comments, shares, watch time,
with charts. Today the numbers are split across the Sunday Telegram report, YouTube Studio, Instagram, TikTok
Studio and Play Console.

## Approaches
- **A. Private claude.ai page, refreshed on request (picked).** No hosting, numbers stay private, no engine change.
  Numbers are as of the last refresh.
- B. Self-updating GitHub Pages page: always current, but the repo is public, so IG/TikTok/install numbers would be
  public, and engine runs would write token-derived data to a public file. Rejected for privacy and risk.
- C. Local HTML from a script: private and current, but only on this PC (not the phone).

## What it shows
1. **Login health strip** (top): per source ✅ fresh / ⚠ stale (last good numbers + their date) / ❌ failed (reason).
   Warns 14 days before a known expiry (IG token data access ~2027-03-15). A failed source's numbers are greyed and
   labelled "as of <date>", never shown as current.
2. KPI tiles per platform: videos, avg views, likes, comments, shares (+ watch time where available); Play total
   installs (read by hand from Play Console at refresh time).
3. Views per day, one line per platform.
4. Avg views by format × platform (grouped bars).
5. Top 10 videos across platforms: hook, format, platform, views, link.
6. YouTube-only "what's working": persona, hook type, music, ending (from stats.jsonl ingredients).

## Data
- YouTube: `state/<app>/stats.jsonl` (newest line per video) + ledger.
- Instagram: live Graph insights per Reel (local `.env` token), matched to format via ledger `post_id`.
- TikTok: live `/v2/video/list/` (local encrypted token, **never refreshed locally**: expired = stale). Matched to
  format by caption text vs ledger `caption_text`; no caption = "unmatched".
- Installs: typed in at refresh (no Play API access, by Pratap's choice 2026-12-16).

## How
- `tools/dashboard_data.py <app>` writes `cache/dashboard_<app>.json` (cache/ is git-ignored; nothing committed).
  Only named number fields are copied; tokens never leave the process.
- Claude turns the JSON into a private claude.ai artifact (charts inline). "Refresh the dashboard" = run the script,
  republish the same artifact. Stale fallback: the previous JSON's numbers for a source that failed this time.
- Counts only, never comment text.

## Not in scope
Auto-updating; editing anything from the page; per-video install attribution (Play can't provide it).
