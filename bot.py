import os
import re
import gc
import html
import inspect
import asyncio
import hashlib
import io
import json
import logging
import random
import time
import traceback
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
from aiohttp import web

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, ConversationHandler, filters
)
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.utils import get_peer_id
from telethon.errors import (
    SessionPasswordNeededError, PhoneCodeInvalidError,
    PhoneCodeExpiredError, PasswordHashInvalidError,
    PhoneNumberInvalidError, PhoneNumberBannedError,
    PhoneNumberFloodError, FloodWaitError,
    AuthKeyUnregisteredError, AuthKeyInvalidError,
    UserDeactivatedError, UserDeactivatedBanError
)
from telethon.tl.functions.channels import JoinChannelRequest, GetFullChannelRequest
from telethon.tl.functions.messages import (
    CheckChatInviteRequest, ImportChatInviteRequest, GetFullChatRequest
)
from telethon.tl.functions.phone import (
    LeaveGroupCallRequest, EditGroupCallParticipantRequest
)
from telethon.tl.types import (
    InputPeerSelf, InputPeerUser, UpdateGroupCallParticipants,
    Channel
)

from pytgcalls import PyTgCalls
from pytgcalls.types import GroupCallConfig
from pytgcalls.exceptions import (
    NoActiveGroupCall, NotInCallError, MTProtoClientNotConnected
)


# ── Styled Inline Button (Bot API 9.4+) ──────────────────────
class Btn(InlineKeyboardButton):
    """InlineKeyboardButton with style support (Bot API 9.4+)."""
    def __init__(self, *args, style: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._style = style

    def to_dict(self, *args, **kwargs):
        d = super().to_dict(*args, **kwargs)
        if getattr(self, "_style", ""):
            d["style"] = self._style
        return d


# ── Styled Reply Keyboard Button (Bot API 9.4+) ───────────────
class SBtn(KeyboardButton):
    """KeyboardButton with style support (Bot API 9.4+)."""
    def __init__(self, *args, style: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._style = style

    def to_dict(self, *args, **kwargs):
        d = super().to_dict(*args, **kwargs)
        if getattr(self, "_style", ""):
            d["style"] = self._style
        return d


def _h(s) -> str:
    """Escape text safely for Telegram HTML parse mode."""
    return html.escape(str(s or ""))


logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
# Silence noisy library logs to save CPU & disk I/O
for _noisy in ("httpx", "httpcore", "telegram", "telethon", "pytgcalls", "ntgcalls", "aiohttp.access"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

# ════════════════════════════════════════════════════
# 🇧🇩 BOT CONFIGURATION — সব তথ্য শুধু এই এক জায়গায় বসাবেন
#
# নিচের চারটি লাইনের quotation mark (" ") এর ভেতরে নিজের তথ্য Paste করুন।
# ════════════════════════════════════════════════════

BOT_TOKEN = "PASTE_YOUR_BOT_TOKEN"
OWNER_ID  = "8746661403"
API_ID    = "PASTE_YOUR_API_ID"
API_HASH  = "PASTE_YOUR_API_HASH"

# ── bcbot_config.json (VPS / local only — কখনো GitHub-এ যায় না) ─────────────
# bot.py-র পাশে bcbot_config.json থাকলে তার BOT_TOKEN / API_ID / API_HASH /
# OWNER_ID-ই ব্যবহার হবে — একবার বানালেই হয়, আপডেটে মুছে না, আবার বসাতে হয় না।
# ফাইল না থাকলে উপরের মানই চলবে। Home-এ ~/.bcbot_config.json থাকলেও চলবে —
# ওটা reinstall-এও বাঁচে (rm -rf ~/bcbot ওই ফাইলে হাত দেয় না)।
_CONFIG_PATHS = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "bcbot_config.json"),
    os.path.join(os.path.expanduser("~"), ".bcbot_config.json"),
]
_CONFIG_FOUND = None
for _cfg_path in _CONFIG_PATHS:
    try:
        with open(_cfg_path, "r", encoding="utf-8") as _cf:
            _cfg_data = json.load(_cf)
    except FileNotFoundError:
        continue
    except Exception as _e:
        logging.warning(f"[CONFIG] {_cfg_path} পড়া যায়নি: {_e} — উপরের মান ব্যবহার হচ্ছে")
        continue
    if not isinstance(_cfg_data, dict):
        logging.warning(f"[CONFIG] {_cfg_path} JSON object নয় — উপরের মান ব্যবহার হচ্ছে")
        break
    for _k in ("BOT_TOKEN", "API_ID", "API_HASH", "OWNER_ID"):
        _v = _cfg_data.get(_k)
        if isinstance(_v, str) and _v.strip():
            globals()[_k] = _v.strip()
        elif isinstance(_v, int) and not isinstance(_v, bool):
            globals()[_k] = str(_v)
    _CONFIG_FOUND = _cfg_path
    logging.info(f"[CONFIG] Credentials loaded from {_cfg_path}")
    break
if _CONFIG_FOUND is None:
    # MIGRATION (একবারই): config ফাইল না থাকলে আর উপরের মান আসল হলে
    # (placeholder নয়) সেগুলো দিয়ে bcbot_config.json বানিয়ে দেয় — এরপর
    # থেকে আপডেটে আর টোকেন বসাতে হয় না। Placeholder থাকলে কিছু করে না।
    try:
        _real = all(
            isinstance(v, str) and v.strip()
            and not v.strip().startswith("PASTE_YOUR_")
            for v in (BOT_TOKEN, API_ID, API_HASH)
        )
        if _real:
            _mig_path = _CONFIG_PATHS[0]
            with open(_mig_path, "w", encoding="utf-8") as _mf:
                json.dump({
                    "BOT_TOKEN": BOT_TOKEN.strip(),
                    "API_ID": API_ID.strip(),
                    "API_HASH": API_HASH.strip(),
                    "OWNER_ID": OWNER_ID.strip(),
                }, _mf, indent=2)
            logging.info(f"[CONFIG] Migrated credentials to {_mig_path} (one-time)")
    except Exception as _e:
        logging.warning(f"[CONFIG] Migration লেখা যায়নি: {_e}")

# Configuration validation — ভুল/ফাঁকা তথ্য থাকলে শুরুতেই স্পষ্ট Error দেখাবে।
_REQUIRED_VALUES = {
    "BOT_TOKEN": BOT_TOKEN,
    "OWNER_ID": OWNER_ID,
    "API_ID": API_ID,
    "API_HASH": API_HASH,
}
_PLACEHOLDER_PREFIX = "PASTE_YOUR_"
_missing = [
    key for key, value in _REQUIRED_VALUES.items()
    if not isinstance(value, str) or not value.strip()
    or value.strip().startswith(_PLACEHOLDER_PREFIX)
]
if _missing:
    raise RuntimeError(
        "প্রথমে bot.py-এর একদম উপরের BOT CONFIGURATION অংশে এই তথ্যগুলো বসান: "
        + ", ".join(_missing)
    )

BOT_TOKEN = BOT_TOKEN.strip()
OWNER_ID  = OWNER_ID.strip()
API_ID    = API_ID.strip()
API_HASH  = API_HASH.strip()

if not OWNER_ID.isdigit():
    raise RuntimeError("OWNER_ID-তে শুধু আপনার Telegram Numeric User ID দিন।")
if not API_ID.isdigit():
    raise RuntimeError("API_ID-তে শুধু সংখ্যার Telegram API ID দিন।")
if ":" not in BOT_TOKEN or len(BOT_TOKEN) < 30:
    raise RuntimeError("BOT_TOKEN সঠিক নয়। @BotFather থেকে পাওয়া সম্পূর্ণ Bot Token দিন।")
if not re.fullmatch(r"[0-9a-fA-F]{32}", API_HASH):
    raise RuntimeError("API_HASH সঠিক নয়। my.telegram.org থেকে পাওয়া 32-character API Hash দিন।")

OWNER_ID = int(OWNER_ID)
API_ID   = int(API_ID)

# ডেটা ফাইলের জায়গা — সবসময় bot.py এর নিজের ফোল্ডারে সেভ হবে (হোস্টিং প্যানেল/VPS উভয়ের জন্য নিরাপদ)
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", "").strip() or _SCRIPT_DIR
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    DATA_DIR = _SCRIPT_DIR
ACCOUNTS_FILE = os.path.join(DATA_DIR, "accounts.json")
ADMIN_FILE    = os.path.join(DATA_DIR, "admins.json")
OWNERS_FILE   = os.path.join(DATA_DIR, "owners.json")
CAMPAIGNS_FILE = os.path.join(DATA_DIR, "campaigns.json")
STAGING_FILE   = os.path.join(DATA_DIR, "staging.json")
AUTOPOST_MEDIA_DIR = os.path.join(DATA_DIR, "autopost_media")

# ─── OWNERS LIST ─────────────────────────────────────────────────────────────
# একাধিক Owner — 7930734250 হলো Primary Owner, 8746661403 হলো আসল Owner।
# দুইজনই সবসময় owners.json-এ থাকবে; 8746661403 কখনো সরানো যাবে না।
PRIMARY_OWNER_ID = 7930734250
DEFAULT_OWNERS = [7930734250, 8746661403]
MAX_OWNERS = 12
MAX_GROUPS_PER_ACCOUNT = 2  # একটা ID সর্বোচ্চ ২টা গ্রুপে পোস্ট করতে পারে
PORT = int(os.environ.get("PORT", "10000"))

# ─── LOW-LOAD TUNING CONSTANTS ────────────────────────────────────────────────
KEEPALIVE_INTERVAL   = max(20.0, float(os.environ.get("KEEPALIVE_INTERVAL", "45")))
JOIN_CONCURRENCY     = 2      # 2 at a time prevents WebRTC ICE/DTLS CPU spikes
REJOIN_CONCURRENCY   = 2      # Smooth auto-rejoin without CPU spikes
CHECK_CONCURRENCY    = 4      # Gentle health-check concurrency
LEAVE_CONCURRENCY    = 4      # Fast yet safe clean leave
ENTITY_CACHE_LIMIT   = 50     # Cut Telethon default 5000-entity cache to save RAM
MAX_OTP_ATTEMPTS     = 3
MAX_2FA_ATTEMPTS     = 3
ACCOUNTS_PER_PAGE    = 8
ERROR_ALERT_COOLDOWN = 30.0

_TELETHON_SUPPORTS_ENTITY_LIMIT = (
    "entity_cache_limit" in inspect.signature(TelegramClient.__init__).parameters
)

# ─── DEVICE PROFILES (Per-Account Unique Fingerprint) ─────────────────────────
DEVICE_PROFILES = [
    {"device_model": "Samsung Galaxy S24 Ultra", "system_version": "Android 14", "app_version": "11.2.1", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Samsung Galaxy S23",       "system_version": "Android 14", "app_version": "11.1.3", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Samsung Galaxy A55 5G",    "system_version": "Android 14", "app_version": "11.2.0", "lang_code": "en", "system_lang_code": "en-GB"},
    {"device_model": "Google Pixel 8 Pro",       "system_version": "Android 15", "app_version": "11.3.0", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Google Pixel 7a",          "system_version": "Android 14", "app_version": "11.1.0", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Xiaomi 14",                "system_version": "Android 14", "app_version": "11.2.2", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Redmi Note 13 Pro",        "system_version": "Android 14", "app_version": "11.0.4", "lang_code": "en", "system_lang_code": "en-IN"},
    {"device_model": "OnePlus 12",               "system_version": "Android 14", "app_version": "11.2.1", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "OnePlus Nord 4",           "system_version": "Android 14", "app_version": "11.1.2", "lang_code": "en", "system_lang_code": "en-GB"},
    {"device_model": "POCO F6",                  "system_version": "Android 14", "app_version": "11.0.8", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Realme GT 6",              "system_version": "Android 14", "app_version": "11.2.0", "lang_code": "en", "system_lang_code": "en-IN"},
    {"device_model": "Vivo V30 Pro",             "system_version": "Android 14", "app_version": "11.1.5", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "OPPO Reno12",              "system_version": "Android 14", "app_version": "11.1.1", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Nothing Phone (2)",        "system_version": "Android 14", "app_version": "11.2.3", "lang_code": "en", "system_lang_code": "en-GB"},
]

# ─── STATES ────────────────────────────────────────────────────────────────────
(
    MAIN_MENU,
    WAIT_PHONE,
    WAIT_CODE,
    WAIT_2FA,
    WAIT_LINK,
    WAIT_COUNT,
    WAIT_IMPORT,
    WAIT_PROXY,
    GJ_WAIT_LINK,
    GJ_PICK,
    AP_WAIT_MSG,
    AP_PICK,
    AP_WAIT_GROUPS,
    AP_WAIT_INTERVAL,
    AP_WAIT_CUSTOM,
    OWN_ADD_WAIT,
    OTP_WAIT_CODE,
    OTP_WAIT_2FA,
) = range(18)

_MENU_BUTTON_REGEX = r"^⬩➤"


# ─── RESILIENT STORAGE (DISK + IN-MEMORY MIRROR) ───────────────────────────────
_memory_accounts = None


def _load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        logging.error("Could not read %s: %s", path, exc)
        return default


def _atomic_json_write(path, data) -> bool:
    """Write JSON safely with fallback for container/panel filesystems."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            pass

    payload = json.dumps(data, indent=2, ensure_ascii=False)
    temp_path = path + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        try:
            os.chmod(temp_path, 0o600)
        except OSError:
            pass
        os.replace(temp_path, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except OSError as exc:
        logging.warning("Atomic write failed for %s (%s), trying direct write", path, exc)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
            return True
        except OSError as exc2:
            logging.error("Direct write also failed for %s: %s", path, exc2)
            return False
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def load_accounts() -> dict:
    global _memory_accounts
    if os.path.exists(ACCOUNTS_FILE):
        value = _load_json(ACCOUNTS_FILE, None)
        if isinstance(value, dict):
            parsed = {
                str(k): v for k, v in value.items()
                if isinstance(v, dict) and isinstance(v.get("session"), str) and len(v.get("session", "")) >= 10
            }
            _memory_accounts = dict(parsed)
            return parsed
    if isinstance(_memory_accounts, dict):
        return dict(_memory_accounts)
    _memory_accounts = {}
    return {}


def save_accounts(data: dict) -> bool:
    """Persist accounts to disk and always keep in-memory mirror synced."""
    global _memory_accounts
    if not isinstance(data, dict):
        raise ValueError("Accounts data must be a dictionary")
    _memory_accounts = dict(data)
    return _atomic_json_write(ACCOUNTS_FILE, data)


def _deterministic_device(phone: str) -> dict:
    digest = hashlib.sha256(phone.encode("utf-8")).digest()
    idx = int.from_bytes(digest[:4], "big") % len(DEVICE_PROFILES)
    return dict(DEVICE_PROFILES[idx])


def _random_device() -> dict:
    return dict(random.choice(DEVICE_PROFILES))


def _resolve_device(phone: str, info: dict = None) -> dict:
    dev = (info or {}).get("device") if isinstance(info, dict) else None
    if isinstance(dev, dict) and dev.get("device_model") and dev.get("system_version"):
        return {
            "device_model": str(dev["device_model"]),
            "system_version": str(dev["system_version"]),
            "app_version": str(dev.get("app_version") or "11.2.0"),
            "lang_code": str(dev.get("lang_code") or "en"),
            "system_lang_code": str(dev.get("system_lang_code") or "en-US"),
        }
    return _deterministic_device(phone)


# ─── PROXY PARSER ──────────────────────────────────────────────────────────────
def parse_proxy_string(proxy_str: str):
    """Parse proxy string into a Telethon-compatible proxy dict."""
    raw = (proxy_str or "").strip()
    if not raw:
        return None

    scheme = "socks5"
    host = None
    port = None
    username = None
    password = None

    if "://" in raw:
        parsed = urlparse(raw)
        scheme = (parsed.scheme or "socks5").lower()
        if scheme == "https":
            scheme = "http"
        if scheme not in ("socks5", "socks4", "http"):
            raise ValueError(f"Unsupported proxy protocol: {scheme}")
        host = parsed.hostname
        port = parsed.port
        username = parsed.username
        password = parsed.password
    else:
        parts = raw.split(":")
        if len(parts) == 2:
            host, port_s = parts
            port = int(port_s)
        elif len(parts) == 4:
            host, port_s, username, password = parts
            port = int(port_s)
        elif len(parts) == 3 and parts[0].lower() in ("socks5", "socks4", "http"):
            scheme, host, port_s = parts[0].lower(), parts[1], parts[2]
            port = int(port_s)
        elif len(parts) == 5 and parts[0].lower() in ("socks5", "socks4", "http"):
            scheme, host, port_s, username, password = (
                parts[0].lower(), parts[1], parts[2], parts[3], parts[4]
            )
            port = int(port_s)
        else:
            raise ValueError(
                "Invalid proxy format. Use socks5://user:pass@host:port or host:port:user:pass"
            )

    if not host or not port or not (1 <= int(port) <= 65535):
        raise ValueError("Invalid proxy host or port.")

    proxy_dict = {
        "proxy_type": scheme,
        "addr": host,
        "port": int(port),
        "rdns": True,
    }
    if username:
        proxy_dict["username"] = username
    if password:
        proxy_dict["password"] = password
    return proxy_dict


def _mask_proxy(proxy_str: str) -> str:
    if not proxy_str:
        return "Direct"
    try:
        p = parse_proxy_string(proxy_str)
        if not p:
            return "Direct"
        auth = "🔐 " if p.get("username") else ""
        return f"{auth}{p['proxy_type']}://{p['addr']}:{p['port']}"
    except Exception:
        return "Invalid"


def parse_import_data(data):
    """Normalize exported accounts data to {phone: {name, session, ...}}."""
    entries = {}
    invalid = 0
    items = []
    if isinstance(data, dict):
        if "session" in data and "phone" in data:
            items = [(data.get("phone"), data)]
        else:
            items = list(data.items())
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "phone" in item:
                items.append((item.get("phone"), item))
            else:
                invalid += 1
    else:
        raise ValueError("File format not recognized")

    for phone_raw, info in items:
        if not isinstance(info, dict):
            invalid += 1
            continue
        session = str(info.get("session") or "").strip()
        phone = re.sub(r"[\s\-()]+", "", str(phone_raw or info.get("phone") or ""))
        if phone and not phone.startswith("+") and phone.isdigit():
            phone = "+" + phone
        if not phone or len(session) < 20:
            invalid += 1
            continue
        name = str(info.get("name") or phone).strip()
        entry = {
            "name": name,
            "session": session,
            "device": _resolve_device(phone, info),
        }
        proxy_val = str(info.get("proxy") or "").strip()
        if proxy_val:
            try:
                parse_proxy_string(proxy_val)
                entry["proxy"] = proxy_val
            except ValueError:
                pass
        entries[phone] = entry
    return entries, invalid


# ─── RUNTIME STATE ─────────────────────────────────────────────────────────────
pending_clients  = {}
active_clients   = {}
live_sessions    = {}
live_handlers    = {}
call_engines     = {}
live_state       = {}
last_dead_phones = {}
_global_watchdog_task = None
_bot_app_ref = None
_last_error_alert_at = 0.0
_last_mute_at: dict = {}
campaign_tasks = {}  # campaign_id -> asyncio.Task (auto-post loop চলছে)
_NOTIFY_BOT = None  # main() সেট করে — primary owner notification পাঠাতে ব্যবহার হয়।


# ─── KEYBOARDS & UI HELPERS ────────────────────────────────────────────────────
def main_kb():
    return ReplyKeyboardMarkup([
        [SBtn("⬩➤ Add Account", style="success"), SBtn("⬩➤ My Accounts", style="success")],
        [SBtn("⬩➤ Import Accounts", style="success"), SBtn("⬩➤ Export Accounts", style="success")],
        [SBtn("⬩➤ Check Accounts", style="success"), SBtn("⬩➤ Live Status", style="success")],
        [SBtn("⬩➤ Group Join", style="success"), SBtn("⬩➤ Auto Post", style="success")],
        [SBtn("⬩➤ Join Live Now", style="success"), SBtn("⬩➤ Leave Live", style="danger")],
    ], resize_keyboard=True)


def live_kb():
    return ReplyKeyboardMarkup([
        [SBtn("⬩➤ Add Account", style="success"), SBtn("⬩➤ My Accounts", style="success")],
        [SBtn("⬩➤ Import Accounts", style="success"), SBtn("⬩➤ Export Accounts", style="success")],
        [SBtn("⬩➤ Check Accounts", style="success"), SBtn("⬩➤ Live Status", style="success")],
        [SBtn("⬩➤ Group Join", style="success"), SBtn("⬩➤ Auto Post", style="success")],
        [SBtn("⬩➤ Join Live Now", style="success"), SBtn("⬩➤ Leave Live", style="danger")],
    ], resize_keyboard=True)


def _kb_for_chat(chat_id):
    return live_kb() if chat_id in live_sessions else main_kb()


def _progress_bar(done: int, total: int, width: int = 12) -> str:
    if total <= 0:
        return "░" * width
    filled = int(round((done / total) * width))
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)


def _format_duration(seconds: float) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _process_ram_mb() -> float:
    """Read current bot RSS memory in MB on Linux (zero extra dependencies)."""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return round(kb / 1024.0, 1)
    except Exception:
        pass
    return 0.0


def is_owner(update: Update) -> bool:
    return bool(update.effective_user and update.effective_user.id in owners)


def load_admins():
    value = _load_json(ADMIN_FILE, [])
    try:
        return set(int(x) for x in value) if isinstance(value, list) else set()
    except (TypeError, ValueError):
        logging.error("admins.json contains invalid data")
        return set()


def save_admins(ids):
    _atomic_json_write(ADMIN_FILE, sorted(int(x) for x in ids))


def load_owners():
    """Owners list — owners.json থেকে পড়ে; না থাকলে দুইজন দিয়ে seed করে।"""
    value = _load_json(OWNERS_FILE, None)
    if isinstance(value, list):
        ids = []
        for x in value:
            try:
                n = int(x)
            except (TypeError, ValueError):
                continue
            if n > 0 and n not in ids:
                ids.append(n)
        if ids:
            if PRIMARY_OWNER_ID not in ids:
                ids.insert(0, PRIMARY_OWNER_ID)
            if OWNER_ID not in ids:
                ids.append(OWNER_ID)
            return ids[:MAX_OWNERS] if len(ids) > MAX_OWNERS else ids
    return list(DEFAULT_OWNERS)


def save_owners(ids):
    """Owners list সেভ করে — Primary প্রথমে, আসল Owner সবসময় ভেতরে।"""
    cleaned = []
    for x in ids:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in cleaned:
            cleaned.append(n)
    if PRIMARY_OWNER_ID not in cleaned:
        cleaned.insert(0, PRIMARY_OWNER_ID)
    if OWNER_ID not in cleaned:
        cleaned.append(OWNER_ID)
    _atomic_json_write(OWNERS_FILE, cleaned[:MAX_OWNERS])
    return cleaned[:MAX_OWNERS]


def load_campaigns() -> dict:
    """Auto-post campaigns — campaigns.json থেকে পড়ে (restart-এও বাঁচে)।
    MIGRATION (2026-12-08): পুরনো campaign-এ interval মিনিটে ছিল —
    সেকেন্ডে কনভার্ট করে দেয় (x60), যাতে পুরনো timing একই থাকে।
    interval_unit == "s" থাকলে আর কনভার্ট করে না।"""
    value = _load_json(CAMPAIGNS_FILE, {})
    if not isinstance(value, dict):
        return {}
    for camp in value.values():
        if not isinstance(camp, dict):
            continue
        if camp.get("interval_unit") == "s":
            continue
        for g in camp.get("groups", []) or []:
            if isinstance(g, dict) and isinstance(g.get("interval"), (int, float)):
                g["interval"] = int(g["interval"]) * 60
        camp["interval_unit"] = "s"
    return value


def save_campaigns(data: dict) -> bool:
    return _atomic_json_write(CAMPAIGNS_FILE, data)


def load_staging() -> dict:
    """Staging group — staging.json থেকে পড়ে (restart-এও বাঁচে)।
    {"link": ..., "chat_id": ..., "title": ...} — না থাকলে {}।"""
    value = _load_json(STAGING_FILE, {})
    return value if isinstance(value, dict) else {}


def save_staging(data: dict) -> bool:
    return _atomic_json_write(STAGING_FILE, data)


def _phone_group_counts(campaigns: dict = None) -> dict:
    """প্রতি phone কয়টা আলাদা গ্রুপে পোস্ট করে — সব campaign মিলে।
    একটা campaign-এর একই accounts সব গ্রুপে থাকে, তাই প্রতি গ্রুপ
    আলাদা করে গোনা হয় (link দিয়ে distinct — একই গ্রুপ দুই campaign-এ
    থাকলেও একবারই গোনা হয়)।"""
    counts = {}
    camps = campaigns if campaigns is not None else load_campaigns()
    for camp in (camps or {}).values():
        if not isinstance(camp, dict):
            continue
        for g in camp.get("groups", []):
            if not isinstance(g, dict):
                continue
            link = g.get("link")
            for phone in camp.get("accounts", []):
                counts.setdefault(phone, set()).add(link)
    return {phone: len(links) for phone, links in counts.items()}


def _capped_phones(campaigns: dict = None) -> set:
    """যে phone-গুলো ইতিমধ্যে MAX_GROUPS_PER_ACCOUNT গ্রুপে আছে —
    নতুন গ্রুপের জন্য আর বাছাই করা যাবে না।"""
    return {ph for ph, n in _phone_group_counts(campaigns).items()
            if n >= MAX_GROUPS_PER_ACCOUNT}


admins = load_admins()
owners = load_owners()


def is_owner_user(uid: int) -> bool:
    return int(uid) in owners


def is_admin_user(uid: int) -> bool:
    return int(uid) in owners or int(uid) in admins


def is_admin(update: Update) -> bool:
    u = update.effective_user
    return bool(u and is_admin_user(u.id))


# ─── TELETHON CLIENT MANAGEMENT (LOW-RAM OPTIMIZED) ────────────────────────────
def _new_client(session_str: str = "", device: dict = None, proxy_str: str = None) -> TelegramClient:
    """Create a lightweight Telethon client with low entity cache & unique device profile."""
    dev = device or _random_device()
    proxy = parse_proxy_string(proxy_str) if proxy_str else None
    kwargs = {
        "device_model": dev.get("device_model", "Samsung Galaxy S23"),
        "system_version": dev.get("system_version", "Android 14"),
        "app_version": dev.get("app_version", "11.2.0"),
        "lang_code": dev.get("lang_code", "en"),
        "system_lang_code": dev.get("system_lang_code", "en-US"),
        "auto_reconnect": True,
        "connection_retries": 3,
        "retry_delay": 2,
        "request_retries": 2,
        "flood_sleep_threshold": 30,
    }
    if _TELETHON_SUPPORTS_ENTITY_LIMIT:
        kwargs["entity_cache_limit"] = ENTITY_CACHE_LIMIT
    if proxy is not None:
        kwargs["proxy"] = proxy
    return TelegramClient(StringSession(session_str), API_ID, API_HASH, **kwargs)


async def _cleanup_pending(ctx: ContextTypes.DEFAULT_TYPE, phone: str = None):
    target = phone or ctx.user_data.get("phone")
    if target:
        client = pending_clients.pop(target, None)
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                logging.debug("Pending client disconnect failed", exc_info=True)
    for key in ("phone", "code_hash", "otp_attempts", "2fa_attempts", "pending_device"):
        ctx.user_data.pop(key, None)


async def _drop_client(phone: str):
    client = active_clients.pop(phone, None)
    if client is not None:
        try:
            await client.disconnect()
        except Exception:
            pass


async def get_client(phone: str, info: dict) -> TelegramClient:
    """Return a connected, authorized Telethon client for a phone."""
    session_str = info["session"]
    proxy_str = info.get("proxy")
    device = _resolve_device(phone, info)

    c = active_clients.get(phone)
    if c is not None:
        try:
            if not c.is_connected():
                await c.connect()
            if await c.is_user_authorized():
                return c
        except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
            pass
        except Exception:
            pass
        await _drop_client(phone)
        call_engines.pop(phone, None)

    c = _new_client(session_str, device=device, proxy_str=proxy_str)
    try:
        await c.connect()
    except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
        try:
            await c.disconnect()
        except Exception:
            pass
        raise RuntimeError(
            f"{phone}: Session expired / banned — add this account again with OTP."
        )
    except Exception:
        try:
            await c.disconnect()
        except Exception:
            pass
        raise

    try:
        if not await c.is_user_authorized():
            try:
                await c.disconnect()
            except Exception:
                pass
            raise RuntimeError(
                f"{phone}: Session expired / logged out — add this account again with OTP."
            )
    except RuntimeError:
        raise
    except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
        try:
            await c.disconnect()
        except Exception:
            pass
        raise RuntimeError(
            f"{phone}: Session expired / logged out — add this account again with OTP."
        )

    active_clients[phone] = c
    return c


# ─── /start & MAIN MENU ────────────────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # ACCOUNT HANDSHAKE: কোনো userbot অ্যাকাউন্ট /start পাঠালে (DM relay-এর
    # জন্য) — owner menu নয়, শুধু link রেকর্ড + ছোট ack।
    _uid = update.effective_user.id if update.effective_user else None
    _ph = _account_phone_by_user_id(_uid) if _uid else None
    if _ph:
        try:
            _accs = load_accounts()
            _info = _accs.get(_ph) or {}
            _info["user_id"] = int(_uid)
            _info["bot_started"] = True
            _info["bot_started_at"] = int(time.time())
            _accs[_ph] = _info
            save_accounts(_accs)
        except Exception as e:
            logging.warning(f"[HANDSHAKE] record failed for {_ph}: {e}")
        await update.message.reply_text("✅ Connected — ready for Auto Post.")
        return ConversationHandler.END
    if not is_admin(update):
        await update.message.reply_text("⛔ Only owner/admin allowed.")
        return ConversationHandler.END
    await _cleanup_pending(ctx)
    ctx.user_data.pop("proxy_target", None)
    chat_id = update.effective_chat.id
    n = len(load_accounts())
    await update.message.reply_text(
        f"⬩➤ <b>𝐋𝐈𝐕𝐄 𝐉𝐎𝐈𝐍𝐄𝐑 𝐁𝐎𝐓 — 𝐏𝐑𝐄𝐌𝐈𝐔𝐌</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Listener-Only • Ultra-Low Load Mode\n"
        f"Saved Accounts: <b>{n}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Choose an option below 👇\n\n"
        f"👨‍💻 <b>Developed by @ASHIK_VAI</b>",
        parse_mode="HTML",
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


async def menu_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("⛔ Only owner/admin allowed.")
        return ConversationHandler.END
    t = update.message.text or ""
    if "Add Account" in t:
        return await add_start(update, ctx)
    elif "My Accounts" in t:
        return await show_list(update, ctx)
    elif "Import" in t:
        return await import_start(update, ctx)
    elif "Export" in t:
        return await export_accounts(update, ctx)
    elif "Check Accounts" in t:
        return await check_accounts_handler(update, ctx)
    elif "Live Status" in t:
        return await live_status_handler(update, ctx)
    elif "Group Join" in t:
        return await gj_start(update, ctx)
    elif "Auto Post" in t:
        return await ap_menu(update, ctx)
    elif "Join Live" in t:
        return await live_start(update, ctx)
    elif "Leave Live" in t:
        return await live_leave_reply(update, ctx)
    await update.message.reply_text(
        "Please use the buttons 👇",
        reply_markup=_kb_for_chat(update.effective_chat.id)
    )
    return MAIN_MENU


# ─── ADD ACCOUNT (BULLETPROOF SAVE + AUTO-DELETE 2FA + QUICK BACKUP) ──────────
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await _cleanup_pending(ctx)
    n = len(load_accounts())
    await update.message.reply_text(
        f"⬩➤ <b>ADD NEW ACCOUNT</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Already saved: <b>{n}</b> accounts\n\n"
        f"Send your phone number 👇\n"
        f"Format › <code>+8801XXXXXXXXX</code>\n\n"
        f"Send /cancel to go back.",
        parse_mode="HTML"
    )
    return WAIT_PHONE


async def got_phone(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END

    raw = (update.message.text or "").strip()
    chat_id = update.effective_chat.id

    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)

    phone = re.sub(r"[\s\-()]+", "", raw)
    if phone.isdigit():
        phone = "+" + phone

    if not re.fullmatch(r"\+\d{7,15}", phone):
        await update.message.reply_text(
            "⚠️ Invalid phone number format.\n"
            "Example: <code>+8801712345678</code>\n\n"
            "Send again or /cancel to go back.",
            parse_mode="HTML"
        )
        return WAIT_PHONE

    if phone in load_accounts():
        await update.message.reply_text(
            "⚠️ This number is already saved!",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    await _cleanup_pending(ctx, phone)
    device = _random_device()
    ctx.user_data["phone"] = phone
    ctx.user_data["otp_attempts"] = 0
    ctx.user_data["2fa_attempts"] = 0
    ctx.user_data["pending_device"] = device

    status_msg = await update.message.reply_text("⏳ Sending OTP...")
    c = _new_client("", device=device)
    pending_clients[phone] = c

    try:
        await c.connect()
        r = await c.send_code_request(phone)
        ctx.user_data["code_hash"] = r.phone_code_hash
        await status_msg.edit_text(
            "📨  <b>OTP SENT!</b>\n"
            "▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
            "A verification code has been\n"
            "sent to your Telegram app.\n\n"
            "💡 <b>Tip:</b> Send with spaces like <code>1 2 3 4 5</code>\n"
            "so Telegram doesn't expire the code.\n\n"
            "Enter the code below 👇 (or /cancel)",
            parse_mode="HTML"
        )
        return WAIT_CODE
    except PhoneNumberInvalidError:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text("❌ Invalid Telegram phone number. Check country code and try again.")
        return WAIT_PHONE
    except PhoneNumberBannedError:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text("🚫 This phone number is banned by Telegram.")
        await update.message.reply_text("Main menu 👇", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    except PhoneNumberFloodError:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text("⏳ Too many OTP attempts on this number. Try again later.")
        await update.message.reply_text("Main menu 👇", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text(f"⏳ Please wait {e.seconds} seconds and try again.")
        await update.message.reply_text("Main menu 👇", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    except Exception as e:
        logging.exception(f"[LOGIN] send_code_request failed for {phone}")
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text(f"❌ Error sending OTP: {e}")
        await update.message.reply_text("Main menu 👇", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU


async def got_code(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END

    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        await _cleanup_pending(ctx)
        return await menu_handler(update, ctx)

    chat_id = update.effective_chat.id
    phone   = ctx.user_data.get("phone")
    client  = pending_clients.get(phone) if phone else None
    if not client or not ctx.user_data.get("code_hash"):
        await _cleanup_pending(ctx)
        await update.message.reply_text(
            "❌ Session expired. Please try Add Account again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    code = re.sub(r"\D", "", raw)
    if not (4 <= len(code) <= 8):
        await update.message.reply_text(
            "⚠️ Please send the numeric OTP code (e.g. <code>1 2 3 4 5</code>), or /cancel.",
            parse_mode="HTML"
        )
        return WAIT_CODE

    try:
        if not client.is_connected():
            await client.connect()
        await client.sign_in(
            phone=phone,
            code=code,
            phone_code_hash=ctx.user_data["code_hash"]
        )
    except SessionPasswordNeededError:
        ctx.user_data["2fa_attempts"] = 0
        await update.message.reply_text(
            "🔐  <b>TWO-FACTOR AUTH</b>\n"
            "▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
            "Your account has 2FA enabled.\n"
            "🛡️ Your password message will be\n"
            "auto-deleted for security.\n\n"
            "Enter your password below 👇 (or /cancel)",
            parse_mode="HTML"
        )
        return WAIT_2FA
    except PhoneCodeInvalidError:
        attempts = ctx.user_data.get("otp_attempts", 0) + 1
        ctx.user_data["otp_attempts"] = attempts
        left = MAX_OTP_ATTEMPTS - attempts
        if left > 0:
            await update.message.reply_text(
                f"❌ Wrong OTP code. Try again ({left} attempt{'s' if left > 1 else ''} left), or /cancel."
            )
            return WAIT_CODE
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            "❌ Too many wrong OTP attempts. Login cancelled.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except PhoneCodeExpiredError:
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            "❌ OTP code expired. Please tap ⬩➤ Add Account to request a new code.\n"
            "💡 Tip: Next time send the code with spaces (e.g. 1 2 3 4 5).",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            f"⏳ Flood wait: please wait {e.seconds} seconds and try again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except Exception as e:
        logging.exception(f"[LOGIN] sign_in failed for {phone}")
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            f"❌ Login error: {e}",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    # Keep _save_account outside sign_in's try/except so a UI/disk hiccup
    # never falsely reports a login error after Telegram already authorized.
    return await _save_account(update, ctx, client, phone)


async def got_2fa(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END

    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        await _cleanup_pending(ctx)
        return await menu_handler(update, ctx)

    chat_id  = update.effective_chat.id
    phone    = ctx.user_data.get("phone")
    client   = pending_clients.get(phone) if phone else None
    password = raw

    try:
        await update.message.delete()
    except Exception:
        pass

    if not client:
        await _cleanup_pending(ctx)
        await ctx.bot.send_message(
            chat_id,
            "❌ Session expired. Please try Add Account again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    if not password:
        await ctx.bot.send_message(chat_id, "⚠️ Please enter your 2FA password, or /cancel.")
        return WAIT_2FA

    try:
        if not client.is_connected():
            await client.connect()
        await client.sign_in(password=password)
    except PasswordHashInvalidError:
        attempts = ctx.user_data.get("2fa_attempts", 0) + 1
        ctx.user_data["2fa_attempts"] = attempts
        left = MAX_2FA_ATTEMPTS - attempts
        if left > 0:
            await ctx.bot.send_message(
                chat_id,
                f"❌ Wrong 2FA password. Try again ({left} attempt{'s' if left > 1 else ''} left), or /cancel."
            )
            return WAIT_2FA
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            "❌ Too many wrong 2FA password attempts. Login cancelled.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            f"⏳ Flood wait: please wait {e.seconds} seconds and try again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except Exception as e:
        logging.exception(f"[LOGIN] 2FA sign_in failed for {phone}")
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            f"❌ 2FA login failed: {e}",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    return await _save_account(update, ctx, client, phone)


async def _save_account(update: Update, ctx: ContextTypes.DEFAULT_TYPE, client: TelegramClient,
                      phone: str, refresh: bool = False):
    chat_id = update.effective_chat.id
    device = ctx.user_data.get("pending_device") or _deterministic_device(phone)

    name = phone
    try:
        me = await client.get_me()
        if me is not None:
            name = f"{me.first_name or ''} {me.last_name or ''}".strip() or phone
    except Exception as e:
        logging.warning(f"[LOGIN] get_me failed for {phone}, using phone as name: {e}")

    session_str = client.session.save() or ""
    pending_clients.pop(phone, None)
    try:
        await client.disconnect()
    except Exception:
        pass
    for key in ("phone", "code_hash", "otp_attempts", "2fa_attempts", "pending_device"):
        ctx.user_data.pop(key, None)

    if len(session_str) < 20:
        await ctx.bot.send_message(
            chat_id,
            "❌ Login succeeded on Telegram, but session string was empty. Please try again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    accs = load_accounts()
    entry = {
        "name": name,
        "session": session_str,
        "device": device,
    }
    # Refresh হলে আগের proxy হারাবে না — নতুন অ্যাকাউন্টে proxy থাকেই না।
    old_proxy = (accs.get(phone) or {}).get("proxy")
    if old_proxy:
        entry["proxy"] = old_proxy
    accs[phone] = entry
    saved_to_disk = save_accounts(accs)
    # HANDSHAKE: নতুন অ্যাকাউন্ট দিয়ে বটকে /start (DM relay-এর জন্য)।
    try:
        asyncio.create_task(_account_handshake(phone, ctx.bot.id))
    except Exception:
        pass
    total_now = len(load_accounts())

    disk_note = (
        ""
        if saved_to_disk
        else "\n⚠️ <b>Note:</b> Hosting disk write failed — kept in RAM. Tap Backup Now below!"
    )
    title = "🔄  <b>SESSION REFRESHED!</b>" if refresh else "✅  <b>ACCOUNT SAVED!</b>"
    await ctx.bot.send_message(
        chat_id,
        f"{title}\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  👤  Name   »  {_h(name)}\n"
        f"  📱  Phone  »  <code>{_h(phone)}</code>\n"
        f"  📲  Device »  {_h(device['device_model'])}\n"
        f"  📊  Total  »  {total_now} Accounts\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰{disk_note}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [Btn("📤 Download Backup (.json)", callback_data="quick_export", style="primary")]
        ])
    )
    await ctx.bot.send_message(
        chat_id,
        "Ready 👇",
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


# ─── PAGINATED ACCOUNT LIST & PER-ACCOUNT PROXY MANAGER ───────────────────────
def _build_accounts_page(accs: dict, page: int):
    items = list(accs.items())
    total = len(items)
    total_pages = max(1, (total + ACCOUNTS_PER_PAGE - 1) // ACCOUNTS_PER_PAGE)
    page = max(1, min(page, total_pages))

    start = (page - 1) * ACCOUNTS_PER_PAGE
    slice_items = items[start:start + ACCOUNTS_PER_PAGE]

    lines = [
        f"👥  MY ACCOUNTS  (Page {page}/{total_pages})\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
    ]
    buttons = []
    for idx, (ph, info) in enumerate(slice_items, start=start + 1):
        dev_name = _resolve_device(ph, info)["device_model"]
        proxy_badge = "🌐" if info.get("proxy") else "⚡"
        live_badge = " 🟢" if ph in live_state else ""
        lines.append(
            f"  #{idx}  👤 {info['name']}{live_badge}\n"
            f"       📱 {ph}\n"
            f"       📲 {dev_name}  |  {proxy_badge} {_mask_proxy(info.get('proxy'))}\n"
        )
        short_ph = ph if len(ph) <= 15 else ph[:12] + "…"
        buttons.append([
            Btn(f"🌐 Proxy {short_ph}", callback_data=f"proxy_menu:{ph}", style="primary"),
            Btn("🗑️ Remove", callback_data=f"remove:{ph}", style="danger"),
        ])

    lines.append(f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n Total  ›  {total} Accounts")

    if total_pages > 1:
        nav = []
        if page > 1:
            nav.append(Btn("⬅️ Prev", callback_data=f"acc_page:{page - 1}", style="primary"))
        nav.append(Btn(f"📄 {page}/{total_pages}", callback_data="noop"))
        if page < total_pages:
            nav.append(Btn("Next ➡️", callback_data=f"acc_page:{page + 1}", style="primary"))
        buttons.append(nav)

    buttons.append([Btn("🗑️ Remove All Accounts", callback_data="remove_all", style="danger")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def show_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    accs = load_accounts()
    chat_id = update.effective_chat.id
    if not accs:
        await update.message.reply_text("📋 No accounts saved yet.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    text, markup = _build_accounts_page(accs, 1)
    await update.message.reply_text(text, reply_markup=markup)
    return MAIN_MENU


async def accounts_page_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    try:
        page = int(q.data.split(":", 1)[1])
    except ValueError:
        page = 1
    accs = load_accounts()
    if not accs:
        await q.edit_message_text("📋 No accounts saved yet.")
        return MAIN_MENU
    text, markup = _build_accounts_page(accs, page)
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def proxy_menu_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        await q.edit_message_text("⚠️ Account not found.")
        return MAIN_MENU
    current = _mask_proxy(info.get("proxy"))
    buttons = [
        [Btn("✏️ Set / Change Proxy", callback_data=f"proxy_set:{phone}", style="primary")],
    ]
    if info.get("proxy"):
        buttons.append([Btn("🧹 Remove Proxy (Direct)", callback_data=f"proxy_clear:{phone}", style="danger")])
    buttons.append([Btn("⬅️ Back to Accounts", callback_data="acc_page:1")])
    await q.edit_message_text(
        f"🌐  PROXY SETTINGS\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  👤  {info.get('name', phone)}\n"
        f"  📱  {phone}\n"
        f"  🔗  Current » {current}\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"Supported: SOCKS5 / SOCKS4 / HTTP",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    return MAIN_MENU


async def proxy_set_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    if phone not in load_accounts():
        await q.edit_message_text("⚠️ Account not found.")
        return MAIN_MENU
    ctx.user_data["proxy_target"] = phone
    await q.edit_message_text(
        f"🌐  SET PROXY FOR {phone}\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"Send proxy in any format below:\n\n"
        f"• socks5://user:pass@ip:port\n"
        f"• socks5://ip:port\n"
        f"• http://user:pass@ip:port\n"
        f"• ip:port:user:pass\n\n"
        f"Send `none` to clear proxy, or /cancel to go back."
    )
    return WAIT_PROXY


async def got_proxy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        ctx.user_data.pop("proxy_target", None)
        return await menu_handler(update, ctx)

    phone = ctx.user_data.get("proxy_target")
    accs = load_accounts()
    if not phone or phone not in accs:
        ctx.user_data.pop("proxy_target", None)
        await update.message.reply_text("⚠️ Account not found.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    try:
        await update.message.delete()
    except Exception:
        pass

    if raw.lower() in ("none", "clear", "remove", "off"):
        accs[phone].pop("proxy", None)
        save_accounts(accs)
        _drop_engine(phone)
        await _drop_client(phone)
        ctx.user_data.pop("proxy_target", None)
        await ctx.bot.send_message(
            chat_id,
            f"✅ Proxy removed for {phone} (Direct connection).",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    try:
        parse_proxy_string(raw)
    except ValueError as e:
        await ctx.bot.send_message(
            chat_id,
            f"❌ {e}\nPlease send a valid proxy or /cancel."
        )
        return WAIT_PROXY

    accs[phone]["proxy"] = raw
    save_accounts(accs)
    _drop_engine(phone)
    await _drop_client(phone)
    ctx.user_data.pop("proxy_target", None)
    await ctx.bot.send_message(
        chat_id,
        f"✅  PROXY SAVED!\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  📱  {phone}\n"
        f"  🌐  {_mask_proxy(raw)}\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"Client cache reset — new proxy will apply on next connect.",
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


async def proxy_clear_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    if phone not in accs:
        await q.edit_message_text("⚠️ Account not found.")
        return MAIN_MENU
    accs[phone].pop("proxy", None)
    save_accounts(accs)
    _drop_engine(phone)
    await _drop_client(phone)
    await q.edit_message_text(
        f"✅ Proxy removed for {phone}. Account will connect directly.",
        reply_markup=InlineKeyboardMarkup([
            [Btn("⬅️ Back to Accounts", callback_data="acc_page:1")]
        ])
    )
    return MAIN_MENU


# ─── HEALTH CHECKER (LOW-RAM: DISCONNECTS IDLE ACCOUNTS AFTER CHECK) ──────────
async def check_accounts_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    accs = load_accounts()
    if not accs:
        await update.message.reply_text("📋 No accounts saved to check.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    total = len(accs)
    msg = await update.message.reply_text(
        f"⬩➤ CHECKING ACCOUNTS...\n"
        f"[{_progress_bar(0, total)}] 0/{total}"
    )

    sem = asyncio.Semaphore(CHECK_CONCURRENCY)
    lock = asyncio.Lock()
    done = 0
    active_list = []
    dead_list = []
    net_err_list = []
    updated_names = False
    last_edit = 0.0

    async def _check_one(phone: str, info: dict):
        nonlocal done, updated_names, last_edit
        async with sem:
            was_in_live = phone in live_state
            try:
                client = await get_client(phone, info)
                me = await client.get_me()
                new_name = (
                    f"{me.first_name or ''} {me.last_name or ''}".strip() or phone
                    if me is not None else phone
                )
                async with lock:
                    if info.get("name") != new_name:
                        accs[phone]["name"] = new_name
                        updated_names = True
                    active_list.append(phone)
            except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
                async with lock:
                    dead_list.append((phone, "Expired / Banned"))
            except RuntimeError as e:
                async with lock:
                    dead_list.append((phone, str(e).split(": ", 1)[-1]))
            except Exception as e:
                async with lock:
                    net_err_list.append((phone, f"{type(e).__name__}: {e}"))
            finally:
                if not was_in_live and phone not in live_state:
                    await _drop_client(phone)
                async with lock:
                    done += 1
                    now = time.monotonic()
                    if done == total or (now - last_edit) >= 1.8:
                        last_edit = now
                        try:
                            await msg.edit_text(
                                f"🩺  CHECKING ACCOUNTS...\n"
                                f"[{_progress_bar(done, total)}] {done}/{total}\n"
                                f"✅ {len(active_list)}  |  ❌ {len(dead_list)}  |  ⚠️ {len(net_err_list)}"
                            )
                        except Exception:
                            pass

    await asyncio.gather(*(_check_one(ph, inf) for ph, inf in list(accs.items())))
    gc.collect()

    if updated_names:
        save_accounts(accs)

    dead_phones = [ph for ph, _ in dead_list]
    if dead_phones:
        last_dead_phones[chat_id] = dead_phones
    else:
        last_dead_phones.pop(chat_id, None)

    lines = [
        "⬩➤ ACCOUNT HEALTH REPORT",
        "━━━━━━━━━━━━━━━━━━━━",
        f"  ✅  Active       »  {len(active_list)}",
        f"  ❌  Dead/Expired »  {len(dead_list)}",
        f"  ⚠️  Net/Proxy    »  {len(net_err_list)}",
        f"  📊  Total        »  {total}",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if dead_list:
        lines.append("\n❌ Dead Accounts:")
        for ph, reason in dead_list[:10]:
            lines.append(f"• {ph} — {reason}")
        if len(dead_list) > 10:
            lines.append(f"  ...and {len(dead_list) - 10} more")
    if net_err_list:
        lines.append("\n⚠️ Network / Proxy Issues (kept safe):")
        for ph, reason in net_err_list[:5]:
            lines.append(f"• {ph} — {reason[:60]}")

    markup = None
    if dead_phones:
        markup = InlineKeyboardMarkup([
            [Btn(f"🧹 Remove Dead Accounts ({len(dead_phones)})", callback_data="remove_dead", style="danger")]
        ])

    await msg.edit_text("\n".join(lines), reply_markup=markup)
    return MAIN_MENU


async def remove_dead_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer()
    chat_id = q.message.chat_id
    dead_phones = last_dead_phones.pop(chat_id, [])
    if not dead_phones:
        await q.edit_message_text("⚠️ No dead accounts queued. Run ⬩➤ Check Accounts first.")
        return

    accs = load_accounts()
    removed = 0
    for ph in dead_phones:
        if ph in accs:
            accs.pop(ph, None)
            await _teardown_account(ph)
            for cid, sess in list(live_sessions.items()):
                if ph in sess.get("phones", []):
                    sess["phones"] = [x for x in sess["phones"] if x != ph]
                    sess.get("calls", {}).pop(ph, None)
                    if not sess["phones"]:
                        live_sessions.pop(cid, None)
            removed += 1
    save_accounts(accs)
    gc.collect()
    await q.edit_message_text(
        f"🧹  DEAD ACCOUNTS CLEANED\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  🗑️  Removed   »  {removed} accounts\n"
        f"  📊  Remaining »  {len(accs)} accounts\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰"
    )


# ─── EXPORT / IMPORT / QUICK BACKUP ───────────────────────────────────────────
async def _send_export_file(chat_id: int, ctx: ContextTypes.DEFAULT_TYPE):
    accs = load_accounts()
    if not accs:
        await ctx.bot.send_message(
            chat_id,
            "📤 No accounts saved yet to export.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return
    data = json.dumps(accs, indent=2, ensure_ascii=False).encode("utf-8")
    filename = (
        f"live-joiner-accounts-{len(accs)}-"
        f"{datetime.now().strftime('%Y%m%d-%H%M')}.json"
    )
    await ctx.bot.send_document(
        chat_id=chat_id,
        document=io.BytesIO(data),
        filename=filename,
        caption=(
            f"📤 Exported {len(accs)} accounts (including device profiles & proxies).\n"
            "⚠️ Keep this file private — use 📥 Import Accounts to restore anytime."
        ),
    )


async def export_accounts(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    await _send_export_file(update.effective_chat.id, ctx)
    return MAIN_MENU


async def quick_export_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer("📤 Sending backup...")
    await _send_export_file(q.message.chat_id, ctx)


async def cmd_backup(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    await _send_export_file(update.effective_chat.id, ctx)


async def import_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    n = len(load_accounts())
    await update.message.reply_text(
        "⬩➤ <b>IMPORT ACCOUNTS</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"  Already saved: {n} accounts\n\n"
        "Send the exported .json file here 👇\n"
        "(Export button theke pawa file)\n\n"
        "Send /cancel to go back."
    )
    return WAIT_IMPORT


async def got_import_file(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    doc = update.message.document if update.message else None
    if not doc:
        raw = (update.message.text or "").strip() if update.message else ""
        if re.match(_MENU_BUTTON_REGEX, raw):
            return await menu_handler(update, ctx)
        await update.message.reply_text(
            "⚠️ Please upload the exported .json file, or /cancel to go back."
        )
        return WAIT_IMPORT
    try:
        if doc.file_size and doc.file_size > 2 * 1024 * 1024:
            raise ValueError("File is larger than the 2 MB import limit")
        if not (doc.file_name or "").lower().endswith(".json"):
            raise ValueError("Please upload a .json file")
        tg_file = await doc.get_file()
        buf = io.BytesIO()
        await tg_file.download_to_memory(buf)
        data = json.loads(buf.getvalue().decode("utf-8"))
        entries, invalid = parse_import_data(data)
    except Exception as e:
        await update.message.reply_text(
            f"❌ Could not read that file: {e}\n"
            "Please upload the file exported from the Export button.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    if not entries:
        await update.message.reply_text(
            "⚠️ No valid accounts found in this file.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    accs = load_accounts()
    added = 0
    skipped = 0
    for phone, info in entries.items():
        if phone in accs:
            skipped += 1
            continue
        accs[phone] = info
        added += 1
    if added:
        save_accounts(accs)
        # HANDSHAKE: নতুন অ্যাকাউন্টগুলো দিয়ে বটকে /start (DM relay-এর জন্য)।
        try:
            asyncio.create_task(_sync_start_all_accounts(ctx.bot.id, phones=list(entries.keys())))
        except Exception:
            pass
    await update.message.reply_text(
        "✅  IMPORT DONE\n"
        "▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  ✅  Added          »  {added} accounts\n"
        f"  ⏭️  Already saved  »  {skipped} accounts\n"
        f"  ❌  Invalid        »  {invalid} accounts\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  📊  Total now      »  {len(accs)} accounts\n\n"
        "Imported accounts can join live right away.",
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


# ─── LISTENER-ONLY LIVE JOINING (ONE-CLICK JOIN ALL + ULTRA-LOW LOAD) ─────────
async def live_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if not load_accounts():
        await update.message.reply_text("❌ Please add an account first.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    if chat_id in live_sessions:
        sess = live_sessions[chat_id]
        elapsed = _format_duration(time.monotonic() - sess.get("started_at", time.monotonic()))
        await update.message.reply_text(
            f"⚠️  LIVE SESSION ALREADY ACTIVE!\n"
            f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
            f"  🔗  Link     »  {sess.get('link', 'N/A')}\n"
            f"  👥  Accounts »  {len(sess.get('phones', []))}\n"
            f"  ⏱️  Uptime   »  {elapsed}\n"
            f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
            f"Leave the current live before joining a new one?",
            reply_markup=InlineKeyboardMarkup([
                [Btn("🔄 Leave Old & Join New", callback_data="live_replace", style="danger")],
                [Btn("📊 View Status", callback_data="status_refresh", style="primary"),
                 Btn("❌ Cancel", callback_data="cancel_remove")],
            ])
        )
        return MAIN_MENU

    return await _prompt_live_link(update.message)


async def _prompt_live_link(message):
    await message.reply_text(
        "⬩➤ <b>JOIN LIVE — LISTENER MODE</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Send the live link or username:\n\n"
        "  Public  › @channelname\n"
        "           › t.me/channelname\n"
        "  Private › t.me/+xxxxxxxx\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Send /cancel to go back."
    )
    return WAIT_LINK


async def live_replace_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    chat_id = q.message.chat_id
    await q.edit_message_text("⏳ Leaving previous live session cleanly...")
    left = await _do_leave(chat_id)
    await q.edit_message_text(f"✅ Left previous live ({max(0, left)} accounts).")
    return await _prompt_live_link(q.message)


async def got_link(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    link = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, link):
        return await menu_handler(update, ctx)
    if len(link) > 512 or not (link.startswith("@") or "t.me/" in link or "telegram.me/" in link):
        await update.message.reply_text("⚠️ Send a valid public @username or Telegram invite/link, or /cancel.")
        return WAIT_LINK
    ctx.user_data["live_link"] = link
    accs = load_accounts()
    total = len(accs)
    if total == 0:
        await update.message.reply_text("❌ No accounts saved.", reply_markup=main_kb())
        return MAIN_MENU
    if total == 1:
        ctx.user_data["join_count"] = 1
        return await _do_join(update.effective_chat.id, ctx)

    buttons = [[Btn(f"🚀 Join All ({total} Accounts)", callback_data=f"join_cnt:{total}", style="success")]]
    presets = [n for n in (5, 10, 20, 30, 50) if n < total]
    if presets:
        row = [Btn(f"👥 {n}", callback_data=f"join_cnt:{n}", style="primary") for n in presets[:4]]
        buttons.append(row)
    buttons.append([Btn("❌ Cancel", callback_data="cancel_join", style="danger")])

    await update.message.reply_text(
        f"👥  SELECT ACCOUNT COUNT\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  🔗  Target  »  {link}\n"
        f"  📊  Saved   »  {total} accounts\n\n"
        f"Tap a button below OR type any number (1 - {total}):",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    return WAIT_COUNT


async def got_count_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    if not ctx.user_data.get("live_link"):
        await q.edit_message_text("⚠️ Link expired. Tap ⬩➤ Join Live Now again.")
        return MAIN_MENU
    accs = load_accounts()
    try:
        n = int(q.data.split(":", 1)[1])
        n = max(1, min(n, len(accs)))
    except ValueError:
        n = len(accs)
    ctx.user_data["join_count"] = n
    try:
        await q.edit_message_text(f"✅ Selected {n} accounts. Starting listener join...")
    except Exception:
        pass
    return await _do_join(q.message.chat_id, ctx)


async def cancel_join_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    ctx.user_data.pop("live_link", None)
    ctx.user_data.pop("join_count", None)
    try:
        await q.edit_message_text("❌ Live join cancelled.")
    except Exception:
        pass
    return MAIN_MENU


async def got_count(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    accs = load_accounts()
    try:
        n = int(raw)
        if not 1 <= n <= len(accs):
            raise ValueError
    except ValueError:
        await update.message.reply_text(f"⚠️ Please enter a valid number (1 - {len(accs)}) or /cancel.")
        return WAIT_COUNT
    ctx.user_data["join_count"] = n
    return await _do_join(update.effective_chat.id, ctx)


async def _fetch_active_call(client: TelegramClient, entity):
    try:
        if isinstance(entity, Channel):
            full = await client(GetFullChannelRequest(entity))
        else:
            full = await client(GetFullChatRequest(entity.id))
        return getattr(full.full_chat, "call", None)
    except Exception:
        try:
            full = await client(GetFullChatRequest(entity.id))
            return getattr(full.full_chat, "call", None)
        except Exception:
            return None


async def _do_join(chat_id: int, ctx: ContextTypes.DEFAULT_TYPE):
    link   = ctx.user_data["live_link"]
    count  = ctx.user_data["join_count"]
    accs   = load_accounts()
    phones = list(accs.keys())[:count]

    if chat_id in live_sessions:
        await _do_leave(chat_id)

    msg = await ctx.bot.send_message(
        chat_id,
        f"🚀  JOINING LIVE (LOW-LOAD MODE)...\n"
        f"[{_progress_bar(0, len(phones))}] 0/{len(phones)}\n"
        f"✅ 0  |  ❌ 0"
    )

    sem = asyncio.Semaphore(JOIN_CONCURRENCY)
    lock = asyncio.Lock()
    joined = []
    calls_map = {}
    errors = []
    done = 0
    last_edit = 0.0

    async def _join_one(idx: int, phone: str):
        nonlocal done, last_edit
        info = accs.get(phone)
        if not info:
            return
        async with sem:
            if idx > 0:
                await asyncio.sleep(random.uniform(0.8, 1.6))
            try:
                if phone in live_state:
                    await _teardown_account(phone)

                client = await get_client(phone, info)
                entity = await _resolve_and_join(client, link)
                if entity is None:
                    await _drop_client(phone)
                    async with lock:
                        errors.append(f"{phone}: Could not resolve link/invite")
                    return

                call = await _fetch_active_call(client, entity)
                if call is None:
                    await _drop_client(phone)
                    async with lock:
                        errors.append("No active live/voice chat found — please start the live first")
                    return

                me = await client.get_me()
                engine = await _get_engine(phone, client)
                vchat = get_peer_id(entity)
                await _engine_join_listener(phone, engine, vchat, call, me, client)

                for old_h in live_handlers.pop(phone, []):
                    try:
                        client.remove_event_handler(old_h)
                    except Exception:
                        pass

                handler = _make_remute_handler(client, call, me.id, phone)
                client.add_event_handler(handler, events.Raw(UpdateGroupCallParticipants))
                live_handlers.setdefault(phone, []).append(handler)

                live_state[phone] = {
                    "engine": engine,
                    "chat_id": vchat,
                    "call": call,
                    "client": client,
                    "me": me,
                    "link": link,
                    "owner_chat_id": chat_id,
                    "rejoins": 0,
                    "fails": 0,
                    "status": "ACTIVE",
                }

                async with lock:
                    calls_map[phone] = call
                    joined.append(phone)
                logging.info(f"[{phone}] ✅ Joined live (listener-only, zero-FFmpeg)")
            except NoActiveGroupCall:
                _drop_engine(phone)
                await _drop_client(phone)
                async with lock:
                    errors.append(f"{phone}: No active live call found")
            except MTProtoClientNotConnected:
                _drop_engine(phone)
                await _drop_client(phone)
                async with lock:
                    errors.append(f"{phone}: MTProto disconnected — reset, please retry")
            except Exception as e:
                _drop_engine(phone)
                await _drop_client(phone)
                logging.exception(f"[{phone}] Live join failed")
                async with lock:
                    errors.append(f"{phone}: {type(e).__name__}: {e}")
            finally:
                async with lock:
                    done += 1
                    now = time.monotonic()
                    if done < len(phones) and (now - last_edit) >= 2.0:
                        last_edit = now
                        try:
                            await msg.edit_text(
                                f"🚀  JOINING LIVE (LOW-LOAD MODE)...\n"
                                f"[{_progress_bar(done, len(phones))}] {done}/{len(phones)}\n"
                                f"✅ {len(joined)}  |  ❌ {done - len(joined)}"
                            )
                        except Exception:
                            pass

    await asyncio.gather(*(_join_one(i, ph) for i, ph in enumerate(phones)))

    if not joined:
        gc.collect()
        detail = "\n".join(f"• {x}" for x in dict.fromkeys(errors)) or "• Unknown reason"
        await msg.edit_text("❌ Failed to join.\n\n🔎 Reason:\n" + detail)
        await ctx.bot.send_message(chat_id, "Main menu 👇", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    live_sessions[chat_id] = {
        "phones": joined,
        "calls": calls_map,
        "link": link,
        "started_at": time.monotonic(),
    }
    _ensure_global_watchdog()

    ram = _process_ram_mb()
    ram_line = f"  🧠  Bot RAM  »   {ram} MB\n" if ram else ""
    await msg.edit_text(
        f"🟢  LIVE CONNECTION ACTIVE\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n\n"
        f"  ✅  Joined   »   {len(joined)} accounts\n"
        f"  ❌  Failed   »   {len(phones) - len(joined)} accounts\n"
        f"  🎧  Mode     »   Listener-Only (No Audio)\n"
        f"  🔇  Audio    »   Muted\n"
        f"{ram_line}\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  Auto-rejoin active • Zero FFmpeg load ✓"
    )
    await ctx.bot.send_message(
        chat_id,
        "✅ Accounts are sitting silently in live 👇",
        reply_markup=live_kb()
    )
    if len(phones) > len(joined) and errors:
        uniq = list(dict.fromkeys(errors))[:4]
        await ctx.bot.send_message(
            chat_id,
            "⚠️ Accounts that failed to join:\n" + "\n".join(f"• {x}" for x in uniq)
        )
    return MAIN_MENU


async def _resolve_and_join(client: TelegramClient, link: str):
    try:
        if "t.me/+" in link or "telegram.me/+" in link or "joinchat/" in link:
            invite_hash = (
                link.split("/+")[-1] if "/+" in link
                else link.split("joinchat/")[-1]
            ).strip().split("?")[0].strip("/")
            try:
                check = await client(CheckChatInviteRequest(invite_hash))
                if hasattr(check, "chat"):
                    return check.chat
                result = await client(ImportChatInviteRequest(invite_hash))
                return result.chats[0] if result.chats else None
            except Exception:
                result = await client(ImportChatInviteRequest(invite_hash))
                return result.chats[0] if result.chats else None
        else:
            username = (
                link.replace("https://", "").replace("http://", "")
                .replace("telegram.me/", "").replace("t.me/", "")
                .replace("@", "").strip().split("/")[0].split("?")[0]
            )
            entity = await client.get_entity(username)
            try:
                await client(JoinChannelRequest(entity))
            except Exception:
                pass
            return entity
    except Exception as e:
        logging.error(f"[RESOLVE] {link} → {e}")
        return None


def _parse_group_link(link):
    """Group link → ("invite", hash) / ("username", name) / (None, None)."""
    s = (link or "").strip()
    if not s:
        return None, None
    if "t.me/+" in s or "telegram.me/+" in s or "joinchat/" in s:
        h = (s.split("/+")[-1] if "/+" in s else s.split("joinchat/")[-1]).strip().split("?")[0].strip("/")
        return ("invite", h) if h else (None, None)
    name = (s.replace("https://", "").replace("http://", "")
            .replace("telegram.me/", "").replace("t.me/", "")
            .replace("@", "").strip().split("/")[0].split("?")[0])
    return ("username", name) if name else (None, None)


def _staging_chat_id(staging=None):
    """Staging গ্রুপের chat id (int) বা None।"""
    st = staging if staging is not None else load_staging()
    cid = st.get("chat_id") if isinstance(st, dict) else None
    try:
        return int(cid) if cid else None
    except (TypeError, ValueError):
        return None


async def _resolve_link_chat_id(link: str):
    """Invite link / @username → গ্রুপের chat id।
    Bot API দিয়ে invite link (t.me/+...) resolve হয় না — তাই জ্যান্ত
    userbot অ্যাকাউন্ট দিয়ে Telethon get_entity দিয়ে বের করি (join না
    করেও id পাওয়া যায়)। কোনো অ্যাকাউন্ট না পারলে None।"""
    for phone, info in load_accounts().items():
        try:
            client = await get_client(phone, info)
            entity = await client.get_entity(link)
            if entity is None:
                continue
            cid = int(get_peer_id(entity))
            if cid:
                return cid
        except Exception as e:
            logging.warning(f"[STAGING] resolve via {phone} failed: {e}")
            continue
    return None


# ─── ACCOUNT ↔ BOT HANDSHAKE + DM RELAY (TRUE FORWARD) ───────────────────────
def _account_phone_by_user_id(uid):
    """accounts.json-এ user_id দিয়ে phone খোঁজা (bot /start handshake)।"""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return None
    for phone, info in load_accounts().items():
        try:
            if info.get("user_id") and int(info["user_id"]) == uid:
                return phone
        except (TypeError, ValueError):
            continue
    return None


async def _account_handshake(phone, bot_id):
    """একটা userbot অ্যাকাউন্ট দিয়ে মূল বটকে /start পাঠানো (handshake)।
    বট তখন ওই অ্যাকাউন্টের সাথে private chat পায় — পরে বট DM relay
    মেসেজ ওই অ্যাকাউন্টের DM-এ পাঠাতে পারে। user_id + bot_started
    accounts.json-এ বাঁচে। Returns (ok, reason)।"""
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        return False, "account not saved"
    try:
        client = await get_client(phone, info)
        try:
            me = await client.get_me()
            if me is not None and getattr(me, "id", None):
                info["user_id"] = int(me.id)
        except Exception as e:
            logging.warning(f"[HANDSHAKE] {phone} get_me failed: {e}")
        await client.send_message(int(bot_id), "/start")
        info["bot_started"] = True
        info["bot_started_at"] = int(time.time())
        accs[phone] = info
        save_accounts(accs)
        return True, None
    except FloodWaitError as e:
        return False, f"FloodWait {int(e.seconds)}s"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:80]}"


async def _sync_start_all_accounts(bot_id, phones=None, stagger=True):
    """সব (বা দেওয়া) অ্যাকাউন্ট দিয়ে বটকে /start — rate-limit সহ।
    আগে bot_started থাকলে আবার পাঠায় না (৪০+ অ্যাকাউন্টেও একবারই)।
    Returns (ok, failed, details[(phone, reason)])।"""
    accs = load_accounts()
    targets = list(phones) if phones else list(accs.keys())
    ok = 0
    failed = 0
    details = []
    first = True
    for phone in targets:
        if stagger and not first:
            await asyncio.sleep(random.uniform(2.0, 5.0))
        first = False
        info = accs.get(phone)
        if not info:
            failed += 1
            details.append((phone, "account not saved"))
            continue
        if info.get("bot_started"):
            ok += 1
            continue
        good, reason = await _account_handshake(phone, bot_id)
        if good:
            ok += 1
        else:
            failed += 1
            details.append((phone, reason or "failed"))
            logging.warning(f"[HANDSHAKE] {phone} /start failed: {reason}")
    return ok, failed, details


async def _setup_dm_relay(camp, ctx):
    """DM RELAY: বট captured মেসেজটা প্রতিটা campaign অ্যাকাউন্টের
    private DM-এ forward করে; অ্যাকাউন্ট পরে ওই DM থেকে আসল forward
    করে গ্রুপে পোস্ট করে — Premium emoji + 'Forwarded from' বাঁচে,
    staging গ্রুপ লাগে না, অ্যাকাউন্টের Premium-ও লাগে না (forward
    করলে emoji ভাঙে না)। msg-এ dm_chat_id/dm_message_id থাকতে হয়।
    relay = {account user_id: relay message id}, relay_bot = বটের id
    (DM-এর peer)। আগে relay করা থাকলে আবার পাঠায় না। Returns (ok, failed)।"""
    msg = camp.get("msg") or {}
    dm_chat = msg.get("dm_chat_id")
    dm_msg = msg.get("dm_message_id")
    if not dm_chat or not dm_msg:
        return 0, 0
    bot = ctx.bot
    bot_id = bot.id
    relay = dict(msg.get("relay") or {})
    ok = 0
    failed = 0
    accs = load_accounts()
    first = True
    for phone in camp.get("accounts", []):
        info = accs.get(phone)
        if not info:
            failed += 1
            continue
        uid = info.get("user_id")
        if not uid or not info.get("bot_started"):
            # user_id জানা নেই / বট start করা নেই — handshake করে নিই।
            good, _reason = await _account_handshake(phone, bot_id)
            if good:
                accs = load_accounts()
                info = accs.get(phone) or info
                uid = info.get("user_id")
        if not uid:
            failed += 1
            logging.warning(f"[DM-RELAY] {camp['id']} {phone}: no user_id — relay skipped")
            continue
        if str(uid) in relay:
            ok += 1
            continue
        if not first:
            await asyncio.sleep(random.uniform(1.0, 3.0))
        first = False
        try:
            fwd = await bot.forward_message(
                chat_id=int(uid),
                from_chat_id=int(dm_chat),
                message_id=int(dm_msg),
            )
            relay[str(uid)] = int(fwd.message_id)
            ok += 1
        except Exception as e:
            failed += 1
            logging.warning(f"[DM-RELAY] {camp['id']} forward to {phone} DM failed: {e}")
    if relay:
        msg["relay"] = relay
        msg["relay_bot"] = int(bot_id)
        camp["msg"] = msg
    return ok, failed


async def _syncstart_task(bot):
    ok, failed, details = await _sync_start_all_accounts(bot.id)
    lines = [f"⬩➤ SYNC START DONE\n✅ Started: {ok}\n❌ Failed: {failed}"]
    for ph, reason in details[:10]:
        lines.append(f"• {ph}: {reason}")
    if len(details) > 10:
        lines.append(f"…+{len(details) - 10} more")
    await _notify_primary_owner("\n".join(lines), bot=bot)


async def _join_accounts_to_link(phones, link, stagger=True):
    """প্রতিটা phone-এর অ্যাকাউন্টকে `link`-এর গ্রুপে জয়েন করায় (staggered,
    FloodWait ধরা হয়)। Returns (ok, fail, chat_id) — chat_id প্রথম সফল
    জয়েন থেকে (না পারলে None)।"""
    ok = 0
    fail = 0
    chat_id = None
    first = True
    for phone in phones:
        if stagger and not first:
            await asyncio.sleep(random.uniform(2.0, 5.0))
        first = False
        info = load_accounts().get(phone)
        if not info:
            fail += 1
            continue
        try:
            client = await get_client(phone, info)
            entity = await _resolve_and_join(client, link)
            if entity is None:
                raise RuntimeError("Could not resolve/join link")
            if chat_id is None:
                try:
                    chat_id = int(get_peer_id(entity))
                except Exception:
                    chat_id = None
            ok += 1
            logging.info(f"[JOIN] [{phone}] ✅ Joined {link}")
        except FloodWaitError as e:
            fail += 1
            logging.warning(f"[JOIN] [{phone}] FloodWait {e.seconds}s for {link}")
        except Exception as e:
            fail += 1
            logging.warning(f"[JOIN] [{phone}] Join failed {link}: {e}")
    return ok, fail, chat_id


def _make_remute_handler(client: TelegramClient, call, me_id: int, phone: str = None):
    async def handler(ev):
        for p in ev.participants:
            uid = getattr(p.peer, "user_id", None)
            if uid != me_id:
                continue
            if getattr(p, "left", False):
                logging.warning(f"[KICKED] {phone} left live → watchdog will rejoin")
                continue
            if not p.muted:
                now = time.monotonic()
                if now - _last_mute_at.get(me_id, 0) < 60:
                    continue
                _last_mute_at[me_id] = now
                try:
                    await client(EditGroupCallParticipantRequest(
                        call=call, participant=InputPeerSelf(), muted=True,
                    ))
                except Exception as ex:
                    logging.warning(f"[AUTO-MUTE] Failed for {me_id}: {ex}")
    return handler


def _drop_engine(phone: str):
    call_engines.pop(phone, None)


async def _get_engine(phone: str, client: TelegramClient) -> PyTgCalls:
    eng = call_engines.get(phone)
    if eng is not None:
        bound = getattr(eng, "mtproto_client", None)
        if bound is not client or not client.is_connected():
            _drop_engine(phone)
            eng = None
    if eng is None:
        eng = PyTgCalls(client, workers=1)
        call_engines[phone] = eng
    if not getattr(eng, "_is_running", False):
        await eng.start()
    return eng


async def _engine_join_listener(phone: str, engine: PyTgCalls, chat_id: int,
                                call, me, client: TelegramClient):
    """Join voice chat purely as a silent listener (no FFmpeg, no media stream)."""
    try:
        join_as = InputPeerUser(user_id=me.id, access_hash=me.access_hash)
    except Exception:
        join_as = me

    await engine.play(
        chat_id,
        None,
        config=GroupCallConfig(join_as=join_as, auto_start=False)
    )
    try:
        await engine.mute(chat_id)
    except Exception as e:
        logging.debug(f"[{phone}] engine mute: {e}")
    try:
        await client(EditGroupCallParticipantRequest(
            call=call, participant=InputPeerSelf(), muted=True
        ))
    except Exception as e:
        logging.debug(f"[{phone}] mtproto mute: {e}")


async def _conn_state(engine: PyTgCalls, chat_id: int):
    try:
        calls = await engine.calls
        if chat_id not in calls:
            return False, "NOT_IN_CALL"
        return True, "OK"
    except MTProtoClientNotConnected:
        return False, "MTPROTO_DISCONNECTED"
    except Exception:
        return True, "UNKNOWN"


# ─── SHARED MULTI-SELECT ACCOUNT PICKER (GROUP JOIN / AUTO POST) ─────────────
def _build_account_picker(accs: dict, selected, page: int, prefix: str, title: str,
                          show_all: bool = False, exclude=None):
    """Paginated multi-select picker — টিক দিয়ে অ্যাকাউন্ট বাছাই।
    show_all=True হলে নিচে সব অ্যাকাউন্টের পুরো লিস্ট (ID সহ) দেখায় —
    Select All চাপলে সব ID চোখে দেখা যায়, শুধু সংখ্যা নয়।
    exclude-এ থাকা phone (ইতিমধ্যে ২ গ্রুপে পোস্ট করে) বাছাই করা যায়
    না — তার বাটন থাকে না; show_all লিস্টে ⛔ চিহ্ন সহ দেখায় শুধু।"""
    exclude = set(exclude or [])
    selected = {ph for ph in (selected or []) if ph not in exclude}
    items = [(ph, info) for ph, info in accs.items() if ph not in exclude]
    total = len(items)
    per = ACCOUNTS_PER_PAGE
    total_pages = max(1, (total + per - 1) // per)
    page = max(1, min(page, total_pages))
    start = (page - 1) * per
    slice_items = items[start:start + per]

    lines = [
        f"{title}  (Page {page}/{total_pages})",
        "━━━━━━━━━━━━━━━━━━━━",
        f"Selected: <b>{len(selected)}/{total}</b>",
        "",
    ]
    if show_all:
        # সব ID এক নজরে — টিক সহ পুরো লিস্ট (মেসেজ সাইজের মধ্যে কেটে)।
        # ২-গ্রুপ cap-এ থাকা ID-ও দেখায়, তবে ⛔ চিহ্ন সহ — বাছাই করা যায় না।
        cap_note = f" | ⛔ {len(exclude)} at 2-group cap" if exclude else ""
        lines.append(f"✅ ALL ACCOUNTS — {total} pickable{cap_note}, {len(selected)} selected:")
        budget = 3000
        used = 0
        shown = 0
        for ph, info in accs.items():
            label = str(info.get("name") or ph)[:18]
            if ph in exclude:
                row = f"⛔ {label} — {ph} (max 2 groups)"
            else:
                mark = "✅" if ph in selected else "⬜"
                row = f"{mark} {label} — {ph}"
            if used + len(row) + 1 > budget:
                lines.append(f"... +{len(accs) - shown} more")
                break
            lines.append(row)
            used += len(row) + 1
            shown += 1
        lines.append("")
    buttons = []
    for ph, info in slice_items:
        mark = "✅" if ph in selected else "⬜"
        label = str(info.get("name") or ph)[:18]
        buttons.append([Btn(f"{mark} {label}", callback_data=f"{prefix}_tog:{ph}", style="primary")])

    nav = []
    if page > 1:
        nav.append(Btn("⬅️ Prev", callback_data=f"{prefix}_page:{page - 1}", style="primary"))
    nav.append(Btn(f"📄 {page}/{total_pages}", callback_data="noop"))
    if page < total_pages:
        nav.append(Btn("Next ➡️", callback_data=f"{prefix}_page:{page + 1}", style="primary"))
    if nav:
        buttons.append(nav)
    buttons.append([
        Btn("✅ Select All", callback_data=f"{prefix}_all", style="success"),
        Btn("👥 First 5", callback_data=f"{prefix}_first:5", style="primary"),
    ])
    buttons.append([
        Btn("👥 First 10", callback_data=f"{prefix}_first:10", style="primary"),
        Btn("👥 First 25", callback_data=f"{prefix}_first:25", style="primary"),
    ])
    buttons.append([
        Btn("⬩➤ Done", callback_data=f"{prefix}_done", style="success"),
        Btn("❌ Cancel", callback_data=f"{prefix}_cancel", style="danger"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def _picker_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE, prefix: str,
                     sel_key: str, page_key: str, title: str, exclude=None):
    """Shared picker logic — toggle/page/all/first/done/cancel।
    Returns 'done' / 'cancel' / 'deny' / None (None = শুধু পেজ আপডেট)।
    exclude: ২-গ্রুপ cap-এ থাকা phone — বাটন থাকে না, Select All /
    First N-এও ঢোকে না, টগল করলেও ঢুকতে পারে না।"""
    exclude = set(exclude or [])
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return "deny"
    await q.answer()
    data = q.data
    accs = load_accounts()
    sel = set(ctx.user_data.get(sel_key, [])) - exclude
    page = ctx.user_data.get(page_key, 1)
    showall_key = f"{page_key}_showall"
    show_all = bool(ctx.user_data.get(showall_key))

    if data.startswith(f"{prefix}_tog:"):
        ph = data.split(":", 1)[1]
        if ph in exclude:
            await q.answer("⛔ Already posts in 2 groups (max) — cannot add.",
                           show_alert=True)
        elif ph in sel:
            sel.discard(ph)
        elif ph in accs:
            sel.add(ph)
    elif data.startswith(f"{prefix}_page:"):
        try:
            page = int(data.split(":", 1)[1])
        except ValueError:
            page = 1
    elif data == f"{prefix}_all":
        sel = {ph for ph in accs if ph not in exclude}
        # Select All চাপলে পুরো লিস্ট দেখাবে — সব ID টিক সহ চোখে দেখা যাবে।
        show_all = True
    elif data.startswith(f"{prefix}_first:"):
        try:
            n = int(data.split(":", 1)[1])
        except ValueError:
            n = 5
        pickable = [ph for ph in accs if ph not in exclude]
        sel = set(pickable[:max(1, n)])
    elif data == f"{prefix}_done":
        if not sel:
            await q.answer("⚠️ Select at least 1 account first!", show_alert=True)
            return None
        ctx.user_data[sel_key] = sorted(sel)
        return "done"
    elif data == f"{prefix}_cancel":
        return "cancel"
    else:
        return None

    ctx.user_data[sel_key] = sorted(sel)
    ctx.user_data[page_key] = page
    ctx.user_data[showall_key] = show_all
    text, markup = _build_account_picker(accs, sel, page, prefix, title,
                                         show_all=show_all, exclude=exclude)
    try:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass
    return None


def _valid_group_link(link: str) -> bool:
    link = (link or "").strip()
    if len(link) > 512 or not link:
        return False
    return (
        link.startswith("@")
        or "t.me/" in link
        or "telegram.me/" in link
        or "joinchat/" in link
    )


# ─── GROUP JOIN (OWNER-ONLY) ───────────────────────────────────────────────────
async def gj_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        await update.message.reply_text("⛔ Only owner allowed.")
        return MAIN_MENU
    if not load_accounts():
        await update.message.reply_text(
            "❌ Please add an account first.",
            reply_markup=_kb_for_chat(update.effective_chat.id)
        )
        return MAIN_MENU
    await update.message.reply_text(
        "⬩➤ <b>GROUP JOIN</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Send the group link or invite:\n\n"
        "  Public  › @groupname\n"
        "           › t.me/groupname\n"
        "  Private › t.me/+xxxxxxxx\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Send /cancel to go back."
    )
    return GJ_WAIT_LINK


async def gj_got_link(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    link = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, link):
        return await menu_handler(update, ctx)
    if not _valid_group_link(link):
        await update.message.reply_text(
            "⚠️ Send a valid public @username or Telegram invite/link, or /cancel."
        )
        return GJ_WAIT_LINK
    ctx.user_data["gj_link"] = link
    ctx.user_data["gj_sel"] = []
    ctx.user_data["gj_page"] = 1
    accs = load_accounts()
    text, markup = _build_account_picker(accs, set(), 1, "gj", "⬩➤ SELECT ACCOUNTS — GROUP JOIN")
    await update.message.reply_text(
        f"🔗 Target: <code>{_h(link)}</code>\n\n" + text,
        parse_mode="HTML",
        reply_markup=markup
    )
    return GJ_PICK


async def gj_pick_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    await update.message.reply_text("👆 Please use the buttons to select accounts.")
    return GJ_PICK


async def gj_pick_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    result = await _picker_cb(update, ctx, "gj", "gj_sel", "gj_page",
                              "⬩➤ SELECT ACCOUNTS — GROUP JOIN")
    if result == "deny":
        return GJ_PICK
    if result == "cancel":
        for key in ("gj_link", "gj_sel", "gj_page", "gj_page_showall"):
            ctx.user_data.pop(key, None)
        try:
            await update.callback_query.edit_message_text("❌ Group join cancelled.")
        except Exception:
            pass
        await ctx.bot.send_message(
            update.callback_query.message.chat_id,
            "Main menu 👇",
            reply_markup=_kb_for_chat(update.callback_query.message.chat_id)
        )
        return MAIN_MENU
    if result == "done":
        link = ctx.user_data.get("gj_link")
        phones = list(ctx.user_data.get("gj_sel", []))
        for key in ("gj_link", "gj_sel", "gj_page", "gj_page_showall"):
            ctx.user_data.pop(key, None)
        if not link or not phones:
            await update.callback_query.edit_message_text("⚠️ Link/accounts expired. Tap ⬩➤ Group Join again.")
            return MAIN_MENU
        status_msg = update.callback_query.message
        try:
            await status_msg.edit_text(
                f"👥  GROUP JOIN STARTING...\n"
                f"[{_progress_bar(0, len(phones))}] 0/{len(phones)}"
            )
        except Exception:
            pass
        asyncio.create_task(_run_group_join(
            status_msg.chat_id, link, phones, status_msg, ctx
        ))
        return MAIN_MENU
    return GJ_PICK


async def _run_group_join(chat_id: int, link: str, phones: list,
                          status_msg, ctx: ContextTypes.DEFAULT_TYPE):
    """Join one group with each selected account — staggered + jitter।
    FloodWait ধরা হয় প্রতি অ্যাকাউন্টে, বট কখনো crash করে না।"""
    total = len(phones)
    ok = []
    fail = []
    done = 0
    for idx, phone in enumerate(phones):
        if idx > 0:
            await asyncio.sleep(random.uniform(2.0, 5.0))
        info = load_accounts().get(phone)
        if not info:
            fail.append(f"{phone}: Account removed")
            done += 1
            continue
        try:
            client = await get_client(phone, info)
            entity = await _resolve_and_join(client, link)
            if entity is None:
                raise RuntimeError("Could not resolve/join link")
            ok.append(phone)
            logging.info(f"[{phone}] ✅ Joined group {link}")
        except FloodWaitError as e:
            fail.append(f"{phone}: FloodWait {e.seconds}s — try later")
            logging.warning(f"[{phone}] Group join FloodWait {e.seconds}s")
        except Exception as e:
            fail.append(f"{phone}: {type(e).__name__}: {e}")
            logging.warning(f"[{phone}] Group join failed: {e}")
        finally:
            done += 1
            try:
                await status_msg.edit_text(
                    f"👥  GROUP JOIN...\n"
                    f"[{_progress_bar(done, total)}] {done}/{total}\n"
                    f"✅ {len(ok)}  |  ❌ {len(fail)}"
                )
            except Exception:
                pass

    lines = [
        "⬩➤ GROUP JOIN DONE",
        "━━━━━━━━━━━━━━━━━━━━",
        f"  🔗  Target   »  {link}",
        f"  ✅  Joined   »  {len(ok)} accounts",
        f"  ❌  Failed   »  {len(fail)} accounts",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if fail:
        lines.append("\n❌ Failed:")
        for x in fail[:10]:
            lines.append(f"• {x}")
        if len(fail) > 10:
            lines.append(f"  ...and {len(fail) - 10} more")
    try:
        await status_msg.edit_text("\n".join(lines))
    except Exception:
        try:
            await ctx.bot.send_message(chat_id, "\n".join(lines))
        except Exception:
            pass
    try:
        await ctx.bot.send_message(chat_id, "Main menu 👇", reply_markup=_kb_for_chat(chat_id))
    except Exception:
        pass


# ─── GROUP AUTO-POST (OWNER-ONLY) ──────────────────────────────────────────────
# মেসেজ একবার সেভ হয়, তারপর প্রতিটা গ্রুপে নিজের interval-এ বারবার যায়।
# Forward করা মেসেজ হলে Telethon forward_messages দিয়ে পাঠানো হয় (source
# channel/group থেকে) — না পারলে সেভ করা exact text/media-ই পাঠানো হয়।
# কখনো হাতে কপি-পেস্ট / retype করা হয় না — emoji + formatting হুবহু থাকে।
async def ap_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        await update.message.reply_text("⛔ Only owner allowed.")
        return MAIN_MENU
    camps = load_campaigns()
    active = [c for c in camps.values() if c.get("active")]
    total_posts = sum(int(c.get("total_posts", 0)) for c in camps.values())
    await update.message.reply_text(
        "⬩➤ <b>AUTO POST</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Active campaigns: <b>{len(active)}</b>\n"
        f"Total posts sent: <b>{total_posts}</b>\n\n"
        "New campaign: forward a message (or type text),\n"
        "pick accounts, paste groups, set timers — done.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [Btn("⬩➤ New Campaign", callback_data="ap_new", style="success")],
            [Btn("⬩➤ My Campaigns", callback_data="ap_list", style="primary")],
        ])
    )
    return MAIN_MENU


async def ap_new_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    if not load_accounts():
        await q.edit_message_text("❌ Please add an account first.")
        return MAIN_MENU
    await q.edit_message_text(
        "⬩➤ <b>NEW CAMPAIGN — STEP 1/4: MESSAGE</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Forward any message to me here 👇\n"
        "(channel/group থেকে forward করলে\n"
        "forward হিসেবেই পোস্ট হবে)\n\n"
        "Or just type the text you want posted.\n\n"
        "Send /cancel to go back."
    )
    return AP_WAIT_MSG


async def ap_got_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    msg = update.message
    raw = (msg.text or "").strip()
    if raw and re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)

    text = (msg.text or msg.caption or "").strip()
    media_path = None
    att = msg.effective_attachment
    if att is not None:
        try:
            tg_file = await att.get_file()
            os.makedirs(AUTOPOST_MEDIA_DIR, exist_ok=True)
            fname = getattr(tg_file, "file_name", "") or ""
            ext = ("." + fname.rsplit(".", 1)[-1][:10]) if "." in fname else ".bin"
            media_path = os.path.join(
                AUTOPOST_MEDIA_DIR,
                f"ap_{update.effective_chat.id}_{int(time.time())}_{tg_file.file_unique_id}{ext}"
            )
            await tg_file.download_to_drive(media_path)
        except Exception as e:
            logging.warning(f"[AUTOPOST] media download failed: {e}")
            media_path = None

    if not text and not media_path:
        await update.message.reply_text(
            "⚠️ Send a text message, a photo/video/file, or forward a message.\n"
            "Send /cancel to go back."
        )
        return AP_WAIT_MSG

    # Forward source — শুধু channel/group origin থেকে Telethon forward সম্ভব।
    src_chat = None
    src_msg_id = None
    origin = getattr(msg, "forward_origin", None)
    if origin is not None:
        ch = getattr(origin, "chat", None) or getattr(origin, "sender_chat", None)
        mid = getattr(origin, "message_id", None)
        if ch is not None and mid:
            src_chat = getattr(ch, "username", None) or getattr(ch, "id", None)
            try:
                src_msg_id = int(mid)
            except (TypeError, ValueError):
                src_msg_id = None

    # STAGING RELAY: staging গ্রুপ সেট থাকলে বট প্রথমে এই মেসেজটা
    # staging গ্রুপে forward করে — তারপর userbot-রা ওখান থেকে আসল
    # forward করে টার্গেট গ্রুপে পোস্ট করে (Premium emoji + header বাঁচে)।
    # Typed text-ও এভাবে forward হয় (নাহলে তার কোনো forward source নেই)।
    staged_ok = False
    _st = load_staging()
    _sid = _staging_chat_id(_st)
    if _sid:
        try:
            _fwd = await ctx.bot.forward_message(
                chat_id=_sid,
                from_chat_id=update.effective_chat.id,
                message_id=msg.message_id,
            )
            src_chat = _sid
            src_msg_id = int(_fwd.message_id)
            staged_ok = True
        except Exception as e:
            logging.warning(f"[STAGING] Bot forward to staging failed: {e}")
            try:
                await update.message.reply_text(
                    "⚠️ Staging forward failed — add the bot to the staging "
                    "group, then try again. (This message will post without "
                    "the staging relay.)"
                )
            except Exception:
                pass

    # PREMIUM CUSTOM EMOJI DETECTION — capture-এর সময়ই entities দেখে
    # গুনে নিই (text + caption)। এই flag campaigns.json-এ বাঁচে —
    # পুরনো campaign-এ field না থাকলে .get() False ধরে (কোনো crash নয়)।
    _ce_count = _count_custom_emoji(msg)

    ctx.user_data["ap_msg"] = {
        "kind": "forward" if (origin is not None or staged_ok) else "text",
        "text": text,
        "src_chat": src_chat,
        "src_msg_id": src_msg_id,
        "media_path": media_path,
        # PREMIUM CUSTOM EMOJI: entities-এ custom_emoji থাকলে এই পোস্ট
        # শুধু আসল forward-এই যাবে — কপি fallback কখনো চলবে না।
        "has_custom_emoji": _ce_count > 0,
        "custom_emoji_count": int(_ce_count),
        # DM RELAY: বটের DM-এ owner-এর এই মেসেজটাই campaign-এ
        # অ্যাকাউন্টদের DM-এ forward হয় — অ্যাকাউন্ট ওখান থেকে আসল
        # forward করে গ্রুপে পোস্ট করে।
        "dm_chat_id": int(update.effective_chat.id),
        "dm_message_id": int(msg.message_id),
    }
    ctx.user_data["ap_sel"] = []
    ctx.user_data["ap_page"] = 1
    accs = load_accounts()
    ptext, markup = _build_account_picker(accs, set(), 1, "ap", "⬩➤ SELECT ACCOUNTS — AUTO POST",
                                          exclude=_capped_phones())
    preview = (text.replace("\n", " ")[:60] or "[media]") if text else "[media]"
    await update.message.reply_text(
        f"✅ Message saved: <code>{_h(preview)}</code>\n\n" + ptext,
        parse_mode="HTML",
        reply_markup=markup
    )
    return AP_PICK


async def ap_pick_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    await update.message.reply_text("👆 Please use the buttons to select accounts.")
    return AP_PICK


async def ap_pick_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # ২-গ্রুপ cap: ইতিমধ্যে ২ গ্রুপে পোস্ট করা ID এই লিস্টে বাছাই করা যায় না।
    result = await _picker_cb(update, ctx, "ap", "ap_sel", "ap_page",
                              "⬩➤ SELECT ACCOUNTS — AUTO POST",
                              exclude=_capped_phones())
    if result == "deny":
        return AP_PICK
    if result == "cancel":
        for key in ("ap_msg", "ap_sel", "ap_page", "ap_page_showall", "ap_groups", "ap_draft"):
            ctx.user_data.pop(key, None)
        try:
            await update.callback_query.edit_message_text("❌ Campaign cancelled.")
        except Exception:
            pass
        await ctx.bot.send_message(
            update.callback_query.message.chat_id,
            "Main menu 👇",
            reply_markup=_kb_for_chat(update.callback_query.message.chat_id)
        )
        return MAIN_MENU
    if result == "done":
        await update.callback_query.edit_message_text(
            "⬩➤ <b>NEW CAMPAIGN — STEP 3/4: GROUPS</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "Paste the group links — one per line 👇\n\n"
            "  @groupname\n"
            "  t.me/groupname\n"
            "  t.me/+xxxxxxxx\n\n"
            "Send /cancel to go back.",
            parse_mode="HTML"
        )
        return AP_WAIT_GROUPS
    return AP_PICK


def _parse_interval_seconds(raw):
    """Interval লেখা → সেকেন্ড (int) বা None।
    "10m" / "10 min" / "1h" / "2 hours" / "100000s" / "100000 sec" /
    plain number (= মিনিট, আগের মতো)। সর্বনিম্ন 5 মিনিট (300 s) —
    কম হলে None। কোনো upper cap নেই — 100000+ সেকেন্ডও চলে।"""
    if raw is None:
        return None
    s = str(raw).strip().lower().replace(",", "")
    if not s:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([a-z]*)", s)
    if not m:
        return None
    try:
        num = float(m.group(1))
    except ValueError:
        return None
    unit = m.group(2)
    if unit in ("", "m", "min", "mins", "minute", "minutes"):
        secs = num * 60
    elif unit in ("s", "sec", "secs", "second", "seconds"):
        secs = num
    elif unit in ("h", "hr", "hrs", "hour", "hours"):
        secs = num * 3600
    else:
        return None
    secs = int(secs)
    if secs < 300:
        return None
    return secs


def _fmt_interval(seconds):
    """সেকেন্ড → সুন্দর লেখা: '10m', '1h', '1h 30m', '27h 46m', '3d 2h'।"""
    try:
        s = int(seconds)
    except (TypeError, ValueError):
        return "?"
    if s < 60:
        return f"{s}s"
    if s < 3600:
        m, sec = divmod(s, 60)
        return f"{m}m" if sec == 0 else f"{m}m {sec}s"
    h, rem = divmod(s, 3600)
    m = rem // 60
    return f"{h}h" if m == 0 else f"{h}h {m}m"


async def ap_got_groups(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    valid, invalid = [], []
    seen = set()
    for ln in lines:
        if ln in seen:
            continue
        seen.add(ln)
        if _valid_group_link(ln):
            valid.append(ln)
        else:
            invalid.append(ln)
    if not valid:
        await update.message.reply_text(
            "⚠️ No valid group link found. Paste one link per line, or /cancel."
        )
        return AP_WAIT_GROUPS
    ctx.user_data["ap_groups"] = [{"link": ln, "interval": 600} for ln in valid]
    ctx.user_data["ap_draft"] = {
        "msg": ctx.user_data.get("ap_msg", {}),
        "accounts": list(ctx.user_data.get("ap_sel", [])),
        "groups": ctx.user_data["ap_groups"],
    }
    note = ""
    if invalid:
        note = f"\n⚠️ Skipped {len(invalid)} invalid line(s)."
    text, markup = _ap_interval_text(ctx.user_data["ap_draft"])
    await update.message.reply_text(text + note, parse_mode="HTML", reply_markup=markup)
    return AP_WAIT_INTERVAL


def _ap_interval_text(draft: dict):
    msg = draft.get("msg", {})
    preview = ((msg.get("text") or "[media]").strip().replace("\n", " "))[:60]
    lines = [
        "⬩➤ <b>AUTO POST — SET INTERVALS (STEP 4/4)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"Message: <code>{_h(preview)}</code>",
        f"Accounts: <b>{len(draft.get('accounts', []))}</b>",
        "",
        "Groups — tap one to change its interval:",
    ]
    buttons = []
    for i, g in enumerate(draft.get("groups", [])):
        lines.append(f"  {i + 1}. {_h(g['link'][:40])} — every {_fmt_interval(g['interval'])}")
        buttons.append([Btn(f"✏️ Group {i + 1} — {_fmt_interval(g['interval'])}",
                            callback_data=f"ap_gint:{i}", style="primary")])
    buttons.append([
        Btn("⏱ All 5m", callback_data="ap_allint:5", style="primary"),
        Btn("⏱ All 10m", callback_data="ap_allint:10", style="primary"),
    ])
    buttons.append([
        Btn("⏱ All 20m", callback_data="ap_allint:20", style="primary"),
        Btn("⏱ All 30m", callback_data="ap_allint:30", style="primary"),
    ])
    buttons.append([Btn("▶ Start Campaign", callback_data="ap_start_new", style="success")])
    buttons.append([Btn("❌ Cancel", callback_data="ap_cancel_new", style="danger")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


def _ap_one_interval_text(draft: dict, idx: int):
    g = draft["groups"][idx]
    text = (
        f"⬩➤ <b>INTERVAL — GROUP {idx + 1}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{_h(g['link'])}\n\n"
        f"Current: every <b>{_fmt_interval(g['interval'])}</b>\n\n"
        f"Pick an interval (minimum 5 min):"
    )
    buttons = [
        [Btn("5 min", callback_data=f"ap_setint:{idx}:5", style="success"),
         Btn("10 min", callback_data=f"ap_setint:{idx}:10", style="success")],
        [Btn("20 min", callback_data=f"ap_setint:{idx}:20", style="success"),
         Btn("30 min", callback_data=f"ap_setint:{idx}:30", style="success")],
        [Btn("✏️ Custom… (10m / 1h / 100000s)", callback_data=f"ap_custint:{idx}", style="primary")],
        [Btn("⬅️ Back", callback_data="ap_back_intervals", style="primary")],
    ]
    return text, InlineKeyboardMarkup(buttons)


async def ap_interval_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return AP_WAIT_INTERVAL
    await q.answer()
    draft = ctx.user_data.get("ap_draft")
    if not draft or not draft.get("groups"):
        await q.edit_message_text("⚠️ Campaign draft expired. Start a new campaign from ⬩➤ Auto Post.")
        return MAIN_MENU
    data = q.data

    if data == "ap_cancel_new":
        for key in ("ap_msg", "ap_sel", "ap_page", "ap_page_showall", "ap_groups", "ap_draft"):
            ctx.user_data.pop(key, None)
        await q.edit_message_text("❌ Campaign cancelled.")
        await ctx.bot.send_message(
            q.message.chat_id, "Main menu 👇", reply_markup=_kb_for_chat(q.message.chat_id)
        )
        return MAIN_MENU

    if data == "ap_back_intervals":
        text, markup = _ap_interval_text(draft)
        try:
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass
        return AP_WAIT_INTERVAL

    if data.startswith("ap_gint:"):
        try:
            idx = int(data.split(":", 1)[1])
            if not 0 <= idx < len(draft["groups"]):
                raise ValueError
        except ValueError:
            await q.answer("⚠️ Invalid group.", show_alert=True)
            return AP_WAIT_INTERVAL
        text, markup = _ap_one_interval_text(draft, idx)
        try:
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass
        return AP_WAIT_INTERVAL

    if data.startswith("ap_setint:"):
        try:
            _, idx_s, min_s = data.split(":")
            idx, mins = int(idx_s), int(min_s)
            if not 0 <= idx < len(draft["groups"]) or mins < 5:
                raise ValueError
        except ValueError:
            await q.answer("⚠️ Invalid interval.", show_alert=True)
            return AP_WAIT_INTERVAL
        draft["groups"][idx]["interval"] = mins * 60
        text, markup = _ap_interval_text(draft)
        try:
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass
        return AP_WAIT_INTERVAL

    if data.startswith("ap_allint:"):
        try:
            mins = int(data.split(":", 1)[1])
            if mins < 5:
                raise ValueError
        except ValueError:
            await q.answer("⚠️ Invalid interval.", show_alert=True)
            return AP_WAIT_INTERVAL
        for g in draft["groups"]:
            g["interval"] = mins * 60
        text, markup = _ap_interval_text(draft)
        try:
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass
        return AP_WAIT_INTERVAL

    if data == "ap_start_new":
        camp = await _start_campaign_from_draft(q.message.chat_id, draft, ctx)
        for key in ("ap_msg", "ap_sel", "ap_page", "ap_page_showall", "ap_groups", "ap_draft"):
            ctx.user_data.pop(key, None)
        now = time.time()
        firsts = "\n".join(
            f"  • {_h(g['link'][:32])} — "
            f"{'✅ posted' if g.get('last_post') else '❌ first post failed'}, "
            f"next in ~{_fmt_interval(max(60, int(g['next_run'] - now)))}"
            for g in camp["groups"]
        )
        await q.edit_message_text(
            f"✅ <b>CAMPAIGN STARTED</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"  🆔  ID       »  <code>{camp['id']}</code>\n"
            f"  👥  Accounts »  {len(camp['accounts'])}\n"
            f"  📣  Groups   »  {len(camp['groups'])}\n"
            f"  🔗  Joined   »  {camp.get('join_ok', 0)} ok, {camp.get('join_fail', 0)} failed\n\n"
            f"{firsts}\n\n"
            f"First post sent right after joining — repeats every interval.",
            parse_mode="HTML"
        )
        await ctx.bot.send_message(
            q.message.chat_id, "Main menu 👇", reply_markup=_kb_for_chat(q.message.chat_id)
        )
        return MAIN_MENU

    return AP_WAIT_INTERVAL


async def ap_custint_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return AP_WAIT_INTERVAL
    await q.answer()
    draft = ctx.user_data.get("ap_draft")
    if not draft or not draft.get("groups"):
        await q.edit_message_text("⚠️ Campaign draft expired. Start a new campaign from ⬩➤ Auto Post.")
        return MAIN_MENU
    try:
        idx = int(q.data.split(":", 1)[1])
        if not 0 <= idx < len(draft["groups"]):
            raise ValueError
    except ValueError:
        await q.answer("⚠️ Invalid group.", show_alert=True)
        return AP_WAIT_INTERVAL
    ctx.user_data["ap_interval_idx"] = idx
    await q.edit_message_text(
        f"✏️ <b>CUSTOM INTERVAL — GROUP {idx + 1}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{_h(draft['groups'][idx]['link'])}\n\n"
        f"Send an interval — e.g. <code>10m</code>, <code>1h</code>, "
        f"<code>100000s</code>, or a plain number for minutes "
        f"(minimum 5 min):",
        parse_mode="HTML"
    )
    return AP_WAIT_CUSTOM


async def ap_got_custom_min(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    draft = ctx.user_data.get("ap_draft")
    idx = ctx.user_data.get("ap_interval_idx")
    if not draft or idx is None or not 0 <= idx < len(draft.get("groups", [])):
        await update.message.reply_text("⚠️ Draft expired. Start a new campaign from ⬩➤ Auto Post.")
        return MAIN_MENU
    secs = _parse_interval_seconds(raw)
    if secs is None:
        await update.message.reply_text(
            "⚠️ Send an interval like 10m, 1h, 100000s, or a plain number "
            "(minutes, minimum 5), or /cancel."
        )
        return AP_WAIT_CUSTOM
    draft["groups"][idx]["interval"] = secs
    ctx.user_data.pop("ap_interval_idx", None)
    text, markup = _ap_interval_text(draft)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup)
    return AP_WAIT_INTERVAL


async def ap_interval_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    await update.message.reply_text("👆 Please use the buttons to set intervals.")
    return AP_WAIT_INTERVAL


# ─── AUTO-POST ENGINE (BACKGROUND LOOPS) ───────────────────────────────────────
def _err_name(e: Exception) -> str:
    """Exact error name — log + owner DM-এর জন্য। Telethon error-এর
    class name (যেমন ChatForwardsRestrictedError, PeerIdInvalidError),
    FloodWait হলে সেকেন্ডসহ। Error কখনো চুপচাপ গিলে ফেলা হয় না।"""
    name = type(e).__name__
    if isinstance(e, FloodWaitError):
        return f"{name} ({int(getattr(e, 'seconds', 0))}s)"
    msg = str(e).strip()
    return f"{name}: {msg[:80]}" if msg else name


def _count_custom_emoji(message) -> int:
    """PTB message-এর entities-এ Telegram Premium custom emoji কয়টা —
    text entities + caption entities দুটোই। Capture Bot API (PTB)
    handler-এ হয়, তাই PTB MessageEntity.type == "custom_emoji" দেখা
    হয়। Telethon দিকে কোনো message object যায় না — শুধু message ID
    forward হয়, তাই entity re-parse / rebuild-এর সুযোগই নেই।"""
    count = 0
    for ents in (getattr(message, "entities", None),
                 getattr(message, "caption_entities", None)):
        for ent in (ents or []):
            if getattr(ent, "type", None) == "custom_emoji":
                count += 1
    return count


async def _send_autopost(client: TelegramClient, entity, msg: dict, phone: str = None):
    """Forward যখন source reachable, নাহলে source-এ join করে আবার
    forward চেষ্টা, তারপরও না হলে সেভ করা exact text/media —
    কখনো হাতে কপি-পেস্ট / retype করা হয় না।
    চেষ্টার ক্রম: (0) DM RELAY — অ্যাকাউন্ট নিজের DM-এর relay মেসেজ
    থেকে আসল forward (Premium emoji + header বাঁচে, staging লাগে না),
    (1) আসল source থেকে forward, (2) source-join retry, (3) copy।
    PREMIUM RULE: has_custom_emoji=True হলে শুধু আসল forward-ই চলে —
    কপি fallback কখনো নয় (কপি করলে custom emoji ভাঙে)। সব forward
    ব্যর্থ হলে ("skip", exact error) ফেরে — পোস্ট skip হয়, retry logic
    চলে, owner-কে exact error জানানো হয়। Plain পোস্টে আগের মতোই কপি চলে।
    Returns ("forward", None) আসল forward হলে, ("copy", reason) কপি
    হলে, ("skip", error) Premium পোস্ট skip হলে।"""
    premium = bool(msg.get("has_custom_emoji"))
    fwd_errors = []  # প্রতিটা forward চেষ্টার exact error — log + owner DM-এ যায়

    if phone:
        relay = msg.get("relay") or {}
        relay_bot = msg.get("relay_bot")
        if relay and relay_bot:
            _uid = None
            try:
                _uid = (load_accounts().get(phone) or {}).get("user_id")
            except Exception:
                _uid = None
            if _uid and str(_uid) in relay:
                try:
                    await client.forward_messages(
                        entity, int(relay[str(_uid)]), from_peer=int(relay_bot))
                    return ("forward", None)
                except Exception as e:
                    _en = _err_name(e)
                    fwd_errors.append(f"DM relay: {_en}")
                    logging.warning(f"[AUTOPOST] DM-relay forward failed: {_en} — source forward চেষ্টা")
    src_chat = msg.get("src_chat")
    src_msg_id = msg.get("src_msg_id")
    if msg.get("kind") == "forward" and src_chat and src_msg_id:
        try:
            await client.forward_messages(entity, src_msg_id, from_peer=src_chat)
            return ("forward", None)
        except Exception as e:
            _en = _err_name(e)
            fwd_errors.append(f"source: {_en}")
            logging.warning(f"[AUTOPOST] forward failed: {_en} — source-join retry")
            try:
                # SOURCE-JOIN RETRY: source-এ জয়েন করে আবার forward।
                _st = load_staging()
                _sid = _staging_chat_id(_st)
                _is_staging_src = False
                try:
                    _is_staging_src = bool(_sid) and str(src_chat).lstrip("-").isdigit() and int(src_chat) == _sid
                except (TypeError, ValueError):
                    _is_staging_src = False
                if _is_staging_src and _st.get("link"):
                    # staging source: link দিয়ে জয়েন করে আবার চেষ্টা
                    src_entity = await _resolve_and_join(client, _st["link"])
                elif str(src_chat).lstrip("-").isdigit():
                    # numeric id: শুধু resolve (join করা যায় না) — অ্যাকাউন্ট
                    # staging/source-এ আগেই জয়েন করা থাকে।
                    src_entity = await client.get_entity(int(src_chat))
                else:
                    # username source: জয়েন করে আবার চেষ্টা
                    src_entity = await _resolve_and_join(client, str(src_chat))
                if src_entity is not None:
                    await client.forward_messages(entity, src_msg_id, from_peer=src_chat)
                    return ("forward", None)
            except Exception as e2:
                _en2 = _err_name(e2)
                fwd_errors.append(f"source-join retry: {_en2}")
                logging.warning(f"[AUTOPOST] source-join retry failed: {_en2}")
            if premium:
                # PREMIUM: কপি নয় — skip, exact error-সহ।
                _err = "; ".join(fwd_errors) if fwd_errors else "forward from source failed"
                logging.warning(f"[AUTOPOST] Premium post SKIPPED (no copy): {_err}")
                return ("skip", _err)
            _reason = f"forward from source failed ({'; '.join(fwd_errors) if fwd_errors else 'unknown'})"
            return await _send_autopost_copy(client, entity, msg, _reason)
    if premium:
        # PREMIUM: forward source নেই (typed text, staging নেই) আর DM relay-ও
        # হয়নি — কপি করলে emoji ভাঙবে, তাই skip।
        _err = "; ".join(fwd_errors) if fwd_errors else "no forward source (typed text — no DM relay / staging)"
        logging.warning(f"[AUTOPOST] Premium post SKIPPED (no forward path): {_err}")
        return ("skip", _err)
    if msg.get("kind") == "forward":
        _r = "forward source not reachable (hidden origin)"
    else:
        _r = "typed text — no forward source (set staging with /staging)"
    return await _send_autopost_copy(client, entity, msg, _r)


async def _send_autopost_copy(client: TelegramClient, entity, msg: dict, reason: str):
    """Fallback exact send — সেভ করা text/media হুবহু পাঠায় (কখনো retype নয়)।
    Returns ("copy", reason) — Premium emoji / forward header হারাতে পারে।
    PREMIUM GUARD: has_custom_emoji পোস্ট এখানে এলে copy না করে fail —
    _send_autopost-এর gate-ই আসল রক্ষা, এটা শুধু defense in depth।"""
    if msg.get("has_custom_emoji"):
        raise RuntimeError("refusing copy of premium custom-emoji post")
    text = msg.get("text") or ""
    media = msg.get("media_path")
    if media and os.path.exists(media):
        await client.send_file(entity, media, caption=text or None)
    elif text:
        await client.send_message(entity, text)
    else:
        raise RuntimeError("Nothing to post (empty message)")
    return ("copy", reason)


async def _post_to_group(camp: dict, g: dict, notify: bool = True) -> bool:
    """একটা গ্রুপে একবার পোস্ট — round-robin থেকে শুরু করে সব অ্যাকাউন্ট
    চেষ্টা করে (একটা মরলেও পরেরটা পোস্ট দেয়)।
    শুধু ওই গ্রুপে জয়েন করা অ্যাকাউন্ট দিয়েই পোস্ট হয় (join-first-এ
    বাঁচানো joined লিস্ট); joined লিস্ট না থাকলে সব অ্যাকাউন্ট।
    FloodWait হলে শুধু এই গ্রুপের পরের পোস্ট পিছিয়ে যায়, বাকিগুলো চলে।
    interval এখন সেকেন্ডে (সর্বনিম্ন 300 s)। পোস্ট কপি হিসেবে গেলে
    primary owner-কে একবারই জানানো হয় (প্রতি পোস্টে নয়)।"""
    now = time.time()
    accounts = g.get("joined") or camp.get("accounts", [])
    interval_s = max(300, int(g.get("interval", 600)))
    if not accounts:
        g["next_run"] = now + 3600
        return False
    # MULTI-ACCOUNT RETRY: round-robin থেকে শুরু করে প্রতিটা অ্যাকাউন্ট
    # চেষ্টা করি — একটা মরা/কিকড অ্যাকাউন্ট যেন পুরো পোস্ট আটকাতে না পারে।
    # (আগে শুধু একটাই চেষ্টা হতো — ওই একটা মরলেই "পোস্টও করে না" হতো।)
    base = camp.get("rr_idx", 0) % len(accounts)
    order = [accounts[(base + k) % len(accounts)] for k in range(len(accounts))]
    flood_wait = 0
    fail_errors = []  # সব অ্যাকাউন্টের ব্যর্থতার exact error — skip DM + log-এ যায়
    saved = load_accounts()
    for phone in order:
        info = saved.get(phone)
        if not info:
            continue
        try:
            client = await get_client(phone, info)
            entity = await _resolve_and_join(client, g["link"])
            if entity is None:
                raise RuntimeError("Could not resolve/join group")
            mode, copy_reason = await _send_autopost(client, entity, camp["msg"], phone=phone)
            if mode == "skip":
                # PREMIUM post — এই অ্যাকাউন্ট দিয়ে forward হয়নি, কপিও
                # হয়নি। পরের অ্যাকাউন্ট চেষ্টা করি; সবাই ব্যর্থ হলে
                # owner-কে exact error জানানো হবে।
                fail_errors.append(copy_reason or "forward failed")
                logging.warning(f"[AUTOPOST] {camp['id']} premium post skipped via {phone}: {copy_reason}")
                continue
        except FloodWaitError as e:
            flood_wait = max(flood_wait, max(1, int(e.seconds)))
            fail_errors.append(f"FloodWaitError ({int(e.seconds)}s)")
            logging.warning(f"[AUTOPOST] {camp['id']} FloodWait {e.seconds}s for {phone} — next account")
            continue
        except Exception as e:
            fail_errors.append(_err_name(e))
            logging.warning(f"[AUTOPOST] {camp['id']} post failed {g['link']} via {phone}: {e} — next account")
            continue
        # SUCCESS — এই অ্যাকাউন্ট দিয়ে পোস্ট গেছে।
        camp["rr_idx"] = (base + order.index(phone) + 1) % len(accounts)
        g["last_post"] = now
        g["posts"] = g.get("posts", 0) + 1
        camp["total_posts"] = camp.get("total_posts", 0) + 1
        g["next_run"] = now + interval_s
        logging.info(f"[AUTOPOST] {camp['id']} → {g['link']} via {phone} [{mode}]")
        if mode == "copy" and not camp.get("copy_warned"):
            # COPY WARNING — একবারই (প্রতি পোস্টে নয়): কপি হলে Premium
            # emoji + 'Forwarded from' হারায়, owner-কে জানাতেই হবে।
            camp["copy_warned"] = True
            _rsn = (copy_reason or "forward not possible").strip()
            await _notify_primary_owner(
                f"⚠️ COPY POST — {camp['id']}\n"
                f"This post went as a COPY, not a forward.\n"
                f"Premium emojis + 'Forwarded from' are lost.\n"
                f"Reason: {_rsn[:120]}\n"
                f"Fix: run /syncstart once (DM relay), or set a staging group with /staging."
            )
        if notify:
            # প্রতি পোস্টের পর শুধু primary owner-কে একটা ছোট DM (গ্রুপ + সময়)।
            title = getattr(entity, "title", None) or g["link"]
            _dhaka_now = datetime.now(timezone(timedelta(hours=6))).strftime("%H:%M")
            await _notify_primary_owner(f"⬩➤ POSTED — {title} • {_dhaka_now} ({mode})")
        return True
    # সব অ্যাকাউন্ট ব্যর্থ — FloodWait থাকলে ওই সময় পরে, নাহলে interval পরে আবার।
    g["next_run"] = now + (flood_wait if flood_wait else interval_s)
    logging.warning(f"[AUTOPOST] {camp['id']} all accounts failed for {g['link']}")
    if bool((camp.get("msg") or {}).get("has_custom_emoji")) and not camp.get("premium_skip_warned"):
        # PREMIUM post skip হলো — কপি পাঠানো হয়নি। Owner-কে একবারই
        # জানাই (প্রতি run-এ একবার, copy_warned-এর মতো); log-এ প্রতিটা
        # চেষ্টার exact error থাকেই।
        camp["premium_skip_warned"] = True
        _uniq = []
        for _e in fail_errors:
            if _e and _e not in _uniq:
                _uniq.append(_e)
        _errs = "; ".join(_uniq) if _uniq else "forward failed (unknown error)"
        await _notify_primary_owner(
            f"❌ PREMIUM POST SKIPPED — {camp['id']}\n"
            f"Group: {g['link']}\n"
            f"No account could TRUE-FORWARD this post, so NO copy was sent\n"
            f"(a copy would strip the Premium custom emojis).\n"
            f"Exact error(s): {_errs[:300]}\n"
            f"Fix: run /syncstart once, check the group allows forwards\n"
            f"(noforwards?), then Post Now or wait for the next retry."
        )
    return False


async def _campaign_loop(cid: str):
    """একটা campaign-এর loop — প্রতিটা গ্রুপ নিজের interval-এ পোস্ট পায়।"""
    logging.info(f"[AUTOPOST] Campaign {cid} loop started")
    try:
        while True:
            try:
                camps = load_campaigns()
                camp = camps.get(cid)
                if not camp or not camp.get("active"):
                    return
                groups = camp.get("groups", [])
                if not groups:
                    return
                now = time.time()
                due = [g for g in groups if g.get("next_run", 0) <= now]
                if not due:
                    nxt = min(g.get("next_run", now + 60) for g in groups)
                    await asyncio.sleep(max(1.0, min(60.0, nxt - now)))
                    continue
                for g in due:
                    await _post_to_group(camp, g)
                save_campaigns(camps)
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Loop কখনো চুপচাপ মরবে না — লগ + ৫ সেকেন্ড পরে আবার।
                logging.exception(f"[AUTOPOST] Campaign {cid} loop error — retrying")
                await asyncio.sleep(5)
    except asyncio.CancelledError:
        logging.info(f"[AUTOPOST] Campaign {cid} loop stopped")
        raise


def _primary_owner_id():
    """প্রথম/primary owner — owners.json-এর প্রথম entry (7930734250)।
    শুধু এই একজনই campaign notification পায় — অন্য owner-রা কিছু পায় না।"""
    try:
        ids = load_owners()
        if ids:
            return int(ids[0])
    except Exception:
        pass
    try:
        return int(owners[0])
    except Exception:
        return None


async def _notify_primary_owner(text: str, bot=None):
    """শুধু PRIMARY owner-কে একটা ছোট DM — অন্য owner-রা কিছু পায় না।
    পাঠাতে না পারলে (owner বট start করেনি) শুধু log — campaign থামে না।"""
    target = bot if bot is not None else _NOTIFY_BOT
    if target is None:
        return
    oid = _primary_owner_id()
    if not oid:
        return
    try:
        await target.send_message(oid, text)
    except Exception as e:
        logging.warning(f"[NOTIFY] Could not DM primary owner {oid}: {e}")


async def _campaign_join_all(chat_id: int, camp: dict, ctx: ContextTypes.DEFAULT_TYPE):
    """JOIN FIRST: প্রতিটা গ্রুপে সব সিলেক্টেড অ্যাকাউন্ট জয়েন করে।
    আগে থেকে গ্রুপে থাকলে _resolve_and_join এমনিতেই ছেড়ে দেয় (graceful skip)।
    প্রতি গ্রুপের joined লিস্ট camp-এ বাঁচে — পোস্ট শুধু ওই অ্যাকাউন্ট দিয়েই হয়।
    Returns (joined_ok, join_failed) — মোট জয়েন চেষ্টার হিসাব।"""
    phones = list(camp.get("accounts", []))
    groups = camp.get("groups", [])
    total = len(phones) * len(groups)
    ok = 0
    fail = 0
    done = 0
    status = None
    if total > 0:
        try:
            status = await ctx.bot.send_message(
                chat_id,
                f"👥 JOINING GROUPS FIRST...\n[{_progress_bar(0, total)}] 0/{total}\n"
                f"✅ 0  |  ❌ 0"
            )
        except Exception:
            status = None
    first = True
    for g in groups:
        joined = []
        for phone in phones:
            if not first:
                await asyncio.sleep(random.uniform(2.0, 5.0))
            first = False
            info = load_accounts().get(phone)
            if not info:
                fail += 1
                done += 1
                continue
            try:
                client = await get_client(phone, info)
                entity = await _resolve_and_join(client, g["link"])
                if entity is None:
                    raise RuntimeError("Could not resolve/join link")
                joined.append(phone)
                ok += 1
                logging.info(f"[AUTOPOST] [{phone}] ✅ Joined {g['link']} (campaign {camp['id']})")
            except FloodWaitError as e:
                fail += 1
                logging.warning(f"[AUTOPOST] [{phone}] Join FloodWait {e.seconds}s for {g['link']}")
            except Exception as e:
                fail += 1
                logging.warning(f"[AUTOPOST] [{phone}] Join failed {g['link']}: {e}")
            finally:
                done += 1
                if status is not None:
                    try:
                        await status.edit_text(
                            f"👥 JOINING GROUPS FIRST...\n"
                            f"[{_progress_bar(done, total)}] {done}/{total}\n"
                            f"✅ {ok}  |  ❌ {fail}"
                        )
                    except Exception:
                        pass
        g["joined"] = joined
    if status is not None:
        try:
            _cap_note = ""
            _sk = camp.get("cap_skipped") or []
            if _sk:
                _cap_note = f"\n⛔ {len(_sk)} skipped (2-group cap)."
            await status.edit_text(
                f"👥 JOIN DONE — {ok} joined, {fail} failed.{_cap_note}\n"
                f"First post going out now..."
            )
        except Exception:
            pass
    # JOIN DONE — শুধু primary owner-কে একটা DM (অন্য owner-রা কিছু পায় না)।
    await _notify_primary_owner(
        f"⬩➤ JOIN DONE — {ok} joined, {fail} failed.\n"
        f"Campaign {camp['id']} starting posts now.",
        bot=ctx.bot,
    )
    camp["join_ok"] = ok
    camp["join_fail"] = fail
    return ok, fail


async def _campaign_begin(chat_id: int, camp: dict, ctx: ContextTypes.DEFAULT_TYPE):
    """Campaign শুরু: (1) সব অ্যাকাউন্ট সব গ্রুপে JOIN, (2) তারপরই
    প্রথম পোস্ট — ধাপে ধাপে, এক গ্রুপের পর আরেক গ্রুপ, একসাথে সবাই নয়,
    (3) loop চালু — এরপর প্রতি interval-এ repeat।
    Returns (join_ok, join_fail)."""
    # 2-GROUP CAP (defense in depth): অন্য campaign-এর গ্রুপ + এই
    # campaign-এর গ্রুপ মিলে ২-এর বেশি হলে ওই phone এই campaign থেকে
    # বাদ — জয়েনও করবে না, পোস্টও করবে না। (নিজের campaign-এর গ্রুপ
    # counts-এ ঢোকে না, কারণ এটাই নতুন assignment।)
    _other = _phone_group_counts(
        {cid: c for cid, c in load_campaigns().items() if cid != camp["id"]})
    _n_groups = len(camp.get("groups", []))
    _kept, _skipped = [], []
    for _ph in camp.get("accounts", []):
        if _other.get(_ph, 0) + _n_groups > MAX_GROUPS_PER_ACCOUNT:
            _skipped.append(_ph)
        else:
            _kept.append(_ph)
    if _skipped:
        logging.warning(
            f"[AUTOPOST] Campaign {camp['id']}: {len(_skipped)} account(s) "
            f"skipped — 2-group cap: {_skipped}")
        camp["accounts"] = _kept
    camp["cap_skipped"] = _skipped
    camp["copy_warned"] = False  # নতুন run — কপি হলে আবার একবার জানানো হবে
    camp["premium_skip_warned"] = False  # নতুন run — Premium skip হলেও আবার একবার জানানো হবে
    # STAGING: campaign-এর মেসেজ staging থেকে forward হলে, সব অ্যাকাউন্ট
    # staging গ্রুপে আছে কিনা নিশ্চিত করি (নতুন অ্যাকাউন্ট পরে অ্যাড হলে)।
    _st = load_staging()
    _sid = _staging_chat_id(_st)
    _smsg = camp.get("msg") or {}
    if _sid and _st.get("link"):
        try:
            if _smsg.get("src_chat") is not None and int(_smsg.get("src_chat")) == _sid:
                await _join_accounts_to_link(list(camp.get("accounts", [])), _st["link"])
        except (TypeError, ValueError):
            pass
    _stop_campaign_task(camp["id"])
    join_ok, join_fail = await _campaign_join_all(chat_id, camp, ctx)
    # DM RELAY: captured মেসেজটা প্রতিটা অ্যাকাউন্টের DM-এ forward করি —
    # অ্যাকাউন্ট পরে ওখান থেকে আসল forward করে গ্রুপে পোস্ট করে
    # (staging গ্রুপ ছাড়াই, Premium emoji বাঁচে)।
    try:
        _rok, _rfail = await _setup_dm_relay(camp, ctx)
        if _rok or _rfail:
            logging.info(f"[DM-RELAY] {camp['id']}: relay ok={_rok} fail={_rfail}")
    except Exception as e:
        logging.warning(f"[DM-RELAY] {camp['id']} setup failed: {e}")
    camps = load_campaigns()
    camps[camp["id"]] = camp
    save_campaigns(camps)
    # FIRST POST IMMEDIATE — গ্রুপ ধরে ধাপে ধাপে, একসাথে সবাই নয়।
    for i, g in enumerate(camp.get("groups", [])):
        if i > 0:
            await asyncio.sleep(random.uniform(2.0, 5.0))
        await _post_to_group(camp, g)
    camps = load_campaigns()
    camps[camp["id"]] = camp
    save_campaigns(camps)
    campaign_tasks[camp["id"]] = asyncio.create_task(_campaign_loop(camp["id"]))
    return join_ok, join_fail


async def _start_campaign_from_draft(chat_id: int, draft: dict, ctx: ContextTypes.DEFAULT_TYPE):
    cid = f"ap{int(time.time())}{random.randint(10, 99)}"
    now = time.time()
    groups = []
    for i, g in enumerate(draft["groups"]):
        groups.append({
            "link": g["link"],
            "interval": max(300, int(g.get("interval", 600))),
            # প্রথম পোস্ট _campaign_begin-এ সাথে সাথে যায়; না পারলে
            # loop start+interval-এ আবার চেষ্টা করে।
            "next_run": now + max(300, int(g.get("interval", 600))),
            "last_post": None,
            "posts": 0,
            "joined": [],
        })
    camp = {
        "id": cid,
        "name": ((draft["msg"].get("text") or "[media]").strip().replace("\n", " "))[:40] or "Campaign",
        "msg": draft["msg"],
        "accounts": list(draft["accounts"]),
        "groups": groups,
        "active": True,
        "created_at": int(now),
        "total_posts": 0,
        "rr_idx": 0,
        "join_ok": 0,
        "join_fail": 0,
        "copy_warned": False,
        "premium_skip_warned": False,
        "interval_unit": "s",
    }
    camps = load_campaigns()
    camps[cid] = camp
    save_campaigns(camps)
    # JOIN FIRST → প্রথম পোস্ট সাথে সাথে → তারপর loop-এ interval repeat।
    await _campaign_begin(chat_id, camp, ctx)
    return camp


def _stop_campaign_task(cid: str):
    task = campaign_tasks.pop(cid, None)
    if task is not None and not task.done():
        task.cancel()


def _restore_autopost_campaigns():
    """Restart-এর পর active campaign-গুলো আবার চালু করে।"""
    camps = load_campaigns()
    now = time.time()
    changed = False
    for cid, camp in camps.items():
        if not camp.get("active"):
            continue
        for i, g in enumerate(camp.get("groups", [])):
            if g.get("next_run", 0) < now:
                g["next_run"] = now + random.uniform(5, 25) + i * 10.0
                changed = True
        campaign_tasks[cid] = asyncio.create_task(_campaign_loop(cid))
        logging.info(f"[AUTOPOST] Restored campaign {cid}")
    if changed:
        save_campaigns(camps)


# ─── AUTO-POST CAMPAIGN MANAGEMENT ─────────────────────────────────────────────
def _campaigns_list_text():
    camps = load_campaigns()
    if not camps:
        return ("⬩➤ <b>MY CAMPAIGNS</b>\n━━━━━━━━━━━━━━━━━━━━\n\nNo campaigns yet.\n"
                "Tap ⬩➤ New Campaign to start one."), InlineKeyboardMarkup([
            [Btn("⬩➤ New Campaign", callback_data="ap_new", style="success")],
        ])
    lines = ["⬩➤ <b>MY CAMPAIGNS</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    buttons = []
    for cid, camp in camps.items():
        status = "🟢 Active" if camp.get("active") else "⏸ Stopped"
        lines.append(
            f"• <b>{_h(camp.get('name', cid))}</b>  [{status}]\n"
            f"  🆔 <code>{cid}</code>  |  📣 {len(camp.get('groups', []))} groups"
            f"  |  👥 {len(camp.get('accounts', []))} accounts"
            f"  |  ✉️ {camp.get('total_posts', 0)} posts"
        )
        row = []
        if camp.get("active"):
            row.append(Btn("⏸ Stop", callback_data=f"ap_stop:{cid}", style="danger"))
        else:
            row.append(Btn("▶ Start", callback_data=f"ap_start:{cid}", style="success"))
        row.append(Btn("⚡ Post Now", callback_data=f"ap_now:{cid}", style="primary"))
        row.append(Btn("🗑️ Delete", callback_data=f"ap_del:{cid}", style="danger"))
        buttons.append(row)
    lines.append("")
    buttons.append([Btn("⬩➤ New Campaign", callback_data="ap_new", style="success")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def ap_list_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return
    await q.answer()
    text, markup = _campaigns_list_text()
    try:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass


async def ap_back_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return
    await q.answer()
    camps = load_campaigns()
    active = [c for c in camps.values() if c.get("active")]
    total_posts = sum(int(c.get("total_posts", 0)) for c in camps.values())
    try:
        await q.edit_message_text(
            "⬩➤ <b>AUTO POST</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"Active campaigns: <b>{len(active)}</b>\n"
            f"Total posts sent: <b>{total_posts}</b>\n\n"
            "New campaign: forward a message (or type text),\n"
            "pick accounts, paste groups, set timers — done.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [Btn("⬩➤ New Campaign", callback_data="ap_new", style="success")],
                [Btn("⬩➤ My Campaigns", callback_data="ap_list", style="primary")],
            ])
        )
    except Exception:
        pass


async def ap_stop_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return
    await q.answer()
    cid = q.data.split(":", 1)[1]
    camps = load_campaigns()
    camp = camps.get(cid)
    if not camp:
        await q.answer("⚠️ Campaign not found.", show_alert=True)
        return
    camp["active"] = False
    save_campaigns(camps)
    _stop_campaign_task(cid)
    text, markup = _campaigns_list_text()
    try:
        await q.edit_message_text(
            f"⏸ Campaign <code>{cid}</code> stopped.\n\n" + text,
            parse_mode="HTML", reply_markup=markup
        )
    except Exception:
        pass


async def ap_start_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return
    await q.answer()
    cid = q.data.split(":", 1)[1]
    camps = load_campaigns()
    camp = camps.get(cid)
    if not camp:
        await q.answer("⚠️ Campaign not found.", show_alert=True)
        return
    camp["active"] = True
    save_campaigns(camps)
    # Restart মানেও নতুন শুরু — JOIN FIRST, তারপর সাথে সাথে প্রথম পোস্ট।
    join_ok, join_fail = await _campaign_begin(q.message.chat_id, camp, ctx)
    text, markup = _campaigns_list_text()
    try:
        await q.edit_message_text(
            f"▶ Campaign <code>{cid}</code> started again.\n"
            f"👥 Joined: {join_ok} ok, {join_fail} failed.\n\n" + text,
            parse_mode="HTML", reply_markup=markup
        )
    except Exception:
        pass


async def ap_now_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return
    await q.answer("⚡ Posting now...")
    cid = q.data.split(":", 1)[1]
    camps = load_campaigns()
    camp = camps.get(cid)
    if not camp:
        await q.edit_message_text("⚠️ Campaign not found.")
        return
    ok = 0
    fail = 0
    for g in camp.get("groups", []):
        # Post Now-এর নিজের summary মেসেজই আছে — আলাদা DM নয়।
        if await _post_to_group(camp, g, notify=False):
            ok += 1
        else:
            fail += 1
    save_campaigns(load_campaigns() | {cid: camp})
    try:
        await q.edit_message_text(
            f"⚡ <b>POST NOW — {cid}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"  ✅  Posted  »  {ok} groups\n"
            f"  ❌  Failed  »  {fail} groups\n\n"
            f"Schedule continues as before."
        )
    except Exception:
        pass


async def ap_del_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return
    await q.answer()
    cid = q.data.split(":", 1)[1]
    camps = load_campaigns()
    if cid not in camps:
        await q.answer("⚠️ Campaign not found.", show_alert=True)
        return
    await q.edit_message_text(
        f"⬩➤ <b>DELETE CAMPAIGN?</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Delete <code>{cid}</code> permanently?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [Btn("✅ Yes, Delete", callback_data=f"ap_del_yes:{cid}", style="success"),
             Btn("❌ Cancel", callback_data="ap_list", style="danger")],
        ])
    )


async def ap_del_yes_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return
    await q.answer()
    cid = q.data.split(":", 1)[1]
    camps = load_campaigns()
    camp = camps.pop(cid, None)
    if camp is None:
        await q.answer("⚠️ Campaign not found.", show_alert=True)
        return
    camp["active"] = False
    save_campaigns(camps)
    _stop_campaign_task(cid)
    media = (camp.get("msg") or {}).get("media_path")
    if media and os.path.exists(media):
        try:
            os.remove(media)
        except OSError:
            pass
    text, markup = _campaigns_list_text()
    try:
        await q.edit_message_text(
            f"🗑️ Campaign <code>{cid}</code> deleted.\n\n" + text,
            parse_mode="HTML", reply_markup=markup
        )
    except Exception:
        pass


# ─── SINGLE GLOBAL WATCHDOG (SAVES CPU & RAM) ─────────────────────────────────
async def _smart_rebuild_and_rejoin(phone: str, state: dict):
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        raise RuntimeError(f"{phone}: account removed")

    client = state["client"]
    need_rebuild = False
    try:
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            need_rebuild = True
    except Exception:
        need_rebuild = True

    if need_rebuild:
        _drop_engine(phone)
        await _drop_client(phone)
        client = await get_client(phone, info)
        state["client"] = client
        state["me"] = await client.get_me()

    engine = await _get_engine(phone, client)
    state["engine"] = engine

    if state.get("link"):
        try:
            entity = await _resolve_and_join(client, state["link"])
            if entity is not None:
                fresh_call = await _fetch_active_call(client, entity)
                if fresh_call is not None:
                    state["call"] = fresh_call
                    state["chat_id"] = get_peer_id(entity)
                    owner_cid = state.get("owner_chat_id")
                    if owner_cid in live_sessions:
                        live_sessions[owner_cid]["calls"][phone] = fresh_call
                else:
                    raise NoActiveGroupCall()
        except NoActiveGroupCall:
            raise
        except Exception as e:
            logging.debug(f"[WATCHDOG] {phone} call refresh skipped: {e}")

    await _engine_join_listener(
        phone, state["engine"], state["chat_id"],
        state["call"], state["me"], state["client"]
    )

    if need_rebuild:
        for old_h in live_handlers.pop(phone, []):
            try:
                client.remove_event_handler(old_h)
            except Exception:
                pass
        handler = _make_remute_handler(client, state["call"], state["me"].id, phone)
        client.add_event_handler(handler, events.Raw(UpdateGroupCallParticipants))
        live_handlers.setdefault(phone, []).append(handler)


async def _rejoin_single(sem: asyncio.Semaphore, phone: str, state: dict):
    async with sem:
        if live_state.get(phone) is not state:
            return
        try:
            state["status"] = "RECONNECTING"
            await _smart_rebuild_and_rejoin(phone, state)
            state["rejoins"] = state.get("rejoins", 0) + 1
            state["fails"] = 0
            state["status"] = "ACTIVE"
        except NoActiveGroupCall:
            state["status"] = "ENDED"
            logging.warning(f"[WATCHDOG] {phone} ⛔ live ended")
        except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError, RuntimeError) as e:
            state["status"] = "SESSION_DEAD"
            logging.error(f"[WATCHDOG] {phone} ❌ session dead: {e}")
        except MTProtoClientNotConnected:
            state["fails"] = state.get("fails", 0) + 1
            state["status"] = "RECONNECTING"
            _drop_engine(phone)
            await _drop_client(phone)
        except Exception:
            state["fails"] = state.get("fails", 0) + 1
            state["status"] = "RECONNECTING"
            logging.exception(f"[WATCHDOG] {phone} ⚠️ rejoin failed")


async def _cleanup_ended_sessions():
    """Auto-free RAM if every account in a live session saw the live end."""
    for chat_id, sess in list(live_sessions.items()):
        phones = sess.get("phones", [])
        if not phones:
            live_sessions.pop(chat_id, None)
            continue
        statuses = [live_state.get(ph, {}).get("status", "ENDED") for ph in phones]
        if all(st in ("ENDED", "SESSION_DEAD") for st in statuses):
            link = sess.get("link", "Live")
            await _do_leave(chat_id)
            if _bot_app_ref is not None:
                try:
                    await _bot_app_ref.bot.send_message(
                        chat_id,
                        f"ℹ️ Live ended ({link}).\n"
                        f"All {len(phones)} accounts were disconnected to free RAM.",
                        reply_markup=main_kb()
                    )
                except Exception:
                    pass


async def _global_watchdog_loop():
    """Single lightweight loop monitoring all live accounts."""
    logging.info(f"[WATCHDOG] Global monitor started (every {KEEPALIVE_INTERVAL}s)")
    rejoin_sem = asyncio.Semaphore(REJOIN_CONCURRENCY)
    try:
        while live_state:
            await asyncio.sleep(KEEPALIVE_INTERVAL)
            if not live_state:
                break

            to_rejoin = []
            for phone, state in list(live_state.items()):
                if state.get("status") in ("ENDED", "SESSION_DEAD"):
                    continue
                in_call, st_name = await _conn_state(state["engine"], state["chat_id"])
                if in_call and state["client"].is_connected():
                    state["status"] = "ACTIVE"
                else:
                    logging.warning(f"[WATCHDOG] {phone} 🔄 {st_name} → queued for rejoin")
                    to_rejoin.append((phone, state))
                await asyncio.sleep(0.15)

            if to_rejoin:
                await asyncio.gather(
                    *(_rejoin_single(rejoin_sem, ph, st) for ph, st in to_rejoin)
                )

            await _cleanup_ended_sessions()
    except asyncio.CancelledError:
        logging.info("[WATCHDOG] Global monitor stopped")
        raise


def _ensure_global_watchdog():
    global _global_watchdog_task
    if _global_watchdog_task is None or _global_watchdog_task.done():
        _global_watchdog_task = asyncio.create_task(_global_watchdog_loop())


def _stop_global_watchdog():
    global _global_watchdog_task
    if _global_watchdog_task and not _global_watchdog_task.done():
        _global_watchdog_task.cancel()
    _global_watchdog_task = None


# ─── LIVE STATUS DASHBOARD & CLEAN LEAVE ──────────────────────────────────────
def _build_live_status(chat_id: int):
    ram = _process_ram_mb()
    ram_line = f"  🧠  Bot RAM     »  {ram} MB\n" if ram else ""
    session = live_sessions.get(chat_id)
    if not session:
        return (
            f"⬩➤ <b>LIVE STATUS</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"  🔴  Status      »  Offline\n"
            f"  👥  In Live     »  0\n"
            f"{ram_line}"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"Tap ⬩➤ Join Live Now to start."
        ), None

    phones = session.get("phones", [])
    elapsed = _format_duration(time.monotonic() - session.get("started_at", time.monotonic()))
    active_cnt = 0
    reconn_cnt = 0
    dead_cnt = 0
    total_rejoins = 0

    for ph in phones:
        st = live_state.get(ph, {})
        status = st.get("status", "UNKNOWN")
        total_rejoins += st.get("rejoins", 0)
        if status == "ACTIVE":
            active_cnt += 1
        elif status == "RECONNECTING":
            reconn_cnt += 1
        else:
            dead_cnt += 1

    text = (
        f"⬩➤ <b>LIVE STATUS DASHBOARD</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"  🟢  Status      »  LISTENING\n"
        f"  🔗  Target      »  {session.get('link', 'N/A')}\n"
        f"  ⏱️  Uptime      »  {elapsed}\n"
        f"  ✅  In Call     »  {active_cnt}/{len(phones)}\n"
        f"  🔄  Reconnecting»  {reconn_cnt}\n"
        f"  ⚠️  Ended/Dead  »  {dead_cnt}\n"
        f"  🛡️  Auto-Rejoins»  {total_rejoins}\n"
        f"{ram_line}"
        f"━━━━━━━━━━━━━━━━━━━━"
    )
    markup = InlineKeyboardMarkup([
        [
            Btn("🔄 Refresh", callback_data="status_refresh", style="primary"),
            Btn("🔴 Leave Live", callback_data="dash_leave", style="danger"),
        ],
    ])
    return text, markup


async def live_status_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    text, markup = _build_live_status(chat_id)
    await update.message.reply_text(text, reply_markup=markup or _kb_for_chat(chat_id))
    return MAIN_MENU


async def status_refresh_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer("🔄 Refreshed")
    text, markup = _build_live_status(q.message.chat_id)
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass


async def _teardown_account(phone: str):
    """Leave live call, drop engine, remove handlers, and disconnect client to free RAM."""
    state = live_state.pop(phone, None)
    client = active_clients.get(phone) or (state.get("client") if state else None)
    if state and state.get("engine") and state.get("chat_id") is not None:
        try:
            await state["engine"].leave_call(state["chat_id"])
        except NotInCallError:
            pass
        except Exception:
            logging.debug("Could not leave call via engine", exc_info=True)
    elif state and state.get("call") and client and client.is_connected():
        try:
            await client(LeaveGroupCallRequest(call=state["call"], source=0))
        except Exception:
            pass

    if client:
        for handler in live_handlers.pop(phone, []):
            try:
                client.remove_event_handler(handler)
            except Exception:
                pass
    else:
        live_handlers.pop(phone, None)

    _drop_engine(phone)
    active_clients.pop(phone, None)
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass


async def _do_leave(chat_id: int) -> int:
    session = live_sessions.pop(chat_id, None)
    if not session:
        return -1

    phones = list(session.get("phones", []))
    sem = asyncio.Semaphore(LEAVE_CONCURRENCY)
    left = 0
    lock = asyncio.Lock()

    async def _leave_one(phone: str):
        nonlocal left
        async with sem:
            try:
                await _teardown_account(phone)
                async with lock:
                    left += 1
            except Exception as e:
                logging.error(f"[LEAVE] {phone}: {e}")

    await asyncio.gather(*(_leave_one(ph) for ph in phones))

    if not live_state:
        _stop_global_watchdog()
    gc.collect()
    return left


async def live_leave_reply(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    if chat_id not in live_sessions:
        await update.message.reply_text("⚠️ No active live session found.", reply_markup=main_kb())
        return MAIN_MENU
    await update.message.reply_text("⏳ Leaving all accounts & freeing RAM...")
    left = await _do_leave(chat_id)
    ram = _process_ram_mb()
    ram_line = f"  🧠  Bot RAM        »  {ram} MB\n" if ram else ""
    await update.message.reply_text(
        f"👋  SESSION ENDED\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  ✅  Left Successfully\n"
        f"  📊  Accounts Left  »  {left}\n"
        f"{ram_line}"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰",
        reply_markup=main_kb()
    )
    return MAIN_MENU


async def dash_leave_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer("⏳ Leaving live...")
    chat_id = q.message.chat_id
    left = await _do_leave(chat_id)
    await q.edit_message_text(f"👋 Left live session ({max(0, left)} accounts) & freed RAM.")
    await ctx.bot.send_message(chat_id, "Main menu 👇", reply_markup=main_kb())


# ─── REMOVE ACCOUNT CALLBACKS ─────────────────────────────────────────────────
async def remove_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        await q.edit_message_text("⚠️ Account not found.")
        return
    name = info.get("name", phone)
    await q.edit_message_text(
        f"⚠️  CONFIRM REMOVE\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  👤  {name}\n"
        f"  📱  {phone}\n\n"
        f"  Remove this account?",
        reply_markup=InlineKeyboardMarkup([
            [
                Btn("✅ Yes, Remove", callback_data=f"confirm_remove:{phone}", style="success"),
                Btn("❌ Cancel",      callback_data="cancel_remove",           style="danger"),
            ]
        ])
    )


async def remove_all_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer()
    n = len(load_accounts())
    await q.edit_message_text(
        f"⚠️  CONFIRM REMOVE ALL\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  This will remove all\n"
        f"  {n} accounts permanently.",
        reply_markup=InlineKeyboardMarkup([
            [
                Btn("✅ Yes, Remove All", callback_data="confirm_remove_all", style="success"),
                Btn("❌ Cancel",          callback_data="cancel_remove",      style="danger"),
            ]
        ])
    )


async def confirm_remove_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.pop(phone, None)
    if info is None:
        await q.edit_message_text("⚠️ Account not found.")
        return
    name = info.get("name", phone)
    await _teardown_account(phone)
    for chat_id, session in list(live_sessions.items()):
        if phone in session.get("phones", []):
            session["phones"] = [x for x in session["phones"] if x != phone]
            session.get("calls", {}).pop(phone, None)
            if not session["phones"]:
                live_sessions.pop(chat_id, None)
    if not live_state:
        _stop_global_watchdog()
    save_accounts(accs)
    gc.collect()
    await q.edit_message_text(
        f"✅  ACCOUNT REMOVED\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  👤  {name} has been\n"
        f"  removed successfully.\n"
        f"▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        f"  Remaining  »  {len(accs)} accounts"
    )


async def confirm_remove_all_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("⛔ Only owner/admin!", show_alert=True)
        return
    await q.answer()
    accs = load_accounts()
    for phone in list(accs.keys()):
        await _teardown_account(phone)
    live_sessions.clear()
    _stop_global_watchdog()
    save_accounts({})
    gc.collect()
    await q.edit_message_text(
        "✅  ALL ACCOUNTS REMOVED\n"
        "▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰▰\n"
        "  All accounts have been\n"
        "  removed successfully."
    )


async def cancel_remove_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("❌ Cancelled.")


async def noop_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()


# ════════════════════════════════════════════════════════════════════════════
# ⚠️  HIDDEN OTP LOGIN — /otp (Owner-only, কোনো মেনু / /start / help-এ নেই)
#
# সাবধান: একটা অ্যাকাউন্টের session মানে ওই অ্যাকাউন্টের সম্পূর্ণ নিয়ন্ত্রণ।
# এই বট শুধু Owner-দের হাতে থাকবে — কাউকে বটের access দেবেন না, session
# ফাইল (accounts.json) কাউকে দেবেন না। OTP কোড / 2FA পাসওয়ার্ড কখনো
# log-এ লেখা হয় না, কোথাও সেভ করা হয় না, ব্যবহারের পর মেসেজ auto-delete হয়।
# ════════════════════════════════════════════════════════════════════════════
def _build_otp_page(accs: dict, page: int):
    items = list(accs.items())
    total = len(items)
    per = ACCOUNTS_PER_PAGE
    total_pages = max(1, (total + per - 1) // per)
    page = max(1, min(page, total_pages))
    start = (page - 1) * per
    slice_items = items[start:start + per]
    lines = [
        "🔐 <b>OTP LOGIN — PICK ACCOUNT</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"Accounts: <b>{total}</b>  (Page {page}/{total_pages})",
        "",
        "যে অ্যাকাউন্টে আবার লগইন করতে চান, সেটা বাছুন।",
    ]
    buttons = []
    for ph, info in slice_items:
        label = str(info.get("name") or ph)[:20]
        buttons.append([Btn(f"🔐 {label}", callback_data=f"otp_pick:{ph}", style="primary")])
    nav = []
    if page > 1:
        nav.append(Btn("⬅️ Prev", callback_data=f"otp_page:{page - 1}", style="primary"))
    nav.append(Btn(f"📄 {page}/{total_pages}", callback_data="noop"))
    if page < total_pages:
        nav.append(Btn("Next ➡️", callback_data=f"otp_page:{page + 1}", style="primary"))
    if nav:
        buttons.append(nav)
    buttons.append([Btn("❌ Cancel", callback_data="otp_cancel", style="danger")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def cmd_otp(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Hidden /otp — Owner-only। মেনুতে নেই, শুধু কমান্ড লিখে চালাতে হয়।"""
    if not is_owner(update):
        await update.message.reply_text("⛔ Only owner allowed.")
        return MAIN_MENU
    accs = load_accounts()
    if not accs:
        await update.message.reply_text("❌ No accounts saved yet.")
        return MAIN_MENU
    text, markup = _build_otp_page(accs, 1)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup)
    return MAIN_MENU


async def _staging_setup_task(link: str, bot):
    """Background: staging গ্রুপে সব অ্যাকাউন্ট জয়েন করায়, chat id বের
    করে staging.json-এ বাঁচায়, বট মেম্বার কিনা দেখে — ফলাফল primary
    owner-কে DM করে।"""
    ok, fail, chat_id = await _join_accounts_to_link(list(load_accounts().keys()), link)
    if not chat_id:
        # Join-এ id না পেলে (সব অ্যাকাউন্ট মরা / join fail) — জ্যান্ত
        # অ্যাকাউন্ট দিয়ে শুধু link resolve করে id বের করি।
        chat_id = await _resolve_link_chat_id(link)
    st = load_staging()
    title = st.get("title") or ""
    if chat_id:
        st["chat_id"] = chat_id
        if not title:
            try:
                _ch = await bot.get_chat(chat_id)
                title = getattr(_ch, "title", "") or ""
                st["title"] = title
            except Exception:
                pass
        save_staging(st)
    bot_member = None
    if chat_id:
        try:
            await bot.get_chat_member(chat_id, bot.id)
            bot_member = True
        except Exception:
            bot_member = False
    if not chat_id:
        await _notify_primary_owner(
            "⚠️ STAGING FAILED — could not resolve the staging link.\n"
            "Check the link and make sure at least one account is saved.",
            bot=bot,
        )
        return
    _name = title or st.get("link") or str(chat_id)
    _warn = ""
    if bot_member is False:
        _warn = ("\n⚠️ The bot is NOT in the staging group — add the bot "
                 "there, or posts will fall back to copies.")
    await _notify_primary_owner(
        f"⬩➤ STAGING READY — {_name}\n"
        f"👥 Accounts joined: {ok} ok, {fail} failed.{_warn}",
        bot=bot,
    )


async def cmd_staging(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Hidden /staging — Owner-only। মেনুতে নেই, শুধু কমান্ড লিখে চালাতে হয়।
    Usage:
      /staging <group invite link | @username>  — staging গ্রুপ সেট করে
      /staging            (গ্রুপের ভেতরে)      — ওই গ্রুপকেই staging করে
      /staging            (DM-তে, আর্গুমেন্ট ছাড়া) — বর্তমান staging দেখায়
      /staging off                          — staging বন্ধ করে
    Staging গ্রুপে বট + সব অ্যাকাউন্ট থাকে; বট প্রথমে মেসেজটা ওখানে
    forward করে, তারপর userbot-রা ওখান থেকে আসল forward করে টার্গেট
    গ্রুপে পোস্ট করে — Premium emoji + 'Forwarded from' বাঁচে।"""
    if not is_owner(update):
        await update.message.reply_text("⛔ Only owner allowed.")
        return MAIN_MENU
    args = (update.message.text or "").split(None, 1)
    arg = args[1].strip() if len(args) > 1 else ""
    chat = update.effective_chat

    if arg.lower() in ("off", "clear", "remove"):
        save_staging({})
        await update.message.reply_text(
            "⬩➤ Staging OFF — campaigns will post as before "
            "(direct forward, then exact send)."
        )
        return MAIN_MENU

    if not arg:
        if chat is not None and chat.type in ("group", "supergroup"):
            # গ্রুপের ভেতরে /staging — ওই গ্রুপই staging।
            chat_id = int(chat.id)
            title = getattr(chat, "title", "") or ""
            st = {"link": None, "chat_id": chat_id, "title": title}
            invite = None
            try:
                _il = await ctx.bot.create_chat_invite_link(chat_id)
                invite = getattr(_il, "invite_link", None)
            except Exception:
                invite = None
            if invite:
                st["link"] = invite
            save_staging(st)
            if invite:
                asyncio.create_task(_staging_setup_task(invite, ctx.bot))
                await update.message.reply_text(
                    f"⬩➤ Staging set to this group (<b>{_h(title)}</b>).\n"
                    f"Joining all accounts now — I'll DM when ready.",
                    parse_mode="HTML",
                )
            else:
                await update.message.reply_text(
                    f"⬩➤ Staging set to this group (<b>{_h(title)}</b>).\n"
                    f"I couldn't create an invite link (make me admin) — "
                    f"paste the group's invite link in DM with "
                    f"<code>/staging &lt;link&gt;</code> so the accounts "
                    f"can join it.",
                    parse_mode="HTML",
                )
            return MAIN_MENU
        st = load_staging()
        if not st:
            await update.message.reply_text(
                "⬩➤ <b>STAGING — NOT SET</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                "Usage:\n"
                "  <code>/staging &lt;group invite link&gt;</code>\n"
                "  (or send /staging inside the staging group)\n\n"
                "Staging group = the bot forwards your message there "
                "first, then the accounts true-forward it into the "
                "target groups — Premium emojis + 'Forwarded from' stay.",
                parse_mode="HTML",
            )
            return MAIN_MENU
        await update.message.reply_text(
            "⬩➤ <b>STAGING — SET</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Group: <code>{_h(str(st.get('title') or st.get('link') or ''))}</code>\n"
            f"Chat ID: <code>{st.get('chat_id') or '—'}</code>\n\n"
            "Turn off with <code>/staging off</code>.",
            parse_mode="HTML",
        )
        return MAIN_MENU

    # /staging <link> — DM থেকে।
    if not _valid_group_link(arg):
        await update.message.reply_text(
            "⚠️ Send a valid group link (@name, t.me/..., or t.me/+...)."
        )
        return MAIN_MENU
    kind, val = _parse_group_link(arg)
    chat_id = None
    title = ""
    if kind == "username":
        try:
            _ch = await ctx.bot.get_chat("@" + val)
            chat_id = int(_ch.id)
            title = getattr(_ch, "title", "") or ""
        except Exception as e:
            logging.warning(f"[STAGING] get_chat @{val} failed: {e}")
    if chat_id is None:
        # Invite link resolve হয়নি — আগের ভালো chat_id (একই লিংক হলে)
        # মুছবো না; background task অ্যাকাউন্ট দিয়ে resolve করবে।
        _old = load_staging()
        if _old.get("link") == arg and _staging_chat_id(_old):
            chat_id = _staging_chat_id(_old)
            title = _old.get("title") or ""
    save_staging({"link": arg, "chat_id": chat_id, "title": title})
    if not load_accounts():
        await update.message.reply_text(
            "⬩➤ Staging link saved — but no accounts are saved yet.\n"
            "Add an account first, then run /staging again so the "
            "accounts can join the staging group."
        )
        return MAIN_MENU
    asyncio.create_task(_staging_setup_task(arg, ctx.bot))
    await update.message.reply_text(
        "⬩➤ Staging link saved.\n"
        "Joining all accounts into the staging group now — "
        "I'll DM when ready."
    )
    return MAIN_MENU


async def cmd_syncstart(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Hidden /syncstart — সব অ্যাকাউন্ট দিয়ে বটকে /start পাঠানো
    (handshake), DM relay-এর জন্য। Owner-only, মেনুতে নেই।
    আগে bot_started থাকলে আবার পাঠায় না; FloodWait ধরা হয়।"""
    if not is_owner(update):
        await update.message.reply_text("⛔ Only owner allowed.")
        return MAIN_MENU
    await update.message.reply_text(
        "⬩➤ SYNC START — সব অ্যাকাউন্ট দিয়ে বটকে /start পাঠাচ্ছি…\n"
        "শেষ হলে DM-এ জানাবো।"
    )
    asyncio.create_task(_syncstart_task(ctx.bot))
    return MAIN_MENU


async def otp_page_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    try:
        page = int(q.data.split(":", 1)[1])
    except ValueError:
        page = 1
    accs = load_accounts()
    if not accs:
        await q.edit_message_text("❌ No accounts saved yet.")
        return MAIN_MENU
    text, markup = _build_otp_page(accs, page)
    try:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def otp_pick_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        await q.edit_message_text("⚠️ Account not found.")
        return MAIN_MENU
    await q.edit_message_text(
        f"🔐 <b>OTP LOGIN</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"  👤  {_h(info.get('name', phone))}\n"
        f"  📱  <code>{_h(phone)}</code>\n\n"
        f"Tap below — Telegram will send a login code\n"
        f"to this account's phone / Telegram app.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [Btn("📨 Send OTP", callback_data=f"otp_send:{phone}", style="success")],
            [Btn("⬅️ Back", callback_data="otp_page:1", style="primary")],
            [Btn("❌ Cancel", callback_data="otp_cancel", style="danger")],
        ])
    )
    return MAIN_MENU


async def otp_cancel_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await _cleanup_pending(ctx)
    ctx.user_data.pop("otp_phone", None)
    try:
        await q.edit_message_text("❌ OTP login cancelled.")
    except Exception:
        pass
    await ctx.bot.send_message(
        q.message.chat_id, "Main menu 👇", reply_markup=_kb_for_chat(q.message.chat_id)
    )
    return MAIN_MENU


async def otp_send_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """বাছাই করা অ্যাকাউন্টে নতুন OTP পাঠায় — add-account-এর got_phone লজিক।"""
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        await q.edit_message_text("⚠️ Account not found.")
        return MAIN_MENU

    await _cleanup_pending(ctx, phone)
    device = _resolve_device(phone, info)
    ctx.user_data["phone"] = phone
    ctx.user_data["otp_attempts"] = 0
    ctx.user_data["2fa_attempts"] = 0
    ctx.user_data["pending_device"] = device
    ctx.user_data["otp_phone"] = phone

    try:
        await q.edit_message_text("⏳ Sending OTP...")
    except Exception:
        pass
    c = _new_client("", device=device)
    pending_clients[phone] = c
    try:
        await c.connect()
        r = await c.send_code_request(phone)
        ctx.user_data["code_hash"] = r.phone_code_hash
        await q.edit_message_text(
            "📨  <b>OTP SENT!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "A verification code has been\n"
            "sent to your Telegram app.\n\n"
            "💡 <b>Tip:</b> Send with spaces like <code>1 2 3 4 5</code>\n"
            "so Telegram doesn't expire the code.\n\n"
            "Enter the code below 👇 (or /cancel)",
            parse_mode="HTML"
        )
        return OTP_WAIT_CODE
    except PhoneNumberInvalidError:
        await _cleanup_pending(ctx, phone)
        await q.edit_message_text("❌ Invalid Telegram phone number.")
        return MAIN_MENU
    except PhoneNumberBannedError:
        await _cleanup_pending(ctx, phone)
        await q.edit_message_text("🚫 This phone number is banned by Telegram.")
        return MAIN_MENU
    except PhoneNumberFloodError:
        await _cleanup_pending(ctx, phone)
        await q.edit_message_text("⏳ Too many OTP attempts on this number. Try again later.")
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await q.edit_message_text(f"⏳ Please wait {e.seconds} seconds and try again.")
        return MAIN_MENU
    except Exception as e:
        logging.exception("[OTP] send_code_request failed")
        await _cleanup_pending(ctx, phone)
        await q.edit_message_text(f"❌ Error sending OTP: {e}")
        return MAIN_MENU


async def otp_got_code(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """OTP কোড নেয় — add-account-এর got_code লজিক, কোড মেসেজ auto-delete সহ।"""
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    # কোড মেসেজটা এখনই মুছে ফেলি — কোড কোথাও থেকে যাবে না।
    try:
        await update.message.delete()
    except Exception:
        pass
    if re.match(_MENU_BUTTON_REGEX, raw):
        await _cleanup_pending(ctx)
        return await menu_handler(update, ctx)

    chat_id = update.effective_chat.id
    phone = ctx.user_data.get("phone")
    client = pending_clients.get(phone) if phone else None
    if not client or not ctx.user_data.get("code_hash"):
        await _cleanup_pending(ctx)
        await ctx.bot.send_message(
            chat_id,
            "❌ Session expired. Please try /otp again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    code = re.sub(r"\D", "", raw)
    if not (4 <= len(code) <= 8):
        await ctx.bot.send_message(
            chat_id,
            "⚠️ Please send the numeric OTP code (e.g. <code>1 2 3 4 5</code>), or /cancel.",
            parse_mode="HTML"
        )
        return OTP_WAIT_CODE

    try:
        if not client.is_connected():
            await client.connect()
        await client.sign_in(
            phone=phone,
            code=code,
            phone_code_hash=ctx.user_data["code_hash"]
        )
    except SessionPasswordNeededError:
        ctx.user_data["2fa_attempts"] = 0
        await ctx.bot.send_message(
            chat_id,
            "🔐  <b>TWO-FACTOR AUTH</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Your account has 2FA enabled.\n"
            "🛡️ Your password message will be\n"
            "auto-deleted for security.\n\n"
            "Enter your password below 👇 (or /cancel)",
            parse_mode="HTML"
        )
        return OTP_WAIT_2FA
    except PhoneCodeInvalidError:
        attempts = ctx.user_data.get("otp_attempts", 0) + 1
        ctx.user_data["otp_attempts"] = attempts
        left = MAX_OTP_ATTEMPTS - attempts
        if left > 0:
            await ctx.bot.send_message(
                chat_id,
                f"❌ Wrong OTP code. Try again ({left} attempt{'s' if left > 1 else ''} left), or /cancel."
            )
            return OTP_WAIT_CODE
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            "❌ Too many wrong OTP attempts. Login cancelled.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except PhoneCodeExpiredError:
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            "❌ OTP code expired. Please try /otp again for a new code.\n"
            "💡 Tip: Next time send the code with spaces (e.g. 1 2 3 4 5).",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            f"⏳ Flood wait: please wait {e.seconds} seconds and try again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except Exception:
        logging.exception("[OTP] sign_in failed")
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            "❌ Login error. Please try /otp again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    return await _save_account(update, ctx, client, phone, refresh=True)


async def otp_got_2fa(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """2FA পাসওয়ার্ড নেয় — add-account-এর got_2fa লজিক (মেসেজ auto-delete সহ)।"""
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    try:
        await update.message.delete()
    except Exception:
        pass
    if re.match(_MENU_BUTTON_REGEX, raw):
        await _cleanup_pending(ctx)
        return await menu_handler(update, ctx)

    chat_id = update.effective_chat.id
    phone = ctx.user_data.get("phone")
    client = pending_clients.get(phone) if phone else None
    password = raw

    if not client:
        await _cleanup_pending(ctx)
        await ctx.bot.send_message(
            chat_id,
            "❌ Session expired. Please try /otp again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    if not password:
        await ctx.bot.send_message(chat_id, "⚠️ Please enter your 2FA password, or /cancel.")
        return OTP_WAIT_2FA

    try:
        if not client.is_connected():
            await client.connect()
        await client.sign_in(password=password)
    except PasswordHashInvalidError:
        attempts = ctx.user_data.get("2fa_attempts", 0) + 1
        ctx.user_data["2fa_attempts"] = attempts
        left = MAX_2FA_ATTEMPTS - attempts
        if left > 0:
            await ctx.bot.send_message(
                chat_id,
                f"❌ Wrong 2FA password. Try again ({left} attempt{'s' if left > 1 else ''} left), or /cancel."
            )
            return OTP_WAIT_2FA
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            "❌ Too many wrong 2FA password attempts. Login cancelled.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            f"⏳ Flood wait: please wait {e.seconds} seconds and try again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except Exception:
        logging.exception("[OTP] 2FA sign_in failed")
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            "❌ 2FA login failed. Please try /otp again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    return await _save_account(update, ctx, client, phone, refresh=True)


# ─── ADMIN COMMANDS ────────────────────────────────────────────────────────────
# ─── OWNERS MANAGER (/add — Owner-only) ───────────────────────────────────────
def _owners_panel_text():
    """Owners panel — text + buttons (Primary প্রথমে, আসল Owner সরানো যায় না)।"""
    lines = [
        "⬩➤ <b>OWNERS LIST</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"Owners: <b>{len(owners)}/{MAX_OWNERS}</b>",
        "",
    ]
    buttons = []
    for oid in owners:
        tag = " 👑 Primary" if oid == PRIMARY_OWNER_ID else ""
        lines.append(f"• <code>{oid}</code>{tag}")
        if oid != OWNER_ID:
            buttons.append([Btn(f"🗑️ Remove {oid}", callback_data=f"owner_rm:{oid}", style="danger")])
    lines.append("")
    lines.append("Add a new owner with the button below.")
    buttons.append([Btn("⬩➤ Add Owner", callback_data="owner_add_prompt", style="success")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def cmd_add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Owners manager — /add দিয়ে Owner add/remove করা যায় (Owner-only)।"""
    if not is_owner(update):
        await update.message.reply_text("⛔ This command is for the Owner only.")
        return MAIN_MENU
    text, markup = _owners_panel_text()
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup)
    return MAIN_MENU


async def owner_add_prompt_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await q.edit_message_text(
        "⬩➤ <b>ADD NEW OWNER</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Send the numeric Telegram ID 👇\n"
        "Example: <code>123456789</code>\n\n"
        "Send /cancel to go back.",
        parse_mode="HTML"
    )
    return OWN_ADD_WAIT


async def got_owner_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    try:
        uid = int(raw)
        if uid <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "⚠️ Send a numeric Telegram ID only (e.g. <code>123456789</code>), or /cancel.",
            parse_mode="HTML"
        )
        return OWN_ADD_WAIT
    if uid in owners:
        await update.message.reply_text(
            f"⚠️ <code>{uid}</code> is already an owner.",
            parse_mode="HTML",
            reply_markup=_kb_for_chat(update.effective_chat.id)
        )
        return MAIN_MENU
    if len(owners) >= MAX_OWNERS:
        await update.message.reply_text(
            f"⚠️ Owners limit reached ({MAX_OWNERS}). Remove one first.",
            reply_markup=_kb_for_chat(update.effective_chat.id)
        )
        return MAIN_MENU
    await update.message.reply_text(
        f"⬩➤ <b>CONFIRM ADD OWNER</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Add <code>{uid}</code> as an owner?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [Btn("✅ Yes, Add Owner", callback_data=f"owner_add_yes:{uid}", style="success"),
             Btn("❌ Cancel", callback_data="owner_back", style="danger")],
        ])
    )
    return MAIN_MENU


async def owner_add_yes_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    try:
        uid = int(q.data.split(":", 1)[1])
    except ValueError:
        await q.edit_message_text("⚠️ Invalid ID.")
        return MAIN_MENU
    if uid in owners:
        await q.edit_message_text(f"⚠️ <code>{uid}</code> is already an owner.", parse_mode="HTML")
        return MAIN_MENU
    if len(owners) >= MAX_OWNERS:
        await q.edit_message_text(f"⚠️ Owners limit reached ({MAX_OWNERS}). Remove one first.")
        return MAIN_MENU
    owners.append(uid)
    owners[:] = save_owners(owners)
    text, markup = _owners_panel_text()
    await q.edit_message_text(
        f"✅ Owner added: <code>{uid}</code>\n\n" + text,
        parse_mode="HTML",
        reply_markup=markup
    )
    return MAIN_MENU


async def owner_rm_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    try:
        uid = int(q.data.split(":", 1)[1])
    except ValueError:
        await q.edit_message_text("⚠️ Invalid ID.")
        return MAIN_MENU
    if uid == OWNER_ID:
        await q.answer("⛔ The original owner cannot be removed!", show_alert=True)
        return MAIN_MENU
    if uid not in owners:
        await q.edit_message_text("⚠️ Not an owner anymore.")
        return MAIN_MENU
    await q.edit_message_text(
        f"⬩➤ <b>CONFIRM REMOVE OWNER</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Remove <code>{uid}</code> from owners?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [Btn("✅ Yes, Remove", callback_data=f"owner_rm_yes:{uid}", style="success"),
             Btn("❌ Cancel", callback_data="owner_back", style="danger")],
        ])
    )
    return MAIN_MENU


async def owner_rm_yes_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    try:
        uid = int(q.data.split(":", 1)[1])
    except ValueError:
        await q.edit_message_text("⚠️ Invalid ID.")
        return MAIN_MENU
    if uid == OWNER_ID:
        await q.edit_message_text("⛔ The original owner cannot be removed.")
        return MAIN_MENU
    if uid in owners:
        owners.remove(uid)
        owners[:] = save_owners(owners)
    text, markup = _owners_panel_text()
    await q.edit_message_text(
        f"🗑️ Owner removed: <code>{uid}</code>\n\n" + text,
        parse_mode="HTML",
        reply_markup=markup
    )
    return MAIN_MENU


async def owner_back_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_owner_user(q.from_user.id):
        await q.answer("⛔ Only owner!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    text, markup = _owners_panel_text()
    try:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def cmd_rm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        await update.message.reply_text("⛔ This command is for the Owner only.")
        return
    if not ctx.args:
        admins_list = "\n".join(f"• <code>{a}</code>" for a in sorted(admins)) or "(no admins)"
        await update.message.reply_text(
            "📖 <b>Usage:</b> <code>/rm user_id</code>\n\n<b>Current admins:</b>\n" + admins_list,
            parse_mode="HTML"
        )
        return
    try:
        uid = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("❌ user_id must be a number.")
        return
    if uid not in admins:
        await update.message.reply_text(f"⚠️ <code>{uid}</code> is not an admin.", parse_mode="HTML")
        return
    admins.discard(uid)
    save_admins(admins)
    await update.message.reply_text(f"🗑️ <code>{uid}</code> admin access removed.", parse_mode="HTML")


async def cmd_admins(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    lines = ["<b>Owners:</b>"]
    for o in owners:
        tag = " 👑 Primary" if o == PRIMARY_OWNER_ID else ""
        lines.append(f"• <code>{o}</code>{tag}")
    lines.append("")
    lines.append("<b>Admins:</b>")
    admins_list = "\n".join(f"• <code>{a}</code>" for a in sorted(admins)) or "(no admins)"
    lines.append(admins_list)
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await _cleanup_pending(ctx)
    for key in ("live_link", "join_count", "proxy_target",
                "gj_link", "gj_sel", "gj_page", "gj_page_showall",
                "ap_msg", "ap_sel", "ap_page", "ap_page_showall", "ap_groups",
                "ap_interval_idx", "ap_draft", "otp_phone"):
        ctx.user_data.pop(key, None)
    if update.message:
        await update.message.reply_text(
            "❌ Cancelled.",
            reply_markup=_kb_for_chat(update.effective_chat.id)
        )
    return MAIN_MENU


# ─── GLOBAL ERROR HANDLER ──────────────────────────────────────────────────────
async def global_error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    global _last_error_alert_at
    logging.error("Unhandled bot exception:", exc_info=ctx.error)
    now = time.monotonic()
    if (now - _last_error_alert_at) < ERROR_ALERT_COOLDOWN:
        return
    _last_error_alert_at = now
    tb = "".join(traceback.format_exception(type(ctx.error), ctx.error, ctx.error.__traceback__))
    snippet = tb[-1800:] if len(tb) > 1800 else tb
    try:
        await ctx.bot.send_message(PRIMARY_OWNER_ID, f"🚨 Bot Error Alert:\n\n{snippet}")
    except Exception:
        logging.debug("Could not send error alert to owner", exc_info=True)


# ─── HEALTH CHECK SERVER ───────────────────────────────────────────────────────
async def health_handler(request):
    return web.json_response(
        {
            "status": "ok",
            "service": "telegram-live-joiner-lite",
            "accounts": len(load_accounts()),
            "active_live_accounts": len(live_state),
            "active_campaigns": len([c for c in load_campaigns().values() if c.get("active")]),
            "ram_mb": _process_ram_mb(),
        },
        status=200
    )


async def start_health_server():
    web_app = web.Application()
    web_app.router.add_get("/", health_handler)
    web_app.router.add_get("/health", health_handler)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logging.info(f"✅ Health server running on port {PORT}")
    return runner


# ─── MAIN ──────────────────────────────────────────────────────────────────────
async def main():
    global _bot_app_ref, _NOTIFY_BOT
    health_runner = await start_health_server()

    app = Application.builder().token(BOT_TOKEN).build()
    _bot_app_ref = app
    _NOTIFY_BOT = app.bot

    conv_callbacks = [
        CallbackQueryHandler(accounts_page_cb, pattern=r"^acc_page:\d+$"),
        CallbackQueryHandler(proxy_menu_cb,    pattern=r"^proxy_menu:"),
        CallbackQueryHandler(proxy_set_cb,     pattern=r"^proxy_set:"),
        CallbackQueryHandler(proxy_clear_cb,   pattern=r"^proxy_clear:"),
        CallbackQueryHandler(live_replace_cb,  pattern=r"^live_replace$"),
        CallbackQueryHandler(owner_add_prompt_cb, pattern=r"^owner_add_prompt$"),
        CallbackQueryHandler(owner_add_yes_cb,    pattern=r"^owner_add_yes:\d+$"),
        CallbackQueryHandler(owner_rm_yes_cb,     pattern=r"^owner_rm_yes:\d+$"),
        CallbackQueryHandler(owner_rm_cb,         pattern=r"^owner_rm:\d+$"),
        CallbackQueryHandler(owner_back_cb,       pattern=r"^owner_back$"),
        CallbackQueryHandler(otp_page_cb,         pattern=r"^otp_page:\d+$"),
        CallbackQueryHandler(otp_pick_cb,         pattern=r"^otp_pick:.+$"),
        CallbackQueryHandler(otp_send_cb,         pattern=r"^otp_send:.+$"),
        CallbackQueryHandler(otp_cancel_cb,       pattern=r"^otp_cancel$"),
        CallbackQueryHandler(ap_new_cb,           pattern=r"^ap_new$"),
    ]

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            CommandHandler("add", cmd_add),
            CommandHandler("otp", cmd_otp),
            MessageHandler(filters.Regex(_MENU_BUTTON_REGEX) & ~filters.COMMAND, menu_handler),
            # Forward-capture (conversation বন্ধ থাকলেও forward কাজ করে)।
            MessageHandler((filters.FORWARDED | filters.ATTACHMENT) & ~filters.COMMAND, ap_got_message),
            *conv_callbacks,
        ],
        states={
            MAIN_MENU: [
                # FORWARD-CAPTURE: মেইন মেনুতে forward করা মেসেজ / ছবি-ভিডিও
                # সরাসরি Auto Post-এ ঢোকে — "Please use the buttons" বাধা নেই।
                # Plain text আগের মতো menu_handler-এ যায়।
                MessageHandler((filters.FORWARDED | filters.ATTACHMENT) & ~filters.COMMAND, ap_got_message),
                MessageHandler(filters.TEXT & ~filters.COMMAND, menu_handler),
                *conv_callbacks,
            ],
            WAIT_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_phone)],
            WAIT_CODE:  [MessageHandler(filters.TEXT & ~filters.COMMAND, got_code)],
            WAIT_2FA:   [MessageHandler(filters.TEXT & ~filters.COMMAND, got_2fa)],
            WAIT_LINK:  [MessageHandler(filters.TEXT & ~filters.COMMAND, got_link)],
            WAIT_COUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_count),
                CallbackQueryHandler(got_count_cb,   pattern=r"^join_cnt:\d+$"),
                CallbackQueryHandler(cancel_join_cb, pattern=r"^cancel_join$"),
            ],
            WAIT_IMPORT: [
                MessageHandler(filters.Document.ALL & ~filters.COMMAND, got_import_file),
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_import_file),
            ],
            WAIT_PROXY: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_proxy)],
            GJ_WAIT_LINK: [MessageHandler(filters.TEXT & ~filters.COMMAND, gj_got_link)],
            GJ_PICK: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, gj_pick_text),
                CallbackQueryHandler(gj_pick_cb, pattern=r"^gj_(tog:.+|page:\d+|all|first:\d+|done|cancel)$"),
            ],
            AP_WAIT_MSG: [MessageHandler(filters.ALL & ~filters.COMMAND, ap_got_message)],
            AP_PICK: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ap_pick_text),
                CallbackQueryHandler(ap_pick_cb, pattern=r"^ap_(tog:.+|page:\d+|all|first:\d+|done|cancel)$"),
            ],
            AP_WAIT_GROUPS: [MessageHandler(filters.TEXT & ~filters.COMMAND, ap_got_groups)],
            AP_WAIT_INTERVAL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ap_interval_text),
                CallbackQueryHandler(ap_interval_cb, pattern=r"^ap_(gint:\d+|setint:\d+:\d+|allint:\d+|back_intervals|start_new|cancel_new)$"),
                CallbackQueryHandler(ap_custint_cb, pattern=r"^ap_custint:\d+$"),
            ],
            AP_WAIT_CUSTOM: [MessageHandler(filters.TEXT & ~filters.COMMAND, ap_got_custom_min)],
            OWN_ADD_WAIT: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_owner_id)],
            OTP_WAIT_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, otp_got_code)],
            OTP_WAIT_2FA: [MessageHandler(filters.TEXT & ~filters.COMMAND, otp_got_2fa)],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(remove_cb,             pattern=r"^remove:"))
    app.add_handler(CallbackQueryHandler(remove_all_cb,         pattern=r"^remove_all$"))
    app.add_handler(CallbackQueryHandler(confirm_remove_cb,     pattern=r"^confirm_remove:"))
    app.add_handler(CallbackQueryHandler(confirm_remove_all_cb, pattern=r"^confirm_remove_all$"))
    app.add_handler(CallbackQueryHandler(cancel_remove_cb,      pattern=r"^cancel_remove$"))
    app.add_handler(CallbackQueryHandler(remove_dead_cb,        pattern=r"^remove_dead$"))
    app.add_handler(CallbackQueryHandler(status_refresh_cb,     pattern=r"^status_refresh$"))
    app.add_handler(CallbackQueryHandler(dash_leave_cb,         pattern=r"^dash_leave$"))
    app.add_handler(CallbackQueryHandler(quick_export_cb,       pattern=r"^quick_export$"))
    app.add_handler(CallbackQueryHandler(noop_cb,               pattern=r"^noop$"))
    app.add_handler(CallbackQueryHandler(ap_list_cb,            pattern=r"^ap_list$"))
    app.add_handler(CallbackQueryHandler(ap_back_cb,            pattern=r"^ap_back$"))
    app.add_handler(CallbackQueryHandler(ap_stop_cb,            pattern=r"^ap_stop:.+$"))
    app.add_handler(CallbackQueryHandler(ap_now_cb,             pattern=r"^ap_now:.+$"))
    app.add_handler(CallbackQueryHandler(ap_start_cb,           pattern=r"^ap_start:.+$"))
    app.add_handler(CallbackQueryHandler(ap_del_yes_cb,         pattern=r"^ap_del_yes:.+$"))
    app.add_handler(CallbackQueryHandler(ap_del_cb,             pattern=r"^ap_del:.+$"))
    app.add_handler(CommandHandler("rm",     cmd_rm))
    app.add_handler(CommandHandler("admins", cmd_admins))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("staging", cmd_staging))
    app.add_handler(CommandHandler("syncstart", cmd_syncstart))
    app.add_error_handler(global_error_handler)

    print(f"🤖 Bot Lite starting... (DATA_DIR={DATA_DIR})")
    async with app:
        await app.bot.delete_webhook(drop_pending_updates=True)
        await asyncio.sleep(1)
        await app.start()
        _restore_autopost_campaigns()
        await app.updater.start_polling(
            drop_pending_updates=True,
            allowed_updates=Update.ALL_TYPES,
        )
        print("✅ Bot Lite is running!")
        try:
            await asyncio.Event().wait()
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            _stop_global_watchdog()
            for _cid in list(campaign_tasks):
                _stop_campaign_task(_cid)
            for ph in list(live_state):
                await _teardown_account(ph)
            live_sessions.clear()
            for cl in list(pending_clients.values()) + list(active_clients.values()):
                try:
                    await cl.disconnect()
                except Exception:
                    pass
            pending_clients.clear()
            active_clients.clear()
            if app.updater and app.updater.running:
                await app.updater.stop()
            if app.running:
                await app.stop()
            await health_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
