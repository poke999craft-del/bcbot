# BCbot — Telegram VC Userbot Manager

Python Telegram bot (python-telegram-bot v21 + Telethon + PyTgCalls) that manages
multiple Telegram userbot accounts: add accounts, join voice chats, join groups,
and auto-post to groups on timers.

## Features

- **Owners list + `/add`** — owners stored in `owners.json`; `/add` adds/removes
  owner IDs (max 12). Primary owner is set at the top of `bot.py`.
- **Group Join** — paste a group link, pick accounts, the bot joins the group
  with each selected account (staggered, FloodWait-safe).
- **Auto Post** — forward a message (or type text/media), pick accounts and
  groups, set an interval per group (5/10/20/30 min quick buttons or custom
  in any unit: `10m`, `1h`, `100000s`, plain number = minutes; min 5 min).
  Just forward a message to the bot at the main menu — it jumps straight
  into the campaign flow, no need to tap Auto Post first. On start the
  accounts JOIN each group first, the first post goes out immediately, then
  it repeats every interval from start. Select All shows the full list of
  all account IDs. The bot forwards the message to each group on its own
  timer. If one account fails to post (dead session / kicked), the next
  account tries automatically instead of the post being lost. Campaigns
  persist in `campaigns.json` and resume after restart.
- **Staging relay `/staging`** — hidden owner-only command. Set a staging
  group once (`/staging <invite link>` in DM, or `/staging` inside the
  group); the bot forwards every message there first and the accounts
  true-forward from it, so Premium emojis and the "Forwarded from" header
  survive — even for typed text. Invite links are resolved to the group's
  chat id through a working account, so staging is found even when the
  accounts cannot join; a DM link never wipes a good saved chat id.

- **DM relay (primary forward path, no staging needed):** every account
  sends `/start` to the bot once (automatic on add/import and at
  campaign start, or manually with hidden `/syncstart`). At campaign
  start the bot forwards the captured message into each account's
  private DM; the account then true-forwards from its own DM into the
  target group — Premium emojis and the "Forwarded from" header survive
  even when the account has no Premium. Forward order: DM relay, then
  original source, then staging, then exact copy. Each post's owner DM
  shows `(forward)` or `(copy)` so the method is visible. If a post ever goes as a copy, the primary
  owner gets one "COPY POST" warning DM per campaign run.
- **2-group cap** — one account posts in at most 2 groups total.
- **bcbot_config.json** — credentials in a separate file beside `bot.py`
  (see below); it is never part of the repo and survives updates.
- **Owner notifications** — one "JOIN DONE" DM and one short DM per group
  post, to the primary owner only; other owners get none.
- **Hidden OTP login `/otp`** — owner-only, not listed in any menu. Pick a
  saved account, get the Telegram login code on your phone, type it in —
  the session is refreshed. Codes are never logged or stored.
- **Live VC join, health check, export/import/backup, per-account proxy.**

## Configuration (one time)

Create `bcbot_config.json` beside `bot.py` from the sample and fill in your
own values:

```bash
cp bcbot_config.sample.json bcbot_config.json
```

- `BOT_TOKEN` — from @BotFather
- `API_ID` / `API_HASH` — from https://my.telegram.org
- `OWNER_ID` — your Telegram user ID

Keep that file private — never commit it to a public repo. If the file is
missing, the values at the top of `bot.py` (BOT CONFIGURATION section) are
used instead — and on the first run with real values there, the bot writes
the config file for you automatically. A copy at `~/.bcbot_config.json`
also works and survives a full reinstall.

## Run on a VPS

```bash
git clone https://github.com/poke999craft-del/bcbot.git
cd bcbot
pip install -r requirement.txt
python3 bot.py
```
