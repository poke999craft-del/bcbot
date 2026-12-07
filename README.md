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
  groups, set an interval per group (5/10/20/30 min or custom, min 5 min).
  The bot forwards the message to each group on its own timer. Campaigns
  persist in `campaigns.json` and resume after restart.
- **Hidden OTP login `/otp`** — owner-only, not listed in any menu. Pick a
  saved account, get the Telegram login code on your phone, type it in —
  the session is refreshed. Codes are never logged or stored.
- **Live VC join, health check, export/import/backup, per-account proxy.**

## Run on a VPS

```bash
git clone https://github.com/poke999craft-del/bcbot.git
cd bcbot
pip install -r requirement.txt
python3 bot.py
```

Before the first run, paste your own values at the top of `bot.py`
(BOT CONFIGURATION section):

- `BOT_TOKEN` — from @BotFather
- `API_ID` / `API_HASH` — from https://my.telegram.org

Keep those values private — never commit the real ones to a public repo.
