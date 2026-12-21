import telebot
from telebot import types
import time
import threading
from flask import Flask, request
import os
import html
import json
import base64
import zlib
import re
import traceback
import urllib.request
from datetime import datetime, timedelta, date
import zoneinfo

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN = int(os.environ.get("ADMIN_ID", "5350498285"))
WALLET = "01210111960"
BINANCE = "570980785"
MYNUM = "01210111960"
PHOTO_URL = "https://i.postimg.cc/fbJj2Vvd/IMG-20261213-102758-019.jpg"
ID_PHOTO_URL = "https://i.postimg.cc/3N1T4nNn/Screenshot-2026-12-13-21-08-32-596-com-google-android-googlequicksearchbox.jpg"
BINANCE_PHOTO_URL = "https://i.postimg.cc/1XV5xdQ4/1797250061570.jpg"

bot = telebot.TeleBot(TOKEN)
data = {}
app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is running!"

def get_my_size():
    total = 0
    for root, dirs, files in os.walk("."):
        if ".git" in root:
            continue
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except:
                pass
    return total

CASH = {"30UC": 40, "60UC": 55, "325UC": 280, "660UC": 570, "1800UC": 1425}
USDT = {"30UC": "0.70", "60UC": "1", "325UC": "5", "660UC": "10.1", "1800UC": "25.3"}
CAIRO_TZ = zoneinfo.ZoneInfo("Africa/Cairo")
EL_ALAMEIN_LAT = 30.83
EL_ALAMEIN_LNG = 28.95

state = {"auto_mode": True, "bot_enabled": True, "maintenance_until": None, "skipped": set(), "prayer_cache_date": None, "prayer_times": {}, "panel_msg_id": None, "panel_ids": [], "admin_order_ids": []}
PRAYER_NAMES_AR = {"Dhuhr": "الظهر", "Asr": "العصر", "Maghrib": "المغرب", "Isha": "العشاء"}

def save_order_ids():
    try:
        with open("order_ids.json", "w") as f:
            json.dump(state["admin_order_ids"], f)
    except:
        pass

def load_order_ids():
    try:
        with open("order_ids.json", "r") as f:
            state["admin_order_ids"] = json.load(f)
    except:
        state["admin_order_ids"] = []

PANEL_IDS_FILE = "panel_ids.json"
PANEL_IDS_MAX = 6

def save_panel_ids():
    try:
        with open(PANEL_IDS_FILE, "w") as f:
            json.dump(state["panel_ids"], f)
    except Exception as e:
        print("panel ids save failed", e)

def load_panel_ids():
    try:
        with open(PANEL_IDS_FILE, "r") as f:
            ids = json.load(f)
        if isinstance(ids, list):
            state["panel_ids"] = [int(x) for x in ids][-PANEL_IDS_MAX:]
    except Exception:
        pass

def remember_panel_id(mid):
    ids = [x for x in state["panel_ids"] if x != mid]
    ids.append(mid)
    state["panel_ids"] = ids[-PANEL_IDS_MAX:]
    state["panel_msg_id"] = mid
    save_panel_ids()

# Telegram calls at recovery time get a hard wall-clock bound. The bot library's
# own socket timeouts do not bound the whole call, and a call that never returns
# parks this thread forever while everything else looks healthy.
TELEGRAM_CALL_TIMEOUT = 20


def _call_with_timeout(fn, *args, timeout=None, **kwargs):
    """Run a Telegram call, giving up after `timeout` seconds (default: the constant)."""
    limit = TELEGRAM_CALL_TIMEOUT if timeout is None else timeout
    box = {}

    def runner():
        try:
            box["result"] = fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - reported to the caller below
            box["error"] = e

    worker = threading.Thread(target=runner, daemon=True)
    worker.start()
    worker.join(limit)
    if worker.is_alive():
        raise TimeoutError("telegram call did not return within %ss" % limit)
    if "error" in box:
        raise box["error"]
    return box.get("result")


def cleanup_panels():
    """Delete every panel message we still know about, then forget them."""
    with PANEL_LOCK:
        return _cleanup_panels_locked()


def _panel_ids_snapshot():
    """Every panel message we know about: the ones we sent and the pinned one."""
    ids = list(state["panel_ids"])
    if state.get("panel_msg_id") and state["panel_msg_id"] not in ids:
        ids.append(state["panel_msg_id"])
    try:
        chat = _call_with_timeout(bot.get_chat, ADMIN)
        pinned = getattr(chat, "pinned_message", None)
        if pinned and getattr(pinned, "message_id", None) not in ids:
            ids.append(pinned.message_id)
    except Exception as e:
        print("panel cleanup get_chat failed", mask_text(e, 120))
    return ids


def _pinned_message_id():
    try:
        chat = _call_with_timeout(bot.get_chat, ADMIN)
        pinned = getattr(chat, "pinned_message", None)
        return getattr(pinned, "message_id", None) if pinned else None
    except Exception as e:
        print("panel pin lookup failed", mask_text(e, 120))
        return None


def _cleanup_panels_locked(keep_pinned=True):
    """Delete the stray panels. The pinned one is the state of record: keep it.

    Deleting it here is what left the admin chat with no panel at all after a
    boot, and with it went the state line the next boot needed.
    """
    pinned = _pinned_message_id() if keep_pinned else None
    kept = []
    for mid in _panel_ids_snapshot():
        if pinned is not None and mid == pinned:
            kept.append(mid)
            continue
        try:
            _call_with_timeout(bot.delete_message, ADMIN, mid)
        except Exception as e:
            print("panel delete failed", mid, mask_text(e, 120))
            kept.append(mid)
    state["panel_ids"] = kept[-PANEL_IDS_MAX:]
    state["panel_msg_id"] = pinned if pinned in kept else None
    save_panel_ids()

load_order_ids()
load_panel_ids()

BOT_STATE_FILE = "bot_state.json"


def save_bot_state():
    """Persist the switches the panel controls, so a restart does not silently reopen the store."""
    try:
        with open(BOT_STATE_FILE, "w") as f:
            json.dump(
                {
                    "auto_mode": state.get("auto_mode", True),
                    "bot_enabled": state.get("bot_enabled", True),
                    "maintenance_until": state["maintenance_until"].isoformat()
                    if state.get("maintenance_until")
                    else None,
                    "skipped": sorted(state.get("skipped") or []),
                    # The order counter lives here as well as on the panel: the
                    # panel is only redrawn when he acts, so a restart must not
                    # take its number from a stale panel and reuse an order id.
                    "order_counter": int(counter.get("n", 0)),
                },
                f,
            )
    except Exception as e:
        print("bot state save failed", e)


def load_bot_state():
    try:
        with open(BOT_STATE_FILE, "r") as f:
            d = json.load(f)
    except Exception:
        return
    try:
        if "auto_mode" in d:
            state["auto_mode"] = bool(d["auto_mode"])
        if "bot_enabled" in d:
            state["bot_enabled"] = bool(d["bot_enabled"])
        if d.get("maintenance_until"):
            state["maintenance_until"] = datetime.fromisoformat(d["maintenance_until"])
        if isinstance(d.get("skipped"), list):
            state["skipped"] = set(d["skipped"])
        if "order_counter" in d:
            # The counter itself is defined further down the file; keep the
            # number here and let it be applied where the counter exists.
            try:
                with counter_lock:
                    counter["n"] = max(int(counter.get("n", 0)), int(d["order_counter"]))
            except NameError:
                globals().setdefault("_PENDING_COUNTER", int(d["order_counter"]))
        print("bot state loaded", state["auto_mode"], state["bot_enabled"], state["maintenance_until"])
    except Exception as e:
        print("bot state load failed", e)


STATE_PREFIX = "state:"


WA_SESSION_FIELDS = ("step", "name", "pkg", "pubg", "pubg_pending", "id_confirmed",
                     "amount", "amount_ok", "sender", "proof_type", "proof_media_id",
                     "order_id", "ocr_amount", "ocr_package")
WA_SESSION_PERSIST_MAX = 3
WA_SESSION_IDLE_STEPS = ("menu", "done", "closed")


def _pack_wa_sessions():
    """The conversations worth surviving a restart: mid-flow, newest last.

    The transfer screenshot itself is never packed - only its media id, which
    is enough to fetch it again when the order is created.
    """
    out = []
    try:
        with wa_state_lock:
            for wa_id, sess in wa_state.items():
                if sess.get("step") in WA_SESSION_IDLE_STEPS or not sess.get("step"):
                    continue
                item = {"id": wa_id}
                for f in WA_SESSION_FIELDS:
                    if sess.get(f) is not None:
                        item[f] = sess[f]
                out.append(item)
    except Exception as e:
        print("session pack failed", repr(e)[:120], flush=True)
        return []
    return out[-WA_SESSION_PERSIST_MAX:]


def _unpack_wa_sessions(items):
    """Restore packed conversations. A live session in this process wins."""
    try:
        with wa_state_lock:
            for item in items:
                wa_id = item.get("id")
                if not wa_id:
                    continue
                cur = wa_state.get(wa_id)
                if cur and cur.get("step") not in WA_SESSION_IDLE_STEPS:
                    continue
                sess = {f: item[f] for f in WA_SESSION_FIELDS if item.get(f) is not None}
                if "step" not in sess:
                    continue
                wa_state[wa_id] = sess
    except Exception as e:
        print("session restore failed", repr(e)[:120], flush=True)


ORDERS_PERSIST_MAX = 12
orders = {}
orders_lock = threading.Lock()


ORDER_FIELDS = ("status", "pkg", "pubg", "wa", "amount", "ts")


def _pack_orders():
    """The order record that must survive a restart and the message cleanup."""
    try:
        with orders_lock:
            keys = list(orders)[-ORDERS_PERSIST_MAX:]
            out = {}
            for k in keys:
                rec = orders[k]
                out[k] = {
                    "s": rec.get("status", "open"),
                    "p": str(rec.get("pkg", ""))[:12],
                    "u": str(rec.get("pubg", ""))[:15],
                    "w": str(rec.get("wa", ""))[:8],
                    "a": rec.get("amount"),
                    "t": str(rec.get("ts", ""))[:5],
                }
            return out
    except Exception as e:
        print("orders pack failed", repr(e)[:120], flush=True)
        return {}


def _unpack_orders(packed):
    try:
        with orders_lock:
            for oid, val in packed.items():
                if oid in orders:
                    continue
                if isinstance(val, dict):
                    orders[oid] = {
                        "status": val.get("s", "open"),
                        "pkg": val.get("p", ""),
                        "pubg": val.get("u", ""),
                        "wa": val.get("w", ""),
                        "amount": val.get("a"),
                        "ts": val.get("t", ""),
                    }
                else:
                    orders[oid] = {"status": val}
    except Exception as e:
        print("orders restore failed", repr(e)[:120], flush=True)


def record_order(order_id, pkg="", pubg="", wa_id="", amount=None):
    """Open an order and keep what the shop needs to answer questions later."""
    try:
        note_activity()
    except Exception:
        pass
    with orders_lock:
        rec = orders.setdefault(order_id, {})
        rec["status"] = rec.get("status") or "open"
        rec["pkg"] = pkg
        rec["pubg"] = pubg
        rec["wa"] = mask(wa_id)
        rec["amount"] = amount
        rec["ts"] = time.strftime("%H:%M")


def order_status(order_id):
    with orders_lock:
        return (orders.get(order_id) or {}).get("status")


def set_order_status(order_id, status):
    with orders_lock:
        rec = orders.setdefault(order_id, {})
        rec["status"] = status


def state_payload(level=0):
    """The state of record. `level` trims it to fit the panel's 4096 characters."""
    seen_part = seen[-SEEN_PERSIST_MAX:] if level == 0 else (seen[-5:] if level == 1 else [])
    order_msgs_part = list(state.get("admin_order_ids") or [])[-ORDER_MSGS_PERSIST_MAX:]
    if level >= 2:
        order_msgs_part = order_msgs_part[-10:]
    if level >= 3:
        order_msgs_part = order_msgs_part[-5:]
    sessions_part = _pack_wa_sessions() if level < 3 else []
    orders_part = _pack_orders()
    if level >= 3:
        orders_part = {k: orders_part[k] for k in list(orders_part)[-6:]}
    return {
        "v": 1,
        "auto_mode": bool(state.get("auto_mode", True)),
        "bot_enabled": bool(state.get("bot_enabled", True)),
        "maintenance_until": state["maintenance_until"].isoformat()
        if state.get("maintenance_until")
        else None,
        "skipped": sorted(state.get("skipped") or []),
        # The order number counter rides along, so a restart cannot hand the
        # same number to a second order.
        "order_counter": int(counter.get("n", 0)),
        # Recent inbound message ids ride along too, so a message Meta
        # redelivers around a restart is not processed a second time.
        "seen": seen_part,
        # Conversations in progress, so a customer who already sent his proof
        # does not fall back to the menu after a restart.
        "wa_sessions": sessions_part,
        # The order messages the admin chat is holding, so the cleanup that
        # deletes the oldest ones still works after a restart.
        "order_msgs": order_msgs_part,
        # Order status, so a confirm button cannot fire twice - not even across
        # a restart.
        "orders": orders_part,
    }


def state_line(level=0, spoiler=False):
    """Machine-readable line carried inside the pinned panel message.

    Telegram bots cannot read chat history, so after a restart the only message
    the bot can still find is the pinned one. The panel holds the pin, so the
    state rides on it as this single JSON line - never parsed from the wording.
    """
    raw = STATE_PREFIX + " " + json.dumps(state_payload(level), ensure_ascii=False)
    if spoiler:
        # Hidden until tapped: the line has to stay in the message because it is
        # the state of record, but it should not be in his face.
        return "\n\n" + '<span class="tg-spoiler">' + html.escape(raw, quote=False) + "</span>"
    return "\n\n" + raw


def apply_state_payload(d):
    try:
        if "auto_mode" in d:
            state["auto_mode"] = bool(d["auto_mode"])
        if "bot_enabled" in d:
            state["bot_enabled"] = bool(d["bot_enabled"])
        mu = d.get("maintenance_until")
        state["maintenance_until"] = datetime.fromisoformat(mu) if mu else None
        if isinstance(d.get("skipped"), list):
            state["skipped"] = set(d["skipped"])
        if "order_counter" in d:
            # never move the counter backwards: a stale panel must not reuse a number
            counter["n"] = max(int(counter.get("n", 0)), int(d["order_counter"]))
        if isinstance(d.get("seen"), list):
            with seen_lock:
                for mid in d["seen"]:
                    if mid and mid not in seen:
                        seen.append(mid)
                if len(seen) > 500:
                    del seen[:250]
        if isinstance(d.get("wa_sessions"), list):
            _unpack_wa_sessions(d["wa_sessions"])
        if isinstance(d.get("orders"), dict):
            _unpack_orders(d["orders"])
        if isinstance(d.get("order_msgs"), list):
            ids = [int(x) for x in d["order_msgs"] if isinstance(x, int) or str(x).isdigit()]
            merged = list(state.get("admin_order_ids") or [])
            for mid in ids:
                if mid not in merged:
                    merged.append(mid)
            state["admin_order_ids"] = merged[-100:]
        return True
    except Exception as e:
        print("state payload apply failed", e)
        return False


def load_state_from_panel():
    """Recover the switches from the pinned panel after a restart.

    Returns one of:
      "recovered"     - the state line was read and applied
      "no_pin"        - the admin chat has no pinned message (nothing to read)
      "no_state_line" - a pinned message exists but carries no state line
      "error"         - the Telegram call itself failed (worth retrying)
    """
    try:
        chat = _call_with_timeout(bot.get_chat, ADMIN)
        pinned = getattr(chat, "pinned_message", None)
        text = getattr(pinned, "text", None) or getattr(pinned, "caption", None) or ""
    except Exception as e:
        rlog("state recovery: telegram call failed:", repr(e)[:200])
        return "error"
    if not pinned:
        rlog("state recovery: admin chat has no pinned message")
        return "no_pin"
    payload = carrier_decode(text)
    if payload is not None:
        try:
            ok = apply_state_payload(payload)
        except Exception as e:
            rlog("state recovery parse failed:", repr(e)[:200])
            return "no_state_line"
        rlog("state recovered from panel:", ok, state["auto_mode"], state["bot_enabled"], state["maintenance_until"])
        return "recovered"
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith(STATE_PREFIX):
            raw = line[len(STATE_PREFIX):].strip()
            try:
                ok = apply_state_payload(json.loads(raw))
            except Exception as e:
                rlog("state recovery parse failed:", repr(e)[:200])
                return "no_state_line"
            rlog("state recovered from panel:", ok, state["auto_mode"], state["bot_enabled"], state["maintenance_until"])
            return "recovered"
    rlog("state recovery: pinned message carries no state line")
    return "no_state_line"


load_bot_state()


def state_saver():
    while True:
        time.sleep(15)
        try:
            save_bot_state()
        except Exception:
            pass


threading.Thread(target=state_saver, daemon=True).start()

def cleanup_old_orders():
    if len(state["admin_order_ids"]) >= 100:
        to_delete = state["admin_order_ids"][:50]
        state["admin_order_ids"] = state["admin_order_ids"][50:]
        save_order_ids()
        for mid in to_delete:
            try:
                bot.delete_message(ADMIN, mid)
                time.sleep(0.1)
            except:
                pass

def fetch_prayer_times():
    today = date.today()
    if state["prayer_cache_date"] == today and state["prayer_times"]:
        return state["prayer_times"]
    try:
        url = f"https://api.aladhan.com/v1/timings/{today.strftime('%d-%m-%Y')}?latitude={EL_ALAMEIN_LAT}&longitude={EL_ALAMEIN_LNG}&method=5&timezonestring=Africa/Cairo"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            j = json.loads(r.read().decode())
        timings = j["data"]["timings"]
        res = {}
        for k in ["Dhuhr", "Asr", "Maghrib", "Isha"]:
            hh, mm = timings[k].split(":")[:2]
            dt = datetime(today.year, today.month, today.day, int(hh), int(mm), tzinfo=CAIRO_TZ)
            res[k] = dt
        state["prayer_times"] = res
        state["prayer_cache_date"] = today
        state["skipped"] = {s for s in state["skipped"] if s.startswith(str(today))}
        return res
    except Exception as e:
        print("prayer fetch error", e)
        res = {}
        fallback = {"Dhuhr": (12, 45), "Asr": (15, 55), "Maghrib": (18, 15), "Isha": (19, 40)}
        for k, (h, m) in fallback.items():
            res[k] = datetime(today.year, today.month, today.day, h, m, tzinfo=CAIRO_TZ)
        state["prayer_times"] = res
        state["prayer_cache_date"] = today
        return res

def now_cairo():
    return datetime.now(CAIRO_TZ)

def get_closure_status():
    now = now_cairo()
    if not state["bot_enabled"]:
        return True, "manual", None, None
    if not state["auto_mode"]:
        if state["maintenance_until"] and now < state["maintenance_until"]:
            left = int((state["maintenance_until"] - now).total_seconds())
            return True, "maintenance", left, None
        return False, None, None, None
    if state["maintenance_until"] and now < state["maintenance_until"]:
        left = int((state["maintenance_until"] - now).total_seconds())
        return True, "maintenance", left, None
    if now.hour < 9:
        open_time = now.replace(hour=9, minute=0, second=0, microsecond=0)
        left = int((open_time - now).total_seconds())
        return True, "night", left, None
    if now.hour >= 23:
        open_time = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        left = int((open_time - now).total_seconds())
        return True, "night", left, None
    prayers = fetch_prayer_times()
    for k, pt in prayers.items():
        end = pt + timedelta(minutes=20)
        if pt <= now < end:
            key = f"{now.date()}_{k}"
            if key in state["skipped"]:
                continue
            left = int((end - now).total_seconds())
            return True, "prayer", left, k
    return False, None, None, None

def fmt_left(sec):
    if sec is None:
        return ""
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h} ساعة و {m:02d} دقيقة"
    return f"{m:02d}:{s:02d} دقيقة"

WA_CONFIRM_ID = os.environ.get("WA_CONFIRM_ID", "1").strip().lower() not in ("0", "false", "no")
WA_CHECK_AMOUNT = os.environ.get("WA_CHECK_AMOUNT", "1").strip().lower() not in ("0", "false", "no")
# Read the amount and the package off the transfer screenshot itself. Needs
# Tesseract in the image, so it is off unless the service has it.
WA_RECEIPT_OCR = os.environ.get("WA_RECEIPT_OCR", "0").strip().lower() not in ("0", "false", "no")


def customer_closed_text():
    closed, reason, left, prayer = get_closure_status()
    t = "مرحبًا بك في TAHAWY STORE\n\n"
    t += "هام: علمًا أن مواعيد العمل الرسمية من الساعة 9 صباحًا حتى الساعة 11 مساءً\n\n"
    t += "نعتذر، جارٍ العمل على التطوير لتقديم خدمة أفضل لك\n"
    if left is not None:
        if reason == "night":
            t += f"\n⏳ باقي على فتح المتجر: {fmt_left(left)}\n"
        elif reason == "prayer":
            t += f"\n⏳ باقي من وقت التوقف: {fmt_left(left)}\n"
        else:
            t += f"\n⏳ المتبقي من وقت التوقف: {fmt_left(left)}\n"
    t += "\nيرجى المحاولة مرة أخرى بعد قليل."
    return t

def send_closed_to_customer(cid):
    m = types.InlineKeyboardMarkup()
    m.add(types.InlineKeyboardButton("🛟 التواصل مع الدعم", url=f"https://wa.me/20{MYNUM}"))
    m.add(types.InlineKeyboardButton("🔄 المحاولة مرة أخرى", callback_data="main"))
    try:
        bot.send_message(cid, customer_closed_text(), reply_markup=m)
    except:
        pass

def is_customer_blocked(uid):
    if uid == ADMIN:
        return False
    closed, _, _, _ = get_closure_status()
    return closed

def admin_status_line():
    closed, reason, left, prayer = get_closure_status()
    if not state["bot_enabled"]:
        return "🔴 حالة البوت: متوقف نهائي"
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        return f"🟡 حالة البوت: صيانة\n⏳ المتبقي: {fmt_left(left)}"
    if closed and reason in ["prayer", "night"]:
        if reason == "prayer":
            return f"🔴 حالة البوت: متوقف مؤقتًا\n⏳ المتبقي: {fmt_left(left)}"
        return f"🔴 حالة البوت: متوقف مؤقتًا - خارج مواعيد العمل\n⏳ باقي على الفتح: {fmt_left(left)}"
    if not state["auto_mode"]:
        return "🟣 حالة البوت: يدوي - يعمل 24 ساعة"
    return "🟢 حالة البوت: يعمل تلقائي"

def admin_panel_markup():
    m = types.InlineKeyboardMarkup()
    closed, reason, left, prayer = get_closure_status()
    if closed and reason == "prayer":
        m.add(types.InlineKeyboardButton("🔓 تخطي التوقف للصلاة", callback_data="adm_skip_prayer"))
    m.add(types.InlineKeyboardButton("🟢 تفعيل الوضع الاوتوماتيكي", callback_data="adm_auto_on"))
    m.add(types.InlineKeyboardButton("🟣 إيقاف الوضع الاوتوماتيكي", callback_data="adm_auto_off"))
    m.add(types.InlineKeyboardButton("🟡 20 دقيقة صيانة", callback_data="adm_maintenance_20"))
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        left2 = int((state["maintenance_until"] - now_cairo()).total_seconds())
        white_text = f"⚪ الحالة والوقت المتبقي للصيانة: {fmt_left(left2)}"
    elif closed and reason == "prayer":
        white_text = f"⚪ باقي من توقف الصلاة: {fmt_left(left)}"
    elif closed and reason == "night":
        white_text = f"⚪ باقي على فتح المتجر: {fmt_left(left)}"
    elif not state["bot_enabled"]:
        white_text = "⚪ حالة البوت: متوقف نهائي"
    elif not state["auto_mode"]:
        white_text = "⚪ حالة البوت: يدوي - شغال 24 ساعة"
    else:
        white_text = "⚪ حالة البوت: شغال تلقائي"
    m.add(types.InlineKeyboardButton(white_text, callback_data="adm_maintenance_left"))
    m.add(types.InlineKeyboardButton("🔴 إيقاف البوت نهائي", callback_data="adm_bot_off"))
    return m

PANEL_LOCK = threading.RLock()


def send_admin_panel(text_prefix="لوحة تحكم البوت"):
    # The panel is the state of record and it is written from the Telegram
    # thread and from Flask request threads. Without this lock two redraws can
    # delete each other's message and leave two panels, or none.
    with PANEL_LOCK:
        return _send_admin_panel_locked(text_prefix)


PANEL_MAX = 3800  # Telegram's hard limit is 4096; leave room for the markup


def panel_face_line():
    """The one line a partner sees. Plain Arabic, the way he would say it."""
    closed, reason, left, prayer = get_closure_status()
    if not state["bot_enabled"]:
        return "🔴 المتجر متوقف"
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        return "🔧 صيانة — باقي " + fmt_left(left)
    if closed and reason == "prayer":
        return "🕌 متوقف مؤقتًا للصلاة — باقي " + fmt_left(left)
    if closed and reason == "night":
        return "🌙 المتجر مقفول — يفتح بعد " + fmt_left(left)
    if not state["auto_mode"]:
        return "🟣 المتجر شغال — يدوي"
    return "🟢 المتجر شغال"


# The panel has to read as one plain line, but after a restart the pinned
# message is the only thing a bot can read back. So the state of record rides on
# that same line as zero-width characters: nothing to look at in the chat, and
# exact on the wire. Three carrier characters hold one base64 character.
CARRIER_CHARS = ("\u200b", "\u200c", "\u200d", "\u2060")
PANEL_CHAR_BUDGET = 3900  # Telegram's hard limit is 4096


def pack_state(payload):
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")


B64_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def carrier_encode(text):
    """Base64 text as invisible characters: three carrier chars per symbol."""
    out = []
    for ch in text:
        v = B64_ALPHABET.index(ch)
        out.append(CARRIER_CHARS[(v >> 4) & 3])
        out.append(CARRIER_CHARS[(v >> 2) & 3])
        out.append(CARRIER_CHARS[v & 3])
    return "".join(out)


def carrier_decode(blob):
    vals = [CARRIER_CHARS.index(ch) for ch in (blob or "") if ch in CARRIER_CHARS]
    if not vals or len(vals) % 3:
        return None
    chars = []
    for i in range(0, len(vals), 3):
        chars.append(B64_ALPHABET[(vals[i] << 4) | (vals[i + 1] << 2) | vals[i + 2]])
    try:
        s = "".join(chars)
        raw = zlib.decompress(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)))
        payload = json.loads(raw.decode())
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def min_state_payload():
    """Only the switches: the floor when even the trimmed state will not fit."""
    return {
        "v": 1,
        "auto_mode": bool(state.get("auto_mode", True)),
        "bot_enabled": bool(state.get("bot_enabled", True)),
        "maintenance_until": state["maintenance_until"].isoformat()
        if state.get("maintenance_until")
        else None,
        "skipped": sorted(state.get("skipped") or []),
    }


def _compose_panel(text_prefix, level):
    # One line, exactly: the status a partner reads. Nothing else is visible.
    return html.escape(panel_face_line(), quote=False) + carrier_encode(pack_state(state_payload(level)))


def _send_admin_panel_locked(text_prefix="لوحة تحكم البوت", visible_state=False):
    # Snapshot before the send: the old panels are deleted only after the new
    # one exists and is pinned, so a failed send can never leave none behind.
    old_ids = _panel_ids_snapshot()
    cleanup_panels()
    face = html.escape(panel_face_line(), quote=False)
    verify = True
    if visible_state:
        # Only if Telegram ever strips the invisible carrier: a plain, bounded
        # state line under the status line keeps restarts working.
        text = face + "\n\n" + state_line(3)
        verify = False
    else:
        text = None
        for level in (0, 1, 2, 3):
            candidate = _compose_panel(text_prefix, level)
            if len(candidate) <= PANEL_CHAR_BUDGET:
                text = candidate
                break
        if text is None:
            # Even the trimmed state is too big. Keep the status line and carry
            # only the switches: the panel must never approach Telegram's 4096
            # limit, because a panel that cannot be sent is a silent outage.
            text = face + carrier_encode(pack_state(min_state_payload()))
            log("panel over budget, carrying the switches only", len(text))
    try:
        msg = bot.send_message(ADMIN, text, reply_markup=admin_panel_markup(), parse_mode="HTML")
    except Exception as e:
        print("panel send failed", e)
        try:
            # No parse mode: the carrier needs no markup, only the text.
            msg = bot.send_message(ADMIN, face + carrier_encode(pack_state(state_payload(3))),
                                   reply_markup=admin_panel_markup())
            log("panel fell back to plain text after a send failure")
        except Exception as e2:
            log("PANEL WRITE FAILED - state of record not persisted", repr(e2)[:120])
            return False
    remember_panel_id(msg.message_id)
    try:
        bot.pin_chat_message(ADMIN, msg.message_id, disable_notification=True)
    except Exception as e:
        print("panel pin failed", e)
    if verify:
        # Telegram stores text verbatim, but the panel is the state of record:
        # read the pinned message back and confirm the carrier is really there.
        pinned_now = None
        for attempt in (0, 1):
            try:
                chat = _call_with_timeout(bot.get_chat, ADMIN)
                pinned_now = getattr(chat, "pinned_message", None)
            except Exception as e:
                print("panel carrier check failed", mask_text(e, 120))
                break
            if getattr(pinned_now, "message_id", None) == msg.message_id:
                break
            time.sleep(0.4)
        if getattr(pinned_now, "message_id", None) == msg.message_id:
            got = carrier_decode(getattr(pinned_now, "text", "") or "")
            if got is None:
                log("panel carrier NOT preserved by telegram - falling back to a visible state line")
                return _send_admin_panel_locked(text_prefix, visible_state=True)
            log("panel carrier verified from telegram:", len(got.get("orders") or {}), "orders",
                len(got.get("wa_sessions") or []), "sessions")
        elif pinned_now is not None:
            log("panel carrier check skipped: pin not surfaced yet", getattr(pinned_now, "message_id", None))
    for mid in old_ids:
        if mid == msg.message_id:
            continue
        try:
            _call_with_timeout(bot.delete_message, ADMIN, mid)
        except Exception as e:
            print("old panel delete failed", mid, mask_text(e, 120))
    state["panel_ids"] = [msg.message_id]
    state["panel_msg_id"] = msg.message_id
    save_panel_ids()
    # One line per redraw, flushed: the panel is the state of record, so a
    # redraw must be visible from outside the admin chat.
    print("panel redrawn:", (text_prefix or "").split("\n")[0][:60], "msg", msg.message_id, flush=True)
    return True


def btn(txt, cb):
    return types.InlineKeyboardButton(txt, callback_data=cb)


PANEL_BUTTON = "📋 لوحة التحكم"
PANEL_BUTTON_OLD = "📋 اللوحة"  # retired label: draws nothing, from anyone


def admin_reply_keyboard():
    """The panel button the partners can tap. Admin chat only, never a customer."""
    try:
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    except TypeError:
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(types.KeyboardButton(PANEL_BUTTON))
    return kb


def send_admin_keyboard():
    try:
        bot.send_message(ADMIN, "📋 زر اللوحة تحت في أي وقت", reply_markup=admin_reply_keyboard())
        return True
    except Exception as e:
        print("admin keyboard failed", mask_text(e, 120))
        return False


def register_commands():
    """Put /panel and /admin in Telegram's own command menu."""
    try:
        bot.set_my_commands([
            types.BotCommand("panel", "لوحة التحكم"),
            types.BotCommand("admin", "لوحة التحكم"),
        ])
        return True
    except Exception as e:
        print("setMyCommands failed", mask_text(e, 120))
        return False

def show_pkgs(cid):
    m = types.InlineKeyboardMarkup()
    m.row_width = 2
    m.add(btn("🎮 30UC - 40ج", "pkg_30UC"), btn("🎮 60UC - 55ج", "pkg_60UC"))
    m.add(btn("🔥 325UC - 280ج", "pkg_325UC"), btn("💎 660UC - 570ج", "pkg_660UC"))
    m.add(btn("👑 1800UC - 1425ج", "pkg_1800UC"))
    t = "مرحبًا بك في TAHAWY STORE\n\nهام: علمًا أن مواعيد العمل الرسمية من الساعة 9 صباحًا حتى الساعة 11 مساءً\n\nشحن سريع وآمن وبسعر مناسب لك\n\nاختر الباقة:"
    try:
        bot.send_photo(cid, PHOTO_URL, caption=t, reply_markup=m)
    except:
        bot.send_message(cid, t, reply_markup=m)

def show_payment_instructions(uid):
    d = data[uid]
    pkg = d["pkg"]
    if d["method"] == "cash":
        amt = str(CASH[pkg])
        t = f"💸 حول {amt} جنيه\n💳 محفظة: {WALLET}\n\nابعت اسكرين التحويل والرقم اللي حولت منه 👇"
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        bot.send_message(uid, t, reply_markup=m2)
    else:
        amt = USDT[pkg]
        t1 = f"💸 حول {amt} USDT\n🟡 Binance: {BINANCE}"
        bot.send_message(uid, t1)
        t2 = "امشي على الخطوات في الصورة دي 👇\n1- دوس Pay\n2- دوس إرسال\n3- اختار إرسال إلى مستخدم Binance\n4- اكتب الـ ID ده: 570980785\nمتحولش على عنوان ولا شبكة، بالـ ID بس\n\n📸 ابعت اسكرين التحويل 👇"
        try:
            bot.send_photo(uid, BINANCE_PHOTO_URL, caption=t2)
        except:
            bot.send_message(uid, t2)
    d["step"] = "transfer"

@bot.message_handler(commands=['start'])
def start(m):
    uid = m.from_user.id
    if uid == ADMIN:
        send_admin_panel("لوحة تحكم البوت")
        return
    if is_customer_blocked(uid):
        send_closed_to_customer(m.chat.id)
        return
    data[uid] = {}
    data[uid]["name"] = m.from_user.first_name
    data[uid]["user"] = m.from_user.username
    show_pkgs(m.chat.id)

@bot.message_handler(commands=['admin', 'panel'])
def admin_cmd(m):
    if m.from_user.id != ADMIN:
        return
    send_admin_panel("لوحة تحكم البوت")

@bot.message_handler(commands=['order'])
def order_cmd(m):
    """Admin-only: what does the shop know about WA-0012?"""
    if m.from_user.id != ADMIN:
        return
    parts = (m.text or "").split()
    if len(parts) < 2:
        bot.send_message(ADMIN, "اكتب رقم الطلب: /order WA-0012")
        return
    oid = parts[1].strip().upper()
    with orders_lock:
        rec = dict(orders.get(oid) or {})
    if not rec:
        bot.send_message(ADMIN, "مفيش طلب بالرقم " + oid + " في السجل (بنسجل آخر " + str(ORDERS_PERSIST_MAX) + " طلب).")
        return
    label = {"open": "مفتوح ⏳", "ok": "تم الشحن ✅", "no": "مرفوض ❌"}.get(rec.get("status"), "غير معروف")
    bot.send_message(
        ADMIN,
        "🧾 " + oid + " — " + label + "\n"
        "🎮 الباقة: " + str(rec.get("pkg") or "-") + "\n"
        "💰 السعر: " + str(rec.get("amount") if rec.get("amount") is not None else "-") + " جنيه\n"
        "🔢 ID اللاعب: " + str(rec.get("pubg") or "-") + "\n"
        "📱 العميل: " + str(rec.get("wa") or "-") + "\n"
        "🕒 وقت الطلب: " + str(rec.get("ts") or "-"),
    )


@bot.message_handler(commands=['disk'])
def disk_cmd(m):
    if m.from_user.id != ADMIN:
        return
    size = get_my_size()
    kb = size / 1024
    mb = kb / 1024
    bot.send_message(ADMIN, f"💾 مساحتك انت:\n\nحجم ملفات البوت بتاعك: {kb:.1f} KB\nيعني حوالي {mb:.2f} MB\n\n📦 عدد الطلبات المتسجلة دلوقتي: {len(state['admin_order_ids'])} / 100")
    send_admin_panel("لوحة تحكم البوت")

@bot.message_handler(commands=['reply'])
def do_reply(m):
    if m.from_user.id != ADMIN:
        return
    parts = m.text.split(" ", 2)
    if len(parts) < 3:
        return
    try:
        u = int(parts[1])
        msg = parts[2]
        if msg.startswith("_"): msg = msg[1:]
        if msg.startswith(" "): msg = msg[1:]
        bot.send_message(u, msg)
        send_admin_panel("تم الرد ✅")
    except:
        send_admin_panel("الايدي غلط ❌")

@bot.callback_query_handler(func=lambda c: True)
def all_cb(c):
    uid = c.from_user.id
    d = c.data
    cid = c.message.chat.id
    bot.answer_callback_query(c.id)
    if d.startswith("adm_"):
        if uid != ADMIN:
            return
        if d == "adm_skip_prayer":
            closed, reason, left, prayer = get_closure_status()
            if closed and reason == "prayer" and prayer:
                state["skipped"].add(f"{now_cairo().date()}_{prayer}")
                send_admin_panel(f"تم تخطي التوقف للصلاة ({PRAYER_NAMES_AR.get(prayer, prayer)})")
            else:
                send_admin_panel("لا يوجد توقف صلاة حاليًا.")
            return
        if d == "adm_maintenance_20":
            state["bot_enabled"] = True
            state["maintenance_until"] = now_cairo() + timedelta(minutes=20)
            send_admin_panel("تم تفعيل الصيانة لمدة 20 دقيقة.")
            return
        if d == "adm_maintenance_left":
            closed, reason, left, prayer = get_closure_status()
            if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
                left2 = int((state["maintenance_until"] - now_cairo()).total_seconds())
                send_admin_panel(f"🟡 الوضع الحالي: صيانة\n⏳ الوقت المتبقي للصيانة: {fmt_left(left2)}")
            elif closed and reason == "prayer":
                send_admin_panel(f"🔴 الوضع الحالي: متوقف مؤقتًا - توقف صلاة {PRAYER_NAMES_AR.get(prayer, '')}\n⏳ باقي من وقت التوقف: {fmt_left(left)}")
            elif closed and reason == "night":
                send_admin_panel(f"🔴 الوضع الحالي: متوقف مؤقتًا - خارج مواعيد العمل\n⏳ باقي على فتح المتجر: {fmt_left(left)}")
            elif not state["bot_enabled"]:
                send_admin_panel("🔴 الوضع الحالي: البوت متوقف نهائي")
            elif not state["auto_mode"]:
                send_admin_panel("🟣 الوضع الحالي: يدوي - البوت شغال 24 ساعة ومفيش أي عطل")
            else:
                send_admin_panel("🟢 الوضع الحالي: تلقائي - البوت شغال ومفيش أي عطل ✅")
            return
        if d == "adm_auto_on":
            state["auto_mode"] = True
            state["bot_enabled"] = True
            state["maintenance_until"] = None
            send_admin_panel("تم تفعيل الوضع الاوتوماتيكي 🟢")
            return
        if d == "adm_auto_off":
            state["auto_mode"] = False
            state["bot_enabled"] = True
            state["maintenance_until"] = None
            send_admin_panel("تم إيقاف الوضع الاوتوماتيكي 🟣 - يعمل 24 ساعة")
            return
        if d == "adm_bot_on":
            state["bot_enabled"] = True
            state["auto_mode"] = False
            state["maintenance_until"] = None
            send_admin_panel("تم تشغيل البوت يدوي 🟣 - يعمل 24 ساعة")
            return
        if d == "adm_bot_off":
            state["bot_enabled"] = False
            state["maintenance_until"] = None
            send_admin_panel("تم إيقاف البوت نهائي 🔴")
            return
    if d.startswith("wa:"):
        if uid != ADMIN:
            return
        parts = d.split(":")
        if len(parts) >= 4:
            action, order_id, wa_id = parts[1], parts[2], parts[3]
            log("wa callback", action, order_id, mask(wa_id))
            if action == "seen":
                clear_pending_order(order_id)
                bot.send_message(ADMIN, f"👀 تمام — وقفت تنبيهات {order_id}. الطلب لسه مستني قرارك.")
                try:
                    bot.edit_message_reply_markup(ADMIN, c.message.message_id, reply_markup=None)
                except Exception:
                    pass
                return
            current = order_status(order_id)
            if current in ("ok", "no"):
                # Already settled: a second press, or a redelivered callback,
                # must not congratulate the customer twice.
                log("wa callback ignored, order already closed", order_id, current)
                try:
                    bot.edit_message_reply_markup(ADMIN, c.message.message_id, reply_markup=None)
                except Exception:
                    pass
                return
            if action == "ok":
                set_order_status(order_id, "ok")
                clear_pending_order(order_id)
                send_buttons(wa_id, CONFIRM_TEXT)
                bot.send_message(ADMIN, f"✅ تم الشحن — {order_id}")
                # Every order transition redraws the panel, so the pinned panel
                # never shows a state older than the last action.
                send_admin_panel(f"✅ تم تأكيد طلب واتساب — {order_id}")
            elif action == "no":
                set_order_status(order_id, "no")
                clear_pending_order(order_id)
                send_buttons(wa_id, REJECT_TEXT)
                bot.send_message(ADMIN, f"❌ تم الرفض — {order_id}")
                send_admin_panel(f"❌ تم رفض طلب واتساب — {order_id}")
            try:
                bot.edit_message_reply_markup(ADMIN, c.message.message_id, reply_markup=None)
            except Exception as e:
                print("wa callback edit failed", e)
        return
    if uid != ADMIN and is_customer_blocked(uid):
        if d == "main":
            send_closed_to_customer(cid)
            return
        send_closed_to_customer(cid)
        return
    if d == "main":
        show_pkgs(cid)
        return
    if d.startswith("admin_solved_"):
        if uid != ADMIN: return
        u = int(d[13:])
        if u in data: data[u]["step"] = "closed"
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🔄 معاملة اخري", "again"))
        m2.add(btn("🛟 للشكوى والدعم", "support"))
        bot.send_message(u, "تم حل مشكلتك ✅ شكرا ليك 🙏", reply_markup=m2)
        send_admin_panel("تم ارسال تم حل المشكلة للزبون ✅")
        return
    if d.startswith("admin_end_"):
        if uid != ADMIN: return
        u = int(d[10:])
        if u in data: data[u]["step"] = "closed"
        send_admin_panel("تم انهاء المحادثة بصمت 🔒")
        return
    if d.startswith("admin_reply_"):
        if uid != ADMIN: return
        u = int(d[12:])
        data[ADMIN] = {}
        data[ADMIN]["step"] = "admin_reply"
        data[ADMIN]["reply_to"] = u
        bot.send_message(ADMIN, "✍️ اكتب ردك للزبون")
        return
    if d == "more_support":
        data[uid]["step"] = "support"
        bot.send_message(cid, "🛟 اكتب الشكوى الجديدة 🛟")
        return
    if d.startswith("pkg_"):
        pkg = d[4:]
        data[uid] = {}
        data[uid]["pkg"] = pkg
        data[uid]["name"] = c.from_user.first_name
        data[uid]["user"] = c.from_user.username
        m = types.InlineKeyboardMarkup()
        m.add(btn("💳 محفظة كاش", "pay_cash"))
        m.add(btn("🟡 Binance", "pay_binance"))
        t = "✅ اختارت " + pkg + " 🎮\n🔥 TAHAWY STORE 🔥\n👇 اختار طريقة الدفع 👇"
        try: bot.send_photo(cid, PHOTO_URL, caption=t, reply_markup=m)
        except: bot.send_message(cid, t, reply_markup=m)
        return
    if d == "pay_cash":
        data[uid]["method"] = "cash"
        bot.send_message(cid, "💳 محفظة كاش 💳\n🎮 30UC ب 40 جنيه\n🎮 60UC ب 55 جنيه\n🔥 325UC ب 280 جنيه\n💎 660UC ب 570 جنيه\n👑 1800UC ب 1425 جنيه\n")
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        try:
            bot.send_photo(cid, ID_PHOTO_URL, caption="اكتب ID الخاص بيك", reply_markup=m2)
        except:
            bot.send_message(cid, "اكتب ID الخاص بيك", reply_markup=m2)
        data[uid]["step"] = "id"
        return
    if d == "pay_binance":
        data[uid]["method"] = "binance"
        bot.send_message(cid, "🟡 Binance 🟡\n🎮 30UC = 0.70 USDT\n🎮 60UC = 1 USDT\n🔥 325UC = 5 USDT\n💎 660UC = 10.1 USDT\n👑 1800UC = 25.3 USDT\n")
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        try:
            bot.send_photo(cid, ID_PHOTO_URL, caption="اكتب ID الخاص بيك", reply_markup=m2)
        except:
            bot.send_message(cid, "اكتب ID الخاص بيك", reply_markup=m2)
        data[uid]["step"] = "id"
        return
    if d.startswith("confirm_"):
        u = int(d[8:])
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🔄 معاملة اخري", "again"))
        m2.add(btn("🛟 للشكوى والدعم", "support"))
        bot.send_message(u, "🎉🎊 مبروووك تم الشحن 🎉🎊\n🥳🥳🥳🥳🥳🥳\n🎮🎈🎆✨🔥💎👑\nشكرا لانتظارك 🙏❤️\nنتمنا تزورنا تاني 🥰\nلمتابعة الخصومات والعروض 🎁🎁", reply_markup=m2)
        if u in data: del data[u]
        send_admin_panel("✅ تم إتمام المعاملة بنجاح")
        return
    if d.startswith("reject_"):
        u = int(d[7:])
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🔄 معاملة اخري", "again"))
        m2.add(btn("🛟 للشكوى والدعم", "support"))
        bot.send_message(u, "❌ تم الرفض 😔 تواصل مع الدعم 🛟", reply_markup=m2)
        if u in data: del data[u]
        send_admin_panel("تم رفض المعاملة")
        return
    if d == "again":
        show_pkgs(cid)
        return
    if d == "support":
        data[uid] = {}
        data[uid]["name"] = c.from_user.first_name
        data[uid]["user"] = c.from_user.username
        data[uid]["step"] = "support"
        t = "🛟 اكتب شكوتك 🛟\n📱 او كلمنا واتساب: " + MYNUM
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        bot.send_message(cid, t, reply_markup=m2)
        return
    if d == "edit_number":
        data[uid]["step"] = "sender"
        bot.send_message(cid, "📱 اكتب الرقم الصح اللي حولت منو:")
        return
    if d == "done_number":
        send_admin(uid)
        return

@bot.message_handler(content_types=['text'])
def txt_h(m):
    uid = m.from_user.id
    text_now = (m.text or "").strip()
    if text_now in (PANEL_BUTTON, PANEL_BUTTON_OLD):
        # A partner taps the current label; a customer who sends either label
        # gets silence, and the retired label draws nothing even for the admin.
        if uid == ADMIN and text_now == PANEL_BUTTON:
            send_admin_panel("لوحة تحكم البوت")
        return
    if uid == ADMIN:
        if uid in data and data[uid].get("step") == "admin_reply":
            u2 = data[uid].get("reply_to")
            bot.send_message(u2, "💬 رد الدعم: " + m.text)
            data[uid] = {}
            send_admin_panel("تم الرد ✅")
            return
        if m.reply_to_message:
            orig = m.reply_to_message.text or ""
            if "الايدي:" in orig:
                try:
                    part = orig.split("الايدي:")[1]
                    u2 = int(part.split("\n")[0].strip())
                    bot.send_message(u2, "💬 رد الدعم: " + m.text)
                    send_admin_panel("تم الرد ✅")
                    return
                except: pass
        return
    if uid not in data:
        if is_customer_blocked(uid):
            send_closed_to_customer(m.chat.id)
            return
        return
    if data[uid].get("step") in ["id", "profile", "transfer", "sender", "confirm_number", "wait"]:
        pass
    elif is_customer_blocked(uid):
        send_closed_to_customer(m.chat.id)
        return
    if m.text.startswith("/"): return
    st = data[uid].get("step")
    if st == "closed":
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🛟 لمزيد من الشكاوي", "more_support"))
        m2.add(btn("🔄 معاملة اخري", "again"))
        bot.send_message(m.chat.id, "اختر من القائمة 👇👇", reply_markup=m2)
        return
    if st == "id":
        data[uid]["pubg"] = m.text
        show_payment_instructions(uid)
        return
    if st == "sender":
        data[uid]["sender"] = m.text
        data[uid]["step"] = "confirm_number"
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("✏️ تعديل الرقم", "edit_number"))
        m2.add(btn("✅ تم", "done_number"))
        bot.send_message(m.chat.id, f"📱 الرقم اللي كتبته: {m.text}\nلو صح دوس تم، لو غلط دوس تعديل 👇", reply_markup=m2)
        return
    if st == "transfer":
        if data[uid].get("trans"):
            data[uid]["sender"] = m.text
            send_admin(uid)
            return
        data[uid]["sender"] = m.text
        bot.send_message(m.chat.id, "تمام ✅\nدلوقتي ابعت اسكرين التحويل 👇")
        return
    if st == "support":
        nm = data[uid].get("name", "-")
        un = data[uid].get("user", "-")
        t = "🛟 شكوى جديدة 🛟\n👤 الاسم: " + str(nm) + "\n🆔 اليوزر: @" + str(un) + "\n🔢 الايدي: " + str(uid) + "\n📱 رقمي: " + MYNUM + "\n💬 الشكوى: " + m.text
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("✍️ رد", "admin_reply_" + str(uid)))
        m2.add(btn("✅ تم حل المشكلة", "admin_solved_" + str(uid)))
        m2.add(btn("🔒 انهاء المحادثة", "admin_end_" + str(uid)))
        bot.send_message(ADMIN, t, reply_markup=m2)
        # مفيش رسالة /reply ولا اكتب ردك هنا - اللوحة هي اخر رسالة
        m3 = types.InlineKeyboardMarkup()
        m3.add(btn("🛟 لمزيد من الشكاوي", "more_support"))
        m3.add(btn("🔄 معاملة اخري", "again"))
        bot.send_message(m.chat.id, "✅ تم الاستلام ✅\nاختر من القائمة 👇👇", reply_markup=m3)
        data[uid]["step"] = "closed"
        # اللوحة اخر رسالة عند الادمن بعد الشكوى
        send_admin_panel("لوحة تحكم البوت")
        return

@bot.message_handler(content_types=['photo'])
def ph_h(m):
    uid = m.from_user.id
    if uid not in data: return
    st = data[uid].get("step")
    d = data[uid]
    if st == "id":
        d["prof"] = m.photo[-1].file_id
        d["pubg"] = (m.caption or "").strip() or "سكرين - شوف الصورة"
        show_payment_instructions(uid)
        return
    if st == "transfer":
        d["trans"] = m.photo[-1].file_id
        cap = (m.caption or "").strip()
        if d["method"] == "binance":
            send_admin(uid)
            return
        if cap:
            d["sender"] = cap
            send_admin(uid)
            return
        if d.get("sender"):
            send_admin(uid)
            return
        d["step"] = "sender"
        bot.send_message(m.chat.id, "تمام ✅ وصل الاسكرين\nدلوقتي اكتب الرقم اللي حولت منو 📱")
        return

def send_admin(uid):
    d = data[uid]
    un = d.get("user")
    un_txt = "مفيش يوزر" if un is None or str(un) == "None" else "@" + str(un)
    cap = "🆕 طلب جديد 🆕\n"
    cap += "🎮 الباقة: " + d["pkg"] + "\n"
    cap += "👤 الاسم: " + str(d.get("name", "-")) + "\n"
    cap += "🆔 اليوزر: " + un_txt + "\n"
    cap += "🔢 ID: " + str(d.get("pubg", "-")) + "\n"
    cap += "💳 الدفع: " + d["method"] + "\n"
    if d["method"] == "cash":
        cap += "📱 الرقم اللي حول منو: " + str(d.get("sender", "-")) + "\n"
    m = types.InlineKeyboardMarkup()
    m.add(btn("✅ نعم تم الشحن", "confirm_" + str(uid)))
    m.add(btn("❌ رفض", "reject_" + str(uid)))
    if d.get("prof"):
        try:
            msg1 = bot.send_photo(ADMIN, d["prof"], caption="📸 بروفايل / ID")
            state["admin_order_ids"].append(msg1.message_id)
        except: pass
    try:
        msg2 = bot.send_photo(ADMIN, d["trans"], caption=cap, reply_markup=m)
        state["admin_order_ids"].append(msg2.message_id)
    except:
        try:
            msg2 = bot.send_message(ADMIN, cap, reply_markup=m)
            state["admin_order_ids"].append(msg2.message_id)
        except: pass
    save_order_ids()
    cleanup_old_orders()
    m2 = types.InlineKeyboardMarkup()
    m2.add(btn("🔄 معاملة اخري", "again"))
    m2.add(btn("🛟 للشكوى والدعم", "support"))
    bot.send_message(uid, "⏳ تم استلام طلبك وجاري مراجعة البيانات 🔍", reply_markup=m2)
    bot.send_message(uid, "⏱️ الوقت المقدر من 1 الي 10 دقائق كحد اقصي ⏰")
    d["step"] = "wait"
    send_admin_panel("لوحة تحكم البوت")

def run_bot():
    register_commands()
    while True:
        try:
            bot.infinity_polling()
        except Exception as e:
            print("retry", e)
            time.sleep(5)


# ============================================================ WhatsApp channel
# Everything below is the WhatsApp Cloud API bot, merged into the same process
# so one panel, one maintenance state and one admin chat drive both channels.

import hmac
import hashlib
import uuid
import requests
import subprocess

try:
    import receipt_ocr
except Exception as _ocr_err:  # noqa: BLE001 - the native runtime has no tesseract
    receipt_ocr = None
    print("receipt_ocr unavailable:", repr(_ocr_err)[:120], flush=True)
WA_TOKEN = os.environ.get("WHATSAPP_TOKEN", "").strip()
WA_PHONE_ID = os.environ.get("PHONE_NUMBER_ID", "").strip()
WA_VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "tahawy-verify-2026").strip()
WA_APP_SECRET = os.environ.get("APP_SECRET", "").strip()
WA_WALLET = os.environ.get("WALLET_NUMBER", "01210111960").strip()

GRAPH = "https://graph.facebook.com/v21.0"
STORE = "TAHAWY STORE"

WA_CASH = [
    ("30UC", 40),
    ("60UC", 55),
    ("325UC", 280),
    ("660UC", 570),
    ("1800UC", 1425),
]
PRICE = dict(WA_CASH)

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

wa_state = {}
wa_state_lock = threading.Lock()
seen = []
seen_lock = threading.Lock()
counter = {"n": 0}
counter_lock = threading.Lock()
if "_PENDING_COUNTER" in globals():
    counter["n"] = int(globals().pop("_PENDING_COUNTER"))
wa_orders = {}


# ---- repeat alerts for an order nobody has acknowledged -------------------
# Free version of the paid SMS idea: the same alert again every minute until he
# presses "شفت", capped, and it carries how long the order has been waiting.
WA_REMIND_SECONDS = int(os.environ.get("WA_REMIND_SECONDS", "60") or 60)
WA_REMIND_MAX = int(os.environ.get("WA_REMIND_MAX", "10") or 10)

pending_orders = {}
pending_lock = threading.Lock()


def register_pending_order(order_id, wa_id):
    with pending_lock:
        now = time.time()
        pending_orders[order_id] = {"wa_id": wa_id, "since": now, "last": now,
                                    "sent": 0, "done": False}


def clear_pending_order(order_id):
    with pending_lock:
        pending_orders.pop(order_id, None)


def order_wait_text(sec):
    sec = max(0, int(sec))
    m = sec // 60
    if m < 1:
        return "أقل من دقيقة"
    if m == 1:
        return "دقيقة"
    if m < 60:
        return f"{m} دقيقة"
    return f"{m // 60} ساعة و {m % 60} دقيقة"


def send_order_reminder(order_id, rec, waited, last):
    info = wa_orders.get(order_id) or {}
    head = "🔔 آخر تنبيه" if last else "⏰ تنبيه"
    body = (
        f"{head} — الطلب {order_id} لسه مستني تأكيدك\n"
        f"⏱️ فات {order_wait_text(waited)} من أول ما وصل\n"
        f"🎮 {info.get('pkg') or '-'}\n"
        f"🔢 ID اللاعب: {info.get('pubg') or '-'}\n\n"
        "اضغط شفت ✅ لما تشوفه ومش هبعت تاني."
    )
    if last:
        body += "\n(ده آخر تنبيه — مش هبعت تاني)"
    m = types.InlineKeyboardMarkup()
    m.add(
        types.InlineKeyboardButton("👀 شفت ✅", callback_data=f"wa:seen:{order_id}:{rec['wa_id']}"),
        types.InlineKeyboardButton("✅ نعم تم الشحن", callback_data=f"wa:ok:{order_id}:{rec['wa_id']}"),
        types.InlineKeyboardButton("❌ رفض", callback_data=f"wa:no:{order_id}:{rec['wa_id']}"),
    )
    try:
        bot.send_message(ADMIN, body, reply_markup=m)
    except Exception as e:
        print("order reminder failed", mask_text(e))


def tick_reminders(now=None):
    """One pass: re-alert every order still waiting, then stop when told to."""
    now = time.time() if now is None else now
    with pending_lock:
        items = list(pending_orders.items())
    for order_id, rec in items:
        if rec.get("done"):
            continue
        if order_status(order_id) in ("ok", "no"):
            clear_pending_order(order_id)
            continue
        if now - rec["last"] < WA_REMIND_SECONDS:
            continue
        last = (rec["sent"] + 1) >= WA_REMIND_MAX
        send_order_reminder(order_id, rec, now - rec["since"], last)
        with pending_lock:
            r = pending_orders.get(order_id)
            if r is not None:
                r["sent"] += 1
                r["last"] = now
                if last:
                    r["done"] = True


# ---- quiet alert ----------------------------------------------------------
# If the shop is open, the bot is taking orders automatically, and nothing has
# come in for three hours, that is worth one message. It fires once per quiet
# stretch, never at night, never in manual mode, and any order or inbound
# message resets it.
QUIET_ALERT_AFTER = 3 * 3600
quiet_state = {"last_activity": time.time(), "alerted": False}
quiet_lock = threading.Lock()


def note_activity():
    """Any order or any inbound customer message counts as the shop working."""
    with quiet_lock:
        quiet_state["last_activity"] = time.time()
        quiet_state["alerted"] = False


def quiet_alert_text(hours):
    return ("⏰ مفيش أوردر جديد من " + str(hours) + " ساعات\n"
            "المتجر فاتح والبوت شغال، يعني ده مش وقت مقفول.\n"
            "يبقى محتاج تتأكد إن رسايل الواتساب واصلة.")


def should_quiet_alert(now=None):
    """(should_send, hours) for the current moment."""
    now = time.time() if now is None else now
    if not state.get("bot_enabled") or not state.get("auto_mode"):
        return False, 0
    closed, reason, left, prayer = get_closure_status()
    if closed:
        return False, 0
    with quiet_lock:
        idle = now - quiet_state["last_activity"]
        already = quiet_state["alerted"]
    if idle < QUIET_ALERT_AFTER or already:
        return False, 0
    return True, int(idle // 3600)


def quiet_alert_tick(now=None):
    should, hours = should_quiet_alert(now)
    if not should:
        return False
    with quiet_lock:
        quiet_state["alerted"] = True
    try:
        bot.send_message(ADMIN, quiet_alert_text(hours))
        log("quiet alert sent:", hours, "hours idle")
    except Exception as e:
        print("quiet alert send failed", mask_text(e))
        with quiet_lock:
            quiet_state["alerted"] = False
        return False
    return True


def quiet_alert_loop():
    tick = threading.Event()
    while True:
        tick.wait(300)
        try:
            quiet_alert_tick()
        except Exception as e:
            print("quiet alert loop error", mask_text(e))


def reminder_loop():
    # threading.Event().wait rather than time.sleep: a test that stubs sleep
    # must not turn this into a busy loop.
    tick = threading.Event()
    while True:
        tick.wait(10)
        try:
            tick_reminders()
        except Exception as e:
            print("reminder loop error", mask_text(e))
wa_orders_lock = threading.Lock()

SUPPORT_LINK = "https://wa.me/201210111960"

CONFIRM_TEXT = (
    "🎉🎊 مبروووك تم الشحن 🎉🎊\n"
    "🎮 نتمنى لك وقت ممتع في اللعبة\n"
    "شكرا لانتظارك 🙏❤️ نتمنا تزورنا تاني 🥰\n\n"
    "للدعم المباشر: " + SUPPORT_LINK
)
REJECT_TEXT = (
    "❌ للأسف مقدرناش نأكد تحويلك.\n\n"
    "راجع بيانات التحويل وابعتلنا تاني، أو كلّمنا على الدعم وهنساعدك 🙏\n\n"
    "للدعم المباشر: " + SUPPORT_LINK
)
# ---------------------------------------------------------------- helpers

def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def mask(number):
    """A phone number as it may appear in a log: last four digits only."""
    d = "".join(ch for ch in str(number or "") if ch.isdigit())
    if not d:
        return "-"
    return "****" + d[-4:] if len(d) > 4 else "****"


_PHONE_RUN = re.compile(r"\d{9,15}")


def mask_text(text, limit=200):
    """Anything that goes to a log: phone-shaped runs are masked first.

    Exceptions love to carry a customer's number (a dict key, a URL path), so
    the sanitiser runs over the message, not just over the number we knew about.
    """
    return _PHONE_RUN.sub(lambda m: mask(m.group(0)), str(text or ""))[:limit]


def digits(text):
    return (text or "").translate(ARABIC_DIGITS)


def norm_msisdn(value):
    """Digits only, in international form, so 01204030139, 1204030139,
    +20 120 403 0139 and 00201204030139 all compare equal."""
    d = re.sub(r"\D", "", digits(str(value or "")))
    if not d:
        return ""
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("0"):
        d = "20" + d[1:]
    elif len(d) == 10 and d.startswith("1"):
        d = "20" + d
    return d


def parse_test_numbers(raw):
    out = set()
    for part in re.split(r"[,;]+", raw or ""):
        n = norm_msisdn(part)
        if n:
            out.add(n)
    return out


# Numbers exempt from the ID confirmation and the amount check, so the owner
# can test the bot end to end. Comma-separated, any of the usual spellings.
# No default on purpose: an unset variable must mean "nobody is exempt". A
# hardcoded default silently turned the exemption back on whenever the variable
# was removed, and the owner's own test order then skipped the name lookup.
WA_TEST_NUMBERS = parse_test_numbers(os.environ.get("WA_TEST_NUMBERS", ""))


def is_test_number(wa_id):
    n = norm_msisdn(wa_id)
    return bool(n) and n in WA_TEST_NUMBERS


# ---- player name lookup ---------------------------------------------------
# G2Bulk publishes a public checkPlayerId endpoint (no key, 120 calls a minute
# per IP) that answers {"valid":"valid","name":"..."} or {"valid":"invalid"}.
# It is a third party we do not control, so anything unexpected is an error and
# the caller falls back to reading the number back to the customer.
WA_NAME_LOOKUP = os.environ.get("WA_NAME_LOOKUP", "1").strip().lower() not in ("0", "false", "no")
WA_LOOKUP_URL = "https://api.g2bulk.com/v1/games/checkPlayerId"
WA_LOOKUP_TIMEOUT = float(os.environ.get("WA_LOOKUP_TIMEOUT", "3") or 3)
WA_LOOKUP_TTL = int(os.environ.get("WA_LOOKUP_TTL", "600") or 600)

_name_cache = {}
_name_cache_lock = threading.Lock()


def _cache_get(pid):
    with _name_cache_lock:
        rec = _name_cache.get(pid)
        if rec is None:
            return None
        if (time.time() - rec[0]) < WA_LOOKUP_TTL:
            return rec[1], rec[2]
        _name_cache.pop(pid, None)
    return None


def _cache_put(pid, status, name):
    with _name_cache_lock:
        if len(_name_cache) > 500:
            for k in list(_name_cache)[:200]:
                _name_cache.pop(k, None)
        _name_cache[pid] = (time.time(), status, name)


def lookup_player_name(pid):
    """('valid', name) | ('invalid', None) | ('error', None)."""
    cached = _cache_get(pid)
    if cached is not None:
        return cached
    body = {"game": "pubgm", "user_id": str(pid)}
    last = ("error", None)
    for attempt in (1, 2):
        t0 = time.time()
        try:
            r = requests.post(WA_LOOKUP_URL, json=body, timeout=WA_LOOKUP_TIMEOUT)
            ms = int((time.time() - t0) * 1000)
            # An id that does not exist comes back as HTTP 400 with a JSON body
            # {"valid":"invalid"}, not as a 200. Read the body on both.
            if r.status_code in (200, 400):
                try:
                    d = r.json() or {}
                except Exception:
                    d = {}
                status = d.get("valid")
                name = str(d.get("name") or "").strip()
                if status == "valid" and name:
                    log("name lookup ok", ms)
                    _cache_put(pid, "valid", name)
                    return ("valid", name)
                if status == "invalid":
                    log("name lookup invalid", ms)
                    _cache_put(pid, "invalid", None)
                    return ("invalid", None)
                log("name lookup odd shape", r.status_code, ms)
            else:
                log("name lookup http", r.status_code, ms)
        except Exception as e:
            log("name lookup failed", type(e).__name__)
        if attempt == 1:
            time.sleep(0.4)
    return last


def graph_post(payload):
    r = requests.post(
        f"{GRAPH}/{WA_PHONE_ID}/messages",
        headers={"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"},
        json=payload,
        timeout=20,
    )
    if r.status_code >= 300:
        log("send failed", r.status_code, r.text[:400])
    return r


def send_text(wa_id, body):
    graph_post(
        {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "text",
            "text": {"body": body[:4096], "preview_url": False},
        }
    )


def send_buttons(wa_id, body, buttons=None):
    """Message with quick-reply buttons (max 3). Falls back to plain text."""
    if not buttons:
        buttons = [("cmd:menu", "🏠 القائمة الرئيسية"), ("cmd:support", "🛟 للشكوى والدعم")]
    r = graph_post(
        {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body[:1024]},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": i, "title": t[:20]}}
                        for i, t in buttons[:3]
                    ]
                },
            },
        }
    )
    if getattr(r, "status_code", 200) >= 300:
        send_text(wa_id, body + "\n\nاكتب: قائمة")


def support_intro(wa_id, name=""):
    s = get_session(wa_id, name)
    s["step"] = "support"
    send_text(
        wa_id,
        "🛟 للشكوى والدعم\n\n"
        "اكتب شكوتك هنا وهنراجعها في أسرع وقت 🙏\n\n"
        "أو كلّمنا مباشرة على واتساب:\n" + SUPPORT_LINK,
    )


def send_packages(wa_id):
    """Interactive list: one row per package, so the customer taps instead of typing."""
    rows = [
        {
            "id": f"pkg:{pkg}",
            "title": f"{pkg} — {price} جنيه",
            "description": f"شحن {pkg.replace('UC', '')} شدة ببجي",
        }
        for pkg, price in WA_CASH
    ]
    graph_post(
        {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "header": {"type": "text", "text": STORE},
                "body": {
                    "text": (
                        "مرحبًا بك في " + STORE + "\n"
                        "شحن سريع وآمن وبسعر مناسب لك\n\n"
                        "اختر الباقة من القائمة 👇\n"
                        "(أو اكتب رقمها أو حجمها: 1 أو 60UC)"
                    )
                },
                "footer": {"text": "مواعيد العمل من 9 صباحًا حتى 11 مساءً"},
                "action": {
                    "button": "اعرض الباقات",
                    "sections": [{"title": "الباقات المتاحة", "rows": rows}],
                },
            },
        }
    )


def get_media(media_id):
    """Return (bytes, content_type) for an inbound media id, or (None, None)."""
    try:
        r = requests.get(
            f"{GRAPH}/{media_id}",
            headers={"Authorization": f"Bearer {WA_TOKEN}"},
            timeout=20,
        )
        if r.status_code >= 300:
            log("media lookup failed", r.status_code, r.text[:300])
            return None, None
        url = r.json().get("url")
        if not url:
            return None, None
        r2 = requests.get(url, headers={"Authorization": f"Bearer {WA_TOKEN}"}, timeout=60)
        if r2.status_code >= 300:
            log("media download failed", r2.status_code)
            return None, None
        return r2.content, r2.headers.get("Content-Type", "image/jpeg")
    except Exception as e:
        log("media error", mask_text(e))
        return None, None


def notify_admin(text, photo=None, photo_type="image/jpeg", order_id=None, wa_id=None):
    """Post the WhatsApp order into the admin chat the panel lives in."""
    try:
        markup = None
        if order_id and wa_id:
            markup = types.InlineKeyboardMarkup()
            markup.add(
                types.InlineKeyboardButton("✅ نعم تم الشحن", callback_data=f"wa:ok:{order_id}:{wa_id}"),
                types.InlineKeyboardButton("❌ رفض", callback_data=f"wa:no:{order_id}:{wa_id}"),
            )
        sent = None
        if photo:
            try:
                sent = bot.send_photo(ADMIN, photo, caption=text[:1024], reply_markup=markup)
            except Exception as e:
                print("wa order photo failed", mask_text(e))
        if sent is None:
            sent = bot.send_message(ADMIN, text, reply_markup=markup)
        # Record the message so the admin chat's own cleanup can delete the
        # oldest orders later - WhatsApp orders used to be invisible to it.
        if sent is not None and getattr(sent, "message_id", None):
            state["admin_order_ids"].append(sent.message_id)
            save_order_ids()
        if order_id and wa_id:
            register_pending_order(order_id, wa_id)
    except Exception as e:
        print("wa order notify failed", mask_text(e))


_issued_ids = set()


def seed_issued_ids(ids):
    """Remember ids we already handed out, so this process never repeats one."""
    with counter_lock:
        for i in ids:
            if i:
                _issued_ids.add(str(i))


def next_order_id():
    """Unique by construction: the id carries the millisecond it was issued.

    Render's free filesystem is wiped on every deploy, restart and spin-down, so
    a stored counter cannot be trusted to survive. A timestamp cannot collide
    with an id issued before a wipe, and the in-process set stops a repeat
    inside the same millisecond.
    """
    base = now_cairo()
    with counter_lock:
        for step in range(200):
            candidate = "WA-" + (base + timedelta(milliseconds=step)).strftime("%m%d-%H%M%S%f")[:-3]
            if candidate not in _issued_ids:
                _issued_ids.add(candidate)
                counter["n"] += 1
                break
        else:
            candidate = "WA-" + base.strftime("%m%d-%H%M%S%f")[:-3] + "-" + uuid.uuid4().hex[:4]
            _issued_ids.add(candidate)
            counter["n"] += 1
    save_bot_state()
    return candidate


# Whatever the panel or the order log already knows must never be reissued.
try:
    seed_issued_ids(list(orders.keys()))
except Exception as e:
    print("issued id seed failed", repr(e)[:120])


# ---------------------------------------------------------------- conversation

def menu_text():
    lines = [
        f"مرحبًا بك في {STORE}",
        "",
        "مواعيد العمل الرسمية من 9 صباحًا حتى 11 مساءً",
        "شحن سريع وآمن وبسعر مناسب لك",
        "",
        "اختر الباقة بكتابة رقمها أو حجمها (مثال: 2 أو 60UC):",
    ]
    for i, (pkg, price) in enumerate(WA_CASH, 1):
        lines.append(f"{i}) {pkg} — {price} جنيه")
    return "\n".join(lines)


SIZE_TO_PKG = {pkg.replace("UC", ""): pkg for pkg, _ in WA_CASH}


def parse_package(text):
    """Accept the menu number (1-5), the size alone (30, 60, 325, 660, 1800),
    or the label in any case and spacing (30UC, 60uc, "325 UC")."""
    t = digits(text).strip().upper().replace(" ", "")
    if not t:
        return None
    if t.isdigit() and 1 <= int(t) <= len(WA_CASH):
        return WA_CASH[int(t) - 1][0]
    if t in SIZE_TO_PKG:
        return SIZE_TO_PKG[t]
    if t.endswith("UC") and t[:-2] in SIZE_TO_PKG:
        return SIZE_TO_PKG[t[:-2]]
    return None


def send_payment_prompt(wa_id, s):
    send_text(
        wa_id,
        f"💸 حوّل {PRICE[s['pkg']]} جنيه على محفظة فودافون كاش:\n{WA_WALLET}\n\n"
        "ابعت اسكرين التحويل هنا 👇",
    )


def confirm_player_id(wa_id, s, ok):
    if ok:
        s["pubg"] = s.get("pubg_pending") or ""
        s["pubg_pending"] = None
        s["id_confirmed"] = True
        s["step"] = "proof"
        send_text(wa_id, "تمام ✅ اتأكدنا من الـ ID: " + " ".join(str(s["pubg"])))
        send_payment_prompt(wa_id, s)
        return
    s["pubg_pending"] = None
    s["pending_name"] = None
    s["id_confirmed"] = False
    s["step"] = "player_id"
    send_text(wa_id, "ماشي، اكتب الـ ID تاني بالراحة 👇")


def choose_package(wa_id, pkg, name=""):
    s = get_session(wa_id, name)
    s["pkg"] = pkg
    s["step"] = "player_id"
    # No interim "we are checking" line: the customer types the id and the next
    # thing he sees is the name itself.
    send_text(
        wa_id,
        f"✅ اخترت {pkg} — {PRICE[pkg]} جنيه\n\n"
        "اكتب ID اللاعب في ببجي.\n"
        "هتلاقيه في اللعبة: البروفايل ← ID",
    )


def new_session(wa_id, name=""):
    with wa_state_lock:
        wa_state[wa_id] = {"step": "menu", "name": name}
        return wa_state[wa_id]


def get_session(wa_id, name=""):
    with wa_state_lock:
        s = wa_state.get(wa_id)
        if s is None:
            s = {"step": "menu", "name": name}
            wa_state[wa_id] = s
        return s


def handle_text(wa_id, text, name=""):
    t = digits(text or "").strip()
    low = t.lower()
    s = get_session(wa_id, name)

    if low in ("قائمة", "القائمة", "منيو", "menu", "start", "ابدأ", "ابدا", "/start", "0",
               "hi", "hello", "hey", "السلام عليكم", "مرحبا", "مرحباً", "هاي",
               "صباح الخير", "مساء الخير", "ازيك", "إزيك"):
        new_session(wa_id, name)
        send_packages(wa_id)
        return

    if s["step"] == "menu":
        pkg = parse_package(t)
        if not pkg:
            send_text(wa_id, "مش فاهم اختيارك 🙏 اختار من القائمة:")
            send_packages(wa_id)
            return
        choose_package(wa_id, pkg, name)
        return

    if s["step"] == "player_id":
        pid = t.replace(" ", "")
        if WA_NAME_LOOKUP and not s.get("no_lookup") and pid in ("تخطي", "تخطى", "skip"):
            # He declined the name check. Nothing leaves the bot; he gets the
            # spaced read-back instead. The prompt never offers this, so only a
            # customer who types it himself ever reaches this branch.
            s["no_lookup"] = True
            send_text(wa_id, "تمام، هنكمل على طول.\nاكتب الـ ID 👇")
            return
        if not pid.isdigit() or not (6 <= len(pid) <= 15):
            send_text(wa_id, "الـ ID لازم يكون أرقام بس (من 6 لـ 15 رقم).\nاكتبه تاني 👇")
            return
        if WA_CONFIRM_ID and not is_test_number(wa_id):
            # Read it back before it reaches the admin: a transposed digit here
            # sends the coins to a stranger.
            s["pubg_pending"] = pid
            s.pop("pending_name", None)
            if WA_NAME_LOOKUP and not s.get("no_lookup"):
                status, game_name = lookup_player_name(pid)
                if status == "invalid":
                    # A wrong ID is worth stopping here: it cannot be topped up.
                    s["pubg_pending"] = None
                    send_text(wa_id, "الـ ID ده مش موجود في ببجي ❌\nراجعه من البروفايل واكتبه تاني 👇")
                    return
                if status == "valid" and game_name:
                    s["pending_name"] = game_name
                    s["step"] = "confirm_id"
                    send_buttons(
                        wa_id,
                        "الاسم المسجل على الـ ID ده:\n\n" + game_name
                        + "\n\nاسمك " + game_name + "؟",
                        [("idok", "✅ صح"), ("idno", "❌ غلط")],
                    )
                    return
            s["step"] = "confirm_id"
            send_buttons(
                wa_id,
                "الـ ID اللي هتشحن عليه:\n\n"
                + " ".join(pid)
                + "\n\nراجعه كويس — لو فيه رقم غلط الشحن هيروح لحساب تاني.",
                [("idok", "✅ صح"), ("idno", "❌ غلط")],
            )
            return
        s["pubg"] = pid
        s["step"] = "proof"
        send_payment_prompt(wa_id, s)
        return

    if s["step"] == "confirm_id":
        answer = low.replace(" ", "")
        if answer in ("idok", "1", "صح", "✅صح", "نعم", "ايوه", "أيوه", "yes", "y"):
            confirm_player_id(wa_id, s, True)
            return
        if answer in ("idno", "2", "غلط", "❌غلط", "لا", "لأ", "no", "n"):
            confirm_player_id(wa_id, s, False)
            return
        send_buttons(
            wa_id,
            "راجع الـ ID: " + " ".join(str(s.get("pubg_pending") or "")) + "\nصح ولا غلط؟",
            [("idok", "✅ صح"), ("idno", "❌ غلط")],
        )
        return

    if s["step"] == "amount":
        # The typed amount is gone from the flow. An order already sitting at
        # this step during the deploy moves on without anything being judged.
        s["amount"] = None
        s["amount_ok"] = None
        s["step"] = "sender"
        send_text(wa_id, "تمام ✅ اكتب رقم الموبايل اللي حوّلت منو 📱")
        return

    if s["step"] == "proof":
        send_text(wa_id, "مستني اسكرين التحويل 📸\nابعت صورة التحويل هنا 👇")
        return

    if s["step"] == "sender":
        sender = t.replace(" ", "")
        if not sender.isdigit() or not (9 <= len(sender) <= 15):
            send_text(wa_id, "اكتب رقم الموبايل اللي حوّلت منه (أرقام بس) 📱")
            return
        s["sender"] = sender
        s["step"] = "done"
        order_id = next_order_id()
        s["order_id"] = order_id
        send_buttons(
            wa_id,
            "⏳ تم استلام طلبك وجاري مراجعة البيانات 🔍\n"
            "⏱️ الوقت المقدر من 1 إلى 10 دقائق كحد أقصى",
        )
        summary = (
            "🆕 طلب جديد (واتساب)\n"
            f"🆔 رقم الطلب: {order_id}\n"
            f"🎮 الباقة: {s['pkg']}\n"
            f"💰 السعر: {PRICE[s['pkg']]} جنيه\n"
            f"🔢 ID اللاعب: {s['pubg']}\n"
            + f"📱 الرقم اللي حوّل منه: {sender}\n"
            f"💬 رقم الواتساب: {wa_id}"
        )
        # No empty label on the card: a line with nothing in it is noise on a
        # card he reads on a phone.
        if str(s.get("name") or "").strip():
            summary += "\n👤 الاسم: " + str(s["name"]).strip()
        if s.get("pending_name"):
            summary += "\n🎮 الاسم في اللعبة: " + str(s["pending_name"])
        if is_test_number(wa_id):
            summary += "\n🧪 طلب تجريبي — رقم المالك: تم تخطي تأكيد الـ ID ومطابقة المبلغ"
        else:
            if WA_CONFIRM_ID:
                if s.get("id_confirmed"):
                    summary += ("\n✅ العميل أكّد الاسم: " + str(s["pending_name"])) if s.get("pending_name") else "\n✅ العميل أكّد الـ ID بنفسه"
                else:
                    summary += "\n⚠️ الـ ID مش متأكد من العميل"
            if WA_RECEIPT_OCR and receipt_ocr is not None:
                # Two independent verdicts, each from the picture: what the
                # receipt says against what the order is. Neither claims to have
                # verified the transfer - only what the image reads.
                price = PRICE.get(s.get("pkg"))
                seen_amount = s.get("ocr_amount")
                if seen_amount is None:
                    summary += "\n⚠️ المبلغ غير مقروء من الاسكرين — راجع التحويل"
                elif price is not None and int(seen_amount) == int(price):
                    summary += "\n✅ المبلغ مطابق: " + str(seen_amount) + " جنيه"
                else:
                    summary += ("\n⚠️ المبلغ غير مطابق — الاسكرين بيقول " + str(seen_amount)
                                + " والطلب " + str(price) + " جنيه")
                seen_pkg = s.get("ocr_package")
                # A package that is not in the price list is a misread, and a
                # misread must stay silent rather than accuse the customer.
                if seen_pkg and seen_pkg in PRICE and seen_pkg != s.get("pkg"):
                    summary += ("\n⚠️ الباقة في الاسكرين " + str(seen_pkg)
                                + " والطلب " + str(s.get("pkg")))
        with wa_orders_lock:
            wa_orders[order_id] = {"wa_id": wa_id, "pkg": s["pkg"], "pubg": s["pubg"]}
        paid = s.get("amount") if s.get("amount") is not None else PRICE[s["pkg"]]
        record_order(order_id, s["pkg"], s["pubg"], wa_id, paid)
        proof = s.get("proof")
        if proof is None and s.get("proof_media_id"):
            # restored session: the bytes do not ride on the panel, only the id
            try:
                proof, ctype2 = get_media(s["proof_media_id"])
                if proof is not None:
                    s["proof"] = proof
                    s["proof_type"] = ctype2 or s.get("proof_type") or "image/jpeg"
            except Exception as e:
                print("proof refetch failed", mask_text(e, 120), flush=True)
        notify_admin(summary, proof, s.get("proof_type", "image/jpeg"),
                     order_id=order_id, wa_id=wa_id)
        # No panel redraw here on purpose: a redraw would land under the order and
        # push it up the chat, which is how he misses one. The panel redraws when
        # he acts, or at the next order transition.
        return

    if s["step"] == "support":
        s["step"] = "done"
        send_buttons(wa_id, "✅ وصلتنا شكوتك وهنراجعها ونرد عليك في أسرع وقت 🙏")
        notify_admin(
            "🛟 شكوى جديدة (واتساب)\n"
            f"💬 رقم الواتساب: {wa_id}\n"
            f"👤 الاسم: {s.get('name') or '-'}\n\n"
            f"{t[:900]}"
        )
        # No redraw after the complaint for the same reason: it would bury it.
        return

    if s["step"] == "done":
        send_buttons(wa_id, "طلبك تحت المراجعة ✅")
        return

    new_session(wa_id, name)
    send_text(wa_id, menu_text())


def handle_image(wa_id, media_id, mime, name=""):
    s = get_session(wa_id, name)
    if s["step"] not in ("proof", "menu"):
        send_text(wa_id, "وصلت الصورة ✅ بس محتاجين تكمل الطلب الأول.\nاكتب: قائمة")
        return
    if s["step"] == "menu":
        send_text(wa_id, "وصلت الصورة ✅ اختار الباقة من القائمة:")
        send_packages(wa_id)
        return
    body, ctype = get_media(media_id)
    if body is None:
        send_text(wa_id, "مقدرتش أستلم الصورة 😕\nابعت اسكرين التحويل تاني 👇")
        return
    s["proof"] = body
    s["proof_media_id"] = media_id
    s["proof_type"] = ctype or mime or "image/jpeg"
    # Read the receipt while the picture is in hand: the card is built later, at
    # the sender step, and nothing about the money is asked of the customer.
    if WA_RECEIPT_OCR and receipt_ocr is not None:
        try:
            read = receipt_ocr.read_receipt(body)
        except Exception as e:
            read = {"amount": None, "package": None, "reason": repr(e)[:120]}
        s["ocr_amount"] = read.get("amount")
        s["ocr_package"] = read.get("package")
        s["ocr_reason"] = (read.get("reason") or "")[:120]
        log("receipt read:", read.get("amount"), read.get("package"), (read.get("reason") or "")[:60])
    s["step"] = "sender"
    send_text(wa_id, "تمام ✅ وصل الاسكرين\ndلوقتي اكتب الرقم اللي حوّلت منو 📱")
    # Redraw so this step reaches the panel, which is the only place a restart
    # can read it back from.
    send_admin_panel("📸 وصل إثبات تحويل واتساب — في انتظار رقم المُحوِّل")


def wa_send_closed(wa_id):
    """Same closed / maintenance message the Telegram side sends, with a way out."""
    try:
        body = customer_closed_text()
    except Exception:
        body = "مرحبًا بك في TAHAWY STORE\n\nنعتذر، البوت متوقف مؤقتًا. جرب تاني بعد شوية 🙏"
    send_buttons(wa_id, body, buttons=[("cmd:support", "🛟 للشكوى والدعم")])


SESSION_LOCKS = {}
SESSION_LOCKS_LOCK = threading.Lock()


def _session_guard(wa_id):
    with SESSION_LOCKS_LOCK:
        lk = SESSION_LOCKS.get(wa_id)
        if lk is None:
            lk = threading.Lock()
            SESSION_LOCKS[wa_id] = lk
        return lk


def handle_message(msg):
    """Serialise one customer's messages: two deliveries must not both act on
    the same step (which would create two orders from one conversation)."""
    wa_id = (msg.get("from") or "").strip()
    if not wa_id:
        return
    with _session_guard(wa_id):
        return _handle_message_inner(msg)


def _handle_message_inner(msg):
    wa_id = (msg.get("from") or "").strip()
    if not wa_id:
        return
    name = ((msg.get("profile") or {}).get("name") or "").strip()
    mtype = msg.get("type")

    # one state for both channels: the panel's maintenance / prayer / off switches
    try:
        if is_customer_blocked(wa_id):
            # A customer in the middle of an order keeps his place: he is told
            # where he stopped, and the session is left exactly as it is.
            sess = wa_state.get(wa_id) or {}
            step = sess.get("step")
            if step and step not in WA_SESSION_IDLE_STEPS:
                hint = {
                    "player_id": "كنت بتكتب ID اللاعب",
                    "proof": "كنت هتبعت اسكرين التحويل",
                    "sender": "كنت هتكتب رقم المحوّل",
                }.get(step, "كنت في نص الطلب")
                send_text(
                    wa_id,
                    customer_closed_text()
                    + "\n\n📌 طلبك محفوظ عندنا — " + hint + ".\n"
                    "لما نفتح، كمّل من نفس الخطوة، مش محتاج تبدأ من الأول 🙏",
                )
            else:
                wa_send_closed(wa_id)
            return
    except Exception as e:
        print("wa closure check failed", e)

    # A customer talking to the bot is the shop working, whatever he sends.
    try:
        note_activity()
    except Exception:
        pass

    if mtype == "text":
        handle_text(wa_id, (msg.get("text") or {}).get("body", ""), name)
    elif mtype == "image":
        img = msg.get("image") or {}
        handle_image(wa_id, img.get("id"), img.get("mime_type"), name)
    elif mtype == "interactive":
        inter = msg.get("interactive") or {}
        lr = inter.get("list_reply") or {}
        br = inter.get("button_reply") or {}
        rid = (lr.get("id") or br.get("id") or "").strip()
        title = (lr.get("title") or br.get("title") or "").strip()
        log("interactive reply", rid or title)
        if rid in ("idok", "idno"):
            sess = get_session(wa_id, name)
            if sess.get("step") == "confirm_id":
                confirm_player_id(wa_id, sess, rid == "idok")
            else:
                send_text(wa_id, "مفيش حاجة مستنية تأكيد دلوقتي. اكتب: قائمة")
            return
        if rid.startswith("pkg:"):
            pkg = rid[4:]
            if pkg in PRICE:
                choose_package(wa_id, pkg, name)
                return
        if rid == "cmd:menu":
            new_session(wa_id, name)
            send_packages(wa_id)
            return
        if rid == "cmd:support":
            support_intro(wa_id, name)
            return
        if rid.startswith("pay:"):
            handle_text(wa_id, "تم التحويل", name)
            return
        handle_text(wa_id, title or rid, name)
    elif mtype == "button":
        reply = (msg.get("button") or {}).get("text", "")
        handle_text(wa_id, reply, name)
    else:
        send_text(wa_id, "محتاج رد بالكتابة أو صورة التحويل 📸\nاكتب: قائمة")


def process(payload):
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for msg in value.get("messages") or []:
                mid = msg.get("id")
                with seen_lock:
                    if mid and mid in seen:
                        continue
                    if mid:
                        seen.append(mid)
                        if len(seen) > 500:
                            del seen[:250]
                try:
                    handle_message(msg)
                except Exception as e:
                    # Never leave the customer with silence, and never let a
                    # failed order attempt vanish without telling the admin.
                    log("handler error", mask(msg.get("from")), type(e).__name__, mask_text(e, 160))
                    traceback.print_exc()
                    wa_id = (msg.get("from") or "").strip()
                    if wa_id:
                        try:
                            send_text(wa_id, "حصلت مشكلة مؤقتة عندنا 🙏\nابعت رسالتك تاني، أو اكتب: قائمة")
                        except Exception as e2:
                            log("customer apology failed", mask(wa_id), repr(e2)[:120])
                        try:
                            bot.send_message(
                                ADMIN,
                                "⚠️ رسالة واتساب فشلت من " + mask(wa_id) + "\n"
                                + type(e).__name__ + ": " + mask_text(e) + "\n"
                                + "العميل اتبعتله اعتذار — لو كان طلب، مش هيوصلك، فخليه يبعته تاني.",
                            )
                        except Exception as e3:
                            log("admin failure notice failed", repr(e3)[:120])



# ---------------------------------------------------------------- wa web hooks
# ---------------------------------------------------------------- web

def rss_mb():
    """Resident memory of this process, in MB. 0 when it cannot be read."""
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        pass
    try:
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    except Exception:
        return 0


def tesseract_version():
    """Empty when the runtime has no Tesseract, so /health says which image it is."""
    try:
        out = subprocess.run([os.environ.get("TESSERACT_BIN", "tesseract"), "--version"],
                             capture_output=True, text=True, timeout=5)
        return (out.stdout or out.stderr or "").splitlines()[0][:40]
    except Exception:
        return ""


def tesseract_langs():
    """The language data actually installed in this image."""
    try:
        out = subprocess.run([os.environ.get("TESSERACT_BIN", "tesseract"), "--list-langs"],
                             capture_output=True, text=True, timeout=5)
        lines = [l.strip() for l in (out.stdout or "").splitlines()[1:] if l.strip()]
        return lines[:12]
    except Exception:
        return []


@app.get("/health")
def health():
    return {
        "ok": True,
        "memory_mb": rss_mb(),
        # One field a keyword monitor can watch: true only when this process is
        # actually serving - polling its Telegram side and able to accept Meta's
        # signed webhooks. Operator choices (auto mode, bot enabled) are not in
        # it, so switching the shop to manual at night is not an outage.
        "serving": bool(POLL_TELEGRAM and WA_APP_SECRET),
        "receipt_ocr": bool(WA_RECEIPT_OCR and receipt_ocr is not None),
        "tesseract": tesseract_version(),
        "tesseract_langs": tesseract_langs(),
        "configured": bool(WA_TOKEN and WA_PHONE_ID),
        "telegram_polling": POLL_TELEGRAM,
        "signature_enforced": bool(WA_APP_SECRET),
        "bot_enabled": state.get("bot_enabled"),
        "auto_mode": state.get("auto_mode"),
        "recovery": RECOVERY_STATUS,
    }


@app.post("/ocr-probe")
def ocr_probe():
    """Read an image posted to this endpoint. Off unless OCR_PROBE_TOKEN is set.

    It exists so the reading can be proven on a deployed image with real
    screenshots without sending anything through WhatsApp. It reads only; it
    never replies, never records an order and never touches a session.
    """
    token = os.environ.get("OCR_PROBE_TOKEN", "").strip()
    if not token or receipt_ocr is None:
        return {"ok": False, "error": "not enabled"}, 404
    if request.headers.get("X-Probe-Token", "") != token:
        return {"ok": False, "error": "forbidden"}, 403
    raw = request.get_data() or b""
    if not raw:
        return {"ok": False, "error": "no image"}, 400
    started = time.time()
    try:
        read = receipt_ocr.read_receipt(raw)
    except Exception as e:
        return {"ok": False, "error": repr(e)[:160], "elapsed": round(time.time() - started, 2)}, 500
    return {"ok": True, "amount": read.get("amount"), "package": read.get("package"),
            "reason": read.get("reason", ""), "elapsed": round(time.time() - started, 2),
            "tesseract": tesseract_version(), "langs": tesseract_langs()}


@app.get("/webhook")
def verify():
    args = request.args
    if args.get("hub.mode") == "subscribe" and args.get("hub.verify_token") == WA_VERIFY_TOKEN:
        return args.get("hub.challenge", ""), 200
    return "forbidden", 403


@app.post("/webhook")
def webhook():
    raw = request.get_data()
    if not WA_APP_SECRET:
        # Fail closed. Without the app secret there is no way to tell Meta from
        # anyone else, so nothing is accepted. This must never silently pass.
        log("REJECTED webhook: APP_SECRET is not set, refusing every event")
        return "app secret not configured", 403
    header = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(WA_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not header or not hmac.compare_digest(expected, header):
        log("REJECTED webhook: bad or missing signature")
        return "forbidden", 403
    try:
        payload = request.get_json(force=True, silent=True) or {}
    except Exception:
        payload = {}
    threading.Thread(target=process, args=(payload,), daemon=True).start()
    return "ok", 200




POLL_TELEGRAM = os.environ.get("POLL_TELEGRAM", "1").strip().lower() not in ("0", "false", "no")

if WA_APP_SECRET:
    print("webhook signatures: ENFORCED (APP_SECRET set)")
else:
    print("webhook signatures: APP_SECRET MISSING - every WhatsApp webhook POST will be refused")

if POLL_TELEGRAM:
    threading.Thread(target=run_bot, daemon=True).start()
else:
    print("POLL_TELEGRAM=0 - telegram polling disabled for this instance")

RECOVERY_ATTEMPTS = 3
RECOVERY_RETRY_WAIT = 5

# How many recent message ids ride on the panel. The panel is one Telegram
# message (4096 characters), so this stays small on purpose.
SEEN_PERSIST_MAX = 20
ORDER_MSGS_PERSIST_MAX = 40

# Latest recovery outcome, mirrored on /health so a silent thread cannot hide.
RECOVERY_STATUS = "not started"


def rlog(*parts):
    """Recovery log line: always flushed, never buffered."""
    print(*parts, flush=True)


def set_recovery(status):
    global RECOVERY_STATUS
    RECOVERY_STATUS = status
    rlog("startup recovery status:", status)


def startup_panel_cleanup():
    rlog("startup recovery thread started")
    rlog("test-number exemption:", "off" if not WA_TEST_NUMBERS else "on for %d number(s)" % len(WA_TEST_NUMBERS))
    rlog("player-name lookup:", "on" if WA_NAME_LOOKUP else "off")
    set_recovery("thread started")
    time.sleep(5)
    if not POLL_TELEGRAM:
        rlog("startup panel cleanup skipped: not the polling instance")
        set_recovery("skipped: not the polling instance")
        return
    # Telegram is the source of record. Retry only when the call itself failed;
    # a definitive answer (no pin, no state line) is reported and not retried.
    status = "error"
    for attempt in range(1, RECOVERY_ATTEMPTS + 1):
        rlog("startup state recovery attempt", str(attempt) + "/" + str(RECOVERY_ATTEMPTS))
        set_recovery("attempt " + str(attempt) + "/" + str(RECOVERY_ATTEMPTS))
        try:
from telebot import types
import time
import threading
from flask import Flask, request
import os
import html
import json
import base64
import zlib
import re
import traceback
import urllib.request
from datetime import datetime, timedelta, date
import zoneinfo

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN = int(os.environ.get("ADMIN_ID", "5350498285"))
WALLET = "01210111960"
BINANCE = "570980785"
MYNUM = "01210111960"
PHOTO_URL = "https://i.postimg.cc/fbJj2Vvd/IMG-20261213-102758-019.jpg"
ID_PHOTO_URL = "https://i.postimg.cc/3N1T4nNn/Screenshot-2026-12-13-21-08-32-596-com-google-android-googlequicksearchbox.jpg"
BINANCE_PHOTO_URL = "https://i.postimg.cc/1XV5xdQ4/1797250061570.jpg"

bot = telebot.TeleBot(TOKEN)
data = {}
app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is running!"

def get_my_size():
    total = 0
    for root, dirs, files in os.walk("."):
        if ".git" in root:
            continue
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except:
                pass
    return total

CASH = {"30UC": 40, "60UC": 55, "325UC": 280, "660UC": 570, "1800UC": 1425}
USDT = {"30UC": "0.70", "60UC": "1", "325UC": "5", "660UC": "10.1", "1800UC": "25.3"}
CAIRO_TZ = zoneinfo.ZoneInfo("Africa/Cairo")
EL_ALAMEIN_LAT = 30.83
EL_ALAMEIN_LNG = 28.95

state = {"auto_mode": True, "bot_enabled": True, "maintenance_until": None, "skipped": set(), "prayer_cache_date": None, "prayer_times": {}, "panel_msg_id": None, "panel_ids": [], "admin_order_ids": []}
PRAYER_NAMES_AR = {"Dhuhr": "الظهر", "Asr": "العصر", "Maghrib": "المغرب", "Isha": "العشاء"}

def save_order_ids():
    try:
        with open("order_ids.json", "w") as f:
            json.dump(state["admin_order_ids"], f)
    except:
        pass

def load_order_ids():
    try:
        with open("order_ids.json", "r") as f:
            state["admin_order_ids"] = json.load(f)
    except:
        state["admin_order_ids"] = []

PANEL_IDS_FILE = "panel_ids.json"
PANEL_IDS_MAX = 6

def save_panel_ids():
    try:
        with open(PANEL_IDS_FILE, "w") as f:
            json.dump(state["panel_ids"], f)
    except Exception as e:
        print("panel ids save failed", e)

def load_panel_ids():
    try:
        with open(PANEL_IDS_FILE, "r") as f:
            ids = json.load(f)
        if isinstance(ids, list):
            state["panel_ids"] = [int(x) for x in ids][-PANEL_IDS_MAX:]
    except Exception:
        pass

def remember_panel_id(mid):
    ids = [x for x in state["panel_ids"] if x != mid]
    ids.append(mid)
    state["panel_ids"] = ids[-PANEL_IDS_MAX:]
    state["panel_msg_id"] = mid
    save_panel_ids()

# Telegram calls at recovery time get a hard wall-clock bound. The bot library's
# own socket timeouts do not bound the whole call, and a call that never returns
# parks this thread forever while everything else looks healthy.
TELEGRAM_CALL_TIMEOUT = 20


def _call_with_timeout(fn, *args, timeout=None, **kwargs):
    """Run a Telegram call, giving up after `timeout` seconds (default: the constant)."""
    limit = TELEGRAM_CALL_TIMEOUT if timeout is None else timeout
    box = {}

    def runner():
        try:
            box["result"] = fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - reported to the caller below
            box["error"] = e

    worker = threading.Thread(target=runner, daemon=True)
    worker.start()
    worker.join(limit)
    if worker.is_alive():
        raise TimeoutError("telegram call did not return within %ss" % limit)
    if "error" in box:
        raise box["error"]
    return box.get("result")


def cleanup_panels():
    """Delete every panel message we still know about, then forget them."""
    with PANEL_LOCK:
        return _cleanup_panels_locked()


def _panel_ids_snapshot():
    """Every panel message we know about: the ones we sent and the pinned one."""
    ids = list(state["panel_ids"])
    if state.get("panel_msg_id") and state["panel_msg_id"] not in ids:
        ids.append(state["panel_msg_id"])
    try:
        chat = _call_with_timeout(bot.get_chat, ADMIN)
        pinned = getattr(chat, "pinned_message", None)
        if pinned and getattr(pinned, "message_id", None) not in ids:
            ids.append(pinned.message_id)
    except Exception as e:
        print("panel cleanup get_chat failed", mask_text(e, 120))
    return ids


def _pinned_message_id():
    try:
        chat = _call_with_timeout(bot.get_chat, ADMIN)
        pinned = getattr(chat, "pinned_message", None)
        return getattr(pinned, "message_id", None) if pinned else None
    except Exception as e:
        print("panel pin lookup failed", mask_text(e, 120))
        return None


def _cleanup_panels_locked(keep_pinned=True):
    """Delete the stray panels. The pinned one is the state of record: keep it.

    Deleting it here is what left the admin chat with no panel at all after a
    boot, and with it went the state line the next boot needed.
    """
    pinned = _pinned_message_id() if keep_pinned else None
    kept = []
    for mid in _panel_ids_snapshot():
        if pinned is not None and mid == pinned:
            kept.append(mid)
            continue
        try:
            _call_with_timeout(bot.delete_message, ADMIN, mid)
        except Exception as e:
            print("panel delete failed", mid, mask_text(e, 120))
            kept.append(mid)
    state["panel_ids"] = kept[-PANEL_IDS_MAX:]
    state["panel_msg_id"] = pinned if pinned in kept else None
    save_panel_ids()

load_order_ids()
load_panel_ids()

BOT_STATE_FILE = "bot_state.json"


def save_bot_state():
    """Persist the switches the panel controls, so a restart does not silently reopen the store."""
    try:
        with open(BOT_STATE_FILE, "w") as f:
            json.dump(
                {
                    "auto_mode": state.get("auto_mode", True),
                    "bot_enabled": state.get("bot_enabled", True),
                    "maintenance_until": state["maintenance_until"].isoformat()
                    if state.get("maintenance_until")
                    else None,
                    "skipped": sorted(state.get("skipped") or []),
                    # The order counter lives here as well as on the panel: the
                    # panel is only redrawn when he acts, so a restart must not
                    # take its number from a stale panel and reuse an order id.
                    "order_counter": int(counter.get("n", 0)),
                },
                f,
            )
    except Exception as e:
        print("bot state save failed", e)


def load_bot_state():
    try:
        with open(BOT_STATE_FILE, "r") as f:
            d = json.load(f)
    except Exception:
        return
    try:
        if "auto_mode" in d:
            state["auto_mode"] = bool(d["auto_mode"])
        if "bot_enabled" in d:
            state["bot_enabled"] = bool(d["bot_enabled"])
        if d.get("maintenance_until"):
            state["maintenance_until"] = datetime.fromisoformat(d["maintenance_until"])
        if isinstance(d.get("skipped"), list):
            state["skipped"] = set(d["skipped"])
        if "order_counter" in d:
            # The counter itself is defined further down the file; keep the
            # number here and let it be applied where the counter exists.
            try:
                with counter_lock:
                    counter["n"] = max(int(counter.get("n", 0)), int(d["order_counter"]))
            except NameError:
                globals().setdefault("_PENDING_COUNTER", int(d["order_counter"]))
        print("bot state loaded", state["auto_mode"], state["bot_enabled"], state["maintenance_until"])
    except Exception as e:
        print("bot state load failed", e)


STATE_PREFIX = "state:"


WA_SESSION_FIELDS = ("step", "name", "pkg", "pubg", "pubg_pending", "id_confirmed",
                     "amount", "amount_ok", "sender", "proof_type", "proof_media_id",
                     "order_id", "ocr_amount", "ocr_package")
WA_SESSION_PERSIST_MAX = 3
WA_SESSION_IDLE_STEPS = ("menu", "done", "closed")


def _pack_wa_sessions():
    """The conversations worth surviving a restart: mid-flow, newest last.

    The transfer screenshot itself is never packed - only its media id, which
    is enough to fetch it again when the order is created.
    """
    out = []
    try:
        with wa_state_lock:
            for wa_id, sess in wa_state.items():
                if sess.get("step") in WA_SESSION_IDLE_STEPS or not sess.get("step"):
                    continue
                item = {"id": wa_id}
                for f in WA_SESSION_FIELDS:
                    if sess.get(f) is not None:
                        item[f] = sess[f]
                out.append(item)
    except Exception as e:
        print("session pack failed", repr(e)[:120], flush=True)
        return []
    return out[-WA_SESSION_PERSIST_MAX:]


def _unpack_wa_sessions(items):
    """Restore packed conversations. A live session in this process wins."""
    try:
        with wa_state_lock:
            for item in items:
                wa_id = item.get("id")
                if not wa_id:
                    continue
                cur = wa_state.get(wa_id)
                if cur and cur.get("step") not in WA_SESSION_IDLE_STEPS:
                    continue
                sess = {f: item[f] for f in WA_SESSION_FIELDS if item.get(f) is not None}
                if "step" not in sess:
                    continue
                wa_state[wa_id] = sess
    except Exception as e:
        print("session restore failed", repr(e)[:120], flush=True)


ORDERS_PERSIST_MAX = 12
orders = {}
orders_lock = threading.Lock()


ORDER_FIELDS = ("status", "pkg", "pubg", "wa", "amount", "ts")


def _pack_orders():
    """The order record that must survive a restart and the message cleanup."""
    try:
        with orders_lock:
            keys = list(orders)[-ORDERS_PERSIST_MAX:]
            out = {}
            for k in keys:
                rec = orders[k]
                out[k] = {
                    "s": rec.get("status", "open"),
                    "p": str(rec.get("pkg", ""))[:12],
                    "u": str(rec.get("pubg", ""))[:15],
                    "w": str(rec.get("wa", ""))[:8],
                    "a": rec.get("amount"),
                    "t": str(rec.get("ts", ""))[:5],
                }
            return out
    except Exception as e:
        print("orders pack failed", repr(e)[:120], flush=True)
        return {}


def _unpack_orders(packed):
    try:
        with orders_lock:
            for oid, val in packed.items():
                if oid in orders:
                    continue
                if isinstance(val, dict):
                    orders[oid] = {
                        "status": val.get("s", "open"),
                        "pkg": val.get("p", ""),
                        "pubg": val.get("u", ""),
                        "wa": val.get("w", ""),
                        "amount": val.get("a"),
                        "ts": val.get("t", ""),
                    }
                else:
                    orders[oid] = {"status": val}
    except Exception as e:
        print("orders restore failed", repr(e)[:120], flush=True)


def record_order(order_id, pkg="", pubg="", wa_id="", amount=None):
    """Open an order and keep what the shop needs to answer questions later."""
    try:
        note_activity()
    except Exception:
        pass
    with orders_lock:
        rec = orders.setdefault(order_id, {})
        rec["status"] = rec.get("status") or "open"
        rec["pkg"] = pkg
        rec["pubg"] = pubg
        rec["wa"] = mask(wa_id)
        rec["amount"] = amount
        rec["ts"] = time.strftime("%H:%M")


def order_status(order_id):
    with orders_lock:
        return (orders.get(order_id) or {}).get("status")


def set_order_status(order_id, status):
    with orders_lock:
        rec = orders.setdefault(order_id, {})
        rec["status"] = status


def state_payload(level=0):
    """The state of record. `level` trims it to fit the panel's 4096 characters."""
    seen_part = seen[-SEEN_PERSIST_MAX:] if level == 0 else (seen[-5:] if level == 1 else [])
    order_msgs_part = list(state.get("admin_order_ids") or [])[-ORDER_MSGS_PERSIST_MAX:]
    if level >= 2:
        order_msgs_part = order_msgs_part[-10:]
    if level >= 3:
        order_msgs_part = order_msgs_part[-5:]
    sessions_part = _pack_wa_sessions() if level < 3 else []
    orders_part = _pack_orders()
    if level >= 3:
        orders_part = {k: orders_part[k] for k in list(orders_part)[-6:]}
    return {
        "v": 1,
        "auto_mode": bool(state.get("auto_mode", True)),
        "bot_enabled": bool(state.get("bot_enabled", True)),
        "maintenance_until": state["maintenance_until"].isoformat()
        if state.get("maintenance_until")
        else None,
        "skipped": sorted(state.get("skipped") or []),
        # The order number counter rides along, so a restart cannot hand the
        # same number to a second order.
        "order_counter": int(counter.get("n", 0)),
        # Recent inbound message ids ride along too, so a message Meta
        # redelivers around a restart is not processed a second time.
        "seen": seen_part,
        # Conversations in progress, so a customer who already sent his proof
        # does not fall back to the menu after a restart.
        "wa_sessions": sessions_part,
        # The order messages the admin chat is holding, so the cleanup that
        # deletes the oldest ones still works after a restart.
        "order_msgs": order_msgs_part,
        # Order status, so a confirm button cannot fire twice - not even across
        # a restart.
        "orders": orders_part,
    }


def state_line(level=0, spoiler=False):
    """Machine-readable line carried inside the pinned panel message.

    Telegram bots cannot read chat history, so after a restart the only message
    the bot can still find is the pinned one. The panel holds the pin, so the
    state rides on it as this single JSON line - never parsed from the wording.
    """
    raw = STATE_PREFIX + " " + json.dumps(state_payload(level), ensure_ascii=False)
    if spoiler:
        # Hidden until tapped: the line has to stay in the message because it is
        # the state of record, but it should not be in his face.
        return "\n\n" + '<span class="tg-spoiler">' + html.escape(raw, quote=False) + "</span>"
    return "\n\n" + raw


def apply_state_payload(d):
    try:
        if "auto_mode" in d:
            state["auto_mode"] = bool(d["auto_mode"])
        if "bot_enabled" in d:
            state["bot_enabled"] = bool(d["bot_enabled"])
        mu = d.get("maintenance_until")
        state["maintenance_until"] = datetime.fromisoformat(mu) if mu else None
        if isinstance(d.get("skipped"), list):
            state["skipped"] = set(d["skipped"])
        if "order_counter" in d:
            # never move the counter backwards: a stale panel must not reuse a number
            counter["n"] = max(int(counter.get("n", 0)), int(d["order_counter"]))
        if isinstance(d.get("seen"), list):
            with seen_lock:
                for mid in d["seen"]:
                    if mid and mid not in seen:
                        seen.append(mid)
                if len(seen) > 500:
                    del seen[:250]
        if isinstance(d.get("wa_sessions"), list):
            _unpack_wa_sessions(d["wa_sessions"])
        if isinstance(d.get("orders"), dict):
            _unpack_orders(d["orders"])
        if isinstance(d.get("order_msgs"), list):
            ids = [int(x) for x in d["order_msgs"] if isinstance(x, int) or str(x).isdigit()]
            merged = list(state.get("admin_order_ids") or [])
            for mid in ids:
                if mid not in merged:
                    merged.append(mid)
            state["admin_order_ids"] = merged[-100:]
        return True
    except Exception as e:
        print("state payload apply failed", e)
        return False


def load_state_from_panel():
    """Recover the switches from the pinned panel after a restart.

    Returns one of:
      "recovered"     - the state line was read and applied
      "no_pin"        - the admin chat has no pinned message (nothing to read)
      "no_state_line" - a pinned message exists but carries no state line
      "error"         - the Telegram call itself failed (worth retrying)
    """
    try:
        chat = _call_with_timeout(bot.get_chat, ADMIN)
        pinned = getattr(chat, "pinned_message", None)
        text = getattr(pinned, "text", None) or getattr(pinned, "caption", None) or ""
    except Exception as e:
        rlog("state recovery: telegram call failed:", repr(e)[:200])
        return "error"
    if not pinned:
        rlog("state recovery: admin chat has no pinned message")
        return "no_pin"
    payload = carrier_decode(text)
    if payload is not None:
        try:
            ok = apply_state_payload(payload)
        except Exception as e:
            rlog("state recovery parse failed:", repr(e)[:200])
            return "no_state_line"
        rlog("state recovered from panel:", ok, state["auto_mode"], state["bot_enabled"], state["maintenance_until"])
        return "recovered"
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith(STATE_PREFIX):
            raw = line[len(STATE_PREFIX):].strip()
            try:
                ok = apply_state_payload(json.loads(raw))
            except Exception as e:
                rlog("state recovery parse failed:", repr(e)[:200])
                return "no_state_line"
            rlog("state recovered from panel:", ok, state["auto_mode"], state["bot_enabled"], state["maintenance_until"])
            return "recovered"
    rlog("state recovery: pinned message carries no state line")
    return "no_state_line"


load_bot_state()


def state_saver():
    while True:
        time.sleep(15)
        try:
            save_bot_state()
        except Exception:
            pass


threading.Thread(target=state_saver, daemon=True).start()

def cleanup_old_orders():
    if len(state["admin_order_ids"]) >= 100:
        to_delete = state["admin_order_ids"][:50]
        state["admin_order_ids"] = state["admin_order_ids"][50:]
        save_order_ids()
        for mid in to_delete:
            try:
                bot.delete_message(ADMIN, mid)
                time.sleep(0.1)
            except:
                pass

def fetch_prayer_times():
    today = date.today()
    if state["prayer_cache_date"] == today and state["prayer_times"]:
        return state["prayer_times"]
    try:
        url = f"https://api.aladhan.com/v1/timings/{today.strftime('%d-%m-%Y')}?latitude={EL_ALAMEIN_LAT}&longitude={EL_ALAMEIN_LNG}&method=5&timezonestring=Africa/Cairo"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            j = json.loads(r.read().decode())
        timings = j["data"]["timings"]
        res = {}
        for k in ["Dhuhr", "Asr", "Maghrib", "Isha"]:
            hh, mm = timings[k].split(":")[:2]
            dt = datetime(today.year, today.month, today.day, int(hh), int(mm), tzinfo=CAIRO_TZ)
            res[k] = dt
        state["prayer_times"] = res
        state["prayer_cache_date"] = today
        state["skipped"] = {s for s in state["skipped"] if s.startswith(str(today))}
        return res
    except Exception as e:
        print("prayer fetch error", e)
        res = {}
        fallback = {"Dhuhr": (12, 45), "Asr": (15, 55), "Maghrib": (18, 15), "Isha": (19, 40)}
        for k, (h, m) in fallback.items():
            res[k] = datetime(today.year, today.month, today.day, h, m, tzinfo=CAIRO_TZ)
        state["prayer_times"] = res
        state["prayer_cache_date"] = today
        return res

def now_cairo():
    return datetime.now(CAIRO_TZ)

def get_closure_status():
    now = now_cairo()
    if not state["bot_enabled"]:
        return True, "manual", None, None
    if not state["auto_mode"]:
        if state["maintenance_until"] and now < state["maintenance_until"]:
            left = int((state["maintenance_until"] - now).total_seconds())
            return True, "maintenance", left, None
        return False, None, None, None
    if state["maintenance_until"] and now < state["maintenance_until"]:
        left = int((state["maintenance_until"] - now).total_seconds())
        return True, "maintenance", left, None
    if now.hour < 9:
        open_time = now.replace(hour=9, minute=0, second=0, microsecond=0)
        left = int((open_time - now).total_seconds())
        return True, "night", left, None
    if now.hour >= 23:
        open_time = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        left = int((open_time - now).total_seconds())
        return True, "night", left, None
    prayers = fetch_prayer_times()
    for k, pt in prayers.items():
        end = pt + timedelta(minutes=20)
        if pt <= now < end:
            key = f"{now.date()}_{k}"
            if key in state["skipped"]:
                continue
            left = int((end - now).total_seconds())
            return True, "prayer", left, k
    return False, None, None, None

def fmt_left(sec):
    if sec is None:
        return ""
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h} ساعة و {m:02d} دقيقة"
    return f"{m:02d}:{s:02d} دقيقة"

WA_CONFIRM_ID = os.environ.get("WA_CONFIRM_ID", "1").strip().lower() not in ("0", "false", "no")
WA_CHECK_AMOUNT = os.environ.get("WA_CHECK_AMOUNT", "1").strip().lower() not in ("0", "false", "no")
# Read the amount and the package off the transfer screenshot itself. Needs
# Tesseract in the image, so it is off unless the service has it.
WA_RECEIPT_OCR = os.environ.get("WA_RECEIPT_OCR", "0").strip().lower() not in ("0", "false", "no")


def customer_closed_text():
    closed, reason, left, prayer = get_closure_status()
    t = "مرحبًا بك في TAHAWY STORE\n\n"
    t += "هام: علمًا أن مواعيد العمل الرسمية من الساعة 9 صباحًا حتى الساعة 11 مساءً\n\n"
    t += "نعتذر، جارٍ العمل على التطوير لتقديم خدمة أفضل لك\n"
    if left is not None:
        if reason == "night":
            t += f"\n⏳ باقي على فتح المتجر: {fmt_left(left)}\n"
        elif reason == "prayer":
            t += f"\n⏳ باقي من وقت التوقف: {fmt_left(left)}\n"
        else:
            t += f"\n⏳ المتبقي من وقت التوقف: {fmt_left(left)}\n"
    t += "\nيرجى المحاولة مرة أخرى بعد قليل."
    return t

def send_closed_to_customer(cid):
    m = types.InlineKeyboardMarkup()
    m.add(types.InlineKeyboardButton("🛟 التواصل مع الدعم", url=f"https://wa.me/20{MYNUM}"))
    m.add(types.InlineKeyboardButton("🔄 المحاولة مرة أخرى", callback_data="main"))
    try:
        bot.send_message(cid, customer_closed_text(), reply_markup=m)
    except:
        pass

def is_customer_blocked(uid):
    if uid == ADMIN:
        return False
    closed, _, _, _ = get_closure_status()
    return closed

def admin_status_line():
    closed, reason, left, prayer = get_closure_status()
    if not state["bot_enabled"]:
        return "🔴 حالة البوت: متوقف نهائي"
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        return f"🟡 حالة البوت: صيانة\n⏳ المتبقي: {fmt_left(left)}"
    if closed and reason in ["prayer", "night"]:
        if reason == "prayer":
            return f"🔴 حالة البوت: متوقف مؤقتًا\n⏳ المتبقي: {fmt_left(left)}"
        return f"🔴 حالة البوت: متوقف مؤقتًا - خارج مواعيد العمل\n⏳ باقي على الفتح: {fmt_left(left)}"
    if not state["auto_mode"]:
        return "🟣 حالة البوت: يدوي - يعمل 24 ساعة"
    return "🟢 حالة البوت: يعمل تلقائي"

def admin_panel_markup():
    m = types.InlineKeyboardMarkup()
    closed, reason, left, prayer = get_closure_status()
    if closed and reason == "prayer":
        m.add(types.InlineKeyboardButton("🔓 تخطي التوقف للصلاة", callback_data="adm_skip_prayer"))
    m.add(types.InlineKeyboardButton("🟢 تفعيل الوضع الاوتوماتيكي", callback_data="adm_auto_on"))
    m.add(types.InlineKeyboardButton("🟣 إيقاف الوضع الاوتوماتيكي", callback_data="adm_auto_off"))
    m.add(types.InlineKeyboardButton("🟡 20 دقيقة صيانة", callback_data="adm_maintenance_20"))
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        left2 = int((state["maintenance_until"] - now_cairo()).total_seconds())
        white_text = f"⚪ الحالة والوقت المتبقي للصيانة: {fmt_left(left2)}"
    elif closed and reason == "prayer":
        white_text = f"⚪ باقي من توقف الصلاة: {fmt_left(left)}"
    elif closed and reason == "night":
        white_text = f"⚪ باقي على فتح المتجر: {fmt_left(left)}"
    elif not state["bot_enabled"]:
        white_text = "⚪ حالة البوت: متوقف نهائي"
    elif not state["auto_mode"]:
        white_text = "⚪ حالة البوت: يدوي - شغال 24 ساعة"
    else:
        white_text = "⚪ حالة البوت: شغال تلقائي"
    m.add(types.InlineKeyboardButton(white_text, callback_data="adm_maintenance_left"))
    m.add(types.InlineKeyboardButton("🔴 إيقاف البوت نهائي", callback_data="adm_bot_off"))
    return m

PANEL_LOCK = threading.RLock()


def send_admin_panel(text_prefix="لوحة تحكم البوت"):
    # The panel is the state of record and it is written from the Telegram
    # thread and from Flask request threads. Without this lock two redraws can
    # delete each other's message and leave two panels, or none.
    with PANEL_LOCK:
        return _send_admin_panel_locked(text_prefix)


PANEL_MAX = 3800  # Telegram's hard limit is 4096; leave room for the markup


def panel_face_line():
    """The one line a partner sees. Plain Arabic, the way he would say it."""
    closed, reason, left, prayer = get_closure_status()
    if not state["bot_enabled"]:
        return "🔴 المتجر متوقف"
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        return "🔧 صيانة — باقي " + fmt_left(left)
    if closed and reason == "prayer":
        return "🕌 متوقف مؤقتًا للصلاة — باقي " + fmt_left(left)
    if closed and reason == "night":
        return "🌙 المتجر مقفول — يفتح بعد " + fmt_left(left)
    if not state["auto_mode"]:
        return "🟣 المتجر شغال — يدوي"
    return "🟢 المتجر شغال"


# The panel has to read as one plain line, but after a restart the pinned
# message is the only thing a bot can read back. So the state of record rides on
# that same line as zero-width characters: nothing to look at in the chat, and
# exact on the wire. Three carrier characters hold one base64 character.
CARRIER_CHARS = ("\u200b", "\u200c", "\u200d", "\u2060")
PANEL_CHAR_BUDGET = 3900  # Telegram's hard limit is 4096


def pack_state(payload):
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")


B64_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def carrier_encode(text):
    """Base64 text as invisible characters: three carrier chars per symbol."""
    out = []
    for ch in text:
        v = B64_ALPHABET.index(ch)
        out.append(CARRIER_CHARS[(v >> 4) & 3])
        out.append(CARRIER_CHARS[(v >> 2) & 3])
        out.append(CARRIER_CHARS[v & 3])
    return "".join(out)


def carrier_decode(blob):
    vals = [CARRIER_CHARS.index(ch) for ch in (blob or "") if ch in CARRIER_CHARS]
    if not vals or len(vals) % 3:
        return None
    chars = []
    for i in range(0, len(vals), 3):
        chars.append(B64_ALPHABET[(vals[i] << 4) | (vals[i + 1] << 2) | vals[i + 2]])
    try:
        s = "".join(chars)
        raw = zlib.decompress(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)))
        payload = json.loads(raw.decode())
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def min_state_payload():
    """Only the switches: the floor when even the trimmed state will not fit."""
    return {
        "v": 1,
        "auto_mode": bool(state.get("auto_mode", True)),
        "bot_enabled": bool(state.get("bot_enabled", True)),
        "maintenance_until": state["maintenance_until"].isoformat()
        if state.get("maintenance_until")
        else None,
        "skipped": sorted(state.get("skipped") or []),
    }


def _compose_panel(text_prefix, level):
    # One line, exactly: the status a partner reads. Nothing else is visible.
    return html.escape(panel_face_line(), quote=False) + carrier_encode(pack_state(state_payload(level)))


def _send_admin_panel_locked(text_prefix="لوحة تحكم البوت", visible_state=False):
    # Snapshot before the send: the old panels are deleted only after the new
    # one exists and is pinned, so a failed send can never leave none behind.
    old_ids = _panel_ids_snapshot()
    cleanup_panels()
    face = html.escape(panel_face_line(), quote=False)
    verify = True
    if visible_state:
        # Only if Telegram ever strips the invisible carrier: a plain, bounded
        # state line under the status line keeps restarts working.
        text = face + "\n\n" + state_line(3)
        verify = False
    else:
        text = None
        for level in (0, 1, 2, 3):
            candidate = _compose_panel(text_prefix, level)
            if len(candidate) <= PANEL_CHAR_BUDGET:
                text = candidate
                break
        if text is None:
            # Even the trimmed state is too big. Keep the status line and carry
            # only the switches: the panel must never approach Telegram's 4096
            # limit, because a panel that cannot be sent is a silent outage.
            text = face + carrier_encode(pack_state(min_state_payload()))
            log("panel over budget, carrying the switches only", len(text))
    try:
        msg = bot.send_message(ADMIN, text, reply_markup=admin_panel_markup(), parse_mode="HTML")
    except Exception as e:
        print("panel send failed", e)
        try:
            # No parse mode: the carrier needs no markup, only the text.
            msg = bot.send_message(ADMIN, face + carrier_encode(pack_state(state_payload(3))),
                                   reply_markup=admin_panel_markup())
            log("panel fell back to plain text after a send failure")
        except Exception as e2:
            log("PANEL WRITE FAILED - state of record not persisted", repr(e2)[:120])
            return False
    remember_panel_id(msg.message_id)
    try:
        bot.pin_chat_message(ADMIN, msg.message_id, disable_notification=True)
    except Exception as e:
        print("panel pin failed", e)
    if verify:
        # Telegram stores text verbatim, but the panel is the state of record:
        # read the pinned message back and confirm the carrier is really there.
        pinned_now = None
        for attempt in (0, 1):
            try:
                chat = _call_with_timeout(bot.get_chat, ADMIN)
                pinned_now = getattr(chat, "pinned_message", None)
            except Exception as e:
                print("panel carrier check failed", mask_text(e, 120))
                break
            if getattr(pinned_now, "message_id", None) == msg.message_id:
                break
            time.sleep(0.4)
        if getattr(pinned_now, "message_id", None) == msg.message_id:
            got = carrier_decode(getattr(pinned_now, "text", "") or "")
            if got is None:
                log("panel carrier NOT preserved by telegram - falling back to a visible state line")
                return _send_admin_panel_locked(text_prefix, visible_state=True)
            log("panel carrier verified from telegram:", len(got.get("orders") or {}), "orders",
                len(got.get("wa_sessions") or []), "sessions")
        elif pinned_now is not None:
            log("panel carrier check skipped: pin not surfaced yet", getattr(pinned_now, "message_id", None))
    for mid in old_ids:
        if mid == msg.message_id:
            continue
        try:
            _call_with_timeout(bot.delete_message, ADMIN, mid)
        except Exception as e:
            print("old panel delete failed", mid, mask_text(e, 120))
    state["panel_ids"] = [msg.message_id]
    state["panel_msg_id"] = msg.message_id
    save_panel_ids()
    # One line per redraw, flushed: the panel is the state of record, so a
    # redraw must be visible from outside the admin chat.
    print("panel redrawn:", (text_prefix or "").split("\n")[0][:60], "msg", msg.message_id, flush=True)
    return True


def btn(txt, cb):
    return types.InlineKeyboardButton(txt, callback_data=cb)


PANEL_BUTTON = "📋 لوحة التحكم"
PANEL_BUTTON_OLD = "📋 اللوحة"  # retired label: draws nothing, from anyone


def admin_reply_keyboard():
    """The panel button the partners can tap. Admin chat only, never a customer."""
    try:
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    except TypeError:
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(types.KeyboardButton(PANEL_BUTTON))
    return kb


def send_admin_keyboard():
    try:
        bot.send_message(ADMIN, "📋 زر اللوحة تحت في أي وقت", reply_markup=admin_reply_keyboard())
        return True
    except Exception as e:
        print("admin keyboard failed", mask_text(e, 120))
        return False


def register_commands():
    """Put /panel and /admin in Telegram's own command menu."""
    try:
        bot.set_my_commands([
            types.BotCommand("panel", "لوحة التحكم"),
            types.BotCommand("admin", "لوحة التحكم"),
        ])
        return True
    except Exception as e:
        print("setMyCommands failed", mask_text(e, 120))
        return False

def show_pkgs(cid):
    m = types.InlineKeyboardMarkup()
    m.row_width = 2
    m.add(btn("🎮 30UC - 40ج", "pkg_30UC"), btn("🎮 60UC - 55ج", "pkg_60UC"))
    m.add(btn("🔥 325UC - 280ج", "pkg_325UC"), btn("💎 660UC - 570ج", "pkg_660UC"))
    m.add(btn("👑 1800UC - 1425ج", "pkg_1800UC"))
    t = "مرحبًا بك في TAHAWY STORE\n\nهام: علمًا أن مواعيد العمل الرسمية من الساعة 9 صباحًا حتى الساعة 11 مساءً\n\nشحن سريع وآمن وبسعر مناسب لك\n\nاختر الباقة:"
    try:
        bot.send_photo(cid, PHOTO_URL, caption=t, reply_markup=m)
    except:
        bot.send_message(cid, t, reply_markup=m)

def show_payment_instructions(uid):
    d = data[uid]
    pkg = d["pkg"]
    if d["method"] == "cash":
        amt = str(CASH[pkg])
        t = f"💸 حول {amt} جنيه\n💳 محفظة: {WALLET}\n\nابعت اسكرين التحويل والرقم اللي حولت منه 👇"
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        bot.send_message(uid, t, reply_markup=m2)
    else:
        amt = USDT[pkg]
        t1 = f"💸 حول {amt} USDT\n🟡 Binance: {BINANCE}"
        bot.send_message(uid, t1)
        t2 = "امشي على الخطوات في الصورة دي 👇\n1- دوس Pay\n2- دوس إرسال\n3- اختار إرسال إلى مستخدم Binance\n4- اكتب الـ ID ده: 570980785\nمتحولش على عنوان ولا شبكة، بالـ ID بس\n\n📸 ابعت اسكرين التحويل 👇"
        try:
            bot.send_photo(uid, BINANCE_PHOTO_URL, caption=t2)
        except:
            bot.send_message(uid, t2)
    d["step"] = "transfer"

@bot.message_handler(commands=['start'])
def start(m):
    uid = m.from_user.id
    if uid == ADMIN:
        send_admin_panel("لوحة تحكم البوت")
        return
    if is_customer_blocked(uid):
        send_closed_to_customer(m.chat.id)
        return
    data[uid] = {}
    data[uid]["name"] = m.from_user.first_name
    data[uid]["user"] = m.from_user.username
    show_pkgs(m.chat.id)

@bot.message_handler(commands=['admin', 'panel'])
def admin_cmd(m):
    if m.from_user.id != ADMIN:
        return
    send_admin_panel("لوحة تحكم البوت")

@bot.message_handler(commands=['order'])
def order_cmd(m):
    """Admin-only: what does the shop know about WA-0012?"""
    if m.from_user.id != ADMIN:
        return
    parts = (m.text or "").split()
    if len(parts) < 2:
        bot.send_message(ADMIN, "اكتب رقم الطلب: /order WA-0012")
        return
    oid = parts[1].strip().upper()
    with orders_lock:
        rec = dict(orders.get(oid) or {})
    if not rec:
        bot.send_message(ADMIN, "مفيش طلب بالرقم " + oid + " في السجل (بنسجل آخر " + str(ORDERS_PERSIST_MAX) + " طلب).")
        return
    label = {"open": "مفتوح ⏳", "ok": "تم الشحن ✅", "no": "مرفوض ❌"}.get(rec.get("status"), "غير معروف")
    bot.send_message(
        ADMIN,
        "🧾 " + oid + " — " + label + "\n"
        "🎮 الباقة: " + str(rec.get("pkg") or "-") + "\n"
        "💰 السعر: " + str(rec.get("amount") if rec.get("amount") is not None else "-") + " جنيه\n"
        "🔢 ID اللاعب: " + str(rec.get("pubg") or "-") + "\n"
        "📱 العميل: " + str(rec.get("wa") or "-") + "\n"
        "🕒 وقت الطلب: " + str(rec.get("ts") or "-"),
    )


@bot.message_handler(commands=['disk'])
def disk_cmd(m):
    if m.from_user.id != ADMIN:
        return
    size = get_my_size()
    kb = size / 1024
    mb = kb / 1024
    bot.send_message(ADMIN, f"💾 مساحتك انت:\n\nحجم ملفات البوت بتاعك: {kb:.1f} KB\nيعني حوالي {mb:.2f} MB\n\n📦 عدد الطلبات المتسجلة دلوقتي: {len(state['admin_order_ids'])} / 100")
    send_admin_panel("لوحة تحكم البوت")

@bot.message_handler(commands=['reply'])
def do_reply(m):
    if m.from_user.id != ADMIN:
        return
    parts = m.text.split(" ", 2)
    if len(parts) < 3:
        return
    try:
        u = int(parts[1])
        msg = parts[2]
        if msg.startswith("_"): msg = msg[1:]
        if msg.startswith(" "): msg = msg[1:]
        bot.send_message(u, msg)
        send_admin_panel("تم الرد ✅")
    except:
        send_admin_panel("الايدي غلط ❌")

@bot.callback_query_handler(func=lambda c: True)
def all_cb(c):
    uid = c.from_user.id
    d = c.data
    cid = c.message.chat.id
    bot.answer_callback_query(c.id)
    if d.startswith("adm_"):
        if uid != ADMIN:
            return
        if d == "adm_skip_prayer":
            closed, reason, left, prayer = get_closure_status()
            if closed and reason == "prayer" and prayer:
                state["skipped"].add(f"{now_cairo().date()}_{prayer}")
                send_admin_panel(f"تم تخطي التوقف للصلاة ({PRAYER_NAMES_AR.get(prayer, prayer)})")
            else:
                send_admin_panel("لا يوجد توقف صلاة حاليًا.")
            return
        if d == "adm_maintenance_20":
            state["bot_enabled"] = True
            state["maintenance_until"] = now_cairo() + timedelta(minutes=20)
            send_admin_panel("تم تفعيل الصيانة لمدة 20 دقيقة.")
            return
        if d == "adm_maintenance_left":
            closed, reason, left, prayer = get_closure_status()
            if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
                left2 = int((state["maintenance_until"] - now_cairo()).total_seconds())
                send_admin_panel(f"🟡 الوضع الحالي: صيانة\n⏳ الوقت المتبقي للصيانة: {fmt_left(left2)}")
            elif closed and reason == "prayer":
                send_admin_panel(f"🔴 الوضع الحالي: متوقف مؤقتًا - توقف صلاة {PRAYER_NAMES_AR.get(prayer, '')}\n⏳ باقي من وقت التوقف: {fmt_left(left)}")
            elif closed and reason == "night":
                send_admin_panel(f"🔴 الوضع الحالي: متوقف مؤقتًا - خارج مواعيد العمل\n⏳ باقي على فتح المتجر: {fmt_left(left)}")
            elif not state["bot_enabled"]:
                send_admin_panel("🔴 الوضع الحالي: البوت متوقف نهائي")
            elif not state["auto_mode"]:
                send_admin_panel("🟣 الوضع الحالي: يدوي - البوت شغال 24 ساعة ومفيش أي عطل")
            else:
                send_admin_panel("🟢 الوضع الحالي: تلقائي - البوت شغال ومفيش أي عطل ✅")
            return
        if d == "adm_auto_on":
            state["auto_mode"] = True
            state["bot_enabled"] = True
            state["maintenance_until"] = None
            send_admin_panel("تم تفعيل الوضع الاوتوماتيكي 🟢")
            return
        if d == "adm_auto_off":
            state["auto_mode"] = False
            state["bot_enabled"] = True
            state["maintenance_until"] = None
            send_admin_panel("تم إيقاف الوضع الاوتوماتيكي 🟣 - يعمل 24 ساعة")
            return
        if d == "adm_bot_on":
            state["bot_enabled"] = True
            state["auto_mode"] = False
            state["maintenance_until"] = None
            send_admin_panel("تم تشغيل البوت يدوي 🟣 - يعمل 24 ساعة")
            return
        if d == "adm_bot_off":
            state["bot_enabled"] = False
            state["maintenance_until"] = None
            send_admin_panel("تم إيقاف البوت نهائي 🔴")
            return
    if d.startswith("wa:"):
        if uid != ADMIN:
            return
        parts = d.split(":")
        if len(parts) >= 4:
            action, order_id, wa_id = parts[1], parts[2], parts[3]
            log("wa callback", action, order_id, mask(wa_id))
            if action == "seen":
                clear_pending_order(order_id)
                bot.send_message(ADMIN, f"👀 تمام — وقفت تنبيهات {order_id}. الطلب لسه مستني قرارك.")
                try:
                    bot.edit_message_reply_markup(ADMIN, c.message.message_id, reply_markup=None)
                except Exception:
                    pass
                return
            current = order_status(order_id)
            if current in ("ok", "no"):
                # Already settled: a second press, or a redelivered callback,
                # must not congratulate the customer twice.
                log("wa callback ignored, order already closed", order_id, current)
                try:
                    bot.edit_message_reply_markup(ADMIN, c.message.message_id, reply_markup=None)
                except Exception:
                    pass
                return
            if action == "ok":
                set_order_status(order_id, "ok")
                clear_pending_order(order_id)
                send_buttons(wa_id, CONFIRM_TEXT)
                bot.send_message(ADMIN, f"✅ تم الشحن — {order_id}")
                # Every order transition redraws the panel, so the pinned panel
                # never shows a state older than the last action.
                send_admin_panel(f"✅ تم تأكيد طلب واتساب — {order_id}")
            elif action == "no":
                set_order_status(order_id, "no")
                clear_pending_order(order_id)
                send_buttons(wa_id, REJECT_TEXT)
                bot.send_message(ADMIN, f"❌ تم الرفض — {order_id}")
                send_admin_panel(f"❌ تم رفض طلب واتساب — {order_id}")
            try:
                bot.edit_message_reply_markup(ADMIN, c.message.message_id, reply_markup=None)
            except Exception as e:
                print("wa callback edit failed", e)
        return
    if uid != ADMIN and is_customer_blocked(uid):
        if d == "main":
            send_closed_to_customer(cid)
            return
        send_closed_to_customer(cid)
        return
    if d == "main":
        show_pkgs(cid)
        return
    if d.startswith("admin_solved_"):
        if uid != ADMIN: return
        u = int(d[13:])
        if u in data: data[u]["step"] = "closed"
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🔄 معاملة اخري", "again"))
        m2.add(btn("🛟 للشكوى والدعم", "support"))
        bot.send_message(u, "تم حل مشكلتك ✅ شكرا ليك 🙏", reply_markup=m2)
        send_admin_panel("تم ارسال تم حل المشكلة للزبون ✅")
        return
    if d.startswith("admin_end_"):
        if uid != ADMIN: return
        u = int(d[10:])
        if u in data: data[u]["step"] = "closed"
        send_admin_panel("تم انهاء المحادثة بصمت 🔒")
        return
    if d.startswith("admin_reply_"):
        if uid != ADMIN: return
        u = int(d[12:])
        data[ADMIN] = {}
        data[ADMIN]["step"] = "admin_reply"
        data[ADMIN]["reply_to"] = u
        bot.send_message(ADMIN, "✍️ اكتب ردك للزبون")
        return
    if d == "more_support":
        data[uid]["step"] = "support"
        bot.send_message(cid, "🛟 اكتب الشكوى الجديدة 🛟")
        return
    if d.startswith("pkg_"):
        pkg = d[4:]
        data[uid] = {}
        data[uid]["pkg"] = pkg
        data[uid]["name"] = c.from_user.first_name
        data[uid]["user"] = c.from_user.username
        m = types.InlineKeyboardMarkup()
        m.add(btn("💳 محفظة كاش", "pay_cash"))
        m.add(btn("🟡 Binance", "pay_binance"))
        t = "✅ اختارت " + pkg + " 🎮\n🔥 TAHAWY STORE 🔥\n👇 اختار طريقة الدفع 👇"
        try: bot.send_photo(cid, PHOTO_URL, caption=t, reply_markup=m)
        except: bot.send_message(cid, t, reply_markup=m)
        return
    if d == "pay_cash":
        data[uid]["method"] = "cash"
        bot.send_message(cid, "💳 محفظة كاش 💳\n🎮 30UC ب 40 جنيه\n🎮 60UC ب 55 جنيه\n🔥 325UC ب 280 جنيه\n💎 660UC ب 570 جنيه\n👑 1800UC ب 1425 جنيه\n")
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        try:
            bot.send_photo(cid, ID_PHOTO_URL, caption="اكتب ID الخاص بيك", reply_markup=m2)
        except:
            bot.send_message(cid, "اكتب ID الخاص بيك", reply_markup=m2)
        data[uid]["step"] = "id"
        return
    if d == "pay_binance":
        data[uid]["method"] = "binance"
        bot.send_message(cid, "🟡 Binance 🟡\n🎮 30UC = 0.70 USDT\n🎮 60UC = 1 USDT\n🔥 325UC = 5 USDT\n💎 660UC = 10.1 USDT\n👑 1800UC = 25.3 USDT\n")
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        try:
            bot.send_photo(cid, ID_PHOTO_URL, caption="اكتب ID الخاص بيك", reply_markup=m2)
        except:
            bot.send_message(cid, "اكتب ID الخاص بيك", reply_markup=m2)
        data[uid]["step"] = "id"
        return
    if d.startswith("confirm_"):
        u = int(d[8:])
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🔄 معاملة اخري", "again"))
        m2.add(btn("🛟 للشكوى والدعم", "support"))
        bot.send_message(u, "🎉🎊 مبروووك تم الشحن 🎉🎊\n🥳🥳🥳🥳🥳🥳\n🎮🎈🎆✨🔥💎👑\nشكرا لانتظارك 🙏❤️\nنتمنا تزورنا تاني 🥰\nلمتابعة الخصومات والعروض 🎁🎁", reply_markup=m2)
        if u in data: del data[u]
        send_admin_panel("✅ تم إتمام المعاملة بنجاح")
        return
    if d.startswith("reject_"):
        u = int(d[7:])
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🔄 معاملة اخري", "again"))
        m2.add(btn("🛟 للشكوى والدعم", "support"))
        bot.send_message(u, "❌ تم الرفض 😔 تواصل مع الدعم 🛟", reply_markup=m2)
        if u in data: del data[u]
        send_admin_panel("تم رفض المعاملة")
        return
    if d == "again":
        show_pkgs(cid)
        return
    if d == "support":
        data[uid] = {}
        data[uid]["name"] = c.from_user.first_name
        data[uid]["user"] = c.from_user.username
        data[uid]["step"] = "support"
        t = "🛟 اكتب شكوتك 🛟\n📱 او كلمنا واتساب: " + MYNUM
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🏠 الرجوع للقائمة الرئيسية", "main"))
        bot.send_message(cid, t, reply_markup=m2)
        return
    if d == "edit_number":
        data[uid]["step"] = "sender"
        bot.send_message(cid, "📱 اكتب الرقم الصح اللي حولت منو:")
        return
    if d == "done_number":
        send_admin(uid)
        return

@bot.message_handler(content_types=['text'])
def txt_h(m):
    uid = m.from_user.id
    text_now = (m.text or "").strip()
    if text_now in (PANEL_BUTTON, PANEL_BUTTON_OLD):
        # A partner taps the current label; a customer who sends either label
        # gets silence, and the retired label draws nothing even for the admin.
        if uid == ADMIN and text_now == PANEL_BUTTON:
            send_admin_panel("لوحة تحكم البوت")
        return
    if uid == ADMIN:
        if uid in data and data[uid].get("step") == "admin_reply":
            u2 = data[uid].get("reply_to")
            bot.send_message(u2, "💬 رد الدعم: " + m.text)
            data[uid] = {}
            send_admin_panel("تم الرد ✅")
            return
        if m.reply_to_message:
            orig = m.reply_to_message.text or ""
            if "الايدي:" in orig:
                try:
                    part = orig.split("الايدي:")[1]
                    u2 = int(part.split("\n")[0].strip())
                    bot.send_message(u2, "💬 رد الدعم: " + m.text)
                    send_admin_panel("تم الرد ✅")
                    return
                except: pass
        return
    if uid not in data:
        if is_customer_blocked(uid):
            send_closed_to_customer(m.chat.id)
            return
        return
    if data[uid].get("step") in ["id", "profile", "transfer", "sender", "confirm_number", "wait"]:
        pass
    elif is_customer_blocked(uid):
        send_closed_to_customer(m.chat.id)
        return
    if m.text.startswith("/"): return
    st = data[uid].get("step")
    if st == "closed":
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("🛟 لمزيد من الشكاوي", "more_support"))
        m2.add(btn("🔄 معاملة اخري", "again"))
        bot.send_message(m.chat.id, "اختر من القائمة 👇👇", reply_markup=m2)
        return
    if st == "id":
        data[uid]["pubg"] = m.text
        show_payment_instructions(uid)
        return
    if st == "sender":
        data[uid]["sender"] = m.text
        data[uid]["step"] = "confirm_number"
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("✏️ تعديل الرقم", "edit_number"))
        m2.add(btn("✅ تم", "done_number"))
        bot.send_message(m.chat.id, f"📱 الرقم اللي كتبته: {m.text}\nلو صح دوس تم، لو غلط دوس تعديل 👇", reply_markup=m2)
        return
    if st == "transfer":
        if data[uid].get("trans"):
            data[uid]["sender"] = m.text
            send_admin(uid)
            return
        data[uid]["sender"] = m.text
        bot.send_message(m.chat.id, "تمام ✅\nدلوقتي ابعت اسكرين التحويل 👇")
        return
    if st == "support":
        nm = data[uid].get("name", "-")
        un = data[uid].get("user", "-")
        t = "🛟 شكوى جديدة 🛟\n👤 الاسم: " + str(nm) + "\n🆔 اليوزر: @" + str(un) + "\n🔢 الايدي: " + str(uid) + "\n📱 رقمي: " + MYNUM + "\n💬 الشكوى: " + m.text
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("✍️ رد", "admin_reply_" + str(uid)))
        m2.add(btn("✅ تم حل المشكلة", "admin_solved_" + str(uid)))
        m2.add(btn("🔒 انهاء المحادثة", "admin_end_" + str(uid)))
        bot.send_message(ADMIN, t, reply_markup=m2)
        # مفيش رسالة /reply ولا اكتب ردك هنا - اللوحة هي اخر رسالة
        m3 = types.InlineKeyboardMarkup()
        m3.add(btn("🛟 لمزيد من الشكاوي", "more_support"))
        m3.add(btn("🔄 معاملة اخري", "again"))
        bot.send_message(m.chat.id, "✅ تم الاستلام ✅\nاختر من القائمة 👇👇", reply_markup=m3)
        data[uid]["step"] = "closed"
        # اللوحة اخر رسالة عند الادمن بعد الشكوى
        send_admin_panel("لوحة تحكم البوت")
        return

@bot.message_handler(content_types=['photo'])
def ph_h(m):
    uid = m.from_user.id
    if uid not in data: return
    st = data[uid].get("step")
    d = data[uid]
    if st == "id":
        d["prof"] = m.photo[-1].file_id
        d["pubg"] = (m.caption or "").strip() or "سكرين - شوف الصورة"
        show_payment_instructions(uid)
        return
    if st == "transfer":
        d["trans"] = m.photo[-1].file_id
        cap = (m.caption or "").strip()
        if d["method"] == "binance":
            send_admin(uid)
            return
        if cap:
            d["sender"] = cap
            send_admin(uid)
            return
        if d.get("sender"):
            send_admin(uid)
            return
        d["step"] = "sender"
        bot.send_message(m.chat.id, "تمام ✅ وصل الاسكرين\nدلوقتي اكتب الرقم اللي حولت منو 📱")
        return

def send_admin(uid):
    d = data[uid]
    un = d.get("user")
    un_txt = "مفيش يوزر" if un is None or str(un) == "None" else "@" + str(un)
    cap = "🆕 طلب جديد 🆕\n"
    cap += "🎮 الباقة: " + d["pkg"] + "\n"
    cap += "👤 الاسم: " + str(d.get("name", "-")) + "\n"
    cap += "🆔 اليوزر: " + un_txt + "\n"
    cap += "🔢 ID: " + str(d.get("pubg", "-")) + "\n"
    cap += "💳 الدفع: " + d["method"] + "\n"
    if d["method"] == "cash":
        cap += "📱 الرقم اللي حول منو: " + str(d.get("sender", "-")) + "\n"
    m = types.InlineKeyboardMarkup()
    m.add(btn("✅ نعم تم الشحن", "confirm_" + str(uid)))
    m.add(btn("❌ رفض", "reject_" + str(uid)))
    if d.get("prof"):
        try:
            msg1 = bot.send_photo(ADMIN, d["prof"], caption="📸 بروفايل / ID")
            state["admin_order_ids"].append(msg1.message_id)
        except: pass
    try:
        msg2 = bot.send_photo(ADMIN, d["trans"], caption=cap, reply_markup=m)
        state["admin_order_ids"].append(msg2.message_id)
    except:
        try:
            msg2 = bot.send_message(ADMIN, cap, reply_markup=m)
            state["admin_order_ids"].append(msg2.message_id)
        except: pass
    save_order_ids()
    cleanup_old_orders()
    m2 = types.InlineKeyboardMarkup()
    m2.add(btn("🔄 معاملة اخري", "again"))
    m2.add(btn("🛟 للشكوى والدعم", "support"))
    bot.send_message(uid, "⏳ تم استلام طلبك وجاري مراجعة البيانات 🔍", reply_markup=m2)
    bot.send_message(uid, "⏱️ الوقت المقدر من 1 الي 10 دقائق كحد اقصي ⏰")
    d["step"] = "wait"
    send_admin_panel("لوحة تحكم البوت")

def run_bot():
    register_commands()
    while True:
        try:
            bot.infinity_polling()
        except Exception as e:
            print("retry", e)
            time.sleep(5)


# ============================================================ WhatsApp channel
# Everything below is the WhatsApp Cloud API bot, merged into the same process
# so one panel, one maintenance state and one admin chat drive both channels.

import hmac
import hashlib
import uuid
import requests
import subprocess

try:
    import receipt_ocr
except Exception as _ocr_err:  # noqa: BLE001 - the native runtime has no tesseract
    receipt_ocr = None
    print("receipt_ocr unavailable:", repr(_ocr_err)[:120], flush=True)
WA_TOKEN = os.environ.get("WHATSAPP_TOKEN", "").strip()
WA_PHONE_ID = os.environ.get("PHONE_NUMBER_ID", "").strip()
WA_VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "tahawy-verify-2026").strip()
WA_APP_SECRET = os.environ.get("APP_SECRET", "").strip()
WA_WALLET = os.environ.get("WALLET_NUMBER", "01210111960").strip()

GRAPH = "https://graph.facebook.com/v21.0"
STORE = "TAHAWY STORE"

WA_CASH = [
    ("30UC", 40),
    ("60UC", 55),
    ("325UC", 280),
    ("660UC", 570),
    ("1800UC", 1425),
]
PRICE = dict(WA_CASH)

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

wa_state = {}
wa_state_lock = threading.Lock()
seen = []
seen_lock = threading.Lock()
counter = {"n": 0}
counter_lock = threading.Lock()
if "_PENDING_COUNTER" in globals():
    counter["n"] = int(globals().pop("_PENDING_COUNTER"))
wa_orders = {}


# ---- repeat alerts for an order nobody has acknowledged -------------------
# Free version of the paid SMS idea: the same alert again every minute until he
# presses "شفت", capped, and it carries how long the order has been waiting.
WA_REMIND_SECONDS = int(os.environ.get("WA_REMIND_SECONDS", "60") or 60)
WA_REMIND_MAX = int(os.environ.get("WA_REMIND_MAX", "10") or 10)

pending_orders = {}
pending_lock = threading.Lock()


def register_pending_order(order_id, wa_id):
    with pending_lock:
        now = time.time()
        pending_orders[order_id] = {"wa_id": wa_id, "since": now, "last": now,
                                    "sent": 0, "done": False}


def clear_pending_order(order_id):
    with pending_lock:
        pending_orders.pop(order_id, None)


def order_wait_text(sec):
    sec = max(0, int(sec))
    m = sec // 60
    if m < 1:
        return "أقل من دقيقة"
    if m == 1:
        return "دقيقة"
    if m < 60:
        return f"{m} دقيقة"
    return f"{m // 60} ساعة و {m % 60} دقيقة"


def send_order_reminder(order_id, rec, waited, last):
    info = wa_orders.get(order_id) or {}
    head = "🔔 آخر تنبيه" if last else "⏰ تنبيه"
    body = (
        f"{head} — الطلب {order_id} لسه مستني تأكيدك\n"
        f"⏱️ فات {order_wait_text(waited)} من أول ما وصل\n"
        f"🎮 {info.get('pkg') or '-'}\n"
        f"🔢 ID اللاعب: {info.get('pubg') or '-'}\n\n"
        "اضغط شفت ✅ لما تشوفه ومش هبعت تاني."
    )
    if last:
        body += "\n(ده آخر تنبيه — مش هبعت تاني)"
    m = types.InlineKeyboardMarkup()
    m.add(
        types.InlineKeyboardButton("👀 شفت ✅", callback_data=f"wa:seen:{order_id}:{rec['wa_id']}"),
        types.InlineKeyboardButton("✅ نعم تم الشحن", callback_data=f"wa:ok:{order_id}:{rec['wa_id']}"),
        types.InlineKeyboardButton("❌ رفض", callback_data=f"wa:no:{order_id}:{rec['wa_id']}"),
    )
    try:
        bot.send_message(ADMIN, body, reply_markup=m)
    except Exception as e:
        print("order reminder failed", mask_text(e))


def tick_reminders(now=None):
    """One pass: re-alert every order still waiting, then stop when told to."""
    now = time.time() if now is None else now
    with pending_lock:
        items = list(pending_orders.items())
    for order_id, rec in items:
        if rec.get("done"):
            continue
        if order_status(order_id) in ("ok", "no"):
            clear_pending_order(order_id)
            continue
        if now - rec["last"] < WA_REMIND_SECONDS:
            continue
        last = (rec["sent"] + 1) >= WA_REMIND_MAX
        send_order_reminder(order_id, rec, now - rec["since"], last)
        with pending_lock:
            r = pending_orders.get(order_id)
            if r is not None:
                r["sent"] += 1
                r["last"] = now
                if last:
                    r["done"] = True


# ---- quiet alert ----------------------------------------------------------
# If the shop is open, the bot is taking orders automatically, and nothing has
# come in for three hours, that is worth one message. It fires once per quiet
# stretch, never at night, never in manual mode, and any order or inbound
# message resets it.
QUIET_ALERT_AFTER = 3 * 3600
quiet_state = {"last_activity": time.time(), "alerted": False}
quiet_lock = threading.Lock()


def note_activity():
    """Any order or any inbound customer message counts as the shop working."""
    with quiet_lock:
        quiet_state["last_activity"] = time.time()
        quiet_state["alerted"] = False


def quiet_alert_text(hours):
    return ("⏰ مفيش أوردر جديد من " + str(hours) + " ساعات\n"
            "المتجر فاتح والبوت شغال، يعني ده مش وقت مقفول.\n"
            "يبقى محتاج تتأكد إن رسايل الواتساب واصلة.")


def should_quiet_alert(now=None):
    """(should_send, hours) for the current moment."""
    now = time.time() if now is None else now
    if not state.get("bot_enabled") or not state.get("auto_mode"):
        return False, 0
    closed, reason, left, prayer = get_closure_status()
    if closed:
        return False, 0
    with quiet_lock:
        idle = now - quiet_state["last_activity"]
        already = quiet_state["alerted"]
    if idle < QUIET_ALERT_AFTER or already:
        return False, 0
    return True, int(idle // 3600)


def quiet_alert_tick(now=None):
    should, hours = should_quiet_alert(now)
    if not should:
        return False
    with quiet_lock:
        quiet_state["alerted"] = True
    try:
        bot.send_message(ADMIN, quiet_alert_text(hours))
        log("quiet alert sent:", hours, "hours idle")
    except Exception as e:
        print("quiet alert send failed", mask_text(e))
        with quiet_lock:
            quiet_state["alerted"] = False
        return False
    return True


def quiet_alert_loop():
    tick = threading.Event()
    while True:
        tick.wait(300)
        try:
            quiet_alert_tick()
        except Exception as e:
            print("quiet alert loop error", mask_text(e))


def reminder_loop():
    # threading.Event().wait rather than time.sleep: a test that stubs sleep
    # must not turn this into a busy loop.
    tick = threading.Event()
    while True:
        tick.wait(10)
        try:
            tick_reminders()
        except Exception as e:
            print("reminder loop error", mask_text(e))
wa_orders_lock = threading.Lock()

SUPPORT_LINK = "https://wa.me/201210111960"

CONFIRM_TEXT = (
    "🎉🎊 مبروووك تم الشحن 🎉🎊\n"
    "🎮 نتمنى لك وقت ممتع في اللعبة\n"
    "شكرا لانتظارك 🙏❤️ نتمنا تزورنا تاني 🥰\n\n"
    "للدعم المباشر: " + SUPPORT_LINK
)
REJECT_TEXT = (
    "❌ للأسف مقدرناش نأكد تحويلك.\n\n"
    "راجع بيانات التحويل وابعتلنا تاني، أو كلّمنا على الدعم وهنساعدك 🙏\n\n"
    "للدعم المباشر: " + SUPPORT_LINK
)
# ---------------------------------------------------------------- helpers

def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def mask(number):
    """A phone number as it may appear in a log: last four digits only."""
    d = "".join(ch for ch in str(number or "") if ch.isdigit())
    if not d:
        return "-"
    return "****" + d[-4:] if len(d) > 4 else "****"


_PHONE_RUN = re.compile(r"\d{9,15}")


def mask_text(text, limit=200):
    """Anything that goes to a log: phone-shaped runs are masked first.

    Exceptions love to carry a customer's number (a dict key, a URL path), so
    the sanitiser runs over the message, not just over the number we knew about.
    """
    return _PHONE_RUN.sub(lambda m: mask(m.group(0)), str(text or ""))[:limit]


def digits(text):
    return (text or "").translate(ARABIC_DIGITS)


def norm_msisdn(value):
    """Digits only, in international form, so 01204030139, 1204030139,
    +20 120 403 0139 and 00201204030139 all compare equal."""
    d = re.sub(r"\D", "", digits(str(value or "")))
    if not d:
        return ""
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("0"):
        d = "20" + d[1:]
    elif len(d) == 10 and d.startswith("1"):
        d = "20" + d
    return d


def parse_test_numbers(raw):
    out = set()
    for part in re.split(r"[,;]+", raw or ""):
        n = norm_msisdn(part)
        if n:
            out.add(n)
    return out


# Numbers exempt from the ID confirmation and the amount check, so the owner
# can test the bot end to end. Comma-separated, any of the usual spellings.
# No default on purpose: an unset variable must mean "nobody is exempt". A
# hardcoded default silently turned the exemption back on whenever the variable
# was removed, and the owner's own test order then skipped the name lookup.
WA_TEST_NUMBERS = parse_test_numbers(os.environ.get("WA_TEST_NUMBERS", ""))


def is_test_number(wa_id):
    n = norm_msisdn(wa_id)
    return bool(n) and n in WA_TEST_NUMBERS


# ---- player name lookup ---------------------------------------------------
# G2Bulk publishes a public checkPlayerId endpoint (no key, 120 calls a minute
# per IP) that answers {"valid":"valid","name":"..."} or {"valid":"invalid"}.
# It is a third party we do not control, so anything unexpected is an error and
# the caller falls back to reading the number back to the customer.
WA_NAME_LOOKUP = os.environ.get("WA_NAME_LOOKUP", "1").strip().lower() not in ("0", "false", "no")
WA_LOOKUP_URL = "https://api.g2bulk.com/v1/games/checkPlayerId"
WA_LOOKUP_TIMEOUT = float(os.environ.get("WA_LOOKUP_TIMEOUT", "3") or 3)
WA_LOOKUP_TTL = int(os.environ.get("WA_LOOKUP_TTL", "600") or 600)

_name_cache = {}
_name_cache_lock = threading.Lock()


def _cache_get(pid):
    with _name_cache_lock:
        rec = _name_cache.get(pid)
        if rec is None:
            return None
        if (time.time() - rec[0]) < WA_LOOKUP_TTL:
            return rec[1], rec[2]
        _name_cache.pop(pid, None)
    return None


def _cache_put(pid, status, name):
    with _name_cache_lock:
        if len(_name_cache) > 500:
            for k in list(_name_cache)[:200]:
                _name_cache.pop(k, None)
        _name_cache[pid] = (time.time(), status, name)


def lookup_player_name(pid):
    """('valid', name) | ('invalid', None) | ('error', None)."""
    cached = _cache_get(pid)
    if cached is not None:
        return cached
    body = {"game": "pubgm", "user_id": str(pid)}
    last = ("error", None)
    for attempt in (1, 2):
        t0 = time.time()
        try:
            r = requests.post(WA_LOOKUP_URL, json=body, timeout=WA_LOOKUP_TIMEOUT)
            ms = int((time.time() - t0) * 1000)
            # An id that does not exist comes back as HTTP 400 with a JSON body
            # {"valid":"invalid"}, not as a 200. Read the body on both.
            if r.status_code in (200, 400):
                try:
                    d = r.json() or {}
                except Exception:
                    d = {}
                status = d.get("valid")
                name = str(d.get("name") or "").strip()
                if status == "valid" and name:
                    log("name lookup ok", ms)
                    _cache_put(pid, "valid", name)
                    return ("valid", name)
                if status == "invalid":
                    log("name lookup invalid", ms)
                    _cache_put(pid, "invalid", None)
                    return ("invalid", None)
                log("name lookup odd shape", r.status_code, ms)
            else:
                log("name lookup http", r.status_code, ms)
        except Exception as e:
            log("name lookup failed", type(e).__name__)
        if attempt == 1:
            time.sleep(0.4)
    return last


def graph_post(payload):
    r = requests.post(
        f"{GRAPH}/{WA_PHONE_ID}/messages",
        headers={"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"},
        json=payload,
        timeout=20,
    )
    if r.status_code >= 300:
        log("send failed", r.status_code, r.text[:400])
    return r


def send_text(wa_id, body):
    graph_post(
        {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "text",
            "text": {"body": body[:4096], "preview_url": False},
        }
    )


def send_buttons(wa_id, body, buttons=None):
    """Message with quick-reply buttons (max 3). Falls back to plain text."""
    if not buttons:
        buttons = [("cmd:menu", "🏠 القائمة الرئيسية"), ("cmd:support", "🛟 للشكوى والدعم")]
    r = graph_post(
        {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body[:1024]},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": i, "title": t[:20]}}
                        for i, t in buttons[:3]
                    ]
                },
            },
        }
    )
    if getattr(r, "status_code", 200) >= 300:
        # Buttons are the only way in. If Meta refuses the interactive message
        # there is nothing tappable left to offer, and asking for a typed
        # command is the one thing the customer must never be asked for.
        send_text(wa_id, body)


def support_intro(wa_id, name=""):
    s = get_session(wa_id, name)
    s["step"] = "support"
    send_text(
        wa_id,
        "🛟 للشكوى والدعم\n\n"
        "اكتب شكوتك هنا وهنراجعها في أسرع وقت 🙏\n\n"
        "أو كلّمنا مباشرة على واتساب:\n" + SUPPORT_LINK,
    )


def send_packages(wa_id):
    """Interactive list: one row per package, so the customer taps instead of typing."""
    rows = [
        {
            "id": f"pkg:{pkg}",
            "title": f"{pkg} — {price} جنيه",
            "description": f"شحن {pkg.replace('UC', '')} شدة ببجي",
        }
        for pkg, price in WA_CASH
    ]
    graph_post(
        {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "header": {"type": "text", "text": STORE},
                "body": {
                    "text": (
                        "مرحبًا بك في " + STORE + "\n"
                        "شحن سريع وآمن وبسعر مناسب لك\n\n"
                        "اختر الباقة من القائمة 👇"
                    )
                },
                "footer": {"text": "مواعيد العمل من 9 صباحًا حتى 11 مساءً"},
                "action": {
                    "button": "اعرض الباقات",
                    "sections": [{"title": "الباقات المتاحة", "rows": rows}],
                },
            },
        }
    )


def get_media(media_id):
    """Return (bytes, content_type) for an inbound media id, or (None, None)."""
    try:
        r = requests.get(
            f"{GRAPH}/{media_id}",
            headers={"Authorization": f"Bearer {WA_TOKEN}"},
            timeout=20,
        )
        if r.status_code >= 300:
            log("media lookup failed", r.status_code, r.text[:300])
            return None, None
        url = r.json().get("url")
        if not url:
            return None, None
        r2 = requests.get(url, headers={"Authorization": f"Bearer {WA_TOKEN}"}, timeout=60)
        if r2.status_code >= 300:
            log("media download failed", r2.status_code)
            return None, None
        return r2.content, r2.headers.get("Content-Type", "image/jpeg")
    except Exception as e:
        log("media error", mask_text(e))
        return None, None


def notify_admin(text, photo=None, photo_type="image/jpeg", order_id=None, wa_id=None):
    """Post the WhatsApp order into the admin chat the panel lives in."""
    try:
        markup = None
        if order_id and wa_id:
            markup = types.InlineKeyboardMarkup()
            markup.add(
                types.InlineKeyboardButton("✅ نعم تم الشحن", callback_data=f"wa:ok:{order_id}:{wa_id}"),
                types.InlineKeyboardButton("❌ رفض", callback_data=f"wa:no:{order_id}:{wa_id}"),
            )
        sent = None
        if photo:
            try:
                sent = bot.send_photo(ADMIN, photo, caption=text[:1024], reply_markup=markup)
            except Exception as e:
                print("wa order photo failed", mask_text(e))
        if sent is None:
            sent = bot.send_message(ADMIN, text, reply_markup=markup)
        # Record the message so the admin chat's own cleanup can delete the
        # oldest orders later - WhatsApp orders used to be invisible to it.
        if sent is not None and getattr(sent, "message_id", None):
            state["admin_order_ids"].append(sent.message_id)
            save_order_ids()
        if order_id and wa_id:
            register_pending_order(order_id, wa_id)
    except Exception as e:
        print("wa order notify failed", mask_text(e))


_issued_ids = set()


def seed_issued_ids(ids):
    """Remember ids we already handed out, so this process never repeats one."""
    with counter_lock:
        for i in ids:
            if i:
                _issued_ids.add(str(i))


def next_order_id():
    """Unique by construction: the id carries the millisecond it was issued.

    Render's free filesystem is wiped on every deploy, restart and spin-down, so
    a stored counter cannot be trusted to survive. A timestamp cannot collide
    with an id issued before a wipe, and the in-process set stops a repeat
    inside the same millisecond.
    """
    base = now_cairo()
    with counter_lock:
        for step in range(200):
            candidate = "WA-" + (base + timedelta(milliseconds=step)).strftime("%m%d-%H%M%S%f")[:-3]
            if candidate not in _issued_ids:
                _issued_ids.add(candidate)
                counter["n"] += 1
                break
        else:
            candidate = "WA-" + base.strftime("%m%d-%H%M%S%f")[:-3] + "-" + uuid.uuid4().hex[:4]
            _issued_ids.add(candidate)
            counter["n"] += 1
    save_bot_state()
    return candidate


# Whatever the panel or the order log already knows must never be reissued.
try:
    seed_issued_ids(list(orders.keys()))
except Exception as e:
    print("issued id seed failed", repr(e)[:120])


# ---------------------------------------------------------------- conversation

def menu_text():
    lines = [
        f"مرحبًا بك في {STORE}",
        "",
        "مواعيد العمل الرسمية من 9 صباحًا حتى 11 مساءً",
        "شحن سريع وآمن وبسعر مناسب لك",
        "",
        "اختر الباقة من القائمة 👇",
    ]
    for i, (pkg, price) in enumerate(WA_CASH, 1):
        lines.append(f"{i}) {pkg} — {price} جنيه")
    return "\n".join(lines)


SIZE_TO_PKG = {pkg.replace("UC", ""): pkg for pkg, _ in WA_CASH}


def parse_package(text):
    """Accept the menu number (1-5), the size alone (30, 60, 325, 660, 1800),
    or the label in any case and spacing (30UC, 60uc, "325 UC")."""
    t = digits(text).strip().upper().replace(" ", "")
    if not t:
        return None
    if t.isdigit() and 1 <= int(t) <= len(WA_CASH):
        return WA_CASH[int(t) - 1][0]
    if t in SIZE_TO_PKG:
        return SIZE_TO_PKG[t]
    if t.endswith("UC") and t[:-2] in SIZE_TO_PKG:
        return SIZE_TO_PKG[t[:-2]]
    return None


def send_payment_prompt(wa_id, s):
    send_text(
        wa_id,
        f"💸 حوّل {PRICE[s['pkg']]} جنيه على محفظة فودافون كاش:\n{WA_WALLET}\n\n"
        "ابعت اسكرين التحويل هنا 👇",
    )


def confirm_player_id(wa_id, s, ok):
    if ok:
        s["pubg"] = s.get("pubg_pending") or ""
        s["pubg_pending"] = None
        s["id_confirmed"] = True
        s["step"] = "proof"
        send_text(wa_id, "تمام ✅ اتأكدنا من الـ ID: " + " ".join(str(s["pubg"])))
        send_payment_prompt(wa_id, s)
        return
    s["pubg_pending"] = None
    s["pending_name"] = None
    s["id_confirmed"] = False
    s["step"] = "player_id"
    send_text(wa_id, "ماشي، اكتب الـ ID تاني بالراحة 👇")


def choose_package(wa_id, pkg, name=""):
    s = get_session(wa_id, name)
    s["pkg"] = pkg
    s["step"] = "player_id"
    # No interim "we are checking" line: the customer types the id and the next
    # thing he sees is the name itself.
    send_text(
        wa_id,
        f"✅ اخترت {pkg} — {PRICE[pkg]} جنيه\n\n"
        "اكتب ID اللاعب في ببجي.\n"
        "هتلاقيه في اللعبة: البروفايل ← ID",
    )


def new_session(wa_id, name=""):
    with wa_state_lock:
        wa_state[wa_id] = {"step": "menu", "name": name}
        return wa_state[wa_id]


def get_session(wa_id, name=""):
    with wa_state_lock:
        s = wa_state.get(wa_id)
        if s is None:
            s = {"step": "menu", "name": name}
            wa_state[wa_id] = s
        return s


def handle_text(wa_id, text, name=""):
    t = digits(text or "").strip()
    low = t.lower()
    s = get_session(wa_id, name)

    if low in ("قائمة", "القائمة", "منيو", "menu", "start", "ابدأ", "ابدا", "/start", "0",
               "hi", "hello", "hey", "السلام عليكم", "مرحبا", "مرحباً", "هاي",
               "صباح الخير", "مساء الخير", "ازيك", "إزيك"):
        new_session(wa_id, name)
        send_packages(wa_id)
        return

    if s["step"] == "menu":
        pkg = parse_package(t)
        if not pkg:
            send_text(wa_id, "مش فاهم اختيارك 🙏 اختار من القائمة:")
            send_packages(wa_id)
            return
        choose_package(wa_id, pkg, name)
        return

    if s["step"] == "player_id":
        pid = t.replace(" ", "")
        if WA_NAME_LOOKUP and not s.get("no_lookup") and pid in ("تخطي", "تخطى", "skip"):
            # He declined the name check. Nothing leaves the bot; he gets the
            # spaced read-back instead. The prompt never offers this, so only a
            # customer who types it himself ever reaches this branch.
            s["no_lookup"] = True
            send_text(wa_id, "تمام، هنكمل على طول.\nاكتب الـ ID 👇")
            return
        if not pid.isdigit() or not (6 <= len(pid) <= 15):
            send_text(wa_id, "الـ ID لازم يكون أرقام بس (من 6 لـ 15 رقم).\nاكتبه تاني 👇")
            return
        if WA_CONFIRM_ID and not is_test_number(wa_id):
            # Read it back before it reaches the admin: a transposed digit here
            # sends the coins to a stranger.
            s["pubg_pending"] = pid
            s.pop("pending_name", None)
            if WA_NAME_LOOKUP and not s.get("no_lookup"):
                status, game_name = lookup_player_name(pid)
                if status == "invalid":
                    # A wrong ID is worth stopping here: it cannot be topped up.
                    s["pubg_pending"] = None
                    send_text(wa_id, "الـ ID ده مش موجود في ببجي ❌\nراجعه من البروفايل واكتبه تاني 👇")
                    return
                if status == "valid" and game_name:
                    s["pending_name"] = game_name
                    s["step"] = "confirm_id"
                    send_buttons(
                        wa_id,
                        "الاسم المسجل على الـ ID ده:\n\n" + game_name
                        + "\n\nاسمك " + game_name + "؟",
                        [("idok", "✅ صح"), ("idno", "❌ غلط")],
                    )
                    return
            s["step"] = "confirm_id"
            send_buttons(
                wa_id,
                "الـ ID اللي هتشحن عليه:\n\n"
                + " ".join(pid)
                + "\n\nراجعه كويس — لو فيه رقم غلط الشحن هيروح لحساب تاني.",
                [("idok", "✅ صح"), ("idno", "❌ غلط")],
            )
            return
        s["pubg"] = pid
        s["step"] = "proof"
        send_payment_prompt(wa_id, s)
        return

    if s["step"] == "confirm_id":
        answer = low.replace(" ", "")
        if answer in ("idok", "1", "صح", "✅صح", "نعم", "ايوه", "أيوه", "yes", "y"):
            confirm_player_id(wa_id, s, True)
            return
        if answer in ("idno", "2", "غلط", "❌غلط", "لا", "لأ", "no", "n"):
            confirm_player_id(wa_id, s, False)
            return
        send_buttons(
            wa_id,
            "راجع الـ ID: " + " ".join(str(s.get("pubg_pending") or "")) + "\nصح ولا غلط؟",
            [("idok", "✅ صح"), ("idno", "❌ غلط")],
        )
        return

    if s["step"] == "amount":
        # The typed amount is gone from the flow. An order already sitting at
        # this step during the deploy moves on without anything being judged.
        s["amount"] = None
        s["amount_ok"] = None
        s["step"] = "sender"
        send_text(wa_id, "تمام ✅ اكتب رقم الموبايل اللي حوّلت منو 📱")
        return

    if s["step"] == "proof":
        send_text(wa_id, "مستني اسكرين التحويل 📸\nابعت صورة التحويل هنا 👇")
        return

    if s["step"] == "sender":
        sender = t.replace(" ", "")
        if not sender.isdigit() or not (9 <= len(sender) <= 15):
            send_text(wa_id, "اكتب رقم الموبايل اللي حوّلت منه (أرقام بس) 📱")
            return
        s["sender"] = sender
        s["step"] = "done"
        order_id = next_order_id()
        s["order_id"] = order_id
        send_buttons(
            wa_id,
            "⏳ تم استلام طلبك وجاري مراجعة البيانات 🔍\n"
            "⏱️ الوقت المقدر من 1 إلى 10 دقائق كحد أقصى",
        )
        summary = (
            "🆕 طلب جديد (واتساب)\n"
            f"🆔 رقم الطلب: {order_id}\n"
            f"🎮 الباقة: {s['pkg']}\n"
            f"💰 السعر: {PRICE[s['pkg']]} جنيه\n"
            f"🔢 ID اللاعب: {s['pubg']}\n"
            + f"📱 الرقم اللي حوّل منه: {sender}\n"
            f"💬 رقم الواتساب: {wa_id}"
        )
        # No empty label on the card: a line with nothing in it is noise on a
        # card he reads on a phone.
        if str(s.get("name") or "").strip():
            summary += "\n👤 الاسم: " + str(s["name"]).strip()
        if s.get("pending_name"):
            summary += "\n🎮 الاسم في اللعبة: " + str(s["pending_name"])
        if is_test_number(wa_id):
            summary += "\n🧪 طلب تجريبي — رقم المالك: تم تخطي تأكيد الـ ID ومطابقة المبلغ"
        else:
            if WA_CONFIRM_ID:
                if s.get("id_confirmed"):
                    summary += ("\n✅ العميل أكّد الاسم: " + str(s["pending_name"])) if s.get("pending_name") else "\n✅ العميل أكّد الـ ID بنفسه"
                else:
                    summary += "\n⚠️ الـ ID مش متأكد من العميل"
            if WA_RECEIPT_OCR and receipt_ocr is not None:
                # Two independent verdicts, each from the picture: what the
                # receipt says against what the order is. Neither claims to have
                # verified the transfer - only what the image reads.
                price = PRICE.get(s.get("pkg"))
                seen_amount = s.get("ocr_amount")
                if seen_amount is None:
                    summary += "\n⚠️ المبلغ غير مقروء من الاسكرين — راجع التحويل"
                elif price is not None and int(seen_amount) == int(price):
                    summary += "\n✅ المبلغ مطابق: " + str(seen_amount) + " جنيه"
                else:
                    summary += ("\n⚠️ المبلغ غير مطابق — الاسكرين بيقول " + str(seen_amount)
                                + " والطلب " + str(price) + " جنيه")
                seen_pkg = s.get("ocr_package")
                # A package that is not in the price list is a misread, and a
                # misread must stay silent rather than accuse the customer.
                if seen_pkg and seen_pkg in PRICE and seen_pkg != s.get("pkg"):
                    summary += ("\n⚠️ الباقة في الاسكرين " + str(seen_pkg)
                                + " والطلب " + str(s.get("pkg")))
        with wa_orders_lock:
            wa_orders[order_id] = {"wa_id": wa_id, "pkg": s["pkg"], "pubg": s["pubg"]}
        paid = s.get("amount") if s.get("amount") is not None else PRICE[s["pkg"]]
        record_order(order_id, s["pkg"], s["pubg"], wa_id, paid)
        proof = s.get("proof")
        if proof is None and s.get("proof_media_id"):
            # restored session: the bytes do not ride on the panel, only the id
            try:
                proof, ctype2 = get_media(s["proof_media_id"])
                if proof is not None:
                    s["proof"] = proof
                    s["proof_type"] = ctype2 or s.get("proof_type") or "image/jpeg"
            except Exception as e:
                print("proof refetch failed", mask_text(e, 120), flush=True)
        notify_admin(summary, proof, s.get("proof_type", "image/jpeg"),
                     order_id=order_id, wa_id=wa_id)
        # No panel redraw here on purpose: a redraw would land under the order and
        # push it up the chat, which is how he misses one. The panel redraws when
        # he acts, or at the next order transition.
        return

    if s["step"] == "support":
        s["step"] = "done"
        send_buttons(wa_id, "✅ وصلتنا شكوتك وهنراجعها ونرد عليك في أسرع وقت 🙏")
        notify_admin(
            "🛟 شكوى جديدة (واتساب)\n"
            f"💬 رقم الواتساب: {wa_id}\n"
            f"👤 الاسم: {s.get('name') or '-'}\n\n"
            f"{t[:900]}"
        )
        # No redraw after the complaint for the same reason: it would bury it.
        return

    if s["step"] == "done":
        send_buttons(wa_id, "طلبك تحت المراجعة ✅")
        return

    new_session(wa_id, name)
    # The tappable list, never the plain-text menu: the customer taps a package.
    send_packages(wa_id)


def handle_image(wa_id, media_id, mime, name=""):
    s = get_session(wa_id, name)
    if s["step"] not in ("proof", "menu"):
        send_buttons(wa_id, "وصلت الصورة ✅ بس محتاجين نكمل الطلب الأول.")
        return
    if s["step"] == "menu":
        send_text(wa_id, "وصلت الصورة ✅ اختار الباقة من القائمة:")
        send_packages(wa_id)
        return
    body, ctype = get_media(media_id)
    if body is None:
        send_text(wa_id, "مقدرتش أستلم الصورة 😕\nابعت اسكرين التحويل تاني 👇")
        return
    s["proof"] = body
    s["proof_media_id"] = media_id
    s["proof_type"] = ctype or mime or "image/jpeg"
    # Read the receipt while the picture is in hand: the card is built later, at
    # the sender step, and nothing about the money is asked of the customer.
    if WA_RECEIPT_OCR and receipt_ocr is not None:
        try:
            read = receipt_ocr.read_receipt(body)
        except Exception as e:
            read = {"amount": None, "package": None, "reason": repr(e)[:120]}
        s["ocr_amount"] = read.get("amount")
        s["ocr_package"] = read.get("package")
        s["ocr_reason"] = (read.get("reason") or "")[:120]
        log("receipt read:", read.get("amount"), read.get("package"), (read.get("reason") or "")[:60])
    s["step"] = "sender"
    send_text(wa_id, "تمام ✅ وصل الاسكرين\ndلوقتي اكتب الرقم اللي حوّلت منو 📱")
    # Redraw so this step reaches the panel, which is the only place a restart
    # can read it back from.
    send_admin_panel("📸 وصل إثبات تحويل واتساب — في انتظار رقم المُحوِّل")


def wa_send_closed(wa_id):
    """Same closed / maintenance message the Telegram side sends, with a way out."""
    try:
        body = customer_closed_text()
    except Exception:
        body = "مرحبًا بك في TAHAWY STORE\n\nنعتذر، البوت متوقف مؤقتًا. جرب تاني بعد شوية 🙏"
    send_buttons(wa_id, body, buttons=[("cmd:support", "🛟 للشكوى والدعم")])


SESSION_LOCKS = {}
SESSION_LOCKS_LOCK = threading.Lock()


def _session_guard(wa_id):
    with SESSION_LOCKS_LOCK:
        lk = SESSION_LOCKS.get(wa_id)
        if lk is None:
            lk = threading.Lock()
            SESSION_LOCKS[wa_id] = lk
        return lk


def handle_message(msg):
    """Serialise one customer's messages: two deliveries must not both act on
    the same step (which would create two orders from one conversation)."""
    wa_id = (msg.get("from") or "").strip()
    if not wa_id:
        return
    with _session_guard(wa_id):
        return _handle_message_inner(msg)


def _handle_message_inner(msg):
    wa_id = (msg.get("from") or "").strip()
    if not wa_id:
        return
    name = ((msg.get("profile") or {}).get("name") or "").strip()
    mtype = msg.get("type")

    # one state for both channels: the panel's maintenance / prayer / off switches
    try:
        if is_customer_blocked(wa_id):
            # A customer in the middle of an order keeps his place: he is told
            # where he stopped, and the session is left exactly as it is.
            sess = wa_state.get(wa_id) or {}
            step = sess.get("step")
            if step and step not in WA_SESSION_IDLE_STEPS:
                hint = {
                    "player_id": "كنت بتكتب ID اللاعب",
                    "proof": "كنت هتبعت اسكرين التحويل",
                    "sender": "كنت هتكتب رقم المحوّل",
                }.get(step, "كنت في نص الطلب")
                send_text(
                    wa_id,
                    customer_closed_text()
                    + "\n\n📌 طلبك محفوظ عندنا — " + hint + ".\n"
                    "لما نفتح، كمّل من نفس الخطوة، مش محتاج تبدأ من الأول 🙏",
                )
            else:
                wa_send_closed(wa_id)
            return
    except Exception as e:
        print("wa closure check failed", e)

    # A customer talking to the bot is the shop working, whatever he sends.
    try:
        note_activity()
    except Exception:
        pass

    if mtype == "text":
        handle_text(wa_id, (msg.get("text") or {}).get("body", ""), name)
    elif mtype == "image":
        img = msg.get("image") or {}
        handle_image(wa_id, img.get("id"), img.get("mime_type"), name)
    elif mtype == "interactive":
        inter = msg.get("interactive") or {}
        lr = inter.get("list_reply") or {}
        br = inter.get("button_reply") or {}
        rid = (lr.get("id") or br.get("id") or "").strip()
        title = (lr.get("title") or br.get("title") or "").strip()
        log("interactive reply", rid or title)
        if rid in ("idok", "idno"):
            sess = get_session(wa_id, name)
            if sess.get("step") == "confirm_id":
                confirm_player_id(wa_id, sess, rid == "idok")
            else:
                send_buttons(wa_id, "مفيش حاجة مستنية تأكيد دلوقتي.")
            return
        if rid.startswith("pkg:"):
            pkg = rid[4:]
            if pkg in PRICE:
                choose_package(wa_id, pkg, name)
                return
        if rid == "cmd:menu":
            new_session(wa_id, name)
            send_packages(wa_id)
            return
        if rid == "cmd:support":
            support_intro(wa_id, name)
            return
        if rid.startswith("pay:"):
            handle_text(wa_id, "تم التحويل", name)
            return
        handle_text(wa_id, title or rid, name)
    elif mtype == "button":
        reply = (msg.get("button") or {}).get("text", "")
        handle_text(wa_id, reply, name)
    else:
        send_buttons(wa_id, "محتاج رد بالكتابة أو صورة التحويل 📸")


def process(payload):
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for msg in value.get("messages") or []:
                mid = msg.get("id")
                with seen_lock:
                    if mid and mid in seen:
                        continue
                    if mid:
                        seen.append(mid)
                        if len(seen) > 500:
                            del seen[:250]
                try:
                    handle_message(msg)
                except Exception as e:
                    # Never leave the customer with silence, and never let a
                    # failed order attempt vanish without telling the admin.
                    log("handler error", mask(msg.get("from")), type(e).__name__, mask_text(e, 160))
                    traceback.print_exc()
                    wa_id = (msg.get("from") or "").strip()
                    if wa_id:
                        try:
                            send_buttons(wa_id, "حصلت مشكلة مؤقتة عندنا 🙏\nابعت رسالتك تاني")
                        except Exception as e2:
                            log("customer apology failed", mask(wa_id), repr(e2)[:120])
                        try:
                            bot.send_message(
                                ADMIN,
                                "⚠️ رسالة واتساب فشلت من " + mask(wa_id) + "\n"
                                + type(e).__name__ + ": " + mask_text(e) + "\n"
                                + "العميل اتبعتله اعتذار — لو كان طلب، مش هيوصلك، فخليه يبعته تاني.",
                            )
                        except Exception as e3:
                            log("admin failure notice failed", repr(e3)[:120])



# ---------------------------------------------------------------- wa web hooks
# ---------------------------------------------------------------- web

def rss_mb():
    """Resident memory of this process, in MB. 0 when it cannot be read."""
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        pass
    try:
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    except Exception:
        return 0


def tesseract_version():
    """Empty when the runtime has no Tesseract, so /health says which image it is."""
    try:
        out = subprocess.run([os.environ.get("TESSERACT_BIN", "tesseract"), "--version"],
                             capture_output=True, text=True, timeout=5)
        return (out.stdout or out.stderr or "").splitlines()[0][:40]
    except Exception:
        return ""


def tesseract_langs():
    """The language data actually installed in this image."""
    try:
        out = subprocess.run([os.environ.get("TESSERACT_BIN", "tesseract"), "--list-langs"],
                             capture_output=True, text=True, timeout=5)
        lines = [l.strip() for l in (out.stdout or "").splitlines()[1:] if l.strip()]
        return lines[:12]
    except Exception:
        return []


@app.get("/health")
def health():
    return {
        "ok": True,
        "memory_mb": rss_mb(),
        # One field a keyword monitor can watch: true only when this process is
        # actually serving - polling its Telegram side and able to accept Meta's
        # signed webhooks. Operator choices (auto mode, bot enabled) are not in
        # it, so switching the shop to manual at night is not an outage.
        "serving": bool(POLL_TELEGRAM and WA_APP_SECRET),
        "receipt_ocr": bool(WA_RECEIPT_OCR and receipt_ocr is not None),
        "tesseract": tesseract_version(),
        "tesseract_langs": tesseract_langs(),
        "configured": bool(WA_TOKEN and WA_PHONE_ID),
        "telegram_polling": POLL_TELEGRAM,
        "signature_enforced": bool(WA_APP_SECRET),
        "bot_enabled": state.get("bot_enabled"),
        "auto_mode": state.get("auto_mode"),
        "recovery": RECOVERY_STATUS,
    }


@app.post("/ocr-probe")
def ocr_probe():
    """Read an image posted to this endpoint. Off unless OCR_PROBE_TOKEN is set.

    It exists so the reading can be proven on a deployed image with real
    screenshots without sending anything through WhatsApp. It reads only; it
    never replies, never records an order and never touches a session.
    """
    token = os.environ.get("OCR_PROBE_TOKEN", "").strip()
    if not token or receipt_ocr is None:
        return {"ok": False, "error": "not enabled"}, 404
    if request.headers.get("X-Probe-Token", "") != token:
        return {"ok": False, "error": "forbidden"}, 403
    raw = request.get_data() or b""
    if not raw:
        return {"ok": False, "error": "no image"}, 400
    started = time.time()
    try:
        read = receipt_ocr.read_receipt(raw)
    except Exception as e:
        return {"ok": False, "error": repr(e)[:160], "elapsed": round(time.time() - started, 2)}, 500
    return {"ok": True, "amount": read.get("amount"), "package": read.get("package"),
            "reason": read.get("reason", ""), "elapsed": round(time.time() - started, 2),
            "tesseract": tesseract_version(), "langs": tesseract_langs()}


@app.get("/webhook")
def verify():
    args = request.args
    if args.get("hub.mode") == "subscribe" and args.get("hub.verify_token") == WA_VERIFY_TOKEN:
        return args.get("hub.challenge", ""), 200
    return "forbidden", 403


@app.post("/webhook")
def webhook():
    raw = request.get_data()
    if not WA_APP_SECRET:
        # Fail closed. Without the app secret there is no way to tell Meta from
        # anyone else, so nothing is accepted. This must never silently pass.
        log("REJECTED webhook: APP_SECRET is not set, refusing every event")
        return "app secret not configured", 403
    header = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(WA_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not header or not hmac.compare_digest(expected, header):
        log("REJECTED webhook: bad or missing signature")
        return "forbidden", 403
    try:
        payload = request.get_json(force=True, silent=True) or {}
    except Exception:
        payload = {}
    threading.Thread(target=process, args=(payload,), daemon=True).start()
    return "ok", 200




POLL_TELEGRAM = os.environ.get("POLL_TELEGRAM", "1").strip().lower() not in ("0", "false", "no")

if WA_APP_SECRET:
    print("webhook signatures: ENFORCED (APP_SECRET set)")
else:
    print("webhook signatures: APP_SECRET MISSING - every WhatsApp webhook POST will be refused")

if POLL_TELEGRAM:
    threading.Thread(target=run_bot, daemon=True).start()
else:
    print("POLL_TELEGRAM=0 - telegram polling disabled for this instance")

RECOVERY_ATTEMPTS = 3
RECOVERY_RETRY_WAIT = 5

# How many recent message ids ride on the panel. The panel is one Telegram
# message (4096 characters), so this stays small on purpose.
SEEN_PERSIST_MAX = 20
ORDER_MSGS_PERSIST_MAX = 40

# Latest recovery outcome, mirrored on /health so a silent thread cannot hide.
RECOVERY_STATUS = "not started"


def rlog(*parts):
    """Recovery log line: always flushed, never buffered."""
    print(*parts, flush=True)


def set_recovery(status):
    global RECOVERY_STATUS
    RECOVERY_STATUS = status
    rlog("startup recovery status:", status)


def startup_panel_cleanup():
    rlog("startup recovery thread started")
    rlog("test-number exemption:", "off" if not WA_TEST_NUMBERS else "on for %d number(s)" % len(WA_TEST_NUMBERS))
    rlog("player-name lookup:", "on" if WA_NAME_LOOKUP else "off")
    set_recovery("thread started")
    time.sleep(5)
    if not POLL_TELEGRAM:
        rlog("startup panel cleanup skipped: not the polling instance")
        set_recovery("skipped: not the polling instance")
        return
    # Telegram is the source of record. Retry only when the call itself failed;
    # a definitive answer (no pin, no state line) is reported and not retried.
    status = "error"
    for attempt in range(1, RECOVERY_ATTEMPTS + 1):
        rlog("startup state recovery attempt", str(attempt) + "/" + str(RECOVERY_ATTEMPTS))
        set_recovery("attempt " + str(attempt) + "/" + str(RECOVERY_ATTEMPTS))
        try:
            status = load_state_from_panel()
        except Exception as e:
            rlog("startup state recovery crashed:", repr(e)[:200])
            status = "error"
        if status != "error":
            break
        if attempt < RECOVERY_ATTEMPTS:
            time.sleep(RECOVERY_RETRY_WAIT)
    if status == "recovered":
        rlog("startup state recovery: OK - panel state applied")
    elif status == "no_pin":
        rlog("startup state recovery: no pinned panel yet - running on defaults, nothing was overwritten")
    elif status == "no_state_line":
        rlog("startup state recovery: pinned panel has no state line yet - running on defaults until the first panel redraw")
    else:
        rlog("startup state recovery GAVE UP after", RECOVERY_ATTEMPTS,
             "attempts - running on defaults; the pinned panel was NOT read and the next panel redraw will overwrite its state line")
    try:
        cleanup_panels()
        rlog("startup panel cleanup done")
    except Exception as e:
        rlog("startup panel cleanup failed:", repr(e)[:200])
        set_recovery("cleanup failed: " + status)
        return
    # A boot must leave a panel behind: it is the only durable state, and the
    # cleanup above used to leave the chat with none until something happened.
    # Skip it when recovery errored, so an unread panel is never overwritten.
    if status == "error":
        rlog("startup panel redraw skipped: the old panel could not be read")
        set_recovery("done: " + status)
        return
    try:
        drawn = send_admin_panel("لوحة تحكم البوت — بعد إعادة التشغيل")
        rlog("startup panel redraw:", "ok" if drawn else "failed")
        rlog("startup command menu:", "ok" if register_commands() else "failed")
        set_recovery("done: " + status + ("" if drawn else " (redraw failed)"))
    except Exception as e:
        rlog("startup panel redraw failed:", repr(e)[:200])
        set_recovery("done: " + status + " (redraw failed)")

threading.Thread(target=startup_panel_cleanup, daemon=True).start()

if os.environ.get("WA_REMINDERS", "1").strip().lower() not in ("0", "false", "no"):
    threading.Thread(target=reminder_loop, daemon=True).start()

if os.environ.get("WA_QUIET_ALERT", "1").strip().lower() not in ("0", "false", "no"):
    threading.Thread(target=quiet_alert_loop, daemon=True).start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
