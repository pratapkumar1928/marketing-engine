# Setup checklist (Pratap)

Everything here needs your logins, so it's yours. Roughly 45 minutes, once.

## 1. YouTube (≈15 min)
Uploads from an unverified Google project are public (no audit needed). Quota: 100 uploads/day.
1. console.cloud.google.com → new project `marketing-engine` → APIs & Services → enable **YouTube Data API v3**.
2. Google Auth Platform (OAuth consent screen): **External**, app name `marketing-engine`, your email as support
   contact. Data access → add scope `https://www.googleapis.com/auth/youtube.upload` (nothing else).
3. Audience → **Publish app** so it says **In production**. Don't leave it in *Testing*: test-mode refresh tokens
   die after 7 days. You don't need Google's verification for your own account; you'll just see an
   "unverified app" warning when you sign in.
4. Clients → **Create client** → type **Web application** → authorized redirect URI
   `https://developers.google.com/oauthplayground`. Copy the client ID and secret.
5. developers.google.com/oauthplayground → gear icon → tick **Use your own OAuth credentials** → paste them.
   In "Input your own scopes" enter `https://www.googleapis.com/auth/youtube.upload` → **Authorize APIs** →
   sign in as the ScrollSmack Google account and pick the ScrollSmack channel → Advanced → continue past the
   warning → **Exchange authorization code for tokens** → copy the **Refresh token**.
6. The token stops working if it goes 6 months unused, or if you revoke the app. Then redo step 5.

### 1a. Analytics (the engine learns from its own views, ≈5 min)
The `learn` step reads each Short's stats 3 days after it posts. It needs one more permission:
1. Same Cloud project → APIs & Services → enable **YouTube Analytics API**.
2. Google Auth Platform → Data access → add scope `https://www.googleapis.com/auth/yt-analytics.readonly`.
3. OAuth Playground (as in step 5) with **both** scopes, space-separated:
   `https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/yt-analytics.readonly`
   → copy the new refresh token → `gh secret set SCROLLSMACK_YOUTUBE_REFRESH_TOKEN` and paste it.
   The new token keeps uploading as before.

Until then, each run's "Learn from analytics" step logs `learn failed: analytics: HTTPError 403` and does
nothing else. Posting is not affected.

## 1b. TikTok inbox drafts (≈20 min, then one tap per video)
The engine can't post to TikTok by itself: TikTok only approves fully automatic posting for public apps, not
for a tool that posts to your own account. So each video arrives as a **draft in your TikTok inbox**, and a
Telegram message gives you its caption. Open TikTok → inbox notification → paste caption → Post. TikTok allows
at most **5 unfinished drafts per 24 h**: if you skip them, uploads fail, and after two failures TikTok
auto-pauses (set `platforms.tiktok.resume_after` in `app.yaml` to restart it).
1. developers.tiktok.com → log in → **Manage apps → Connect an app**. Website `https://scrollsmack.app`, privacy
   policy `https://scrollsmack.app/privacy/`, platform **Web**.
2. Add **Login Kit** with redirect URI `https://scrollsmack.app/`, and **Content Posting API** with Direct Post
   **off** (we only use Upload). Scopes: `user.info.basic`, `video.upload`, `video.list` (reads our posts' view counts).
3. **Sandbox** tab → create a sandbox → add the ScrollSmack TikTok account as a target user. Use the sandbox's
   client key/secret. If TikTok refuses uploads in the sandbox (the live test shows an error code in the
   ledger), submit the app for review instead: "posts our own app's marketing videos to our account as inbox
   drafts, which we finish in the TikTok app".
4. Put `TIKTOK_CLIENT_KEY` and `TIKTOK_CLIENT_SECRET` in `.env` and in GitHub secrets.
5. `.venv/Scripts/python tools/tiktok_auth.py scrollsmack`. The first time it prints a `TIKTOK_TOKEN_KEY=…` line:
   add it to `.env` **and** GitHub secrets, then run it again: it prints a sign-in link. Use the **sandbox** client
   key (starts with `sb`); the production one is refused until TikTok approves the app. Sign in as ScrollSmack,
   allow, then run `tools/tiktok_auth.py scrollsmack "<address you landed on>"` within a few minutes.
6. Commit and push `state/scrollsmack/tiktok_token.enc` (encrypted). The bot refreshes and re-commits it.
   **Never run a live (`DRY_RUN=0`) post from your PC**: it would refresh the token locally and the bot's copy
   would stop working. If the report ever shows `tt token refresh failed`, redo steps 5–6.

## 2. Instagram (≈15 min)
Meta disabled the ScrollSmack Instagram on 2026-11-21 and reinstated it on 2026-11-30. If it's ever disabled again,
don't create a replacement (Meta's terms forbid it, and it risks your other Meta accounts). The account must be a
**Business or Creator** account linked to a Facebook Page.
1. developers.facebook.com → My Apps → **Create app** → type **Business**. You're the admin; leave it in
   development mode (that's enough for your own accounts).
2. Add products **Instagram Graph API** and **Facebook Login for Business**.
3. Graph API Explorer → pick the app → **Get User Access Token** with: `instagram_basic`,
   `instagram_content_publish`, `instagram_manage_insights` (Sunday report; enable it first in the app's
   Instagram use case → Permissions and features, or the Explorer won't offer it), `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`.
4. Exchange it for a long-lived user token (Access Token Debugger → "Extend"), then call
   `GET /me/accounts` with it. The `access_token` next to the ScrollSmack Page is a **Page token that doesn't
   expire**. Note the Page `id` too.
5. `GET /<page-id>?fields=instagram_business_account` gives the **Instagram user id**.
6. Add secrets `SCROLLSMACK_META_PAGE_TOKEN`, `SCROLLSMACK_IG_USER_ID` and `SCROLLSMACK_FB_PAGE_ID`.

## 3. Other keys (≈5 min)
- **Pixabay** (b-roll): sign up at pixabay.com → pixabay.com/api/docs/ shows your key under "Parameters → key"
  once you're logged in. Free. (Pexels paused new keys; its provider is still there if you have one.)
- **Gemini**: you already have one (`~/.claude/.env`).
- **Telegram**: reuse the social-engine bot token and your chat id, or make a new bot with @BotFather.
- **YouTube research key** (weekly trend research, ≈5 min): console.cloud.google.com → **New project** (a separate
  one, e.g. `marketing-engine-research`, so research searches never use the uploader's quota) → APIs & Services →
  Library → enable **YouTube Data API v3** → Credentials → **Create credentials → API key** → Edit → API
  restrictions: **Restrict key** to YouTube Data API v3. Add it as secret `YOUTUBE_RESEARCH_API_KEY` (and to
  `.env`). Then Actions → **research** → Run workflow with `dry_run=1`: expect a "DRY RUN" Telegram message.

## 3b. Play installs for the Sunday report (≈10 min, optional)

Without this the Sunday report says `installs: unavailable`; everything else works.

1. Play Console → **Download reports → Statistics**: copy the Cloud Storage URI (`gs://pubsite_prod_…/stats/installs/`).
   The bucket id is the `pubsite_prod_…` part.
2. Play Console → **Users and permissions → Invite new users**: add the ScrollSmack Play service account's email
   (or a new service account) with account permission **View app information and download bulk reports (read-only)**.
   It can take up to a day before the bucket is readable.
3. GitHub secrets: `PLAY_REPORTS_BUCKET` = the bucket id, `PLAY_REPORTS_SA_JSON` = the service account's JSON key
   (the whole file). Set them with `gh secret set NAME < file`, never by pasting through PowerShell.
   A pasted `gs://…` URI also works for the bucket. In the first days of a month, before Play exports the new
   month, the line counts only the days that exist.

## 4. GitHub repo (≈10 min)
1. Create a **public** repo `marketing-engine` under `pratapkumar1928` (empty, no README).
2. Push: `git remote add origin https://github.com/pratapkumar1928/marketing-engine.git && git push -u origin main`.
3. Settings → Code security → enable **Secret scanning** and **Push protection**.
4. Settings → Secrets and variables → Actions → **Secrets**, add:
   `GEMINI_API_KEY`, `PIXABAY_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`,
   `SCROLLSMACK_YOUTUBE_REFRESH_TOKEN`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_TOKEN_KEY`,
   `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
5. Same page → **Variables**: `DRY_RUN` = `1`.

Faster with the GitHub CLI (`gh auth login -h github.com -p https -w -s workflow` once): `gh secret set -f .env`
uploads every `.env` line as a secret, and `gh variable set DRY_RUN --body 1`. Also set Actions → General →
fork PR workflows to "Require approval for all outside collaborators" and workflow permissions to read-only.
GitHub only registers workflows on a push that brings new commits: if Actions shows none (for example after
renaming a branch to `main`), push or merge any new commit.

## 5. Test, then go live
1. Actions → **run** → Run workflow with `dry_run=1`. Expect a green run, a ledger commit by `engine-bot`,
   and a `videos-…` artifact. Watch a couple of the MP4s. Let the schedule run in dry mode for 2 days.
2. Actions → **report** → Run workflow. Expect a Telegram message.
3. One live test: Run workflow with `dry_run=0` while a slot is due. Expect one public Short on the ScrollSmack
   channel, one TikTok inbox draft plus its Telegram caption message, and both in the ledger and the report.
4. After the Instinct AI queue ends (Dec 4): set the `DRY_RUN` variable to `0`. Posting is now fully automatic.

## Stopping it
- Commit an empty `PAUSE` file at the repo root, or set `DRY_RUN` back to `1`.
- To turn off one platform for one app: `enabled: false` in `apps/<app>/app.yaml`.
