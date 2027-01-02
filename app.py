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
import urllib.error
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


# Whether the switches came off the disk. When they did not, the process must
# not sit on a compiled default: manual is the only safe place to stand.
STATE_FROM_FILE = {"ok": False}


def load_bot_state():
    try:
        with open(BOT_STATE_FILE, "r") as f:
            d = json.load(f)
    except Exception as e:
        # No usable file: the store runs manual until the panel is read. A bot
        # that opens itself is worse than one that waits for a tap.
        state["auto_mode"] = False
        print("bot state file unreadable (" + repr(e)[:80] + ") - running MANUAL until the panel is read")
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
        STATE_FROM_FILE["ok"] = "auto_mode" in d
        print("bot state loaded", state["auto_mode"], state["bot_enabled"], state["maintenance_until"])
    except Exception as e:
        state["auto_mode"] = False
        STATE_FROM_FILE["ok"] = False
        print("bot state load failed", e, "- running MANUAL until the panel is read")


STATE_PREFIX = "state:"


# A guarded probe can run the real flow inside this process with the Telegram
# sends captured instead of delivered: what the customer would have seen and
# what the card would have said, without a message leaving the bot.
PROBE = threading.local()


def probe_capture(kind, body):
    if not getattr(PROBE, "on", False):
        return False
    try:
        PROBE.out.append((kind, body))
    except Exception:
        pass
    return True



WA_SESSION_FIELDS = ("step", "name", "pkg", "pubg", "pubg_pending", "id_confirmed",
                     "amount", "amount_ok", "sender", "sender_pending", "proof_type",
                     "proof_media_id", "order_id", "ocr_amount", "ocr_package", "ts",
                     "abandon_sent")
WA_SESSION_PERSIST_MAX = 5
WA_SESSION_IDLE_STEPS = ("menu", "done", "closed")
# A customer on WhatsApp puts the phone down and comes back. Within this window
# he resumes exactly where he stopped, across a deploy too; past it the order
# starts fresh, because the screenshot and the price may have moved.
WA_SESSION_TTL_MIN = 30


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


ORDERS_PERSIST_MAX = 8
orders = {}
orders_lock = threading.Lock()
# The panel carrier holds only the newest few records, so a pending order could
# fall out of it and a restart then orphaned its card ("مفيش بيانات للطلب").
# Every change is written here as well, and read back at boot before the panel.
ORDERS_FILE = "orders_store.json"
ORDERS_RESTORED = {"count": 0, "at": None}


def save_orders_file():
    """Write every order record to disk. Never raises."""
    try:
        with orders_lock:
            rows = {k: dict(v) for k, v in orders.items()}
        # The card message ids travel with the records: a button press after a
        # restart has to find the card it belongs to, or the rebuilt card is
        # posted again and the chat fills with duplicates.
        try:
            with card_msgs_lock:
                mids = {str(k): int(v) for k, v in card_msgs.items()}
        except Exception:
            mids = {}
        tmp = ORDERS_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"at": int(time.time()), "orders": rows, "card_msgs": mids},
                      f, ensure_ascii=False)
        os.replace(tmp, ORDERS_FILE)
    except Exception as e:
        print("orders file save failed", mask_text(e, 120), flush=True)


def load_orders_file():
    """Read the records back at boot. Returns how many were added."""
    try:
        with open(ORDERS_FILE) as f:
            doc = json.load(f)
    except FileNotFoundError:
        return 0
    except Exception as e:
        print("orders file load failed", mask_text(e, 120), flush=True)
        return 0
    rows = doc.get("orders") if isinstance(doc, dict) else None
    if not isinstance(rows, dict):
        return 0
    added = 0
    with orders_lock:
        for oid, rec in rows.items():
            if isinstance(rec, dict) and oid not in orders:
                orders[oid] = rec
                added += 1
    try:
        load_card_msgs(doc.get("card_msgs") or {})
    except Exception:
        pass
    ORDERS_RESTORED["count"] = added
    ORDERS_RESTORED["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print("orders restored from disk:", added, flush=True)
    return added


def load_card_msgs(mids):
    """Card message ids from the disk copy, so a button still finds its card."""
    if not isinstance(mids, dict):
        return 0
    added = 0
    for oid, mid in mids.items():
        try:
            with card_msgs_lock:
                if str(oid) not in card_msgs:
                    card_msgs[str(oid)] = int(mid)
                    added += 1
        except (TypeError, ValueError):
            pass
    if added:
        print("card message ids restored from disk:", added, flush=True)
    return added


def orders_store_check():
    """What the order store holds right now, and how fresh the disk copy is."""
    try:
        with orders_lock:
            total = len(orders)
            pending = sum(1 for r in orders.values()
                          if (r or {}).get("status") not in ("ok", "no"))
        try:
            age = int(time.time() - os.path.getmtime(ORDERS_FILE))
            size = os.path.getsize(ORDERS_FILE)
        except Exception:
            age, size = None, None
        return {"orders": total, "pending": pending, "file_age_s": age,
                "file_bytes": size, "restored_on_boot": ORDERS_RESTORED["count"],
                "restored_at": ORDERS_RESTORED["at"]}
    except Exception as e:
        return {"error": repr(e)[:120]}


ORDER_FIELDS = ("status", "pkg", "pubg", "wa", "amount", "ts",
                "key", "paid_at", "late")


def _pack_orders():
    """The order record that must survive a restart and the message cleanup."""
    try:
        with orders_lock:
            # Pending orders first: a card that is still waiting must never be
            # trimmed away by newer decided ones.
            all_keys = list(orders)
            pending_keys = [k for k in all_keys
                            if (orders[k] or {}).get("status") not in ("ok", "no")]
            decided_keys = [k for k in all_keys if k not in pending_keys]
            keys = pending_keys + decided_keys[-ORDERS_PERSIST_MAX:]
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
                    "b": str(rec.get("who", ""))[:12],
                    # Who to answer on, and when his transfer was confirmed:
                    # the late rule counts from this moment and has to survive
                    # a deploy, otherwise the clock starts again every restart.
                    "k": str(rec.get("key", ""))[:24],
                    "pn": str(rec.get("pname") or "")[:40],
                    "pa": int(rec.get("paid_at") or 0),
                    "lt": int(rec.get("late") or 0),
                    # The proof photo's Telegram file id: the image itself is
                    # never packed, but this is enough to send it again from the
                    # file Telegram keeps. Only for orders still waiting - a
                    # decided order needs no photo and the panel is a budget.
                    "pf": (str(rec.get("proof_file") or "")[:220]
                           if rec.get("status") not in ("ok", "no") else ""),
                    # The card's message id, so a nudge can still be a reply to
                    # the order after a restart instead of a loose message.
                    "m": int(card_msg_of(k) or 0),
                    # The wallet number the customer paid from: the card and
                    # every reminder read it, so a restart must not lose it.
                    "wn": str(rec.get("walletNumber") or "")[:20],
                }
            return out
    except Exception as e:
        print("orders pack failed", repr(e)[:120], flush=True)
        return {}


def _unpack_orders(packed):
    try:
        with orders_lock:
            for oid, val in packed.items():
                if isinstance(val, dict) and val.get("m"):
                    # Restored before the skip below: the card id is useful even
                    # when the order record is already in memory.
                    remember_card_msg(oid, val.get("m"))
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
                        "who": val.get("b", ""),
                        "key": val.get("k", ""),
                        "pname": str(val.get("pn") or ""),
                        "paid_at": int(val.get("pa") or 0),
                        "late": int(val.get("lt") or 0),
                        "proof_file": str(val.get("pf") or ""),
                        "walletNumber": str(val.get("wn") or ""),
                    }
                else:
                    orders[oid] = {"status": val}
    except Exception as e:
        print("orders restore failed", repr(e)[:120], flush=True)


def record_order(order_id, pkg="", pubg="", wa_id="", amount=None, sender=""):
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
        # The full key is what a message to this customer needs; the masked one
        # above is what a human may read. The moment the order is open is the
        # moment the transfer was confirmed, and the late clock starts here.
        rec["key"] = str(wa_id or "")[:24]
        rec["paid_at"] = int(time.time())
        # The number the money came from, on the record: the card, the reminder
        # and every rebuild read it from here, so it must outlive the session.
        wallet = valid_wallet_number(sender)
        if wallet:
            rec["walletNumber"] = wallet
            rec["sender"] = wallet
    save_orders_file()
    # The panel is the copy that survives a restart onto a fresh container: the
    # disk file goes with the container, the pinned message does not.
    try:
        save_state_now()
    except Exception as e:
        rlog("panel save after a new order failed:", str(order_id), repr(e)[:120])


# ---------------------------------------------------------------- customers
# What a returning customer ordered with last time. The panel carrier cannot
# hold a directory - measured, it tops out around 25 customers - so the
# directory lives as a JSON document in the admin chat. Telegram keeps the file,
# so it survives deploys and spin-downs, and only its id rides in the panel.
CUSTOMERS_MAX = 300
CUSTOMERS_OFFER_DAYS = 180
# Where the customer directory file is kept, if anywhere. Empty means it is not
# written out at all: the list lives only in this process, and after a restart a
# returning customer is simply asked for his id again. A private channel or group
# id here keeps the memory across restarts without leaving a file in the admin
# chat, which is the chat his customers' orders already land in.
CUSTOMERS_CHAT = str(os.environ.get("CUSTOMERS_CHAT") or ADMIN).strip()
# Kill switch for the returning-customer offers: set WA_OFFER_LAST=0 in the
# environment and every customer is asked to type, exactly as before.
WA_OFFER_LAST = os.environ.get("WA_OFFER_LAST", "1").strip().lower() not in ("0", "false", "no")
customers = {}
customers_lock = threading.Lock()
customers_doc = {"file_id": None, "msg_id": None}


def customers_get(wa_id):
    with customers_lock:
        rec = customers.get(str(wa_id))
        return dict(rec) if rec else None


def customers_apply(d):
    if not isinstance(d, dict):
        return False
    c = d.get("c")
    if not isinstance(c, dict):
        return False
    with customers_lock:
        for k, v in c.items():
            if isinstance(v, dict):
                customers[str(k)] = {kk: vv for kk, vv in v.items() if isinstance(kk, str)}
    try:
        if d.get("n"):
            counter["n"] = max(int(counter.get("n") or 0), int(d["n"]))
    except Exception:
        pass
    return True


def customers_payload():
    with customers_lock:
        return {"v": 1,
                "n": int(counter.get("n") or 0),
                "c": {k: {kk: vv for kk, vv in v.items() if vv} for k, v in customers.items()}}


CUSTOMERS_SAVE_GAP = 180  # seconds between two uploads of the directory
_customers_saved = {"at": 0, "hash": "", "pending": False}


def customers_save(force=False):
    """Upload the directory as a document in the admin chat, keep its id.

    The pointer is written into the panel before the old copy is deleted, so a
    crash in between can never leave the directory pointing at nothing. Two
    guards keep the chat quiet: an upload only happens when the directory
    actually changed, and never twice inside CUSTOMERS_SAVE_GAP seconds - a
    change that arrives in between rides on the next save.
    """
    try:
        raw = json.dumps(customers_payload(), ensure_ascii=False,
                         separators=(",", ":")).encode()
    except Exception as e:
        log("customers encode failed", repr(e)[:100])
        return False
    if not CUSTOMERS_CHAT:
        # No archive chat set: keep the list in memory only. Nothing is posted,
        # so no file appears in front of him.
        return True
    stamp = hashlib.sha256(raw).hexdigest()[:16]
    now = time.time()
    if not force:
        if stamp == _customers_saved["hash"]:
            return True
        if now - float(_customers_saved["at"] or 0) < CUSTOMERS_SAVE_GAP:
            _customers_saved["pending"] = True
            return True
    old_msg = customers_doc.get("msg_id")
    try:
        msg = _call_with_timeout(bot.send_document, CUSTOMERS_CHAT, ("customers.json", raw),
                                 disable_notification=True)
    except Exception as e:
        log("customers save failed", repr(e)[:120])
        return False
    fid = getattr(getattr(msg, "document", None), "file_id", None)
    if not fid:
        log("customers save: telegram returned no file id")
        return False
    customers_doc["file_id"] = fid
    customers_doc["msg_id"] = getattr(msg, "message_id", None)
    _customers_saved["at"] = now
    _customers_saved["hash"] = stamp
    _customers_saved["pending"] = False
    try:
        save_state_now()
    except Exception as e:
        log("customers pointer not saved", repr(e)[:100])
    if old_msg and old_msg != customers_doc.get("msg_id"):
        try:
            bot.delete_message(CUSTOMERS_CHAT, old_msg)
        except Exception:
            pass
    log("customers saved:", len(customers))
    return True


def customers_load():
    """Read the directory back from Telegram. Called once after recovery."""
    fid = customers_doc.get("file_id")
    if not fid:
        return False
    for attempt in range(1, 4):
        try:
            f = _call_with_timeout(bot.get_file, fid)
            path = getattr(f, "file_path", None)
            if not path:
                log("customers load: no file path")
                return False
            r = requests.get("https://api.telegram.org/file/bot" + TOKEN + "/" + path, timeout=20)
            if r.status_code >= 300:
                log("customers download failed", r.status_code)
            else:
                ok = customers_apply(json.loads(r.content.decode("utf-8")))
                log("customers loaded:", len(customers))
                return ok
        except Exception as e:
            log("customers load failed attempt", str(attempt) + "/3", repr(e)[:120])
        time.sleep(3)
    return False


def customers_remember(wa_id, pid=None, sender=None):
    """Remember what this number ordered with last time, then save."""
    wa_id = str(wa_id or "")
    if not wa_id:
        return False
    now = int(time.time())
    with customers_lock:
        rec = customers.setdefault(wa_id, {})
        rec["n"] = int(rec.get("n") or 0) + 1
        if pid:
            rec["p"] = str(pid)
            rec["pt"] = now
        if sender:
            rec["s"] = str(sender)
            rec["st"] = now
        rec["t"] = now
        if len(customers) > CUSTOMERS_MAX:
            keep = sorted(customers, key=lambda k: customers[k].get("t") or 0)
            for k in keep[:len(customers) - CUSTOMERS_MAX]:
                customers.pop(k, None)
    return customers_save()


def customers_note_delivered(wa_id):
    """Count one shipped order against this buyer, where a restart cannot lose it.

    The order records keep only the last few across a restart, so on their own
    they cannot answer "did this buyer ever get an order from us?". The customer
    directory is the document that survives, and it is written off the request
    thread: a press must not wait on a Telegram upload.
    """
    wa_id = str(wa_id or "")
    if not wa_id:
        return False
    with customers_lock:
        rec = customers.setdefault(wa_id, {})
        rec["d"] = int(rec.get("d") or 0) + 1
        rec["dt"] = int(time.time())
    try:
        threading.Thread(target=customers_save, daemon=True).start()
    except Exception:
        customers_save()
    return True


def customer_history_line(wa_id):
    """One plain line for the card. No judgement, no flags, no colours."""
    rec = customers_get(wa_id) or {}
    try:
        done = int(rec.get("n") or 0)
    except Exception:
        done = 0
    if done <= 0:
        return "🧾 عميل جديد"
    word = "أوردر" if done == 1 else "أوردرات"
    return "🧾 عميل قديم — " + str(done) + " " + word + "، آخر مرة " + _age_text(rec.get("t"))


# ------------------------------------------------------------ wallet warning
# The one line he reads before «تم الشحن»: the same words the store's card
# carries, so the same rule covers both places an order arrives. It shows when
# the buyer has no earlier delivered order here, or when the order is large.
# 500 EGP is where an order stops being small; below it, only a buyer with no
# delivered order gets the line. Evidence missing reads as "no delivered
# order": a warning on the wrong order costs him a look, a missing warning
# costs him the money.
BIG_ORDER_EGP = 500


def delivered_before(wa_id, pubg=None, order_id=None):
    """True only when this buyer already had an order that was really shipped.

    Two sources, because neither is complete alone: the delivered count in the
    customer directory (survives restarts, but only counts orders shipped since
    it was added) and the order records (everything since boot, and only the
    last few across a restart). A rejected or still-open order is not evidence.
    """
    try:
        rec = customers_get(wa_id) or {}
        if int(rec.get("d") or 0) > 0:
            return True
    except Exception:
        pass
    key = str(wa_id or "")[:24]
    pid = str(pubg or "")
    try:
        with orders_lock:
            recs = list(orders.items())
    except Exception:
        return False
    for oid, r in recs:
        if order_id and str(oid) == str(order_id):
            continue
        if r.get("status") != "ok" and not r.get("delivered_at"):
            continue
        if (key and str(r.get("key") or "") == key) or (pid and str(r.get("pubg") or "") == pid):
            return True
    return False


def wallet_warning(wa_id, pubg, price, order_id=None, status=None):
    """The line itself, or an empty string when the order needs no warning."""
    if status in ("ok", "no"):
        return ""
    try:
        big = int(price or 0) >= BIG_ORDER_EGP
    except Exception:
        big = True
    fresh = not delivered_before(wa_id, pubg, order_id)
    if not big and not fresh:
        return ""
    if big and fresh:
        why = "أول طلب للعميل ده وطلب كبير"
    elif big:
        why = "طلب كبير"
    else:
        why = "أول طلب للعميل ده"
    return "🚨 " + why + " — متضغطش «تم الشحن» قبل ما تشوف الفلوس في المحفظة"


def wallet_warning_check():
    """The wallet line proved from outside, on made-up orders only.

    /health reads this. It answers the question the card cannot: is the rule
    live in the process that is serving, and does it still warn where it must?
    Nothing here touches a real order or a real customer.
    """
    key = "health:check"
    try:
        fresh_small = wallet_warning(key, "00000000000", 40)
        with customers_lock:
            had = key in customers
            if not had:
                customers[key] = {"n": 1, "d": 1}
        try:
            known_small = wallet_warning(key, "00000000000", 40)
            big = wallet_warning(key, "00000000000", BIG_ORDER_EGP)
        finally:
            with customers_lock:
                if not had:
                    customers.pop(key, None)
    except Exception as e:
        return "broken: " + repr(e)[:60]
    if not fresh_small:
        return "silent on a first order"
    if known_small:
        return "warns on a known buyer"
    if not big:
        return "silent on a large order"
    return "on (" + str(BIG_ORDER_EGP) + " EGP and up, or a first order)"


def _age_text(ts):
    try:
        days = int((time.time() - int(ts)) // 86400)
    except Exception:
        return ""
    if days <= 0:
        return "النهاردة"
    if days == 1:
        return "امبارح"
    if days == 2:
        return "من يومين"
    if days <= 10:
        return "من " + str(days) + " أيام"
    if days < 30:
        return "من " + str(days) + " يوم"
    months = days // 30
    return "من شهر" if months == 1 else "من " + str(months) + " شهور"


def _too_old(ts):
    try:
        return (time.time() - int(ts)) > CUSTOMERS_OFFER_DAYS * 86400
    except Exception:
        return True


def offer_last_id(wa_id, s, pkg):
    """Offer the id he used last time, with how old it is, as a question."""
    if not WA_OFFER_LAST:
        return False
    rec = customers_get(wa_id) or {}
    pid = str(rec.get("p") or "")
    ts = rec.get("pt") or rec.get("t")
    if not pid or _too_old(ts):
        return False
    s["step"] = "offer_id"
    send_buttons(
        wa_id,
        "✅ اخترت " + PRODUCT_LABEL.get(pkg, str(pkg)) + " — " + str(PRICE.get(pkg)) + " جنيه\n\n"
        "الـ ID اللي استخدمته قبل كده:\n\n" + pid + "\n\n"
        "آخر مرة: " + _age_text(ts) + "\n\nهو نفسه؟",
        [("lastid_yes", "✅ أيوه"), ("lastid_no", "❌ لأ، هكتبه")],
    )
    return True


def offer_last_sender(wa_id, s):
    """Offer the number he transferred from last time, with its age."""
    if not WA_OFFER_LAST:
        return False
    rec = customers_get(wa_id) or {}
    snd = str(rec.get("s") or "")
    ts = rec.get("st") or rec.get("t")
    if not snd or _too_old(ts):
        return False
    s["step"] = "offer_sender"
    send_buttons(
        wa_id,
        "وصلتنا الصورة ✅\n"
        "بس لسه ما وصلناش تأكيد التحويل — الطلب هيتشحن بعد ما نتأكد.\n\n"
        "الرقم اللي حوّلت منو قبل كده:\n\n" + snd + "\n\n"
        "آخر مرة: " + _age_text(ts) + "\n\nهو نفسه؟",
        [("lastsnd_yes", "✅ أيوه"), ("lastsnd_no", "❌ لأ، هكتبه")],
    )
    return True


def order_status(order_id):
    with orders_lock:
        return (orders.get(order_id) or {}).get("status")


def set_order_status(order_id, status):
    with orders_lock:
        rec = orders.setdefault(order_id, {})
        rec["status"] = status
    save_orders_file()
    try:
        save_state_now()
    except Exception as e:
        rlog("panel save after a status change failed:", str(order_id), repr(e)[:120])


def state_payload(level=0):
    """The state of record. `level` trims it to fit the panel's 4096 characters."""
    # Short tails, not full ids: a wamid is ~50 characters and twenty of them
    # push the sessions out of the panel. Ten characters still identify a
    # redelivery, which is all this list is for.
    seen_part = ([m[-10:] for m in seen[-SEEN_PERSIST_MAX:]] if level == 0
                 else ([m[-10:] for m in seen[-5:]] if level == 1 else []))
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
        # Where the customer directory lives: a document in the admin chat.
        "cust": {"f": customers_doc.get("file_id"), "m": customers_doc.get("msg_id")}
        if customers_doc.get("file_id")
        else {},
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
                    if mid and mid not in seen_tails:
                        seen_tails.add(mid)
                if len(seen_tails) > 500:
                    seen_tails.clear()
        if isinstance(d.get("wa_sessions"), list):
            _unpack_wa_sessions(d["wa_sessions"])
        if isinstance(d.get("orders"), dict):
            _unpack_orders(d["orders"])
        if isinstance(d.get("cust"), dict) and d["cust"].get("f"):
            customers_doc["file_id"] = d["cust"]["f"]
            customers_doc["msg_id"] = d["cust"].get("m")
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
    payload = carrier_decode_any(text)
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
load_orders_file()


LAST_FACE = {"line": None}


def panel_face_loop():
    """Keep the pinned line true after a window ends by itself.

    Maintenance, the night close, the prayer pause and the 9am open all end on
    their own, and nothing used to redraw the panel when they did: the line kept
    saying "صيانة" after the shop was already serving customers again, which
    reads as an outage he cannot see the end of.
    """
    tick = threading.Event()
    while True:
        tick.wait(60)
        try:
            line = panel_face_line()
            if LAST_FACE["line"] is None:
                LAST_FACE["line"] = line
                continue
            if line != LAST_FACE["line"]:
                if save_state_now():
                    LAST_FACE["line"] = line
                    rlog("panel line refreshed:", line)
        except Exception as e:
            print("panel line loop error", mask_text(e))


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
    m.add(types.InlineKeyboardButton("🛟 التواصل مع الدعم", callback_data="support"))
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

def bot_state_text():
    """The bot's own state, the line that sits on the panel as a button."""
    closed, reason, left, prayer = get_closure_status()
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        left2 = int((state["maintenance_until"] - now_cairo()).total_seconds())
        return f"⚪ الحالة والوقت المتبقي للصيانة: {fmt_left(left2)}"
    if closed and reason == "prayer":
        return f"⚪ باقي من توقف الصلاة: {fmt_left(left)}"
    if closed and reason == "night":
        return f"⚪ باقي على فتح المتجر: {fmt_left(left)}"
    if not state["bot_enabled"]:
        return "⚪ حالة البوت: متوقف نهائي"
    if not state["auto_mode"]:
        return "⚪ حالة البوت: يدوي - شغال 24 ساعة"
    return "⚪ حالة البوت: شغال تلقائي"


def admin_panel_markup():
    """The panel's buttons, top to bottom, in the layout Sameh drew.

    Telegram lays a keyboard row out in the order the buttons are added, so the
    button he wants on the left is always added first: automatic mode on the
    left and off on the right, then the bot's state on the left and stopping it
    on the right. Every row is added exactly as he asked, including the second
    «إيقاف وضع البوت» on a row of its own.
    """
    m = types.InlineKeyboardMarkup()
    closed, reason, left, prayer = get_closure_status()
    if closed and reason == "prayer":
        m.add(types.InlineKeyboardButton("🔓 تخطي التوقف للصلاة", callback_data="adm_skip_prayer"))
    # 1) the store's announcement: one long line, a row of its own
    m.add(types.InlineKeyboardButton(panel_face_line(), callback_data="adm_status"))
    # 2) automatic mode: on the left, off on the right
    # He put إيقاف on the left and تفعيل on the right. Telegram lays a row out
    # in the order the buttons are added (checked on his own order card: the
    # first button in the row is the one on the left), so إيقاف is added first.
    m.add(types.InlineKeyboardButton("🟣 إيقاف الاوتوماتيك", callback_data="adm_auto_off"),
          types.InlineKeyboardButton("🟢 تفعيل الاوتوماتيك", callback_data="adm_auto_on"))
    # 3) maintenance on a row of its own
    m.add(types.InlineKeyboardButton("🟡 صيانة 20 دقيقة", callback_data="adm_maintenance_20"))
    # 4) stopping the bot: one button, on its own, at the very bottom
    m.add(types.InlineKeyboardButton("🔴 إيقاف البوت", callback_data="adm_bot_off"))
    return m

PANEL_LOCK = threading.RLock()

# How redraws land: an edit leaves the chat alone, a send is the fallback that
# puts a fresh message and a pin back. Both are counted for /health, so a
# redraw that quietly stopped editing is visible from outside.
PANEL_WRITES = {"edit": 0, "send": 0}

# What the panel message says above its buttons. The store's announcement is a
# button row of its own, so this is only a heading - and the place the state
# carrier rides, which is what a restart reads the panel back from.
SHOP_LINK = "https://t.me/tahawy_store_bot"
PANEL_HEADER = "🎛 لوحة التحكم"
PANEL_FOOTER = "▫️"


def send_admin_panel(text_prefix="لوحة تحكم البوت"):
    # The panel is the state of record and it is written from the Telegram
    # thread and from Flask request threads. Without this lock two redraws can
    # delete each other's message and leave two panels, or none.
    with PANEL_LOCK:
        return _send_admin_panel_locked(text_prefix)


def save_state_now():
    """Write the state carrier to the pinned panel in place: one edit, no new
    message, nothing for the admin chat to scroll past.

    Called after every customer message, because the panel used to be rewritten
    only on order events: a deploy in the middle of a conversation then lost
    whatever step the customer was on.
    """
    save_orders_file()
    mid = state.get("panel_msg_id")
    editor = getattr(bot, "edit_message_text", None)
    if not mid or editor is None:
        return False
    text = None
    for level in (0, 1, 2, 3):
        candidate = _compose_panel("", level)
        if len(candidate) <= PANEL_CHAR_BUDGET:
            text = candidate
            break
    if text is None:
        text = html.escape(panel_face_line(), quote=False) + carrier_encode(pack_state(min_state_payload()))
    with PANEL_LOCK:
        try:
            _call_with_timeout(editor, text=text, chat_id=ADMIN, message_id=mid,
                               reply_markup=admin_panel_markup(), parse_mode="HTML")
            return True
        except Exception as e:
            if "not modified" in str(e).lower():
                return True
            log("panel edit failed", repr(e)[:120])
            try:
                return send_admin_panel()
            except Exception as e2:
                log("PANEL WRITE FAILED - state of record not persisted", repr(e2)[:120])
                return False


PANEL_MAX = 3800  # Telegram's hard limit is 4096; leave room for the markup


def panel_face_line():
    """The store's state in one line: «حالة المتجر:» and the state word.

    Every state is written in the same shape - the label, then the state - so
    the top row reads the same way whatever the shop is doing, and the coloured
    dot still says it at a glance.
    """
    closed, reason, left, prayer = get_closure_status()
    if not state["bot_enabled"]:
        return "🔴 حالة المتجر: متوقف"
    if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
        return "🔧 حالة المتجر: صيانة — باقي " + fmt_left(left)
    if closed and reason == "prayer":
        return "🕌 حالة المتجر: متوقف للصلاة — باقي " + fmt_left(left)
    if closed and reason == "night":
        return "🌙 حالة المتجر: مقفول — يفتح بعد " + fmt_left(left)
    if not state["auto_mode"]:
        return "🟣 حالة المتجر: يعمل — يدوي"
    return "🟢 حالة المتجر: يعمل"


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


def carrier_decode_any(blob):
    """Decode the carrier even when Telegram trimmed the end of the message.

    Telegram drops invisible characters at the ends of a message body, so a
    carrier that sits at the very end comes back short or missing. The carrier
    now rides in the middle of the panel, between two visible lines, and the
    decode walks back from the end until a whole copy lines up.
    """
    payload = carrier_decode(blob)
    if payload is not None:
        return payload
    vals = [ch for ch in (blob or "") if ch in CARRIER_CHARS]
    if len(vals) < 3:
        return None
    for drop in range(1, 10):
        cut = len(vals) - drop
        if cut <= 0 or cut % 3:
            continue
        payload = carrier_decode("".join(vals[:cut]))
        if payload is not None:
            return payload
    return None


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
    # The store's own announcement is the first row of buttons now, so printing
    # it here as well would show it twice. What rides in the text is the header
    # a partner reads and the state carrier nothing can see.
    carried = carrier_encode(pack_state(state_payload(level)))
    # The carrier sits between two visible lines: Telegram trims invisible
    # characters off the ends of a message, which is why a trailing carrier came
    # back empty and every press sent a whole new panel. The second copy at the
    # end is only a fallback for clients that keep it.
    return (html.escape(PANEL_HEADER, quote=False) + "\n" + carried + "\n"
            + PANEL_FOOTER + "\n" + carried)


def _panel_edit_in_place(text_prefix="لوحة تحكم البوت", visible_state=False):
    """Redraw the panel where it stands: one edit, no new message, no pin line.

    Every redraw used to send a fresh message and pin it, so Telegram wrote a
    "pinned message" service line in the admin chat each time - sixteen in one
    day. The panel is the state of record, so this returns True only when the
    edit landed AND the state carrier came back from Telegram unchanged.
    Anything else falls through to the send-and-pin path below, which is the one
    that verifies a brand new message: a redraw must never leave no panel.
    """
    save_orders_file()
    mid = state.get("panel_msg_id")
    editor = getattr(bot, "edit_message_text", None)
    if not mid or editor is None or visible_state:
        return False
    text = None
    for level in (0, 1, 2, 3):
        candidate = _compose_panel(text_prefix, level)
        if len(candidate) <= PANEL_CHAR_BUDGET:
            text = candidate
            break
    if text is None:
        carried = carrier_encode(pack_state(min_state_payload()))
        text = (html.escape(PANEL_HEADER, quote=False) + "\n" + carried + "\n"
                + PANEL_FOOTER + "\n" + carried)
    with PANEL_LOCK:
        try:
            # No parse_mode on the edit: Telegram keeps the invisible carrier
            # when it is not parsing markup, and the header carries no markup of
            # its own (it is a single escaped line).
            msg = _call_with_timeout(editor, text=text, chat_id=ADMIN, message_id=int(mid),
                                     reply_markup=admin_panel_markup())
        except Exception as e:
            if "not modified" in str(e).lower():
                # The panel already says exactly this. Telegram refusing an
                # identical edit is the edit landing, not a failure: it is
                # counted and logged so a redraw is never silent.
                PANEL_WRITES["edit"] += 1
                print("panel edit: no change", (text_prefix or "").split("\n")[0][:60],
                      "msg", mid, flush=True)
                return True
            log("panel edit refused, sending a fresh panel:", repr(e)[:120])
            return False
    echoed = getattr(msg, "text", "") or ""
    got = carrier_decode_any(echoed) if echoed else {"assumed": True}
    if got is None:
        # Telegram did not hand the carrier back on the edit, so the panel
        # cannot be trusted as the state of record: send the one that verifies.
        log("panel edit lost the carrier - sending a fresh panel")
        return False
    PANEL_WRITES["edit"] += 1
    if not echoed:
        # Telegram's edit answer carried no message body at all, so there is
        # nothing to read the carrier back from. The edit itself landed (no
        # exception), and the panel text we sent is what the message now holds;
        # the boot verify still reads the carrier from the pinned message.
        print("panel edited in place (no body echoed):", mid, flush=True)
    try:
        LAST_FACE["line"] = panel_face_line()
    except Exception:
        pass
    # The edited message has to stay the pinned one, or the next boot reads a
    # different message back. A pin of a message already pinned writes no line.
    if _pinned_message_id() != int(mid):
        try:
            _call_with_timeout(bot.pin_chat_message, ADMIN, int(mid), disable_notification=True)
        except Exception as e:
            log("panel re-pin failed", repr(e)[:120])
    print("panel edited in place:", (text_prefix or "").split("\n")[0][:60], "msg", mid, flush=True)
    return True


def _send_admin_panel_locked(text_prefix="لوحة تحكم البوت", visible_state=False):
    # Edit the panel where it is; only a refused edit falls through to the
    # send-and-pin path, which is what leaves a "pinned message" line behind.
    if _panel_edit_in_place(text_prefix, visible_state):
        return True
    # Snapshot before the send: the old panels are deleted only after the new
    # one exists and is pinned, so a failed send can never leave none behind.
    old_ids = _panel_ids_snapshot()
    cleanup_panels()
    face = html.escape(PANEL_HEADER, quote=False)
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
            got = carrier_decode_any(getattr(pinned_now, "text", "") or "")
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
    try:
        LAST_FACE["line"] = panel_face_line()
    except Exception:
        pass
    save_panel_ids()
    PANEL_WRITES["send"] += 1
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

def tg_ask_id_confirm(uid, chat_id, pid):
    """The only way the Telegram flow moves past the id: a name to confirm.

    Nothing that mentions payment may be sent before the tap.
    """
    pid = str(pid or "").strip().replace(" ", "")
    data[uid]["pubg"] = pid
    data[uid]["step"] = "confirm_id"
    status, game_name = "unknown", None
    if WA_NAME_LOOKUP:
        try:
            status, game_name = lookup_player_name(pid, "tg:" + str(chat_id))
        except Exception as e:
            print("tg lookup failed", mask_text(e, 120))
    if status == "invalid":
        data[uid]["pubg"] = None
        data[uid]["step"] = "id"
        bot.send_message(chat_id, "الـ ID ده مش موجود في ببجي ❌\nراجعه من البروفايل واكتبه تاني 👇")
        return
    m2 = types.InlineKeyboardMarkup()
    m2.add(btn("✅ صح", "tgid_ok"), btn("❌ غلط", "tgid_no"))
    if status == "valid" and game_name:
        data[uid]["pending_name"] = game_name
        bot.send_message(chat_id, "الاسم المسجل على الـ ID ده:\n\n" + game_name
                         + "\n\nاسمك " + game_name + "؟", reply_markup=m2)
    else:
        bot.send_message(chat_id, "الـ ID اللي هتشحن عليه:\n\n" + " ".join(pid)
                         + "\n\nراجعه كويس — لو فيه رقم غلط الشحن هيروح لحساب تاني.",
                         reply_markup=m2)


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
        t1 = f"💸 حول {amt} USDT\n🔶 Binance: {BINANCE}"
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
    if TG_ENGINE:
        return tg_engine_update(m.chat.id, "text", "/start", m.from_user.first_name or "",
                                username=m.from_user.username or "")
    data[uid] = {}
    data[uid]["name"] = m.from_user.first_name
    data[uid]["user"] = m.from_user.username
    show_pkgs(m.chat.id)

@bot.message_handler(commands=['admin', 'panel'])
def admin_cmd(m):
    if m.from_user.id != ADMIN:
        return
    send_admin_panel("لوحة تحكم البوت")

# ---- numbers he can copy with one tap -------------------------------------
# Every number on a card is wrapped in <code>: Telegram copies a code span on
# a tap, and a code span is not broken across lines, so a long id stays whole.
def hcode(value):
    """A value exactly as it should read on his phone: plain text, nothing added.

    The card he pointed at as correct was plain text with no tags and no
    parse_mode at all. A card sent that way cannot inject markup, so nothing is
    escaped either - escaping would print &amp; on the screen. The card is the
    text and only the text.
    """
    return html.escape(str(value if value not in (None, "") else "-"), quote=False)


def hesc(value):
    """Free text from an order, safe inside an HTML card."""
    return html.escape(str(value if value not in (None, "") else "-"), quote=False)


def htel(value):
    """A number as a link the client draws blue everywhere.

    A text_link is a link in every Telegram client, whatever that client would
    have detected by itself, so the numbers the shop taps are links here - with
    an https:// target, because Telegram renders those and drops tel: ones.
    """
    text = str(value if value not in (None, "") else "-")
    digits = re.sub(r"[^0-9]", "", text)
    if not digits:
        return hcode(text)
    # Telegram drops a tel: anchor and leaves the bare digits white, so every
    # anchor here is an https URL: an Egyptian mobile opens that number in
    # WhatsApp, anything else opens the shop's own bot.
    if len(digits) == 11 and digits.startswith("01"):
        href = "https://wa.me/20" + digits[1:]
    elif len(digits) == 12 and digits.startswith("20"):
        # Already in international form: 201210111960 is the same wallet.
        href = "https://wa.me/" + digits
    else:
        href = SHOP_LINK
    return '<a href="' + html.escape(href, quote=True) + '">' + hcode(text) + "</a>"


def hlink_code(code):
    """The order code as a link, with its # inside the link text."""
    text = "#" + str(code or "-")
    return '<a href="' + SHOP_LINK + '">' + hcode(text) + "</a>"


def strip_tags(text):
    """The same message without markup, for the retry if Telegram refuses it."""
    return html.unescape(re.sub(r"</?code>", "", str(text or "")))


class CopyButton(types.InlineKeyboardButton):
    """A button that puts a number on the clipboard in one tap.

    The bundled telegram library predates copy_text and drops it, so it is
    added back on the way out. If the API ever refuses the keyboard the caller
    falls back to the plain buttons - a card never goes out unactionable.
    """

    def __init__(self, text, copy_text=None, **kw):
        super().__init__(text, **kw)
        self.copy_text = copy_text

    def to_dict(self):
        d = super().to_dict()
        if self.copy_text:
            d["copy_text"] = {"text": str(self.copy_text)}
        return d


def copy_number_buttons(markup, player_id=None, wallet=None):
    """The row of copy buttons under a card, when the numbers are known."""
    row = []
    if player_id:
        row.append(CopyButton("📋 نسخ ID اللاعب", copy_text=player_id))
    if wallet:
        row.append(CopyButton("📋 نسخ رقم المحوّل", copy_text=wallet))
    if not row:
        return markup
    if markup is None:
        markup = types.InlineKeyboardMarkup()
    markup.add(*row)
    return markup


# ---- the admin's order search: a TH- code, a bot order, or a customer's phone
SITE_STATUS_AR = {"received": "في الانتظار ⏳", "processing": "قيد التنفيذ ⏳",
                  "delivered": "تم الشحن ✅", "cancelled": "ملغي ❌"}


def site_order_record(code):
    """(state, record) for a website order: True found, False the shop says no,
    None the shop could not be asked."""
    if not ORDER_API or not ORDER_TOKEN:
        return None, None
    try:
        req = urllib.request.Request(ORDER_API + "/api/admin/orders/" + code,
                                     headers={"x-admin-token": ORDER_TOKEN})
        with urllib.request.urlopen(req, timeout=12) as r:
            j = json.loads(r.read().decode())
        rec = j.get("order") if isinstance(j.get("order"), dict) else j
        return True, (rec if isinstance(rec, dict) else {})
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False, None
        log("admin site order failed", e.code, code)
        return None, None
    except Exception as e:
        log("admin site order failed", mask_text(e, 120))
        return None, None


def site_time_ar(value):
    """The site stores UTC; the shop reads Cairo."""
    try:
        dt = datetime.strptime(str(value)[:19], "%Y-%m-%dT%H:%M:%S")
        dt = dt + timedelta(hours=2)
        return dt.strftime("%d/%m %I:%M") + (" ص" if dt.hour < 12 else " م")
    except Exception:
        return str(value or "-")


def site_order_card_admin(code, rec):
    """One website order as the admin needs it: what, how much, for whom, when.

    Every number is a copyable code span on a line of its own: a number wrapped
    in Arabic text reorders under bidi, and «(الاسم مش متأكد - راجع الـ ID)» came
    out on his phone as «راجع الـ) ID». The name warning therefore sits on a line
    of its own, with no number inside it.
    """
    st = SITE_STATUS_AR.get(str(rec.get("status") or ""), str(rec.get("status") or "-"))
    lines = ["🧾 أوردر " + hlink_code(code) + " — " + hesc(st),
             "🎮 الباقة: " + hcode(rec.get("packageTitle") or rec.get("packageId") or "-"),
             "💰 السعر: " + hcode(rec.get("price") if rec.get("price") is not None else "-") + " جنيه",
             "🔢 ID اللاعب: " + htel(rec.get("playerId") or "-")]
    if rec.get("playerName"):
        lines.append("👤 الاسم: " + hcode(rec.get("playerName")))
    else:
        lines.append("⚠️ الاسم مش متأكد — راجع الـ ID")
    lines.append("💳 الدفع: " + hcode(rec.get("paymentLabel") or rec.get("paymentId") or "-"))
    if rec.get("paymentAddress"):
        lines.append("🏦 محفظة المتجر: " + htel(rec.get("paymentAddress")))
    if rec.get("walletNumber"):
        lines.append("📱 المحوّل من: " + htel(rec.get("walletNumber")))
    if rec.get("telegramId"):
        # The account he ordered from, on a line of its own: it is not the
        # number the money came from, and the two must never be confused.
        lines.append("💬 حساب التيليجرام: " + hcode(rec.get("telegramId")))
    if rec.get("createdAt"):
        lines.append("🕒 وقت الطلب: " + hcode(site_time_ar(rec.get("createdAt"))))
    if rec.get("proof"):
        lines.append("📸 صورة التحويل: موجودة")
    if rec.get("note"):
        lines.append("📝 " + hesc(str(rec.get("note"))[:120]))
    return "\n".join(lines)


# The bot's own statuses in the website card's words, so one builder draws both.
BOT_STATUS_AS_SITE = {"open": "received", "ok": "delivered", "no": "cancelled"}


def bot_record_as_site(oid, rec):
    """A bot order record in the website card's terms.

    The shop likes the website card exactly as it comes out - code spans on
    every number, the player id on its own line, the wallet numbers blue - and
    that builder already sends as HTML on the live service. So the bot order is
    handed to the same builder instead of keeping a second format of its own.
    """
    key = str(rec.get("key") or "")
    created = ""
    try:
        if rec.get("paid_at"):
            created = time.strftime("%Y-%m-%dT%H:%M:%S",
                                    time.gmtime(int(rec["paid_at"])))
    except Exception:
        created = ""
    return {
        "code": str(oid),
        "status": BOT_STATUS_AS_SITE.get(str(rec.get("status") or ""), "received"),
        "packageTitle": PRODUCT_LABEL.get(rec.get("pkg"), str(rec.get("pkg") or "-")),
        "price": rec.get("amount"),
        "playerId": str(rec.get("pubg") or "-"),
        "playerName": str(rec.get("pname") or "").strip(),
        "paymentLabel": "تيليجرام" if is_tg(key) else "واتساب",
        "paymentAddress": WA_WALLET,
        # The number the customer transferred from - never the Telegram account
        # id: that one is not a wallet and matching it is impossible. Empty
        # means the card says nothing rather than something untrue.
        "walletNumber": valid_wallet_number(rec.get("walletNumber")),
        "telegramId": (str(tg_chat_id(key) or "") if is_tg(key) else ""),
        "createdAt": created,
        "proof": bool(rec.get("proof_file")),
    }


def bot_order_card(oid, rec):
    """The bot's order card: the website card's shape, plus its wallet warning."""
    warn = wallet_warning(str(rec.get("key") or ""), rec.get("pubg"),
                          rec.get("amount"), order_id=oid,
                          status=rec.get("status"))
    body = site_order_card_admin(oid, bot_record_as_site(oid, rec))
    if warn:
        head, _, rest = body.partition("\n")
        body = head + "\n" + hesc(warn) + ("\n" + rest if rest else "")
    return body


def orders_by_phone(digits):
    """Bot orders whose customer key or masked number ends with these digits."""
    tail = digits[-9:] if len(digits) >= 9 else digits
    if len(tail) < 6:
        return []
    hits = []
    with orders_lock:
        for oid, rec in orders.items():
            kd = re.sub(r"\D", "", str(rec.get("key") or ""))
            wd = re.sub(r"\D", "", str(rec.get("wa") or ""))
            if tail and (kd.endswith(tail) or tail in wd or wd.endswith(tail)):
                hits.append((oid, dict(rec)))
    hits.sort(key=lambda x: int(x[1].get("paid_at") or 0))
    return hits


def site_orders_by_wallet(wallet):
    """The site's orders paid from this wallet: (state, list).

    New orders carry the wallet the customer will pay from, so the site can
    answer "which order is this transfer for" by the number alone.
    """
    if not ORDER_API or not ORDER_TOKEN:
        return None, []
    try:
        req = urllib.request.Request(ORDER_API + "/api/admin/orders?wallet=" + wallet,
                                     headers={"x-admin-token": ORDER_TOKEN})
        with urllib.request.urlopen(req, timeout=12) as r:
            j = json.loads(r.read().decode())
        rows = j.get("orders") if isinstance(j.get("orders"), list) else []
        return True, [o for o in rows if isinstance(o, dict)]
    except Exception as e:
        log("admin wallet lookup failed", mask_text(e, 120))
        return None, []


def order_answer(q):
    """What the admin gets for whatever he typed: (text, buttons or None).

    A TH- code is asked of the site itself, so it works for orders this
    process never saw. A phone number finds the bot's own orders, the only
    ones that carry a customer's number. Anything else is an order code.
    """
    q = (q or "").strip()
    up = q.upper().replace(" ", "")
    digits = re.sub(r"\D", "", q)

    if up.startswith("TH"):
        state, rec = site_order_record(up)
        if state is True:
            return site_order_card_admin(up, rec or {}), None
        if state is False:
            return "مفيش أوردر بالرقم " + up + " على الموقع.", None
        return "مش عارف اوصل للموقع دلوقتي. جرب تاني.", None

    with orders_lock:
        rec = dict(orders.get(up) or {})
    if rec:
        return bot_order_card(up, rec), None

    # A wallet number the customer pays from: the site keeps it on new orders,
    # and the bot's own orders keep the customer's number. Ask both.
    if re.fullmatch(r"01[0125]\d{8}", digits or ""):
        state, site_hits = site_orders_by_wallet(digits)
        bot_hits = orders_by_phone(digits)
        total = len(site_hits) + len(bot_hits)
        if total == 1:
            if site_hits:
                o = site_hits[0]
                return site_order_card_admin(str(o.get("code") or ""), o), None
            oid, r = bot_hits[0]
            return bot_order_card(oid, r), None
        if total > 1:
            buttons = []
            for o in site_hits[-3:]:
                buttons.append((str(o.get("code") or "") + " — " + site_time_ar(o.get("createdAt")),
                                "ord:" + str(o.get("code") or "")))
            for oid, r in bot_hits[-2:]:
                buttons.append((oid + " — " + str(r.get("ts") or ""), "ord:" + oid))
            return ("لقيت " + str(total) + " طلب بالرقم ده، اختار:", buttons[-5:])
        if state is None:
            return "مش عارف اوصل للموقع دلوقتي. جرب تاني.", None
        return ("مفيش طلب بالرقم " + digits + " لا على الموقع ولا في سجل البوت."), None

    if len(digits) >= 7:
        hits = orders_by_phone(digits)
        if len(hits) == 1:
            oid, r = hits[0]
            return bot_order_card(oid, r), None
        if hits:
            buttons = [(oid + " — " + str(r.get("ts") or ""), "ord:" + oid) for oid, r in hits[-5:]]
            return ("لقيت " + str(len(hits)) + " طلب بالرقم ده، اختار:", buttons)
        return ("مفيش طلب بالرقم " + q + " في سجل البوت.\n"
                "سجل البوت فيه آخر " + str(ORDERS_PERSIST_MAX) + " طلب، "
                "وأوردرات الموقع بتتجاب برقمها TH-."), None

    return ("مفيش طلب بالرقم " + up + " في السجل (بنسجل آخر "
            + str(ORDERS_PERSIST_MAX) + " طلب)."), None


@bot.message_handler(commands=['order'])
def order_cmd(m):
    """Admin-only: an order by its number, a TH- code, or the customer's phone."""
    if m.from_user.id != ADMIN:
        return
    parts = (m.text or "").split()
    if len(parts) < 2:
        bot.send_message(ADMIN, "اكتب رقم الطلب أو رقم تليفون العميل: /order TH-977371")
        return
    text, buttons = order_answer(parts[1])
    if buttons:
        m2 = types.InlineKeyboardMarkup()
        for label, cb in buttons:
            m2.add(types.InlineKeyboardButton(label, callback_data=cb))
        bot.send_message(ADMIN, text, reply_markup=m2)
        return
    # The card's numbers are links: the message is parsed as HTML, and if
    # Telegram refuses the markup the same card goes out as plain text.
    try:
        bot.send_message(ADMIN, text, parse_mode="HTML")
    except Exception as e:
        log("order answer html refused", mask_text(e, 120))
        bot.send_message(ADMIN, strip_tags(text))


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


# ---- website order cards: the press arrives here, the order lives on the site ----
# When the site carries its order cards on this bot (ORDER_CARDS_VIA=shop), a press
# on a card comes to this process, not to the site. So the decision is applied on the
# site's own order record through its admin API, then the card is rewritten with no
# buttons left, using the same two labels the site uses for itself.
ORDER_API = (os.environ.get("ORDER_API") or "").rstrip("/")
ORDER_TOKEN = os.environ.get("ORDER_ADMIN_TOKEN") or ""


def is_site_order(data_):
    """a press on a website order card: d:TH-... (deliver) or r:TH-... (reject)"""
    if not data_ or ":" not in data_:
        return False
    head, code = data_.split(":", 1)
    return head in ("d", "r") and code.upper().startswith("TH-")


def _decide_card(c, order_id, line):
    """Write the decision on the card and take every button off it.

    A decided order that stays pressable is how the same order gets pressed
    twice and answered with a conflict. The whole keyboard goes, not just the
    button that was pressed, and the numbers keep their entities.
    """
    empty = types.InlineKeyboardMarkup()
    cap = getattr(c.message, "caption", None)
    try:
        base = cap if cap is not None else (c.message.text or "")
        body = (str(base) + "\n\n" + line)[:1024 if cap is not None else 4096]
        if cap is not None:
            bot.edit_message_caption(body, c.message.chat.id, c.message.message_id,
                                     reply_markup=empty, parse_mode="HTML")
        else:
            bot.edit_message_text(body, c.message.chat.id, c.message.message_id,
                                  reply_markup=empty, parse_mode="HTML")
        note_card(order_id, "html", "decided card", text=body)
    except Exception as e:
        rlog("decide card edit failed:", str(order_id), repr(e)[:120])


def _finish_card(c, line):
    """Tell him the order is finished and take the buttons off that card.

    A card that can still be pressed is how a finished order got pressed twice
    and read as a broken store.
    """
    try:
        bot.answer_callback_query(c.id, line, show_alert=True)
    except Exception as e:
        rlog("finish card alert failed:", repr(e)[:100])
    try:
        base = c.message.caption if c.message.caption is not None else (c.message.text or "")
        body = (str(base) + "\n\n⚠️ " + line)[:1024 if c.message.caption is not None else 4096]
        code = (c.data.split(":", 1)[1] if ":" in c.data else "").upper()
        empty = types.InlineKeyboardMarkup()
        if c.message.caption is not None:
            bot.edit_message_caption(body, c.message.chat.id, c.message.message_id,
                                     reply_markup=empty, parse_mode="HTML")
        else:
            bot.edit_message_text(body, c.message.chat.id, c.message.message_id,
                                  reply_markup=empty, parse_mode="HTML")
        note_card(code, "html", "finished card", text=body)
    except Exception as e:
        rlog("finish card edit failed:", repr(e)[:100])


def forward_site_press(c):
    code = c.data.split(":", 1)[1].upper()
    action = "delivered" if c.data.startswith("d:") else "cancelled"
    if not ORDER_API or not ORDER_TOKEN:
        bot.answer_callback_query(c.id, "الربط بالموقع مش مضبوط. كلم الدعم.", show_alert=True)
        return
    body = json.dumps({"status": action}).encode()
    req = urllib.request.Request(
        ORDER_API + "/api/admin/orders/" + code + "/status",
        data=body,
        headers={"content-type": "application/json", "x-admin-token": ORDER_TOKEN},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            json.loads(r.read().decode())
        rlog("site press", code, action, 200)
        # The decision is on the site now, so the alerts stop with it instead of
        # waiting for the next poll to notice.
        clear_site_nudge(code)
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            body = json.loads(e.read().decode())
        except Exception:
            body = {}
        rlog("site press refused", code, action, status,
             str(body.get("error") or "")[:40], str(body.get("message") or "")[:60])
        if status == 401:
            bot.answer_callback_query(c.id, "مشكلة في صلاحية الربط بالموقع. كلم الدعم.",
                                      show_alert=True)
            return
        if status == 404:
            clear_site_nudge(code)
            _finish_card(c, "الأوردر " + code + " مش موجود على الموقع.")
            return
        if status == 409:
            clear_site_nudge(code)
            _finish_card(c, "الأوردر " + code + " خلص خلاص: "
                            + str(body.get("message") or ""))
            return
        bot.answer_callback_query(c.id, "الموقع رد بخطأ (" + str(status) + "). جرب تاني.",
                                  show_alert=True)
        return
    except Exception as e:
        rlog("site press failed:", code, action, repr(e)[:120])
        bot.answer_callback_query(c.id, "مش عارف اوصل للموقع دلوقتي. جرب تاني.", show_alert=True)
        return
    label = "✅ تم الشحن" if action == "delivered" else "❌ الطلب مرفوض"
    try:
        _decide_card(c, code, label)
    except Exception as e:
        print("card rewrite failed:", e)
    bot.answer_callback_query(c.id, "تم")


@bot.callback_query_handler(func=lambda c: True)
def all_cb(c):
    uid = c.from_user.id
    d = c.data
    cid = c.message.chat.id
    if d.startswith("ord:") and uid == ADMIN:
        # the pick-list a search sends back: one order per button
        oid = d[4:]
        bot.answer_callback_query(c.id)
        if oid.upper().startswith("TH"):
            site_state, rec = site_order_record(oid.upper())
            if site_state is True:
                _send_card_html(cid, site_order_card_admin(oid.upper(), rec or {}), None,
                                copy_number_buttons(None, (rec or {}).get("playerId"),
                                                    (rec or {}).get("walletNumber")))
            elif site_state is False:
                bot.send_message(cid, "مفيش أوردر بالرقم " + oid + " على الموقع.")
            else:
                bot.send_message(cid, "مش عارف اوصل للموقع دلوقتي. جرب تاني.")
            return
        with orders_lock:
            rec = dict(orders.get(oid) or {})
        if rec:
            _send_card_html(cid, bot_order_card(oid, rec), None,
                            order_card_markup(oid), order_id=oid)
        else:
            bot.send_message(cid, "مفيش طلب بالرقم " + oid + " في السجل.")
        return
    if d.startswith("sth:") and uid == ADMIN:
        # the take button on a site order's alert: the alerts stop and the name
        # of whoever took it goes on the message he pressed.
        code = d[4:].upper()
        who = (getattr(c.from_user, "first_name", "") or "").strip() or "حد من الفريق"
        stopped = clear_site_nudge(code)
        bot.answer_callback_query(c.id, "تمام، الطلب معاك والتنبيه وقف" if stopped else "الطلب معاك")
        stamp = "🤝 استلمها: " + hesc(who) + " — " + hesc(clock_ar())
        try:
            base = c.message.text or ""
            after = types.InlineKeyboardMarkup()
            after.add(btn("✅ تم الشحن", "d:" + code), btn("❌ رفض", "r:" + code))
            after = copy_number_buttons(after, None, None)
            if base:
                stamped = (base + "\n\n" + stamp)[:4096]
                bot.edit_message_text(stamped, cid, c.message.message_id,
                                      reply_markup=after, parse_mode="HTML")
                note_card(code, "html", "take stamp", text=stamped)
            else:
                bot.send_message(cid, stamp)
        except Exception as e:
            print("site take stamp failed", mask_text(e, 120))
            bot.send_message(cid, stamp)
        return
    if is_site_order(d):
        if uid != ADMIN:
            bot.answer_callback_query(c.id, "الازرار دي للمتجر بس.", show_alert=True)
            return
        forward_site_press(c)
        return
    bot.answer_callback_query(c.id)
    if TG_ENGINE and uid != ADMIN and not d.startswith("adm_"):
        return tg_engine_update(cid, "button", d, c.from_user.first_name or "",
                                username=getattr(c.from_user, "username", "") or "")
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
        if d in ("adm_maintenance_left", "adm_status", "adm_bot_state"):
            closed, reason, left, prayer = get_closure_status()
            if state["maintenance_until"] and now_cairo() < state["maintenance_until"]:
                left2 = int((state["maintenance_until"] - now_cairo()).total_seconds())
                detail = "🟡 الوضع الحالي: صيانة\n⏳ الوقت المتبقي للصيانة: " + fmt_left(left2)
            elif closed and reason == "prayer":
                detail = ("🔴 الوضع الحالي: متوقف مؤقتًا - توقف صلاة "
                          + PRAYER_NAMES_AR.get(prayer, "") + "\n⏳ باقي من وقت التوقف: " + fmt_left(left))
            elif closed and reason == "night":
                detail = "🔴 الوضع الحالي: متوقف مؤقتًا - خارج مواعيد العمل\n⏳ باقي على فتح المتجر: " + fmt_left(left)
            elif not state["bot_enabled"]:
                detail = "🔴 الوضع الحالي: البوت متوقف نهائي"
            elif not state["auto_mode"]:
                detail = "🟣 الوضع الحالي: يدوي - البوت شغال 24 ساعة ومفيش أي عطل"
            else:
                detail = "🟢 الوضع الحالي: تلقائي - البوت شغال ومفيش أي عطل ✅"
            # The panel carries one status button now, so one tap answers both
            # questions: what the shop is doing, and what the bot is doing. The
            # bot line is the one the separate button used to show.
            try:
                bot.send_message(ADMIN, panel_face_line() + "\n" + bot_state_text() + "\n\n" + detail)
            except Exception as e:
                print("status detail send failed", mask_text(e, 120))
            send_admin_panel("حالة المتجر")
            return
        if d == "adm_auto_on":
            state["auto_mode"] = True
            state["bot_enabled"] = True
            state["maintenance_until"] = None
            save_bot_state()
            send_admin_panel("تم تفعيل الوضع الاوتوماتيكي 🟢")
            return
        if d == "adm_auto_off":
            state["auto_mode"] = False
            state["bot_enabled"] = True
            state["maintenance_until"] = None
            save_bot_state()
            send_admin_panel("تم إيقاف الوضع الاوتوماتيكي 🟣 - يعمل 24 ساعة")
            return
        if d == "adm_bot_on":
            state["bot_enabled"] = True
            state["auto_mode"] = False
            state["maintenance_until"] = None
            save_bot_state()
            send_admin_panel("تم تشغيل البوت يدوي 🟣 - يعمل 24 ساعة")
            return
        if d == "adm_bot_off":
            state["bot_enabled"] = False
            state["maintenance_until"] = None
            save_bot_state()
            send_admin_panel("تم إيقاف البوت نهائي 🔴")
            return
    if d.startswith("wa:"):
        parts = d.split(":")
        if len(parts) >= 3 and parts[1] == "take":
            # Anyone working the shop can take an order; whoever takes it is
            # named on the chat, and a second person is told who has it.
            order_id = parts[2]
            who = (getattr(c.from_user, "first_name", "") or "").strip() or "حد من الفريق"
            if order_status(order_id) in ("ok", "no"):
                try:
                    bot.answer_callback_query(c.id, "الطلب ده اتقفل خلاص", show_alert=True)
                except Exception:
                    pass
                return
            cur = claim_of(order_id)
            if cur and str(cur.get("uid")) != str(c.from_user.id):
                try:
                    bot.answer_callback_query(c.id, "الطلب ده مع " + str(cur.get("name")), show_alert=True)
                    bot.send_message(ADMIN, "🙋 الطلب " + str(order_id) + " مع " + str(cur.get("name")) + " — مش متاح.")
                except Exception:
                    pass
                return
            claim_order(order_id, c.from_user.id, who)
            clear_pending_order(order_id)
            stamp = "🤝 استلمها: " + hesc(who) + " — " + hesc(clock_ar())
            try:
                bot.answer_callback_query(c.id, "تمام، الطلب معاك والتنبيه وقف")
            except Exception:
                pass
            # The name and the time go on the card itself, so the chat shows
            # who is on the order without anyone asking.
            marked = False
            mid = getattr(getattr(c, "message", None), "message_id", None)
            base = None
            try:
                base = c.message.caption if getattr(c.message, "caption", None) is not None else (c.message.text or "")
            except Exception:
                base = None
            if mid and base:
                try:
                    after_markup = order_card_markup(order_id, taken=True)
                    if getattr(c.message, "caption", None) is not None:
                        stamped = (base + "\n\n" + stamp)[:1024]
                        bot.edit_message_caption(stamped, ADMIN, mid,
                                                 reply_markup=after_markup,
                                                 parse_mode="HTML")
                        note_card(order_id, "html", "take stamp", text=stamped)
                    else:
                        stamped = (base + "\n\n" + stamp)[:4096]
                        bot.edit_message_text(stamped, ADMIN, mid,
                                              reply_markup=after_markup,
                                              parse_mode="HTML")
                        note_card(order_id, "html", "take stamp", text=stamped)
                    marked = True
                except Exception as e:
                    print("take stamp failed", mask_text(e, 120))
            if not marked:
                card_mid = card_msg_of(order_id)
                if card_mid and card_mid != mid:
                    try:
                        bot.send_message(ADMIN, stamp, reply_to_message_id=card_mid,
                                         allow_sending_without_reply=True)
                        marked = True
                    except Exception as e:
                        print("take stamp reply failed", mask_text(e, 120))
            try:
                bot.send_message(ADMIN, ("🤝 الطلب " + str(order_id) + " ماسكه: " + who
                                         + " — والتنبيه وقف" + ("" if marked else " (مقدرتش أكتبها على الكارت)")))
            except Exception:
                pass
            return
        if len(parts) == 2 and parts[1] == "waiting":
            if uid != ADMIN:
                return
            send_waiting_list()
            return
        if len(parts) == 3 and parts[1] == "refund":
            if uid != ADMIN:
                return
            begin_refund(parts[2])
            return
        if uid != ADMIN:
            # A partner may only act on an order he took himself.
            cur = claim_of(parts[2]) if len(parts) >= 3 else None
            if not cur or str(cur.get("uid")) != str(uid):
                try:
                    bot.answer_callback_query(c.id, "الطلب ده مش بتاعك — دوس استلمت الأول", show_alert=True)
                except Exception:
                    pass
                return
        if len(parts) >= 3 and parts[1] in ("ok", "no", "seen"):
            action, order_id = parts[1], parts[2]
            # Cards carry the order number only, so the press works whether or
            # not the contact was known when the card was sent. Older cards
            # still in the chat carry it in a fourth field, which is used as a
            # fallback; the order record always wins.
            wa_id = customer_key_for(order_id, parts[3] if len(parts) >= 4 else "")
            log("wa callback", action, order_id, mask(wa_id))
            if action == "seen":
                clear_pending_order(order_id)
                bot.send_message(ADMIN, f"👀 تمام — وقفت تنبيهات {order_id}. الطلب لسه مستني قرارك.")
                # Seen stops the nudges, not his control of the order: the card
                # keeps its buttons so he can still ship or reject it.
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
                # One confirmation per order: the record is settled atomically
                # and only the call that settled it sends anything.
                settled = mark_delivered(order_id)
                clear_pending_order(order_id)
                if settled:
                    if is_tg(wa_id):
                        # «معاملة أخرى» under the last message too, so a
                        # customer orders again without typing /start.
                        send_buttons(wa_id, delivery_confirmation_text(order_id),
                                     [("cmd:menu", "🔄 معاملة أخرى"),
                                      ("cmd:support", "🛟 للشكوى والدعم")])
                    else:
                        # WhatsApp keeps the message it has always had.
                        send_buttons(wa_id, CONFIRM_TEXT)
                    bot.send_message(ADMIN, f"✅ تم الشحن — {order_id}")
                    # Every order transition redraws the panel, so the pinned panel
                    # never shows a state older than the last action.
                    send_admin_panel(f"✅ تم تأكيد طلب واتساب — {order_id}")
                    try:
                        forget_card(order_id)
                        repost_next_order(order_id)
                    except Exception as e:
                        print("queue repost failed", mask_text(e, 120))
                elif order_status(order_id) is None:
                    # An order older than the record (a restart trims it): there
                    # are no facts to confirm, so nothing is invented.
                    log("wa callback: no record for", order_id)
                    bot.send_message(
                        ADMIN,
                        "⚠️ مفيش بيانات للطلب " + str(order_id)
                        + " في السجل — العميل ماخدش تأكيد. ابعتهوله بإيدك.",
                    )
                else:
                    log("wa callback ignored, order already settled", order_id)
            elif action == "no":
                set_order_status(order_id, "no")
                clear_pending_order(order_id)
                send_buttons(wa_id, TG_REJECT_TEXT if is_tg(wa_id) else REJECT_TEXT)
                bot.send_message(ADMIN, admin_reject_notice(order_id),
                                 parse_mode="HTML")
                send_admin_panel(f"❌ تم رفض طلب واتساب — {order_id}")
                try:
                    forget_card(order_id)
                    repost_next_order(order_id)
                except Exception as e:
                    print("queue repost failed", mask_text(e, 120))
            try:
                _decide_card(c, order_id,
                             "✅ تم الشحن" if action == "ok" else "❌ الطلب مرفوض")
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
        m.add(btn("🔶 Binance", "pay_binance"))
        t = "✅ اختارت " + pkg + " 🎮\n🔥 TAHAWY STORE 🔥\n👇 اختار طريقة الدفع 👇"
        try: bot.send_photo(cid, PHOTO_URL, caption=t, reply_markup=m)
        except: bot.send_message(cid, t, reply_markup=m)
        return
    if d == "pay_cash":
        data[uid]["method"] = "cash"
        # No price-list card here either: the shop does not want the customer
        # to receive it, on either flow.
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
        bot.send_message(cid, "🔶 Binance 🔶\n🎮 30UC = 0.70 USDT\n🎮 60UC = 1 USDT\n🔥 325UC = 5 USDT\n💎 660UC = 10.1 USDT\n👑 1800UC = 25.3 USDT\n")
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
        t = "🛟 اكتب شكوتك 🛟\n📩 اكتب مشكلتك هنا وهنرد عليك في نفس المحادثة"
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
    if d == "tgid_ok":
        if uid in data:
            data[uid]["id_confirmed"] = True
            show_payment_instructions(uid)
        return
    if d == "tgid_no":
        if uid in data:
            data[uid]["step"] = "id"
            data[uid].pop("pending_name", None)
            bot.send_message(cid, "ماشي، اكتب الـ ID تاني بالراحة 👇")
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
    if TG_ENGINE and uid != ADMIN:
        return tg_engine_update(m.chat.id, "text", m.text or "", m.from_user.first_name or "",
                            username=m.from_user.username or "")
    if uid == ADMIN:
        # Two words, and only on a reply: the bot cannot read chat history, so
        # a message he points at is the only message it can name or remove.
        words = text_now.split()
        # He writes it with and without the @, so both spellings work on every
        # form: «مسح» and «مسح@» alone mean everything the bot can still
        # delete, with a number they mean that many. «امسح»/«احذف» stay as they
        # were announced: one message unless a number or «all» follows.
        DEL_WORDS = ("مسح@", "مسح", "امسح", "احذف")
        ALL_BY_DEFAULT = ("مسح@", "مسح")
        ALL_WORDS = ("all", "الكل", "كل")
        all_flag = ((len(words) == 1 and words[0] in ALL_BY_DEFAULT) or
                    (len(words) == 2 and words[0] in DEL_WORDS
                     and words[1].strip().lower() in ALL_WORDS))
        num_flag = (len(words) == 2 and words[0] in DEL_WORDS
                    and digits(words[1]).strip().isdigit())
        if m.reply_to_message is not None and (text_now in DEL_WORDS + ("/id",)
                                               or all_flag or num_flag):
            target = getattr(m.reply_to_message, "message_id", None)
            if text_now == "/id":
                bot.send_message(ADMIN, "ايد الرسالة اللي رديت عليها: " + str(target))
                return
            # The bot can only delete what it sent, and only inside Telegram's
            # 48 hours; anything else answers an error. Errors are counted and
            # reported, never claimed as deleted.
            cap = 100
            asked = 1
            if all_flag:
                asked = cap
            elif num_flag:
                asked = int(digits(words[1]).strip())
            count = max(1, min(asked, cap))
            # The two messages in this chat that are not chat, they are memory:
            # the pinned panel carries the state of record (orders, sessions,
            # switches) and the customers document is the directory. Neither is
            # ever a deletion candidate, whatever number he asks for.
            protected = set()
            try:
                if state.get("panel_msg_id"):
                    protected.add(int(state["panel_msg_id"]))
                if customers_doc.get("msg_id"):
                    protected.add(int(customers_doc["msg_id"]))
            except Exception as e:
                rlog("delete protect list failed", repr(e)[:100])
            gone = 0
            missed = 0
            streak = 0
            for mid in range(target, max(0, target - count), -1):
                if mid in protected:
                    # Skipped, not counted: it is not a message, it is the store.
                    continue
                try:
                    bot.delete_message(ADMIN, mid)
                    gone += 1
                    streak = 0
                except Exception as e:
                    missed += 1
                    streak += 1
                    rlog("bulk delete skipped", str(mid), mask_text(e, 100))
                    if all_flag and streak >= 10:
                        # Ten in a row that are not mine: the rest of the walk
                        # is history the bot never sent.
                        break
            if count == 1 and gone:
                note = "اتمسحت ✅"
            elif gone and not missed:
                note = "اتمسحت " + str(gone) + " رسايل ✅"
            elif gone:
                note = ("مسحت " + str(gone) + " من " + str(count)
                        + " — الباقي مش بتاعي")
            else:
                note = "مقدرتش امسح ولا رسالة — مش بتاعي أو أقدم من 48 ساعة"
            if num_flag and asked > cap:
                note += "\n(الحد الأقصى " + str(cap) + " رسالة في المرة)"
            bot.send_message(ADMIN, note)
            return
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
        pid = (m.text or "").strip().replace(" ", "")
        if not pid.isdigit() or not (6 <= len(pid) <= 15):
            bot.send_message(m.chat.id, "الـ ID لازم يكون أرقام بس (من 6 لـ 15 رقم).\nاكتبه تاني 👇")
            return
        tg_ask_id_confirm(uid, m.chat.id, pid)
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
        t = ("🛟 شكوى جديدة 🛟\n👤 الاسم: " + hesc(nm) + "\n🆔 اليوزر: @" + hesc(un)
             + "\n🔢 الايدي: " + htel(uid) + "\n📱 رقمي: " + htel(MYNUM)
             + "\n💬 الشكوى: " + hesc(m.text or ""))
        m2 = types.InlineKeyboardMarkup()
        m2.add(btn("✍️ رد", "admin_reply_" + str(uid)))
        m2.add(btn("✅ تم حل المشكلة", "admin_solved_" + str(uid)))
        m2.add(btn("🔒 انهاء المحادثة", "admin_end_" + str(uid)))
        try:
            bot.send_message(ADMIN, t, reply_markup=m2, parse_mode="HTML")
        except Exception as e:
            log("legacy complaint html failed", mask_text(e, 120))
            bot.send_message(ADMIN, strip_tags(t), reply_markup=m2)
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
    if uid == ADMIN:
        with refund_lock:
            pending_refund = ADMIN in refund_wait
        if pending_refund:
            take_refund_photo(m.photo[-1].file_id)
            return
    if TG_ENGINE and uid != ADMIN:
        return tg_engine_update(m.chat.id, "image", m.photo[-1].file_id,
                                m.from_user.first_name or "", m.caption or "",
                                username=m.from_user.username or "")
    if uid not in data: return
    st = data[uid].get("step")
    d = data[uid]
    if st == "id":
        d["prof"] = m.photo[-1].file_id
        cap = (m.caption or "").strip().replace(" ", "")
        if cap.isdigit() and 6 <= len(cap) <= 15:
            # The id came in the caption: same confirmation as a typed one.
            tg_ask_id_confirm(uid, m.chat.id, cap)
            return
        # A picture is not an id. Ask for the id and stay put: nothing that
        # mentions payment is sent until the name is confirmed.
        bot.send_message(m.chat.id, "استلمت الصورة ✅ بس محتاج الـ ID مكتوب أرقام.\nاكتبه هنا 👇")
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
        bot.send_message(m.chat.id, "وصلتنا الصورة ✅\n"
                                    "بس لسه ما وصلناش تأكيد التحويل — الطلب هيتشحن بعد ما نتأكد.\n"
                                    "اكتب الرقم اللي حوّلت منو 📱")
        return

def send_admin(uid):
    d = data[uid]
    un = d.get("user")
    un_txt = "مفيش يوزر" if un is None or str(un) == "None" else "@" + str(un)
    cap = "🆕 طلب جديد 🆕\n"
    cap += "🎮 الباقة: " + hcode(d["pkg"]) + "\n"
    cap += "👤 الاسم: " + hcode(d.get("name", "-")) + "\n"
    cap += "🆔 اليوزر: " + hesc(un_txt) + "\n"
    cap += "🔢 ID اللاعب: " + htel(d.get("pubg", "-")) + "\n"
    if d.get("pending_name"):
        cap += "🎮 الاسم في اللعبة: " + hcode(d["pending_name"]) + "\n"
    cap += "💳 الدفع: " + hcode(d["method"]) + "\n"
    if d["method"] == "cash":
        cap += "📱 المحوّل من: " + htel(d.get("sender", "-")) + "\n"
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

LAST_TG_UPDATE = {"ts": 0}


def note_tg_update(updates):
    """Stamp every update Telegram hands over.

    /health reads the age of this stamp. "The polling thread exists" and
    "updates are arriving" are different facts: a poll that died quietly still
    looks like a running thread, and the shop would go deaf with a green light.
    """
    LAST_TG_UPDATE["ts"] = time.time()


def run_bot():
    register_commands()
    try:
        bot.set_update_listener(note_tg_update)
    except Exception as e:
        print("update listener not set", repr(e)[:120])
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
    ("3970UC", 2880),
    ("8340UC", 5760),
    ("16680UC", 11520),
    ("25020UC", 17280),
    ("33360UC", 23040),
    ("41700UC", 28800),
    ("50040UC", 34560),
    ("83400UC", 57600),
]

# Pass and premium products. Same order flow as UC - player id only, no
# password - and cash only: no Binance price exists for them, so Binance is
# never offered on them. Telegram sells them; WhatsApp still sells UC only.
PASS_PRODUCTS = [
    ("RP50", "رويال باس LV1-50", 300),
    ("RP100", "رويال باس LV1-100", 620),
    ("ELITE", "إيليت بلس (Elite Pass Plus)", 1500),
    ("PRIME", "برايم / PRIME", 55),
    ("PRIME_PLUS", "برايم بلس / PRIME PLUS", 500),
]

# What the customer reads for each product key, and what it costs.
PRODUCT_LABEL = {k: k for k, _ in WA_CASH}
PRODUCT_LABEL.update({k: l for k, l, _ in PASS_PRODUCTS})
PRICE = dict(WA_CASH)
PRICE.update({k: p for k, _, p in PASS_PRODUCTS})

# (key, label, price) in the order the customer sees them.
UC_ITEMS = [(k, PRODUCT_LABEL[k], p) for k, p in WA_CASH]
TG_ITEMS = UC_ITEMS + [(k, l, p) for k, l, p in PASS_PRODUCTS]

# The Telegram menu is two levels: three categories, then their packages.
# WhatsApp still gets the flat list of UC packages it has always had.
CATEGORIES = [
    ("uc", "\U0001F3AE \u0634\u062f\u0627\u062a UC"),
    ("rp", "\U0001F39F\uFE0F \u0631\u0648\u064a\u0627\u0644 \u0628\u0627\u0633 RP"),
    ("prem", "\U0001F4A0 \u0628\u0631\u0627\u064a\u0645"),
]
CATEGORY_ITEMS = {
    "uc": [k for k, _ in WA_CASH],
    "rp": ["RP50", "RP100", "ELITE"],
    "prem": ["PRIME", "PRIME_PLUS"],
}
CATEGORY_TITLE = dict(CATEGORIES)
BACK_LABEL = "\U0001F3E0 \u0627\u0644\u0642\u0627\u0626\u0645\u0629 \u0627\u0644\u0631\u0626\u064a\u0633\u064a\u0629"

# The pack pictures the site already shows. The customer sees his pack's
# picture when he picks it, and the shop sees it under the order, so whoever
# tops the order up knows the pack without reading the card.
PACK_IMAGES = {
    "RP50": "pack-rp-a22.jpg",        # Royale Pass A22, LV1-50
    "RP100": "pack-rp-elite.jpg",     # Royale Pass LV1-100
    "ELITE": "pack-rp-elite-plus.jpg",  # Royale Pass Plus
    "PRIME": "pack-prime.jpg",        # Prime
    "PRIME_PLUS": "pack-prime-plus.jpg",  # Prime Plus
}
# One small row of pictures per section: the packs of that section side by side.
# A Telegram button cannot hold an image, so the section's message carries it.
CATEGORY_ROWS = {
    "rp": "pack-row-rp.jpg",      # Royale Pass A22, LV1-100, Plus
    "prem": "pack-row-prime.jpg",  # Prime, Prime Plus
}
_row_bytes = {}
_row_lock = threading.Lock()


def pack_row_bytes(cat):
    """The picture row for a section, read once and kept, or None."""
    name = CATEGORY_ROWS.get(str(cat or ""))
    if not name:
        return None
    with _row_lock:
        got = _row_bytes.get(name)
    if got is not None:
        return got or None
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        with open(path, "rb") as f:
            got = f.read()
    except Exception as e:
        rlog("section row unreadable", name, repr(e)[:100])
        got = b""
    with _row_lock:
        _row_bytes[name] = got
    return got or None


_pack_bytes = {}
_pack_lock = threading.Lock()


def pack_image_bytes(pkg):
    """The picture for this pack, read once and kept, or None if it has none."""
    name = PACK_IMAGES.get(str(pkg or ""))
    if not name:
        return None
    with _pack_lock:
        got = _pack_bytes.get(name)
    if got is not None:
        return got or None
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        with open(path, "rb") as f:
            got = f.read()
    except Exception as e:
        rlog("pack picture unreadable", name, repr(e)[:100])
        got = b""
    with _pack_lock:
        _pack_bytes[name] = got
    return got or None


def send_pack_photo_to_admin(pkg, order_id, reply_to=None):
    """The pack's picture, right under the order card, threaded to it.

    The card itself stays one message with the transfer screenshot as its photo;
    this rides underneath so the pack is visible without reading a line.
    """
    data = pack_image_bytes(pkg)
    if not data:
        return None
    caption = ("🎮 صورة الباقة: " + str(PRODUCT_LABEL.get(pkg, pkg))
               + " — أوردر " + str(order_id))
    if probe_capture("pack photo", caption):
        return None
    kw = {}
    if reply_to:
        kw["reply_to_message_id"] = reply_to
        kw["allow_sending_without_reply"] = True
    try:
        return bot.send_photo(ADMIN, data, caption=caption, **kw)
    except Exception as e:
        rlog("pack photo failed", str(order_id), repr(e)[:120])
        return None


ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

wa_state = {}
wa_state_lock = threading.Lock()
seen = []
# Ids recovered from the panel, kept as their last ten characters.
seen_tails = set()
seen_lock = threading.Lock()
ORDER_START = 1001
# False only when the panel could not be read at boot: then anything numeric
# could repeat a number already printed, so the ids change shape instead.
COUNTER_TRUSTED = True
_counter_warned = {"done": False}
counter = {"n": 0}
counter_lock = threading.Lock()
if "_PENDING_COUNTER" in globals():
    counter["n"] = int(globals().pop("_PENDING_COUNTER"))
wa_orders = {}


# ---- the only alert rule: one nudge a minute, for the first half hour ---
# An order that is still undecided gets one line a minute, from the first
# minute to the thirtieth, then silence. One line, never the whole card, and
# the moment he decides. Nothing is sent outside opening hours.
NUDGE_AT_MINUTES = tuple(range(1, 31))

pending_orders = {}
pending_lock = threading.Lock()


# ---- the queue of orders still waiting for a decision ---------------------
# The cards stack in the admin chat, so the one whose turn it is gets re-posted
# at the bottom whenever he settles another one. The card text is kept so the
# re-post is the same card, not a summary of it.
wa_cards = {}
wa_cards_lock = threading.Lock()
# Who took each order. Kept on the order record too, so a restart does not hand
# a claimed order to a second person.
claims = {}
claims_lock = threading.Lock()


def claim_of(order_id):
    with claims_lock:
        c = claims.get(str(order_id))
        if c:
            return dict(c)
    with orders_lock:
        rec = orders.get(order_id) or {}
    if rec.get("who"):
        return {"uid": rec.get("who_id"), "name": rec.get("who"), "ts": 0}
    return None


def claim_order(order_id, uid, name):
    """True when the order is now his. False when someone else has it."""
    with claims_lock:
        cur = claims.get(str(order_id))
        if cur and str(cur.get("uid")) != str(uid):
            return False
        claims[str(order_id)] = {"uid": uid, "name": name, "ts": time.time()}
    with orders_lock:
        rec = orders.setdefault(order_id, {})
        rec["who"] = name
        rec["who_id"] = str(uid)
    save_orders_file()
    return True
WA_CARDS_MAX = 8
# The message id of each order's card in the admin chat. The one-line nudges are
# sent as replies to it, so tapping a nudge jumps straight back to the order it
# is about instead of leaving him to scroll the chat.
card_msgs = {}
card_msgs_lock = threading.Lock()
CARD_MSGS_MAX = 40


def remember_card_msg(order_id, mid):
    try:
        mid = int(mid)
    except (TypeError, ValueError):
        return
    with card_msgs_lock:
        card_msgs[str(order_id)] = mid
        while len(card_msgs) > CARD_MSGS_MAX:
            card_msgs.pop(next(iter(card_msgs)), None)


def card_msg_of(order_id):
    with card_msgs_lock:
        return card_msgs.get(str(order_id))

# What the last nudges did. A nudge that could not be a reply is written here
# and to the service log, so it is never a silent failure again.
nudge_log = []
nudge_log_lock = threading.Lock()


def note_nudge(order_id, outcome, mid=None, err=""):
    entry = {"t": time.strftime("%H:%M:%S"), "order": str(order_id),
             "outcome": outcome, "mid": mid, "err": str(err)[:160]}
    with nudge_log_lock:
        nudge_log.append(entry)
        while len(nudge_log) > 60:
            nudge_log.pop(0)
    try:
        rlog("nudge", str(order_id), outcome, mid if mid else "-", str(err)[:120])
    except Exception:
        print("nudge", order_id, outcome, mid, str(err)[:120], flush=True)


def order_card_markup(order_id, wa_id=None, taken=False):
    """The buttons an order carries: act on it, stop its alerts, see the queue.

    Built from the order number alone, never from the customer's contact. The
    contact used to ride inside the button data, so any card sent while the bot
    did not have that contact in memory - a card re-posted by a nudge, a card
    rebuilt from the order record, a card re-posted after a restart - went out
    with no buttons at all, and nothing in the log said so. The press now looks
    the customer up from the order record (customer_key_for), so what the
    process remembers can no longer take the buttons away.
    """
    if not order_id:
        return queue_wait_button(None)
    markup = types.InlineKeyboardMarkup()
    # One button for «I have it»: taking the order and stopping its alerts are
    # the same act, and whoever presses is named on the card. Once it is taken
    # the button goes, so the card shows only what is left to do.
    if not taken:
        markup.add(btn("🤝 استلمت — وقّف التنبيه", f"wa:take:{order_id}"))
    markup.add(btn("✅ نعم تم الشحن", f"wa:ok:{order_id}"),
               btn("❌ رفض", f"wa:no:{order_id}"))
    # The numbers on the card copy on a tap, like the numbers in its text.
    with orders_lock:
        rec = dict(orders.get(str(order_id)) or {})
    wallet = None
    key = str(rec.get("key") or "")
    if key and not is_tg(key):
        wallet = local_phone(key) or None
    markup = copy_number_buttons(markup, rec.get("pubg"), wallet)
    return queue_wait_button(markup)


def put_order_buttons(mid, markup, order_id=None):
    """Put the keyboard on a message that is already in the chat."""
    if not mid or markup is None:
        return False
    try:
        bot.edit_message_reply_markup(ADMIN, int(mid), reply_markup=markup)
        return True
    except Exception as e:
        rlog("ORDER BUTTONS NOT APPLIED", str(order_id or "-"), mid, mask_text(e, 140))
        return False


def order_buttons_check():
    """The buttons proved from outside: built, present, and within Telegram's limits.

    /health reads this. A deploy that drops the keyboard, or a button whose
    callback data grows past Telegram's 64 bytes, shows up here instead of
    being discovered on a real order he cannot act on.
    """
    try:
        markup = order_card_markup("999999")
    except Exception as e:
        return "broken: " + repr(e)[:60]
    if markup is None:
        return "no keyboard"
    data = [b.callback_data for row in markup.keyboard for b in row if b.callback_data]
    if not data:
        return "no buttons"
    if any((not d) or len(str(d).encode()) > 64 for d in data):
        return "callback data over 64 bytes"
    for need in ("wa:ok:", "wa:no:", "wa:take:"):
        if not any(str(d).startswith(need) for d in data):
            return "missing " + need
    return "ok"


def ensure_order_buttons(msg, markup, order_id=None):
    """Prove the keyboard landed, and put it back if it did not.

    Telegram can take a send and still hand back a message with no keyboard (a
    copy, an edit, a client that dropped it). The buttons are the only way he
    ships or rejects an order, so "sent" is not the same as "actionable": the
    message is checked and the keyboard applied when it is missing. A failure
    here is written to the log, never swallowed.
    """
    if msg is None or markup is None:
        return False
    if getattr(msg, "reply_markup", None) is not None:
        return True
    mid = getattr(msg, "message_id", None)
    ok = put_order_buttons(mid, markup, order_id)
    if ok:
        rlog("order buttons re-applied", str(order_id or "-"), mid)
    return ok


def local_phone(digits):
    """The number as the transfer shows it: Egypt's 20 dropped from the front."""
    d = re.sub(r"\D", "", str(digits or ""))
    if len(d) == 12 and d.startswith("20"):
        d = "0" + d[2:]
    return d


def card_text_from_record(order_id, rec):
    """The live card for an order, rebuilt from its record: one builder only."""
    return bot_order_card(order_id, rec)


def repost_card(order_id, body, proof=None, ptype="image/jpeg", proof_file=None, wa_id=None):
    """Put an order's card back at the bottom of the chat with its photo on it.

    The card already in the chat is the only durable copy of the screenshot:
    Telegram keeps the file, so the original is copied whenever it is still
    there - the photo rides along, the caption becomes the line this call is
    for, and the buttons come back. A card rebuilt from the order record has no
    picture, so when nothing is left the card says the photo is missing rather
    than going out looking complete.
    """
    markup = order_card_markup(order_id)
    mid = card_msg_of(order_id)
    if mid:
        try:
            copied = bot.copy_message(ADMIN, ADMIN, int(mid), caption=body[:1024],
                                      reply_markup=markup)
            new_mid = getattr(copied, "message_id", None)
            if new_mid:
                # A copy answers with an id only, so the keyboard cannot be
                # read back: it is applied again, which is idempotent and is
                # the only way to be sure the re-posted card is actionable.
                put_order_buttons(new_mid, markup, order_id)
                remember_card_msg(order_id, new_mid)
                if order_id:
                    state["admin_order_ids"].append(new_mid)
                    save_order_ids()
                rlog("card reposted from the original", str(order_id), new_mid)
                return True
        except Exception as e:
            rlog("card copy failed", str(order_id), mask_text(e, 140))
    photo = proof or proof_file or None
    if not photo:
        body += "\n⚠️ صورة التحويل مش محفوظة — اطلبها من العميل"
    sent = notify_admin(body, photo, ptype, order_id=order_id, wa_id=wa_id, register=False)
    if photo and order_id:
        got = _photo_file_id(sent)
        if got:
            with orders_lock:
                rec2 = orders.get(order_id)
                if rec2 is not None:
                    rec2["proof_file"] = got
    return True


def post_order_card(order_id):
    """Post the order's card again, so a nudge has something to reply to.

    After a restart the card id is normally carried on the panel, but an order
    that predates that (or a card deleted by the chat cleanup) leaves the nudge
    with nothing to point at. Re-posting the card costs one message and gives
    the nudge a target he can tap.
    """
    with wa_cards_lock:
        card = dict(wa_cards.get(str(order_id)) or {})
    with orders_lock:
        rec = dict(orders.get(order_id) or {})
    if not card.get("text") and not rec:
        return False
    # Always drawn from the record: a stored card can be an old format with a
    # masked number, and the reminder has to read like the card he knows. With
    # no record at all the stored text is escaped and sent as plain text - an
    # old card with a raw & must never be pushed through HTML.
    if rec:
        body = card_text_from_record(order_id, rec)
    else:
        body = hesc(card.get("text") or "")
        rlog("card rebuilt with no record - sending it plain:", str(order_id))
    wa_id = card.get("wa_id") or str(rec.get("key") or "")
    return repost_card(order_id, body, card.get("proof"), card.get("ptype") or "image/jpeg",
                       card.get("proof_file") or rec.get("proof_file"), wa_id)


def remember_card(order_id, text, proof=None, ptype="image/jpeg", wa_id=None,
                  proof_file=None):
    with wa_cards_lock:
        wa_cards[str(order_id)] = {"text": text, "proof": proof, "ptype": ptype,
                                   "wa_id": wa_id, "proof_file": proof_file,
                                   "ts": time.time()}
        while len(wa_cards) > WA_CARDS_MAX:
            oldest = min(wa_cards, key=lambda k: wa_cards[k].get("ts") or 0)
            wa_cards.pop(oldest, None)


def forget_card(order_id):
    with wa_cards_lock:
        wa_cards.pop(str(order_id), None)


# ---- refunds and the waiting list ----------------------------------------
# Two things on the card need a state of their own: a refund the admin started
# (the screenshot he is about to send) and the list of orders still waiting.
refund_wait = {}
refund_lock = threading.Lock()


def begin_refund(order_id):
    """Remember which order the next screenshot from the admin belongs to."""
    with orders_lock:
        rec = dict(orders.get(order_id) or {})
    info = wa_orders.get(order_id) or {}
    wa_id = info.get("wa_id") or rec.get("wa_id")
    if not wa_id:
        bot.send_message(ADMIN, "⚠️ مش لاقي قناة العميل للطلب " + str(order_id) + " — ابعتهوله بإيدك.")
        return False
    with refund_lock:
        refund_wait[ADMIN] = {"order_id": str(order_id), "wa_id": wa_id, "ts": time.time()}
    bot.send_message(
        ADMIN,
        "💸 استرداد الطلب " + str(order_id) + "\n"
        "ابعت صورة التحويل هنا دلوقتي، وهتوصل للعميل على نفس القناة اللي جاله منها الطلب.",
    )
    return True


def take_refund_photo(file_id):
    """Deliver the screenshot to the customer and clear the waiting state."""
    with refund_lock:
        job = refund_wait.pop(ADMIN, None)
    if not job:
        return None
    wa_id = job.get("wa_id")
    line = "✅ تم استرداد المبلغ وبعتناهولك. صورة التحويل تحت 👇"
    ok = send_refund_proof(wa_id, file_id, line) if wa_id else False
    if ok:
        bot.send_message(ADMIN, "✅ صورة الاسترداد وصلت للعميل — الطلب " + str(job.get("order_id")))
    else:
        bot.send_message(ADMIN, "⚠️ الصورة مش راضية توصل للعميل — ابعتهاله بإيدك.")
    return job


def waiting_text(links=False):
    """Who is waiting, oldest first, his turn on top - the same on both channels.

    `links` is for the Telegram panel, which parses HTML; the owner's WhatsApp
    copy stays plain text so no tag can ever reach a customer's screen.
    """
    q = pending_queue()
    if not q:
        return "مفيش طلبات في الانتظار ✅"
    out = ["📋 الطلبات اللي في الانتظار (" + str(len(q)) + ") — الأقدم الأول:"]
    for i, oid in enumerate(q, 1):
        with orders_lock:
            rec = dict(orders.get(oid) or {})
        info = wa_orders.get(oid) or {}
        pkg = info.get("pkg") or rec.get("pkg") or "-"
        with pending_lock:
            p = dict(pending_orders.get(oid) or {})
        waited = ""
        if p.get("since"):
            waited = " — مستني " + order_wait_text(time.time() - p["since"])
        turn = "  👈 اللي عليه الدور" if i == 1 else ""
        num = htel if links else hcode
        out.append(str(i) + ". " + num(oid) + " — " + str(pkg) + waited + turn)
    return "\n".join(out)[:4096]


def send_waiting_list():
    """The waiting count as a button: who is waiting, oldest first, his turn on top."""
    bot.send_message(ADMIN, waiting_text(links=True), parse_mode="HTML")


# His own WhatsApp number is the shop, not a customer. Two words there give him
# the numbers the Telegram panel already shows, in the chat he has open.
# More than one owner number is allowed: he writes from whichever phone is in
# his hand, and a comma in WA_OWNER_NUMBER keeps the others working.
OWNER_WA = tuple(
    n for n in (re.sub(r"\D", "", part) for part in
                (os.environ.get("WA_OWNER_NUMBER") or "201204030139,201210111960").split(","))
    if n
)
OWNER_ORDERS_WORDS = ("الطلبات", "طلبات", "الاوردرات", "أوردرات", "الحالة", "حالة")
OWNER_WAIT_WORDS = ("الانتظار", "انتظار", "قائمة الانتظار", "المستني")
TELEGRAM_BOT_LINK = "https://t.me/tahawy_store_bot"


def orders_summary_text():
    """The orders count and the last few, for the admin reading on WhatsApp."""
    with orders_lock:
        recs = {k: dict(v) for k, v in orders.items()}
    q = pending_queue()
    shipped = [k for k, v in recs.items() if v.get("status") == "ok"]
    rejected = [k for k, v in recs.items() if v.get("status") == "no"]
    lines = [
        "📊 حالة الطلبات",
        "📋 في الانتظار: " + str(len(q)),
        "✅ اتشحن: " + str(len(shipped)),
        "❌ اترفض: " + str(len(rejected)),
        "🗂️ الطلبات المعروفة دلوقتي: " + str(len(recs)),
    ]
    tail = list(recs)[-6:]
    if tail:
        lines.append("")
        lines.append("آخر الطلبات:")
        for k in reversed(tail):
            r = recs[k]
            st = {"ok": "اتشحن ✅", "no": "اترفض ❌"}.get(r.get("status"), "في الانتظار ⏳")
            lines.append(str(k) + " — " + str(r.get("pkg") or "-") + " — "
                         + str(r.get("amount") or "-") + " جنيه — " + st)
    lines += [
        "",
        "اكتب «الانتظار» تشوف قائمة الانتظار بالتفصيل.",
        "اللوحة الكاملة والأزرار على تيليجرام: " + TELEGRAM_BOT_LINK,
    ]
    return "\n".join(lines)


def owner_wa_command(wa_id, text):
    """Only his own number, and only these two words: the customer flow is untouched."""
    if not OWNER_WA or is_tg(wa_id):
        return False
    if re.sub(r"\D", "", str(wa_id)) not in OWNER_WA:
        return False
    word = (text or "").strip()
    if word in OWNER_WAIT_WORDS:
        send_text(wa_id, waiting_text())
        return True
    if word in OWNER_ORDERS_WORDS:
        send_text(wa_id, orders_summary_text())
        return True
    return False


def queue_wait_button(markup):
    """The waiting count rides on the card as a button, not as a line of text."""
    try:
        q = pending_queue()
    except Exception:
        q = []
    if len(q) > 1 and markup is not None:
        markup.add(types.InlineKeyboardButton("📋 في الانتظار: " + str(len(q)),
                                              callback_data="wa:waiting"))
    return markup


def pending_queue():
    """Order ids still waiting for a decision, oldest first."""
    try:
        with orders_lock:
            ids = [k for k in orders if orders[k].get("status") not in ("ok", "no")]
    except Exception:
        return []
    return ids


def queue_line():
    q = pending_queue()
    return ("\n📋 في الانتظار: " + str(len(q))) if len(q) > 1 else ""


def repost_next_order(acted_id):
    """Put the order whose turn it is back at the bottom of the chat.

    Never the one he just acted on, and only when something is really waiting.
    """
    q = pending_queue()
    if not q:
        return False
    nxt = q[0]
    if str(nxt) == str(acted_id):
        return False
    with wa_cards_lock:
        card = dict(wa_cards.get(str(nxt)) or {})
    with orders_lock:
        rec = dict(orders.get(nxt) or {})
    if not card and not rec:
        return False
    # The contact the buttons need. It is the record's full key, not the
    # masked line on the card - rebuilding with the masked one dropped the
    # buttons, and an order he cannot act on is an order he scrolls past.
    wa_id = card.get("wa_id") or str(rec.get("key") or "")
    body = card_text_from_record(nxt, rec) if rec else card.get("text")
    for line in body.split("\n"):
        if line.startswith("\U0001f4cb في الانتظار"):
            body = body.replace("\n" + line, "")
    body = "\U0001f501 اللي عليه الدور دلوقتي: " + str(nxt) + "\n\n" + body
    return repost_card(nxt, body, card.get("proof"), card.get("ptype") or "image/jpeg",
                       card.get("proof_file") or rec.get("proof_file"), wa_id)


def register_pending_order(order_id, wa_id):
    with pending_lock:
        now = time.time()
        pending_orders[order_id] = {"wa_id": wa_id, "since": now, "last": now,
                                    "sent": 0, "done": False}


def clear_pending_order(order_id):
    with pending_lock:
        pending_orders.pop(order_id, None)


def resume_pending_orders(now=None):
    """Put the orders that were open at boot back on the nudge list.

    The nudge list lives in memory only, so a deploy used to silence the alerts
    on every order that was already waiting - the one failure that costs a
    customer. How many nudges an order has had is derived from the order's own
    clock (paid_at), so a restart resumes the countdown where it stopped instead
    of firing the whole series at once. An order past the last nudge mark is left
    alone: the shop has already been told thirty times.
    """
    now = time.time() if now is None else now
    with orders_lock:
        snapshot = {k: dict(v) for k, v in orders.items()
                    if v.get("status") not in ("ok", "no")}
    # An order with no creation time (an old record recovered from the panel)
    # gets one now, and it is written down: without that, every deploy restarted
    # its nudge count from zero and it never reached the end of the series.
    filled = 0
    with orders_lock:
        for oid, rec in snapshot.items():
            if int(rec.get("paid_at") or 0) <= 0:
                orders[oid]["paid_at"] = int(now)
                snapshot[oid]["paid_at"] = int(now)
                filled += 1
    if filled:
        rlog("orders given a creation time at boot:", filled)
        try:
            save_state_now()
        except Exception as e:
            rlog("saving the recovered creation times failed:", repr(e)[:160])
    resumed = 0
    for order_id, rec in snapshot.items():
        with pending_lock:
            if order_id in pending_orders:
                continue
        paid_at = int(rec.get("paid_at") or 0)
        # No clock on the record: start the countdown now rather than guess, so
        # a restored order can never fire a burst.
        since = paid_at if paid_at > 0 else int(now)
        if since > now:
            since = int(now)
        waited = now - since
        passed = 0
        for minutes in NUDGE_AT_MINUTES:
            if waited >= minutes * 60:
                passed += 1
            else:
                break
        if passed >= len(NUDGE_AT_MINUTES):
            continue
        with pending_lock:
            pending_orders[order_id] = {"wa_id": str(rec.get("key") or ""),
                                        "since": since, "last": now,
                                        "sent": passed, "done": False}
        resumed += 1
    rlog("pending nudges resumed:", resumed, "of", len(snapshot), "open order(s)")
    return resumed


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


REFUND_PENDING_TEXT = ("طلبك لسه معلق عندنا، وجاري استرداد أموالك. "
                       "ابعتلنا رقم المحفظة اللي تحب نبعتلك المبلغ عليه.")


def nudge_text(order_id, pkg, minutes, last=False):
    """The one-line reminder, kept for the log and for older callers."""
    body = ("⏰ الطلب " + str(order_id) + " مستني قرارك من " + str(minutes)
            + (" دقايق" if minutes < 11 else " دقيقة") + " — 🎮 " + str(pkg))
    if last:
        body += " (آخر تنبيه)"
    return body


def nudge_head(minutes, last=False):
    """The one line that says how long the order has waited."""
    head = "⏰ تنبيه " + str(minutes) + (" دقايق" if minutes < 11 else " دقيقة")
    if last:
        head += " (آخر تنبيه)"
    return head


def nudge_card_text(code, minutes, card_body, last=False):
    """The reminder is the order's own card, under one line saying how long.

    He asked for the alert itself to be the order message, so what he reads
    every minute is the card he already knows: package, price, player id, the
    number the customer pays from, the time, and the same buttons. The photo is
    not re-sent: thirty copies of it would bury the chat and the details are
    what he decides on.
    """
    body = str(card_body or "").strip()
    if not body:
        body = "🧾 أوردر " + str(code)
    return nudge_head(minutes, last) + "\n\n" + body


# What the last card actually looked like when it left: which order, HTML with
# its copy-on-tap numbers or a plain fallback, and when. /health reads this so
# "the card went out plain" is answerable from the running service.
LAST_CARD = {"order": None, "mode": None, "at": None, "note": ""}


def note_card(order_id, mode, note="", entities=None, text=None):
    try:
        LAST_CARD["order"] = str(order_id or "") or None
        LAST_CARD["mode"] = mode
        LAST_CARD["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        LAST_CARD["note"] = str(note or "")[:90]
        ents = entities or []
        body = str(text or "")
        units = body.encode("utf-16-le")
        shown = []
        for e in ents:
            off = int(getattr(e, "offset", 0) or 0)
            ln = int(getattr(e, "length", 0) or 0)
            try:
                val = units[off * 2:(off + ln) * 2].decode("utf-16-le")
            except Exception:
                val = ""
            shown.append({"type": getattr(e, "type", None), "value": val})
        LAST_CARD["entities"] = shown
    except Exception:
        pass


def _entity(kind, offset, length):
    ent_cls = getattr(types, "MessageEntity", None)
    if ent_cls is not None:
        return ent_cls(type=kind, offset=offset, length=length)

    class _Ent:
        def __init__(self, **kw):
            self.type = kw.get("type")
            self.offset = kw.get("offset")
            self.length = kw.get("length")
    return _Ent(type=kind, offset=offset, length=length)


def card_entities(text, code=None, player_id=None, wallet=None, sender=None):
    """Every number on the card as an explicit entity, at its real offset.

    Passing any entities array turns off Telegram's own detection, so a card
    that names only the player id goes out with the wallet and sender numbers
    white. Everything the shop taps is marked here instead: the order code as a
    hashtag (including the #, so the whole code is blue) and a phone_number over
    the player id, the store wallet and the sender. Offsets are counted in
    UTF-16 code units, which is what Telegram uses.
    """
    text = str(text or "")
    ents = []
    cursor = 0

    def add(kind, value):
        nonlocal cursor
        v = str(value or "").strip()
        if not v:
            return
        idx = text.find(v, cursor)
        if idx < 0:
            idx = text.find(v)
        if idx < 0:
            return
        off = len(text[:idx].encode("utf-16-le")) // 2
        ln = len(v.encode("utf-16-le")) // 2
        ents.append(_entity(kind, off, ln))
        cursor = idx + len(v)

    if code:
        add("hashtag", "#" + str(code).strip())
    add("phone_number", player_id)
    add("phone_number", wallet)
    add("phone_number", sender)
    return ents or None


# Off: a message that carries our entities stops the client colouring the
# numbers itself, and the plain card is the one that drew them blue.
CARD_ENTITIES_ON = False


def card_entities_for(text, code):
    """The entities for a card about this order, looked up from its record."""
    if not CARD_ENTITIES_ON:
        return None
    code = str(code or "").strip()
    pid = wallet = sender = None
    if code.upper().startswith("TH"):
        state, rec = site_order_record(code.upper())
        if state is True and rec:
            pid = rec.get("playerId")
            wallet = rec.get("paymentAddress")
            sender = rec.get("walletNumber")
    if pid is None and wallet is None:
        with orders_lock:
            rec = dict(orders.get(code) or {})
        if rec:
            pid = rec.get("pubg")
            wallet = WA_WALLET
            key = str(rec.get("key") or "")
            sender = (tg_chat_id(key) or key) if is_tg(key) else local_phone(key)
    return card_entities(text, code, pid, wallet, sender)


def player_entity(text, player_id):
    """Telegram entities that make the player id render like a phone number.

    The card itself stays literal text with no parse_mode, so nothing in a
    customer's name can inject markup. The id is marked with a phone_number
    entity instead: exact offsets, no guessing, and the client draws it the same
    blue it draws the wallet numbers. Offsets are UTF-16 code units, which is
    what Telegram counts.
    """
    pid = str(player_id or "").strip()
    if not pid or pid == "-":
        return None
    idx = str(text or "").find(pid)
    if idx < 0:
        return None
    off = len(str(text)[:idx].encode("utf-16-le")) // 2
    ln = len(pid.encode("utf-16-le")) // 2
    ent_cls = getattr(types, "MessageEntity", None)
    if ent_cls is not None:
        return [ent_cls(type="phone_number", offset=off, length=ln)]
    # A test harness can stand in a bare telebot module; the shape is the same.
    class _Ent:
        def __init__(self, **kw):
            self.type = kw.get("type")
            self.offset = kw.get("offset")
            self.length = kw.get("length")
    return [_Ent(type="phone_number", offset=off, length=ln)]


def _send_card_html(chat, text, reply_to, markup, order_id=None, entities=None):
    """Send a card as HTML, and rebuild it from the record if Telegram refuses.

    The card carries <code> spans so every number copies on a tap. If the markup
    is refused, the card is rebuilt from the order record and sent again as
    HTML; only when that fails too does it go out plain. Every step is logged
    loudly, because a plain card is a card whose numbers cannot be copied.
    """
    kw = {"reply_markup": markup, "parse_mode": "HTML"}
    if reply_to:
        kw["reply_to_message_id"] = reply_to
        kw["allow_sending_without_reply"] = True
    try:
        msg = bot.send_message(chat, text, **kw)
        note_card(order_id, "html", entities=entities, text=text)
        return msg
    except Exception as e:
        err = repr(e)[:140]
        rlog("CARD SEND FAILED - rebuilding from the record:", str(order_id), err)
    rebuilt = None
    if order_id:
        try:
            with orders_lock:
                rec = dict(orders.get(str(order_id)) or {})
            if rec:
                rebuilt = card_text_from_record(str(order_id), rec)
        except Exception as e2:
            rlog("CARD REBUILD FAILED:", str(order_id), repr(e2)[:140])
    if rebuilt:
        try:
            msg = bot.send_message(chat, rebuilt, **kw)
            rlog("CARD RESENT REBUILT FROM RECORD:", str(order_id))
            note_card(order_id, "html", "rebuilt after a send failure")
            return msg
        except Exception as e3:
            rlog("CARD REBUILT SEND FAILED TOO:",
                 str(order_id), repr(e3)[:140])
            note_card(order_id, "plain", "rebuilt send failed: " + repr(e3)[:60])
            return bot.send_message(chat, rebuilt, **kw)
    note_card(order_id, "plain", "send failed: " + err[:60])
    return bot.send_message(chat, text, **kw)


def send_queue_nudge(order_id, rec, minutes):
    info = wa_orders.get(order_id) or {}
    with orders_lock:
        stored = dict(orders.get(order_id) or {})
    pkg = info.get("pkg") or stored.get("pkg") or "-"
    last = minutes >= NUDGE_AT_MINUTES[-1]
    card_body = card_text_from_record(order_id, stored)
    text = nudge_card_text(order_id, minutes, card_body, last)
    # A reply to the order's own card: tapping the nudge jumps back to that
    # message. If the card id is unknown (an order restored from an older
    # panel, or a card deleted by the chat cleanup) the card is posted again
    # first, so the nudge still has something to point at. Every outcome is
    # logged: a nudge that could not carry the link must never be silent.
    sent = False
    mid = card_msg_of(order_id)
    if not mid:
        try:
            if post_order_card(order_id):
                mid = card_msg_of(order_id)
                note_nudge(order_id, "card reposted", mid)
                # The new card id has to reach the panel now, or the next
                # restart would repost the card a second time.
                try:
                    save_state_now()
                except Exception as e:
                    note_nudge(order_id, "card id not saved", mid, repr(e))
            else:
                note_nudge(order_id, "no card to reply to", None)
        except Exception as e:
            note_nudge(order_id, "repost failed", None, repr(e))
    if mid:
        try:
            res = _send_card_html(ADMIN, text, mid, order_card_markup(order_id),
                                  order_id=order_id,
                                  entities=card_entities_for(text, order_id))
            sent = True
            # Telegram answers with reply_to_message only when the quote was
            # really attached; without it the message went out plain.
            quoted = getattr(res, "reply_to_message", None) is not None
            note_nudge(order_id, "reply" if quoted else "reply NOT attached", mid)
            # The reminder is the message that reaches him when he is away from
            # the chat, so it carries the same buttons as the card - and the
            # keyboard is proved on it, not assumed.
            ensure_order_buttons(res, order_card_markup(order_id), order_id)
        except Exception as e:
            note_nudge(order_id, "reply failed", mid, repr(e))
    if not sent:
        try:
            res = _send_card_html(ADMIN, text, None, order_card_markup(order_id),
                                  order_id=order_id,
                                  entities=card_entities_for(text, order_id))
            note_nudge(order_id, "plain", None)
            ensure_order_buttons(res, order_card_markup(order_id), order_id)
        except Exception as e:
            note_nudge(order_id, "send failed", None, repr(e))
    if last and not rec.get("refund_sent"):
        # The last nudge is the moment the shop admits it cannot deliver: the
        # customer is told once that the money is going back, and the order
        # stays open for the wallet number he sends.
        rec["refund_sent"] = True
        wa_id = rec.get("wa_id")
        if wa_id:
            try:
                send_text(wa_id, REFUND_PENDING_TEXT)
            except Exception as e:
                print("refund msg failed", mask_text(e, 120))


def tick_reminders(now=None):
    """One pass: at most three one-line nudges per undecided order, then silence.

    The count of nudges already sent is kept on the order, so a tick that lands
    twice, or a restart, cannot repeat one.
    """
    now = time.time() if now is None else now
    with pending_lock:
        items = list(pending_orders.items())
    try:
        closed = get_closure_status()[0]
    except Exception:
        closed = False
    for order_id, rec in items:
        if order_status(order_id) in ("ok", "no"):
            clear_pending_order(order_id)
            continue
        waited = now - rec["since"]
        sent = int(rec.get("sent") or 0)
        if sent >= len(NUDGE_AT_MINUTES):
            continue
        due = NUDGE_AT_MINUTES[sent] * 60
        if waited < due:
            continue
        if closed:
            # Outside opening hours nothing is sent, and nothing is counted, so
            # the first nudge still arrives when the shop opens.
            continue
        send_queue_nudge(order_id, rec, NUDGE_AT_MINUTES[sent])
        with pending_lock:
            r = pending_orders.get(order_id)
            if r is not None:
                r["sent"] = sent + 1
                r["last"] = now
                if r["sent"] >= len(NUDGE_AT_MINUTES):
                    r["done"] = True


# ---- the same alert for the site's own orders -----------------------------
# A site order (TH-) never reached this list: its card is posted by the mini app,
# not by this process, so an order could sit for days with nobody reminded. The
# site is asked once a minute for the orders it still has open, and each one is
# put on the same clock as the bot's own: one line a minute, from the first
# minute to the thirtieth, then silence. One entry per code, so a tick that
# lands twice - or a restart - cannot repeat a line for the same order.
site_pending = {}
site_pending_lock = threading.Lock()
SITE_OPEN_STATUSES = ("received", "processing")
_SITE_NUDGE_READ = {"ok": None, "at": 0.0, "error": ""}
# The first read of a process is a resume: an order that was already waiting
# when the process started keeps the count its own clock gives it, so a deploy
# never fires the whole series at once. An order that arrives after that first
# read starts at the first mark and gets the full series.
_SITE_NUDGE_RESUMED = {"done": False}


def site_orders_all():
    """(state, rows) the site's orders. None means the site could not be asked."""
    global _SITE_NUDGE_READ
    if not ORDER_API or not ORDER_TOKEN:
        _SITE_NUDGE_READ = {"ok": None, "at": time.time(), "error": "not configured"}
        return None, []
    try:
        req = urllib.request.Request(
            ORDER_API + "/api/admin/orders",
            headers={"x-admin-token": ORDER_TOKEN, "accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            payload = json.loads(r.read().decode())
    except Exception as e:
        _SITE_NUDGE_READ = {"ok": False, "at": time.time(),
                            "error": type(e).__name__ + ": " + str(e)[:120]}
        log("site nudges: site orders unreadable", mask_text(e, 120))
        return None, []
    rows = payload.get("orders") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        _SITE_NUDGE_READ = {"ok": False, "at": time.time(), "error": "no orders list"}
        return None, []
    _SITE_NUDGE_READ = {"ok": True, "at": time.time(), "error": ""}
    return True, [o for o in rows if isinstance(o, dict)]


def site_order_ts(rec):
    """When the order was placed, as a unix time. The site stores UTC."""
    raw = str((rec or {}).get("createdAt") or "")
    try:
        when = datetime.strptime(raw[:19], "%Y-%m-%dT%H:%M:%S")
    except Exception:
        return 0
    return int(when.replace(tzinfo=zoneinfo.ZoneInfo("UTC")).timestamp())


def site_order_marks_passed(created_ts, now):
    """How many one-minute marks an order has already passed."""
    waited = max(0, int(now) - int(created_ts or now))
    passed = 0
    for minutes in NUDGE_AT_MINUTES:
        if waited >= minutes * 60:
            passed += 1
        else:
            break
    return passed


def register_site_nudge(code, rec, now=None, resume=None):
    """Put one open site order on the alert clock. True when it is new to it."""
    now = time.time() if now is None else now
    code = str(code or "").upper()
    status = str((rec or {}).get("status") or "").lower()
    if not code or status not in SITE_OPEN_STATUSES:
        return False
    if resume is None:
        resume = not _SITE_NUDGE_RESUMED["done"]
    since = int(site_order_ts(rec) or now)
    if since > now:
        since = int(now)
    passed = site_order_marks_passed(since, now)
    # A resumed order keeps the count its clock gives it; a new one starts at
    # the first mark. Either way an order past the thirtieth mark is silent.
    sent_from = passed if resume else 0
    if passed >= len(NUDGE_AT_MINUTES):
        sent_from = len(NUDGE_AT_MINUTES)
    with site_pending_lock:
        if code in site_pending:
            return False
        # An order already past the thirtieth mark keeps its place in the list
        # but stays silent: the series is not fired at once because the process
        # was restarted, and the list still drops it when it is settled.
        site_pending[code] = {"since": since, "last": now, "sent": sent_from,
                              "done": sent_from >= len(NUDGE_AT_MINUTES),
                              "pkg": str((rec or {}).get("packageTitle")
                                         or (rec or {}).get("packageId") or "-"),
                              "rec": dict(rec or {})}
    return True


def clear_site_nudge(code):
    with site_pending_lock:
        return site_pending.pop(str(code or "").upper(), None) is not None


def site_nudge_markup(code):
    markup = types.InlineKeyboardMarkup()
    markup.add(btn("✅ تم الشحن", "d:" + code), btn("❌ رفض", "r:" + code))
    markup.add(btn("🤝 استلمت — وقّف التنبيه", "sth:" + code))
    return markup


def send_site_nudge(code, rec, minutes):
    """The site order's own card again, under the line saying how long."""
    rec = rec if isinstance(rec, dict) else {"packageTitle": str(rec or "-")}
    last = minutes >= NUDGE_AT_MINUTES[-1]
    text = nudge_card_text(code, minutes, site_order_card_admin(code, rec), last)
    markup = site_nudge_markup(code)
    # The card the site posted in the chat is the thing he taps back to; the
    # order record carries its message id, so the reminder hangs under it.
    reply_to = None
    tg = rec.get("tg")
    if isinstance(tg, dict):
        try:
            reply_to = int(tg.get("orderMsg") or 0) or None
        except (TypeError, ValueError):
            reply_to = None
    markup = copy_number_buttons(markup, rec.get("playerId"), rec.get("walletNumber"))
    try:
        msg = _send_card_html(ADMIN, text, reply_to, markup, order_id=code,
                              entities=card_entities_for(text, code))
    except Exception as e:
        note_nudge(code, "site send failed", None, repr(e))
        return False
    mid = getattr(msg, "message_id", None)
    note_nudge(code, "site", mid)
    if getattr(msg, "reply_markup", None) is None:
        put_order_buttons(mid, markup, code)
    return True


def tick_site_nudges(now=None):
    """One pass: read the site's open orders, then fire what is due."""
    now = time.time() if now is None else now
    first_read = not _SITE_NUDGE_RESUMED["done"]
    state_, rows = site_orders_all()
    open_rows = {}
    if state_ is True:
        for o in rows:
            code = str(o.get("code") or "").upper()
            if not code:
                continue
            if str(o.get("status") or "").lower() not in SITE_OPEN_STATUSES:
                # Shipped or rejected: the alerts stop with the decision.
                clear_site_nudge(code)
                continue
            open_rows[code] = o
            register_site_nudge(code, o, now, resume=first_read)
            with site_pending_lock:
                r0 = site_pending.get(code)
                if r0 is not None:
                    r0["rec"] = dict(o)
        _SITE_NUDGE_RESUMED["done"] = True
    try:
        closed = get_closure_status()[0]
    except Exception:
        closed = False
    with site_pending_lock:
        items = [(c, dict(r)) for c, r in site_pending.items()]
    fired = 0
    for code, rec in items:
        sent = int(rec.get("sent") or 0)
        if sent >= len(NUDGE_AT_MINUTES):
            continue
        if state_ is True and code not in open_rows:
            # The site no longer lists it open: settled somewhere else.
            clear_site_nudge(code)
            continue
        if now - int(rec.get("since") or now) < NUDGE_AT_MINUTES[sent] * 60:
            continue
        if closed:
            # Outside opening hours nothing is sent and nothing is counted, so
            # the first line still arrives when the shop opens.
            continue
        send_site_nudge(code, rec.get("rec") or {"packageTitle": rec.get("pkg")},
                        NUDGE_AT_MINUTES[sent])
        fired += 1
        with site_pending_lock:
            r = site_pending.get(code)
            if r is not None:
                r["sent"] = sent + 1
                r["last"] = now
                if r["sent"] >= len(NUDGE_AT_MINUTES):
                    r["done"] = True
    return fired


def site_nudge_summary():
    """For /health: what the site's alert list holds, and whether it can be read."""
    with site_pending_lock:
        items = list(site_pending.values())
    return {"orders": len(items),
            "firing": sum(1 for r in items
                          if int(r.get("sent") or 0) < len(NUDGE_AT_MINUTES)),
            "read": _SITE_NUDGE_READ["ok"],
            "error": _SITE_NUDGE_READ["error"],
            "age_s": (int(time.time() - _SITE_NUDGE_READ["at"])
                      if _SITE_NUDGE_READ["at"] else None)}


def site_nudge_loop():
    tick = threading.Event()
    while True:
        tick.wait(60)
        try:
            tick_site_nudges()
        except Exception as e:
            print("site nudge loop error", mask_text(e))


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


_QUIET_SITE_LAST_ERROR = {"msg": ""}


def site_order_activity_since(ts):
    """True when the shop's site took an order after `ts`.

    The shop gets orders two ways: the bot's own chat and the mini app. The
    quiet alert is about "nothing came in", so a site order is activity just as
    much as a bot one - otherwise it fires while the site is busy, which teaches
    him to ignore the one message that is meant to mean the WhatsApp line is
    dead. The site is asked only when the alert is about to fire, so the check
    costs nothing while the shop is busy. None means "could not ask": the alert
    is not held back on a guess.
    """
    if not ORDER_API or not ORDER_TOKEN:
        return None
    try:
        req = urllib.request.Request(
            ORDER_API + "/api/admin/orders",
            headers={"x-admin-token": ORDER_TOKEN, "accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            payload = json.loads(r.read().decode())
    except Exception as e:
        # the reason is kept for /health: a silent fallback is what let this go
        # unnoticed, so the failure says what it was
        _QUIET_SITE_LAST_ERROR["msg"] = type(e).__name__ + ": " + str(e)[:120]
        log("quiet alert: site orders unreadable", mask_text(e, 120))
        return None
    rows = payload.get("orders") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    return _site_orders_have_newer(rows, ts)


def _site_orders_have_newer(rows, ts):
    """True when one of the shop's site orders was placed after `ts`.

    None when the rows carry no readable date at all: that is "could not tell",
    which the caller treats like a site it could not reach.
    """
    newest = 0.0
    for o in rows or []:
        if not isinstance(o, dict):
            continue
        raw = str(o.get("createdAt") or "")
        try:
            when = datetime.strptime(raw[:19], "%Y-%m-%dT%H:%M:%S")
        except Exception:
            continue
        newest = max(newest, when.replace(tzinfo=zoneinfo.ZoneInfo("UTC")).timestamp())
    if not newest:
        return None
    return newest > float(ts or 0)


_QUIET_SITE_PROBE = {"at": 0.0, "value": None}


def quiet_site_probe(now=None):
    """/health: whether the site's orders can really be read right now.

    True  - the site answered and has an order from the last day
    False - the site answered and has none that recent (the read works)
    None  - the site could not be read: the token, the url, or the site itself

    Cached for five minutes, so a monitor polling health cannot hammer the site.
    """
    now = time.time() if now is None else now
    if now - _QUIET_SITE_PROBE["at"] < 300:
        return _QUIET_SITE_PROBE["value"]
    value = site_order_activity_since(now - 86400)
    _QUIET_SITE_PROBE["at"] = now
    _QUIET_SITE_PROBE["value"] = value
    return value


def quiet_alert_tick(now=None):
    should, hours = should_quiet_alert(now)
    if not should:
        return False
    with quiet_lock:
        last = quiet_state["last_activity"]
    # a site order since the last bot activity means this stretch was not quiet
    if site_order_activity_since(last):
        note_activity()
        log("quiet alert held: the site took an order")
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


ABANDON_IDLE_MIN = 10


def abandoned_text(key, sess):
    """One unfinished attempt, in the shop's terms.

    It is not an order and it says so in the first line: nothing here reaches
    the queue, and nothing is counted as one.
    """
    pkg = str(sess.get("pkg") or "")
    lines = ["⚠️ محاولة شحن لم تكتمل",
             "🕒 " + clock_ar()]
    if is_tg(key):
        person = {}
        try:
            person = tg_people.get(int(tg_chat_id(key) or 0)) or {}
        except Exception:
            person = {}
        name = str(person.get("name") or sess.get("name") or "").strip()
        uname = str(person.get("username") or "").strip()
        lines.append("👤 الاسم: " + (hcode(name) if name else "-"))
        if uname:
            lines.append("💬 اليوزر: @" + hcode(uname))
        else:
            lines.append("🆔 حسابه: " + hcode(tg_chat_id(key) or key))
    else:
        lines.append("👤 الاسم: " + hcode(str(sess.get("name") or "-")))
        lines.append("📱 الرقم: " + htel(local_phone(key) or key))
    if pkg:
        lines.append("🎮 الباقة: " + hcode(PRODUCT_LABEL.get(pkg, pkg)))
        if pkg in PRICE:
            lines.append("💰 السعر: " + hcode(PRICE[pkg]) + " جنيه")
    if sess.get("pubg"):
        lines.append("🔢 ID اللاعب: " + htel(sess.get("pubg")))
    if sess.get("sender") or sess.get("sender_pending"):
        lines.append("📱 المحوّل من: " + htel(sess.get("sender") or sess.get("sender_pending")))
    waited = ""
    try:
        waited = order_wait_text(time.time() - float(sess.get("ts") or time.time()))
    except Exception:
        waited = ""
    lines.append("⏳ آخر حركة: من " + hesc(waited or "شوية"))
    return "\n".join(lines)


def tick_abandoned(now=None):
    """One card per unfinished attempt, ten minutes after the last move.

    A session that never chose a package is not an attempt and sends nothing; a
    session that finished has an order and sends nothing; a session that has
    been sitting longer than the resume window is dropped without a card,
    because it will start fresh on its own.
    """
    now = time.time() if now is None else now
    due = []
    with wa_state_lock:
        for key, sess in list(wa_state.items()):
            if not sess or sess.get("abandon_sent"):
                continue
            step = sess.get("step")
            if not step or step in WA_SESSION_IDLE_STEPS:
                continue
            if not sess.get("pkg") or sess.get("order_id"):
                continue
            try:
                ts = float(sess.get("ts") or 0)
            except (TypeError, ValueError):
                ts = 0
            if not ts:
                continue
            age = now - ts
            if age < ABANDON_IDLE_MIN * 60:
                continue
            if age > WA_SESSION_TTL_MIN * 60:
                # Dead conversation: it will not be resumed, so there is
                # nothing worth telling him.
                sess["abandon_sent"] = True
                continue
            due.append((key, dict(sess)))
    sent = 0
    for key, sess in due:
        try:
            send_admin_html(abandoned_text(key, sess))
            sent += 1
        except Exception as e:
            rlog("unfinished attempt card failed", mask(key), repr(e)[:120])
        with wa_state_lock:
            cur = wa_state.get(key)
            if cur is not None:
                cur["abandon_sent"] = True
    if sent:
        rlog("unfinished attempts reported:", sent)
    return sent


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
        try:
            tick_abandoned()
        except Exception as e:
            print("unfinished attempt loop error", mask_text(e))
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
# The same rejection on Telegram: support there is the bot itself, so the text
# names no other channel and carries no WhatsApp link.
TG_REJECT_TEXT = (
    "❌ للأسف مقدرناش نأكد تحويلك.\n\n"
    "راجع بيانات التحويل وابعتلنا تاني، أو اكتبلنا مشكلتك هنا في البوت وهنساعدك 🙏"
)

# ---- the delivery confirmation -------------------------------------------
# One short message when the order is marked delivered: the number he can
# quote, the package, the id it went to, and the time. No internals, no
# supplier, nothing about how the shop works.

def clock_ar(dt=None):
    """A time the way he writes it: 4:55 م."""
    dt = dt or now_cairo()
    hour = dt.hour % 12 or 12
    return str(hour) + ":" + str(dt.minute).zfill(2) + (" ص" if dt.hour < 12 else " م")


def admin_reject_notice(order_id):
    """The one line the shop gets when he rejects an order."""
    return "❌ تم الرفض — " + htel(order_id)


def delivery_confirmation_text(order_id):
    with orders_lock:
        rec = dict(orders.get(order_id) or {})
    pkg = str(rec.get("pkg") or "-")
    pid = str(rec.get("pubg") or "-")
    # The customer's channel decides: a Telegram message is parsed as HTML and
    # draws the links, a WhatsApp message is plain text and would print the tags.
    num = htel if is_tg(rec.get("key")) else hcode
    return (
        "✅ تم شحن طلبك\n"
        "🆔 الطلب: " + num(order_id) + "\n"
        "🎮 الباقة: " + hcode(PRODUCT_LABEL.get(pkg, pkg)) + "\n"
        "🔢 ID اللاعب: " + num(pid) + "\n"
        "🕒 وقت التسليم: " + clock_ar() + "\n\n"
        "لو ناقصك أي حاجة ابعتلنا هنا."
    )


def customer_key_for(order_id, fallback=""):
    """The key a message to this order's customer needs.

    A Telegram key carries a colon ("tg:12345") and the button data is split on
    colons, so the button cannot carry it: the order record is the authority and
    the button is only the fallback for a card posted before the record existed.
    """
    with orders_lock:
        rec = orders.get(order_id) or {}
    return str(rec.get("key") or fallback or "")


def mark_delivered(order_id):
    """Settle an order as delivered, once. True only for the call that wins.

    The status is the guard that survives a restart and the timestamp is the
    second one, so a double press, a redelivered callback or two workers
    landing on the same order can only ever send one confirmation.
    An order the record does not know is never settled from a button.
    """
    with orders_lock:
        rec = orders.get(order_id)
        if not rec:
            return False
        if rec.get("status") in ("ok", "no") or rec.get("delivered_at"):
            return False
        rec["status"] = "ok"
        rec["delivered_at"] = int(time.time())
        buyer = str(rec.get("key") or "")
    # the shipped order is the evidence the next card reads, so it is counted
    # where a restart cannot lose it (never inside the lock: it saves a file)
    customers_note_delivered(buyer)
    return True


# ---- the late-delivery guarantee ------------------------------------------
# The mechanism, not the promise: minutes counted from the moment the customer's
# transfer was confirmed, only while the shop is open, and a customer line when
# the threshold is passed. The compensation amount stays at zero until Samah
# picks one - that money is his, not ours.
def _env_flag(name, default="1"):
    return os.environ.get(name, default).strip().lower() not in ("0", "false", "no")


def _env_int(name, default):
    try:
        return int(str(os.environ.get(name, default)).strip())
    except Exception:
        return default


LATE_GUARANTEE = _env_flag("LATE_GUARANTEE", "0")
LATE_AFTER_MIN = max(1, _env_int("LATE_AFTER_MIN", 20))
LATE_COMP_UC = max(0, _env_int("LATE_COMP_UC", 0))
LATE_MAX_TRIES = 3
OPEN_HOUR = 9
CLOSE_HOUR = 23

# What /health reports, so a deploy can be proved from outside: the code that
# answers is the code that was pushed, not the code someone meant to push.
BUILD_MARKER = "2026-12-31 card: plain text, no parse_mode, no tags, # before the code"


def open_minutes_between(start_ts, end_ts):
    """Minutes that fall inside opening hours (09:00-23:00 Cairo).

    Closed time never counts, so an order placed at 22:55 does not turn late
    overnight: it picks up where it stopped when the shop opens at 09:00.
    """
    try:
        start = datetime.fromtimestamp(float(start_ts), CAIRO_TZ)
        end = datetime.fromtimestamp(float(end_ts), CAIRO_TZ)
    except Exception:
        return 0
    if end <= start:
        return 0
    total = 0.0
    day = start.date()
    guard = 0
    while day <= end.date() and guard < 400:
        guard += 1
        o_open = datetime(day.year, day.month, day.day, OPEN_HOUR, 0, tzinfo=CAIRO_TZ)
        o_close = datetime(day.year, day.month, day.day, CLOSE_HOUR, 0, tzinfo=CAIRO_TZ)
        lo = max(start, o_open)
        hi = min(end, o_close)
        if hi > lo:
            total += (hi - lo).total_seconds()
        day += timedelta(days=1)
    return int(total // 60)


def late_notice_text(order_id):
    """The one line the customer gets when the shop is late."""
    body = ("⏱️ طلبك رقم " + str(order_id) + " اتأخر عن الوقت اللي وعدناك بيه، "
            "وآسفين على ده. شغالين عليه دلوقتي.")
    if LATE_COMP_UC > 0:
        body += "\n🎁 وهنضيفلك " + str(LATE_COMP_UC) + " شدة هدية على الطلب."
    return body


def late_admin_text(order_id, minutes, pkg):
    body = ("⏱️ الطلب " + str(order_id) + " اتأخر — " + str(minutes)
            + " دقيقة من غير تسليم (🎮 " + str(pkg) + ").\n"
            "العميل اتبعتله سطر التأخير.")
    if LATE_COMP_UC > 0:
        body += "\n⚖️ الضمان: زوّد " + str(LATE_COMP_UC) + " شدة هدية على الطلب ده."
    return body


def claim_late(order_id, now):
    """Mark the order late, once. True only for the call that wins."""
    with orders_lock:
        rec = orders.get(order_id)
        if not rec:
            return False
        if rec.get("status") in ("ok", "no"):
            return False
        if rec.get("late") or int(rec.get("late_tries") or 0) >= LATE_MAX_TRIES:
            return False
        rec["late"] = int(now)
        return True


def release_late(order_id):
    """The line did not go out: let the next pass try again, a few times."""
    with orders_lock:
        rec = orders.get(order_id)
        if not rec:
            return
        rec["late"] = 0
        rec["late_tries"] = int(rec.get("late_tries") or 0) + 1


def tick_late(now=None):
    """One pass of the late rule. Returns the orders it told the customer about."""
    now = time.time() if now is None else now
    if not LATE_GUARANTEE:
        return []
    try:
        closed = get_closure_status()[0]
    except Exception:
        closed = False
    if closed:
        # Nothing is sent while the shop is shut - not at night, not in a
        # prayer pause, not in maintenance. The clock keeps the time.
        return []
    with orders_lock:
        items = [(oid, dict(rec)) for oid, rec in orders.items()]
    told = []
    for order_id, rec in items:
        if rec.get("status") in ("ok", "no") or rec.get("late"):
            continue
        paid_at = rec.get("paid_at")
        key = str(rec.get("key") or "")
        if not paid_at or not key:
            continue
        minutes = open_minutes_between(paid_at, now)
        if minutes < LATE_AFTER_MIN:
            continue
        if not claim_late(order_id, now):
            continue
        try:
            res = send_text(key, late_notice_text(order_id))
        except Exception as e:
            print("late notice failed", mask_text(e, 120))
            release_late(order_id)
            continue
        if is_tg(key):
            # Telegram hands back the message; nothing means it did not go out.
            went = res is not None
        else:
            went = getattr(res, "status_code", 200) < 300
        if not went:
            print("late notice not delivered", order_id)
            release_late(order_id)
            continue
        try:
            bot.send_message(ADMIN, late_admin_text(order_id, minutes, rec.get("pkg") or "-"))
        except Exception as e:
            print("late admin line failed", mask_text(e, 120))
        log("late notice sent", order_id, minutes, "min")
        told.append(order_id)
    return told


def late_loop():
    tick = threading.Event()
    while True:
        tick.wait(60)
        try:
            tick_late()
        except Exception as e:
            print("late loop error", mask_text(e))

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


def valid_wallet_number(value):
    """The number the customer transferred from, or "" if it cannot be one.

    Digits only, the same rule the sender step applies: a number that could not
    be a wallet is never stored, and an order is never opened without one.
    """
    d = re.sub(r"\D", "", digits(str(value or "")))
    return d if 9 <= len(d) <= 15 else ""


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
WA_LOOKUP_TIMEOUT = float(os.environ.get("WA_LOOKUP_TIMEOUT", "10") or 10)
WA_LOOKUP_TTL = int(os.environ.get("WA_LOOKUP_TTL", "600") or 600)
# The supplier answers in well under a second when it is healthy. It has been
# seen to stall on a real order, and a 4.5s cap turned that stall into "no
# name": the customer got the read-back instead of the name check. One attempt
# now gets a generous budget, and a second try only happens when the first one
# failed fast, so a slow supplier costs the customer one wait, not two.
WA_LOOKUP_UA = "TAHAWY-STORE-bot/1.0 (+https://tahawy-bot-merged.onrender.com)"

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


def lookup_player_name(pid, key=""):
    """('valid', name) | ('invalid', None) | ('error', None)."""
    cached = _cache_get(pid)
    if cached is not None:
        return cached
    if is_tg(key):
        # A slow supplier must not look like a dead bot: show that he is being
        # checked on. Cosmetic only, and never allowed to break the lookup.
        try:
            cid = tg_chat_id(key)
            if cid is not None:
                bot.send_chat_action(cid, "typing")
        except Exception:
            pass
    body = {"game": "pubgm", "user_id": str(pid)}
    last = ("error", None)
    for attempt in (1, 2):
        t0 = time.time()
        fast = False
        try:
            r = requests.post(WA_LOOKUP_URL, json=body, timeout=WA_LOOKUP_TIMEOUT,
                              headers={"User-Agent": WA_LOOKUP_UA,
                                       "Accept": "application/json"})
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
            fast = (time.time() - t0) < 2.0 and not isinstance(e, requests.exceptions.Timeout)
            log("name lookup failed", type(e).__name__, int((time.time() - t0) * 1000))
        # Retry only when the failure was quick and was not a timeout: a stall
        # already spent the budget, and repeating it would just make the
        # customer wait twice for the same silence.
        if attempt == 1 and fast:
            time.sleep(0.3)
        else:
            break
    return last


# ---------------------------------------------------------------- transport
# The conversation engine talks to a customer through exactly these functions.
# A session key says which channel: a phone number for WhatsApp, "tg:<id>" for
# Telegram. Everything above this line is channel-blind.
TG_PREFIX = "tg:"


def is_tg(key):
    return str(key or "").startswith(TG_PREFIX)


def tg_chat_id(key):
    try:
        return int(str(key)[len(TG_PREFIX):])
    except Exception:
        return None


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


def wa_upload_image(data, mime="image/jpeg"):
    """Upload one image to WhatsApp and return its media id."""
    try:
        r = requests.post(
            f"{GRAPH}/{WA_PHONE_ID}/media",
            headers={"Authorization": f"Bearer {WA_TOKEN}"},
            files={"file": ("refund.jpg", data, mime)},
            data={"messaging_product": "whatsapp", "type": mime},
            timeout=30,
        )
        if r.status_code >= 300:
            log("media upload failed", r.status_code, r.text[:300])
            return None
        return (r.json() or {}).get("id")
    except Exception as e:
        log("media upload error", mask_text(e, 200))
        return None


def send_refund_proof(wa_id, file_id, line):
    """Send the transfer screenshot to the customer on the channel the order
    came from. A screenshot that cannot go out must not lose the message."""
    if is_tg(wa_id):
        cid = tg_chat_id(wa_id)
        if cid is not None:
            try:
                bot.send_photo(cid, file_id, caption=line[:1024])
                return True
            except Exception as e:
                print("refund photo failed", mask_text(e, 120))
        return bool(send_text(wa_id, line))
    mid = None
    try:
        f = bot.get_file(file_id)
        mid = wa_upload_image(bot.download_file(f.file_path), "image/jpeg")
    except Exception as e:
        log("refund photo download failed", mask_text(e, 200))
    if mid:
        r = graph_post({
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "image",
            "image": {"id": mid, "caption": line[:1024]},
        })
        try:
            if r is not None and r.status_code < 300:
                return True
        except Exception:
            pass
    return bool(send_text(wa_id, line))


def send_text(wa_id, body):
    if probe_capture("text", body):
        return None
    if is_tg(wa_id):
        cid = tg_chat_id(wa_id)
        if cid is None:
            return None
        try:
            return bot.send_message(cid, body[:4096])
        except Exception as e:
            print("tg send failed", mask_text(e, 120))
            return None
    # The response goes back to the caller so a send that failed can be told
    # apart from one that went out: every caller that ignores it is unchanged.
    return graph_post(
        {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "text",
            "text": {"body": body[:4096], "preview_url": False},
        }
    )


def send_buttons(wa_id, body, buttons=None):
    """Message with quick-reply buttons (max 3). Falls back to plain text."""
    if probe_capture("buttons", body):
        return None
    if is_tg(wa_id):
        cid = tg_chat_id(wa_id)
        if cid is None:
            return None
        try:
            m = types.InlineKeyboardMarkup()
            for i, t in (buttons or []):
                m.add(types.InlineKeyboardButton(t[:60], callback_data=str(i)))
            try:
                return bot.send_message(cid, body[:4096], reply_markup=m, parse_mode="HTML")
            except Exception as e:
                # A body with a bare & or < is not HTML: send it as it is rather
                # than lose the message.
                print("tg html failed, sending plain", mask_text(e, 120))
                return bot.send_message(cid, strip_tags(body)[:4096], reply_markup=m)
        except Exception as e:
            print("tg buttons failed", mask_text(e, 120))
            return None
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
    if is_tg(wa_id):
        # Telegram keeps the single button it has always had. The support route
        # on this channel is this bot itself, so the text names no other one.
        send_buttons(
            wa_id,
            "🛟 اكتب شكوتك 🛟\n📩 اكتب مشكلتك هنا وهنرد عليك في نفس المحادثة",
            [("cmd:menu", "🏠 الرجوع للقائمة الرئيسية")],
        )
        return
    # The customer is already inside WhatsApp, so the number is named as the
    # support line and never as "WhatsApp": otherwise it reads as if he is being
    # sent to WhatsApp from WhatsApp, and he cannot tell who he is talking to.
    send_text(
        wa_id,
        "🛟 للشكوى والدعم\n\n"
        "لو عندك مشكلة في طلب، اكتبها هنا وهنراجعها على طول.\n\n"
        "ولو تحب تكلم حد من الفريق، ده رقم الدعم:\n" + SUPPORT_LINK,
    )


# The package-button face Telegram has always had, one emoji per package.
TG_PKG_EMOJI = {"30UC": "🎮", "60UC": "🎮", "325UC": "🔥", "660UC": "💎", "1800UC": "👑",
               "3970UC": "💎", "8340UC": "👑", "16680UC": "👑", "25020UC": "👑",
               "33360UC": "👑", "41700UC": "👑", "50040UC": "👑", "83400UC": "👑",
               "RP50": "🎟️", "RP100": "🎟️", "ELITE": "🎟️", "PRIME": "💠", "PRIME_PLUS": "💠"}


def tg_category_markup():
    """The three categories, one per row: the whole main menu on a phone screen."""
    m = types.InlineKeyboardMarkup()
    for cat, label in CATEGORIES:
        m.row(types.InlineKeyboardButton(label, callback_data="cat:" + cat))
    return m


def send_packages(wa_id, photo=True):
    """Interactive menu: the categories first, then the packages inside one.

    photo=True is the greeting a customer gets at /start (store photo, working
    hours, categories). photo=False is the same menu as plain text, which is what
    the back button returns him to.
    """
    if is_tg(wa_id):
        cid = tg_chat_id(wa_id)
        if cid is None:
            return None
        try:
            m = tg_category_markup()
            if photo:
                # Telegram's own greeting: the store photo, the working-hours line
                # and the categories, exactly as a Telegram customer sees it.
                return bot.send_photo(
                    cid,
                    PHOTO_URL,
                    caption="مرحبًا بك في " + STORE + "\n\n"
                    "هام: علمًا أن مواعيد العمل الرسمية من الساعة 9 صباحًا حتى الساعة 11 مساءً\n\n"
                    "شحن سريع وآمن وبسعر مناسب لك\n\n"
                    "اختر القسم:",
                    reply_markup=m,
                )
            return bot.send_message(cid, "اختر القسم:", reply_markup=m)
        except Exception as e:
            print("tg packages failed", mask_text(e, 120))
            return None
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


def send_category(wa_id, cat):
    """One category's packages, with a way back to the main menu."""
    if not is_tg(wa_id):
        send_packages(wa_id)
        return None
    cid = tg_chat_id(wa_id)
    if cid is None:
        return None
    items = CATEGORY_ITEMS.get(cat)
    if not items:
        # A stale tap (an old message, or a category that no longer exists):
        # the customer gets the menu he can act on, not a dead end.
        return send_packages(wa_id, photo=False)
    try:
        m = types.InlineKeyboardMarkup()
        m.row_width = 2
        for pkg in items:
            if pkg not in PRICE:
                continue
            m.add(types.InlineKeyboardButton(
                TG_PKG_EMOJI.get(pkg, "🎟️") + " " + PRODUCT_LABEL.get(pkg, pkg)
                + " - " + str(PRICE[pkg]) + "ج",
                callback_data="pkg:" + str(pkg)))
        m.row(types.InlineKeyboardButton(BACK_LABEL, callback_data="cat:main"))
        row = pack_row_bytes(cat)
        if row is not None:
            # One message: the section's packs as a row of pictures, the pack
            # buttons on it, and nothing else in the caption.
            if probe_capture("section row", "اختر الباقة: " + str(cat)):
                return None
            try:
                return bot.send_photo(cid, row, caption="اختر الباقة:",
                                      reply_markup=m)
            except Exception as e:
                print("tg section row failed", mask_text(e, 120))
        return bot.send_message(
            cid,
            CATEGORY_TITLE.get(cat, "") + "\n\nاختر الباقة:",
            reply_markup=m,
        )
    except Exception as e:
        print("tg category failed", mask_text(e, 120))
        return None


def get_media(media_id, key=""):
    """Return (bytes, content_type) for an inbound media id, or (None, None)."""
    if is_tg(key):
        # Telegram hands us a file id, not a WhatsApp media id.
        try:
            f = _call_with_timeout(bot.get_file, media_id)
            path = getattr(f, "file_path", None)
            if not path:
                return None, None
            r = requests.get("https://api.telegram.org/file/bot" + TOKEN + "/" + path, timeout=20)
            if r.status_code >= 300:
                log("tg media failed", r.status_code)
                return None, None
            return r.content, "image/jpeg"
        except Exception as e:
            log("tg media failed", repr(e)[:100])
            return None, None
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


def _photo_file_id(msg):
    """The handle Telegram gives back for a photo it now keeps."""
    try:
        photos = getattr(msg, "photo", None)
        if photos:
            return getattr(photos[-1], "file_id", None)
        doc = getattr(msg, "document", None)
        if doc is not None:
            return getattr(doc, "file_id", None)
    except Exception:
        return None
    return None


def _send_admin_photo(text, photo, photo_type="image/jpeg", markup=None, order_id=None,
                      entities=None):
    """The proof photo, tried until one route lands, and logged either way.

    Telegram keeps the file, so the message this returns is the durable copy of
    the proof: its file id is what brings the photo back on a later card, after
    a restart or after the chat cleanup. A failure here is never silent - the
    caller puts "photo missing" on the card instead of sending it looking whole.
    """
    caption = text[:1024]
    caption_entities = None
    photo_kw = {"parse_mode": "HTML"}
    rebuilt_caption = [None]
    if isinstance(photo, (bytes, bytearray)):
        data = bytes(photo)
        tries = (
            ("photo", lambda: bot.send_photo(ADMIN, data, reply_markup=markup,
                                             caption=(rebuilt_caption[0] or caption),
                                             **photo_kw)),
            ("document", lambda: bot.send_document(ADMIN, ("proof.jpg", data),
                                                   reply_markup=markup,
                                                   caption=(rebuilt_caption[0] or caption),
                                                   **photo_kw)),
        )
    else:
        tries = (("photo-id", lambda: bot.send_photo(ADMIN, photo, reply_markup=markup,
                                                     caption=(rebuilt_caption[0] or caption),
                                                     **photo_kw)),)
    for name, call in tries:
        try:
            msg = call()
        except Exception as e:
            rlog("proof photo failed", str(order_id or "-"), name, mask_text(e, 160))
            # A refused caption is not a refused photo: the card is rebuilt from
            # the record and the photo is tried once more with it.
            if ("parse" in str(e).lower() or "entit" in str(e).lower()) \
                    and order_id and rebuilt_caption[0] is None:
                try:
                    with orders_lock:
                        rec = dict(orders.get(str(order_id)) or {})
                    if rec:
                        rebuilt_caption[0] = card_text_from_record(str(order_id), rec)[:1024]
                        rlog("PHOTO CAPTION REFUSED - rebuilt from record:",
                             str(order_id))
                except Exception as e2:
                    rlog("caption rebuild failed:", str(order_id), repr(e2)[:120])
                if rebuilt_caption[0]:
                    try:
                        msg = call()
                    except Exception as e3:
                        rlog("proof photo rebuilt caption failed",
                             str(order_id or "-"), name, mask_text(e3, 160))
                        continue
                    if msg is not None:
                        rlog("proof photo sent with rebuilt caption",
                             str(order_id or "-"), name,
                             getattr(msg, "message_id", "-"))
                        return msg
            continue
        if msg is not None:
            rlog("proof photo sent", str(order_id or "-"), name,
                 getattr(msg, "message_id", "-"), (_photo_file_id(msg) or "")[:14])
            return msg
    rlog("PROOF PHOTO NOT SENT", str(order_id or "-"), "the card goes out as text")
    return None


def notify_admin(text, photo=None, photo_type="image/jpeg", order_id=None, wa_id=None,
                 register=True):
    """Post the WhatsApp order into the admin chat the panel lives in."""
    # The card is always rebuilt from the record: a caller's older text can be
    # an old format, and a live card must never come from stale wording.
    # The text the caller built, before the rebuild: the probe reports both, so
    # "the card he was looking at" can be answered for either path.
    probe_capture("card as built", text)
    rec_now = {}
    if order_id:
        try:
            with orders_lock:
                rec_now = dict(orders.get(str(order_id)) or {})
            if rec_now:
                text = card_text_from_record(str(order_id), rec_now)
        except Exception as e:
            rlog("card rebuild for the live card failed:", str(order_id), repr(e)[:120])
    if probe_capture("card", text):
        return None
    try:
        # The same keyboard every other order message carries, built from the
        # order number: a card must never go out without the buttons he acts on.
        markup = order_card_markup(order_id)
        sent = None
        if photo:
            sent = _send_admin_photo(text, photo, photo_type, markup, order_id,
                                     entities=card_entities_for(text, order_id))
        if sent is None:
            body = text
            if photo:
                # A card that lost its photo must say so: a card that looks
                # complete without it is how the shop ships an unverified order.
                body += "\n⚠️ صورة التحويل مش مرفقة — اطلبها من العميل"
            # Same rule as every other card: if the HTML is refused, rebuild the
            # card from the record and send it again - never settle for plain.
            sent = _send_card_html(ADMIN, body, None, markup, order_id=order_id,
                                   entities=card_entities_for(body, order_id))
        ensure_order_buttons(sent, markup, order_id)
        # Record the message so the admin chat's own cleanup can delete the
        # oldest orders later - WhatsApp orders used to be invisible to it.
        if sent is not None and getattr(sent, "message_id", None):
            state["admin_order_ids"].append(sent.message_id)
            save_order_ids()
            if order_id:
                # The nudge replies to this message, so it has to be the card
                # that is on screen now: a re-posted card moves the target.
                remember_card_msg(order_id, sent.message_id)
        if order_id and wa_id and register:
            register_pending_order(order_id, wa_id)
        return sent
    except Exception as e:
        print("wa order notify failed", mask_text(e))
        return None


_issued_ids = set()


def seed_issued_ids(ids):
    """Remember ids we already handed out, so this process never repeats one."""
    with counter_lock:
        for i in ids:
            if i:
                _issued_ids.add(str(i))


def counter_boot(recovery_status):
    """Settle the order counter before this process hands out a number.

    Three sources, highest wins: the panel carrier, the store file in the admin
    chat, and the highest number among the carried orders. A wiped filesystem
    cannot lower it, because none of those live on the filesystem.
    """
    global COUNTER_TRUSTED
    vals = [int(counter.get("n") or 0)]
    try:
        with orders_lock:
            for k in list(orders):
                try:
                    vals.append(int(str(k)))
                except Exception:
                    pass
    except Exception:
        pass
    best = max(vals) if vals else 0
    if recovery_status in ("error", "no_pin", "no_state_line"):
        # Nothing was read that can settle the counter: the panel call failed,
        # there is no pinned panel, or the pin carries no state line. A number
        # already printed could be handed out again - 1001 after a chat was
        # cleared - so this process issues collision-proof temporary ids
        # instead, and the real numbers resume after a boot that can read the
        # panel. A duplicate order number on a paying customer is the worse
        # failure, so the unknown case is the safe one.
        COUNTER_TRUSTED = False
        log("order counter unreadable (" + str(recovery_status)
            + ") - ids will be temporary until the panel is read")
        return False
    COUNTER_TRUSTED = True
    counter["n"] = max(best, ORDER_START - 1)
    log("order counter at boot:", counter["n"], "trusted")
    return True


def next_order_id():
    """1001, 1002, 1003: a number the customer can repeat on the phone.

    Never reused. The counter is durable in two places - the panel carrier,
    rewritten after every customer message, and the store file in the admin
    chat - and at boot the highest of those and of the carried orders wins.
    """
    if not COUNTER_TRUSTED:
        # The counter could not be read: a number might repeat one already
        # printed, so use a shape that cannot collide and say so on the card.
        base = now_cairo()
        with counter_lock:
            candidate = "T-" + base.strftime("%m%d-%H%M%S")
            step = 0
            while candidate in _issued_ids:
                step += 1
                candidate = "T-" + base.strftime("%m%d-%H%M%S") + "-" + str(step)
            _issued_ids.add(candidate)
        if not _counter_warned["done"]:
            _counter_warned["done"] = True
            try:
                bot.send_message(
                    ADMIN,
                    "⚠️ عدّاد أرقام الطلبات مش مقروء.\n"
                    "الأرقام هتطلع مؤقتة (T-...) لحد ما البوت يقرأ اللوحة تاني، "
                    "عشان ما نكررش رقم طلب قديم.",
                )
            except Exception:
                pass
        return candidate
    with counter_lock:
        n = int(counter.get("n") or 0)
        if n < ORDER_START - 1:
            n = ORDER_START - 1
        n += 1
        while str(n) in _issued_ids:
            n += 1
        counter["n"] = n
        _issued_ids.add(str(n))
    save_bot_state()
    return str(n)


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


# Which payment methods each channel offers, as data. Adding or removing a
# method is one line here, and a channel that does not list a method never
# mentions it: no greyed button, no refusal after he has chosen it.
PAY_METHODS = {
    "whatsapp": ("cash",),
    "telegram": ("cash", "binance"),
}
PAY_LABEL = {"cash": "👛 محفظة كاش", "binance": "🔶 Binance"}


def pay_methods_for(key):
    return PAY_METHODS["telegram" if is_tg(key) else "whatsapp"]


def pay_offered(key, method):
    return method in pay_methods_for(key)


def send_photo_url(key, url, caption=""):
    """Send an image by URL. Only Telegram is implemented: no WhatsApp customer
    flow asks for one, and a method his channel does not offer never reaches
    its instructions."""
    if not is_tg(key):
        return None
    cid = tg_chat_id(key)
    if cid is None:
        return None
    return bot.send_photo(cid, url, caption=caption)


def ask_payment_method(wa_id, s):
    """A channel that offers one method goes straight to its instructions, so
    the WhatsApp customer sees exactly what he saw before. A channel that
    offers more than one asks, using only what that channel offers - and only
    what the product can be paid with."""
    methods = [m for m in pay_methods_for(wa_id)
               if m == "cash" or s.get("pkg") in USDT]
    if len(methods) <= 1:
        s["method"] = methods[0]
        send_payment_prompt(wa_id, s)
        return
    s["step"] = "method"
    send_buttons(
        wa_id,
        "👇 اختار طريقة الدفع 👇",
        [("pay:" + m, PAY_LABEL.get(m, m)) for m in methods],
    )


def send_payment_prompt(wa_id, s):
    method = s.get("method") or "cash"
    if method == "binance" and s.get("pkg") not in USDT:
        # No Binance price exists for this product, so it is never sold that
        # way: the customer falls to cash without being told anything.
        method = "cash"
    if not pay_offered(wa_id, method):
        # Not offered on his channel: he never sees it, and is never refused
        # after choosing it - he just gets the method his channel has.
        method = pay_methods_for(wa_id)[0]
    if method == "binance":
        amt = USDT[s["pkg"]]
        send_text(wa_id, f"💸 حول {amt} USDT\n🔶 Binance: {BINANCE}")
        steps = ("امشي على الخطوات في الصورة دي 👇\n"
                 "1- دوس Pay\n2- دوس إرسال\n3- اختار إرسال إلى مستخدم Binance\n"
                 "4- اكتب الـ ID ده: " + str(BINANCE) + "\n"
                 "متحولش على عنوان ولا شبكة، بالـ ID بس\n\n📸 ابعت اسكرين التحويل 👇")
        if send_photo_url(wa_id, BINANCE_PHOTO_URL, steps) is None:
            send_text(wa_id, steps)
        return
    # The price-list card that used to go out before this line is gone at the
    # shop's request: the customer reads the amount in the instruction itself.
    send_text(
        wa_id,
        f"💸 حوّل {PRICE[s['pkg']]} جنيه على محفظة كاش:\n{WA_WALLET}\n\n"
        "ابعت اسكرين التحويل هنا 👇",
    )


def ask_id_confirm(wa_id, s, pid):
    """Read the id back before it reaches the admin: a transposed digit here
    sends the coins to a stranger. One place, so a resumed conversation asks
    exactly the same question as a fresh one."""
    pid = str(pid)
    s["pubg_pending"] = pid
    s.pop("pending_name", None)
    s["step"] = "confirm_id"
    if WA_NAME_LOOKUP and not s.get("no_lookup"):
        status, game_name = lookup_player_name(pid, wa_id)
        if status == "invalid":
            # A wrong ID is worth stopping here: it cannot be topped up.
            s["pubg_pending"] = None
            s["step"] = "player_id"
            send_text(wa_id, "الـ ID ده مش موجود في ببجي ❌\nراجعه من البروفايل واكتبه تاني 👇")
            return
        if status == "valid" and game_name:
            s["pending_name"] = game_name
            send_buttons(
                wa_id,
                "الاسم المسجل على الـ ID ده:\n\n" + game_name
                + "\n\nاسمك " + game_name + "؟",
                [("idok", "✅ صح"), ("idno", "❌ غلط")],
            )
            return
    send_buttons(
        wa_id,
        "الـ ID اللي هتشحن عليه:\n\n"
        + " ".join(pid)
        + "\n\nراجعه كويس — لو فيه رقم غلط الشحن هيروح لحساب تاني.",
        [("idok", "✅ صح"), ("idno", "❌ غلط")],
    )


def resume_flow(wa_id, s, name="", confirm_tap=False):
    """A button tapped late resumes the conversation instead of dumping the
    customer at the menu. True when there was something to resume."""
    if not s:
        return False
    step = s.get("step")
    pid = str(s.get("pubg_pending") or s.get("pubg") or "")
    if confirm_tap and pid:
        # He tapped صح or غلط: the answer belongs to the id question, so ask it
        # again with the same two buttons rather than guess what he meant.
        ask_id_confirm(wa_id, s, pid)
        return True
    if step == "confirm_id" and pid:
        ask_id_confirm(wa_id, s, pid)
        return True
    if step == "player_id":
        send_text(wa_id, "اكتب الـ ID 👇")
        return True
    if step == "method":
        ask_payment_method(wa_id, s)
        return True
    if step == "proof":
        if not s.get("method"):
            ask_payment_method(wa_id, s)
            return True
        send_payment_prompt(wa_id, s)
        return True
    if step == "offer_id" and s.get("pkg"):
        try:
            if offer_last_id(wa_id, s, s.get("pkg")):
                return True
        except Exception:
            pass
    if step == "offer_sender":
        try:
            if offer_last_sender(wa_id, s):
                return True
        except Exception:
            pass
    if step == "confirm_sender" and s.get("sender_pending"):
        ask_sender_confirm(wa_id, s, str(s.get("sender_pending")))
        return True
    if step == "sender":
        send_text(wa_id, "تمام ✅ اكتب رقم الموبايل اللي حوّلت منو 📱")
        return True
    if step == "done":
        send_buttons(wa_id, "طلبك تحت المراجعة ✅")
        return True
    if pid:
        # Nothing waiting, but this number did have an id in play: ask again.
        ask_id_confirm(wa_id, s, pid)
        return True
    return False


def confirm_player_id(wa_id, s, ok):
    if ok:
        s["pubg"] = s.get("pubg_pending") or ""
        s["pubg_pending"] = None
        s["id_confirmed"] = True
        s["step"] = "proof"
        send_text(wa_id, "تمام ✅ اتأكدنا من الـ ID: " + " ".join(str(s["pubg"])))
        ask_payment_method(wa_id, s)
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
    # A returning customer: offer the id he used last time, with its age, and
    # let him tap. A new customer sees exactly the old flow.
    if WA_CONFIRM_ID and not is_test_number(wa_id):
        try:
            if offer_last_id(wa_id, s, pkg):
                return
        except Exception as e:
            print("last id offer failed", repr(e)[:120])
            s["step"] = "player_id"
    # No interim "we are checking" line: the customer types the id and the next
    # thing he sees is the name itself.
    if is_tg(wa_id):
        # Telegram has always answered a package tap with the store photo and
        # its own store line; the id question rides in the caption. No buttons
        # here: the method menu comes after the id, not at this step.
        caption = (
            f"✅ اخترت {PRODUCT_LABEL.get(pkg, pkg)} — {PRICE[pkg]} جنيه\n🔥 TAHAWY STORE 🔥\n\n"
            "اكتب ID اللاعب في ببجي.\n"
            "هتلاقيه في اللعبة: البروفايل ← ID"
        )
        # His pack's own picture first: the store photo is the fallback for
        # the packs that have no picture of their own.
        pack_pic = pack_image_bytes(pkg)
        if pack_pic is not None:
            cid = tg_chat_id(wa_id)
            if cid is not None and probe_capture("pack photo", caption):
                return
            try:
                if cid is not None and bot.send_photo(cid, pack_pic, caption=caption) is not None:
                    return
            except Exception as e:
                print("pack picture send failed", mask_text(e, 120))
        if send_photo_url(wa_id, PHOTO_URL, caption) is not None:
            return
    send_text(
        wa_id,
        f"✅ اخترت {PRODUCT_LABEL.get(pkg, pkg)} — {PRICE[pkg]} جنيه\n\n"
        "اكتب ID اللاعب في ببجي.\n"
        "هتلاقيه في اللعبة: البروفايل ← ID",
    )


def _session_expired(s):
    """True when the conversation is older than the resume window."""
    ts = s.get("ts")
    if not ts:
        return False
    try:
        return (time.time() - int(ts)) > WA_SESSION_TTL_MIN * 60
    except Exception:
        return False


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


def ask_sender_confirm(wa_id, s, sender):
    """Show the number back and wait for a tap: one wrong digit here makes the
    order impossible to match against the wallet."""
    sender = valid_wallet_number(sender)
    if not sender:
        s["step"] = "sender"
        s["sender_pending"] = None
        send_text(wa_id, "اكتب رقم الموبايل اللي حوّلت منه (أرقام بس) 📱")
        return
    s["sender_pending"] = sender
    s["step"] = "confirm_sender"
    send_buttons(
        wa_id,
        "هتحوّل من الرقم ده؟\n\n" + hcode(sender) + "\n\n"
        "راجعه كويس — لو فيه رقم غلط مش هنعرف نطابق التحويل.",
        [("sndok", "✅ أيوه"), ("sndno", "❌ لأ، هكتبه تاني")],
    )


def eta_lines(now=None):
    """The expected-delivery line the customer gets: (Telegram, WhatsApp).

    In manual mode the shop takes orders around the clock, but outside 9-23 the
    work starts when it opens, which is what the site tells the customer too.
    Inside the hours, and in auto mode, the line is the one it has always been.
    """
    now = now or now_cairo()
    outside = (not state.get("auto_mode")) and (now.hour < OPEN_HOUR or now.hour >= CLOSE_HOUR)
    if outside:
        return ("⏱️ هنبدأ التنفيذ أول ما نفتح الساعة 9 صباحًا ⏰",
                "⏱️ هنبدأ التنفيذ أول ما نفتح الساعة 9 صباحًا")
    return ("⏱️ الوقت المقدر من 1 الي 10 دقائق كحد اقصي ⏰",
            "⏱️ الوقت المقدر من 1 إلى 10 دقائق كحد أقصى")


def finish_order(wa_id, s, sender, name=""):
    """The one way an order is created. Nothing reaches this without the number
    it was transferred from having been confirmed."""
    if not s.get("pkg") or not s.get("pubg"):
        # A tap can land on a session with no package: an old "أيوه" left over after the
        # conversation was cleared. This used to raise KeyError while the card
        # was being built, so no card reached the shop at all and the customer
        # waited for an order that did not exist.
        rlog("finish_order with no package", mask(wa_id), str(s.get("step")))
        try:
            bot.send_message(ADMIN, "⚠️ محاولة طلب ناقصة من " + mask(wa_id)
                             + " — مفيش باقة محفوظة، والعميل اتبعتله القائمة تاني.")
        except Exception as e:
            rlog("incomplete order notice failed", repr(e)[:120])
        new_session(wa_id, name)
        send_buttons(wa_id, "لازم نختار الباقة من الأول 🙏")
        send_packages(wa_id)
        return
    sender = valid_wallet_number(sender)
    if not sender:
        # No order without the number the money came from. The card is checked
        # against the wallet by this number, so an order that skips the
        # question is an order the shop cannot settle - the customer goes back
        # to the question and nothing is created.
        rlog("finish_order without a wallet number", mask(wa_id), str(s.get("step")))
        s["step"] = "sender"
        s["sender_pending"] = None
        s["sender"] = ""
        send_text(wa_id, "لازم رقم الموبايل اللي حوّلت منه الأول 📱\n"
                         "اكتبه هنا (أرقام بس) 👇")
        return
    s["sender"] = sender
    s["step"] = "done"
    order_id = next_order_id()
    s["order_id"] = order_id
    if is_tg(wa_id):
        # Telegram keeps the two messages it has always sent here, word for
        # word, buttons on the first one.
        send_buttons(
            wa_id,
            "⏳ تم استلام طلبك وجاري مراجعة البيانات 🔍",
            [("cmd:menu", "🔄 معاملة اخري"), ("cmd:support", "🛟 للشكوى والدعم")],
        )
        send_text(wa_id, eta_lines()[0])
    else:
        send_buttons(
            wa_id,
            "⏳ تم استلام طلبك وجاري مراجعة البيانات 🔍\n"
            "🆔 رقم طلبك: " + str(order_id) + "\n"
            "💳 الدفع: لم يتم إرسال الأموال لسه — بانتظار تأكيد التحويل\n"
            + eta_lines()[1],
        )
    history_line = customer_history_line(wa_id)
    # The card says which channel the order came from: after the merge a
    # Telegram order was labelled "WhatsApp" with "tg:12345" as the number.
    if is_tg(wa_id):
        head_line = "🆕 طلب جديد (تيليجرام)\n"
        contact_line = "💬 حساب التيليجرام: " + hcode(tg_chat_id(wa_id) or wa_id)
    else:
        head_line = "🆕 طلب جديد (واتساب)\n"
        contact_line = "💬 رقم الواتساب: " + hcode(wa_id)
    # the wallet line rides at the top of the card, right under the head line:
    # it is the first thing he reads before he taps «تم الشحن»
    warn = wallet_warning(wa_id, s.get("pubg"), PRICE.get(s["pkg"]), order_id=order_id)
    summary = (
        head_line
        + (hesc(warn) + "\n" if warn else "")
        + "💳 الدفع: لم يتم إرسال الأموال — العميل بعت صورة تحويل بس\n"
        + "🆔 رقم الطلب: " + htel(order_id) + "\n"
        + "🎮 الباقة: " + hcode(PRODUCT_LABEL.get(s['pkg'], s['pkg'])) + "\n"
        + "💰 السعر: " + hcode(PRICE[s['pkg']]) + " جنيه\n"
        + "🔢 ID اللاعب: " + htel(s['pubg']) + "\n"
        + "📱 الرقم اللي حوّل منه: " + htel(sender) + "\n"
        + contact_line
    )
    # No empty label on the card: a line with nothing in it is noise on a
    # card he reads on a phone.
    if str(s.get("name") or "").strip():
        summary += "\n👤 الاسم: " + hcode(str(s["name"]).strip())
    if s.get("pending_name"):
        summary += "\n🎮 الاسم في اللعبة: " + hcode(str(s["pending_name"]))
    if is_test_number(wa_id):
        summary += "\n🧪 طلب تجريبي — رقم المالك: تم تخطي تأكيد الـ ID ومطابقة المبلغ"
    else:
        if WA_CONFIRM_ID:
            if s.get("id_confirmed"):
                summary += ("\n✅ العميل أكّد الاسم: " + hcode(str(s["pending_name"]))) if s.get("pending_name") else "\n✅ العميل أكّد الـ ID بنفسه"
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
                summary += ("\n📷 الصورة بتقول " + hcode(seen_amount)
                            + " جنيه — مطابق للطلب، ومش تأكيد دفع")
            else:
                summary += ("\n⚠️ الصورة بتقول " + hcode(seen_amount)
                            + " جنيه والطلب " + hcode(price) + " جنيه — راجع التحويل")
            seen_pkg = s.get("ocr_package")
            # A package that is not in the price list is a misread, and a
            # misread must stay silent rather than accuse the customer.
            if seen_pkg and seen_pkg in PRICE and seen_pkg != s.get("pkg"):
                summary += ("\n⚠️ الباقة في الاسكرين " + hcode(seen_pkg)
                            + " والطلب " + hcode(s.get("pkg")))
    with wa_orders_lock:
        wa_orders[order_id] = {"wa_id": wa_id, "pkg": s["pkg"], "pubg": s["pubg"]}
    paid = s.get("amount") if s.get("amount") is not None else PRICE[s["pkg"]]
    record_order(order_id, s["pkg"], s["pubg"], wa_id, paid, sender=sender)
    # The name the customer is known by, kept on the record: the card rebuilt
    # for a reminder has to say who the order is for, not just an id.
    try:
        nm = str(s.get("pending_name") or s.get("name") or "").strip()
        if nm:
            with orders_lock:
                orders.setdefault(order_id, {})["pname"] = nm[:40]
    except Exception as e:
        print("order name save failed", mask_text(e, 120))
    # Remember what he ordered with, off the request thread so the card is
    # not held up by a Telegram upload.
    try:
        threading.Thread(target=lambda: customers_remember(wa_id, pid=s.get("pubg"), sender=sender),
                         daemon=True).start()
    except Exception as e:
        print("customer memory thread failed", repr(e)[:120])
    proof = s.get("proof")
    if proof is None and s.get("proof_media_id"):
        # restored session: the bytes do not ride on the panel, only the id
        try:
            proof, ctype2 = get_media(s["proof_media_id"], wa_id)
            if proof is not None:
                s["proof"] = proof
                s["proof_type"] = ctype2 or s.get("proof_type") or "image/jpeg"
        except Exception as e:
            print("proof refetch failed", mask_text(e, 120), flush=True)
    summary += "\n" + hesc(history_line)
    if not COUNTER_TRUSTED:
        summary += "\n⚠️ العدّاد مش مقروء — الرقم مؤقت"
    remember_card(order_id, summary, proof, s.get("proof_type", "image/jpeg"), wa_id)
    sent = notify_admin(summary, proof, s.get("proof_type", "image/jpeg"),
                        order_id=order_id, wa_id=wa_id)
    # Keep the handle Telegram gave back for the photo. The bytes live only in
    # this process, so without this a restart leaves the order with no picture
    # to show - which is exactly how a card went out with no proof on it.
    # The pack's picture goes under the card now, while the card is the last
    # thing in the chat: the card keeps the transfer screenshot as its photo.
    try:
        send_pack_photo_to_admin(s["pkg"], order_id,
                                 reply_to=getattr(sent, "message_id", None))
    except Exception as e:
        rlog("pack photo under the card failed", str(order_id), repr(e)[:120])
    proof_file = _photo_file_id(sent)
    if proof_file:
        s["proof_file"] = proof_file
        with orders_lock:
            rec = orders.get(order_id)
            if rec is not None:
                rec["proof_file"] = proof_file
        try:
            save_state_now()
        except Exception as e:
            print("proof file save failed", repr(e)[:120])
    # No panel redraw here on purpose: a redraw would land under the order and
    # push it up the chat, which is how he misses one. The panel redraws when
    # he acts, or at the next order transition.
    return


def handle_text(wa_id, text, name=""):
    if owner_wa_command(wa_id, text):
        return
    t = digits(text or "").strip()
    low = t.lower()
    s = get_session(wa_id, name)

    if low in ("قائمة", "القائمة", "منيو", "menu", "start", "ابدأ", "ابدا", "/start", "0",
               "hi", "hello", "hey", "السلام عليكم", "مرحبا", "مرحباً", "هاي",
               "صباح الخير", "مساء الخير", "ازيك", "إزيك"):
        new_session(wa_id, name)
        send_packages(wa_id)
        return

    if s["step"] == "offer_id":
        typed = (t or "").replace(" ", "")
        if typed.isdigit() and 6 <= len(typed) <= 15:
            # He typed the id instead of tapping the offer: same confirmation.
            ask_id_confirm(wa_id, s, typed)
            return
    if s["step"] == "offer_sender":
        typed = (t or "").replace(" ", "")
        if typed.isdigit() and 9 <= len(typed) <= 15:
            s["step"] = "sender"
            handle_text(wa_id, typed, name)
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
            ask_id_confirm(wa_id, s, pid)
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
        ask_sender_confirm(wa_id, s, sender)
        return

    if s["step"] == "confirm_sender":
        answer = low.replace(" ", "")
        if answer in ("sndok", "1", "صح", "✅صح", "نعم", "ايوه", "أيوه", "yes", "y"):
            finish_order(wa_id, s, str(s.get("sender_pending") or ""))
            return
        if answer in ("sndno", "2", "غلط", "❌غلط", "لا", "لأ", "no", "n"):
            s["step"] = "sender"
            s["sender_pending"] = None
            send_text(wa_id, "تمام، اكتب الرقم تاني 👇")
            return
        ask_sender_confirm(wa_id, s, str(s.get("sender_pending") or ""))
        return

    if s["step"] == "support":
        s["step"] = "done"
        send_buttons(wa_id, "✅ وصلتنا شكوتك وهنراجعها ونرد عليك في أسرع وقت 🙏")
        send_admin_html(
            "🛟 شكوى جديدة (واتساب)\n"
            "💬 رقم الواتساب: " + htel(wa_id) + "\n"
            "👤 الاسم: " + hesc(s.get('name') or '-') + "\n\n"
            + hesc(t[:900])
        )
        # No redraw after the complaint for the same reason: it would bury it.
        return

    if s["step"] == "done":
        send_buttons(wa_id, "طلبك تحت المراجعة ✅")
        return

    # A customer asking a question mid-order keeps his place: only a finished
    # or idle conversation starts over. This also protects the human-reply path,
    # which will forward from exactly here.
    if s.get("step") not in WA_SESSION_IDLE_STEPS:
        try:
            if resume_flow(wa_id, s, name):
                return
        except Exception as e:
            print("resume after unknown text failed", repr(e)[:120])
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
    body, ctype = get_media(media_id, wa_id)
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
    try:
        if offer_last_sender(wa_id, s):
            send_admin_panel("📸 وصلت صورة تحويل — الدفع لسه مش متأكد (مستني رقم المُحوِّل)")
            return
    except Exception as e:
        print("last sender offer failed", repr(e)[:120])
        s["step"] = "sender"
    send_text(wa_id, "وصلتنا الصورة ✅\n"
                     "بس لسه ما وصلناش تأكيد التحويل — الطلب هيتشحن بعد ما نتأكد.\n"
                     "اكتب الرقم اللي حوّلت منو 📱")
    # Redraw so this step reaches the panel, which is the only place a restart
    # can read it back from.
    send_admin_panel("📸 وصلت صورة تحويل — الدفع لسه مش متأكد (مستني رقم المُحوِّل)")


def wa_send_closed(wa_id):
    """Same closed / maintenance message the Telegram side sends, with a way out."""
    try:
        body = customer_closed_text()
    except Exception:
        body = "مرحبًا بك في TAHAWY STORE\n\nنعتذر، البوت متوقف مؤقتًا. جرب تاني بعد شوية 🙏"
    if is_tg(wa_id):
        # Telegram keeps the two buttons it has always shown here. Support opens
        # the support screen inside this bot (the engine's support callback), so
        # nothing sends a Telegram customer to another channel. The retry
        # carries the engine's menu callback, which is what "main" did on the
        # old flow, so the button does the same thing it always did.
        cid = tg_chat_id(wa_id)
        if cid is None:
            return None
        m = types.InlineKeyboardMarkup()
        m.add(types.InlineKeyboardButton("🛟 التواصل مع الدعم", callback_data="cmd:support"))
        m.add(types.InlineKeyboardButton("🔄 المحاولة مرة أخرى", callback_data="cmd:menu"))
        try:
            return bot.send_message(cid, body, reply_markup=m)
        except Exception as e:
            print("tg closed failed", mask_text(e, 120))
            return None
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


# The swap flag. Off by default: Telegram customers keep the old flow until
# someone sets TG_ENGINE=1 in the service's environment. One variable, and it
# is the only thing the night swap has to change.
TG_ENGINE = os.environ.get("TG_ENGINE", "0").strip() == "1"


# What Telegram tells us about the person on the other end, kept for the
# unfinished-attempt card: the engine only carries the first name.
tg_people = {}
tg_people_lock = threading.Lock()


def tg_person(chat_id, name="", username=""):
    try:
        cid = int(chat_id)
    except (TypeError, ValueError):
        return {}
    with tg_people_lock:
        rec = tg_people.setdefault(cid, {})
        if name:
            rec["name"] = str(name).strip()[:64]
        if username:
            rec["username"] = str(username).strip()[:64]
        rec["at"] = int(time.time())
        return dict(rec)


def tg_engine_update(chat_id, kind, payload, name="", caption="", username=""):
    """Route one Telegram customer update into the conversation engine."""
    tg_person(chat_id, name, username)
    if kind == "image" and caption:
        cap = digits(caption).strip().replace(" ", "")
        sess = wa_state.get(TG_PREFIX + str(chat_id)) or {}
        if cap and sess.get("step") in ("player_id", "offer_id"):
            return tg_feed(chat_id, "text", cap, name)
    return tg_feed(chat_id, kind, payload, name)


def tg_feed(uid, kind, payload, name=""):
    """Feed a Telegram customer message into the conversation engine.

    The engine sees the same message shape it sees from WhatsApp; only the
    session key says which channel to answer on.
    """
    key = TG_PREFIX + str(uid)
    msg = {"id": "tg-%s-%s" % (uid, time.time_ns()), "from": key,
           "profile": {"name": (name or "").strip()}}
    if kind == "text":
        msg["type"] = "text"
        msg["text"] = {"body": payload}
    elif kind == "button":
        msg["type"] = "interactive"
        msg["interactive"] = {"button_reply": {"id": str(payload), "title": str(payload)}}
    elif kind == "image":
        msg["type"] = "image"
        msg["image"] = {"id": payload, "mime_type": "image/jpeg"}
    else:
        msg["type"] = kind
    return handle_message(msg)


def handle_message(msg):
    """Serialise one customer's messages: two deliveries must not both act on
    the same step (which would create two orders from one conversation)."""
    wa_id = (msg.get("from") or "").strip()
    if not wa_id:
        return
    with _session_guard(wa_id):
        try:
            return _handle_message_inner(msg)
        finally:
            # The step the customer is on is now the state of record: a deploy
            # a second later must not take it away.
            try:
                sess = wa_state.get(wa_id)
                if sess is not None:
                    sess["ts"] = int(time.time())
                save_state_now()
            except Exception as e:
                print("wa state persist failed", repr(e)[:120])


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

    # A conversation that has been sitting longer than the window starts fresh:
    # the screenshot and the price may be stale by then. Inside the window it
    # resumes exactly where it stopped.
    try:
        old = wa_state.get(wa_id)
        if old and old.get("step") not in WA_SESSION_IDLE_STEPS and _session_expired(old):
            new_session(wa_id, name)
            send_text(wa_id, "ابتدينا من الأول عشان الوقت طال 🙏")
            send_packages(wa_id)
            return
    except Exception as e:
        print("wa session expiry check failed", repr(e)[:120])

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
            elif not resume_flow(wa_id, sess, name, confirm_tap=True):
                # Genuinely nothing to resume: start the order from the top.
                new_session(wa_id, name)
                send_packages(wa_id)
            return
        if rid in ("sndok", "sndno"):
            sess = get_session(wa_id, name)
            if rid == "sndok" and str(sess.get("sender_pending") or ""):
                finish_order(wa_id, sess, str(sess.get("sender_pending")))
            else:
                sess["step"] = "sender"
                sess["sender_pending"] = None
                send_text(wa_id, "تمام، اكتب الرقم تاني 👇")
            return
        if rid in ("lastid_yes", "lastid_no"):
            sess = get_session(wa_id, name)
            rec = customers_get(wa_id) or {}
            pid = str(rec.get("p") or "")
            if rid == "lastid_yes" and pid and sess.get("pkg"):
                # The lookup runs anyway: a stale id is caught by the name.
                ask_id_confirm(wa_id, sess, pid)
            else:
                sess["step"] = "player_id"
                send_text(wa_id, "اكتب ID اللاعب في ببجي.\nهتلاقيه في اللعبة: البروفايل ← ID")
            return
        if rid in ("lastsnd_yes", "lastsnd_no"):
            sess = get_session(wa_id, name)
            rec = customers_get(wa_id) or {}
            snd = str(rec.get("s") or "")
            if rid == "lastsnd_yes" and snd and sess.get("pubg"):
                # The offer was the confirmation: he tapped أيوه on the number
                # itself, so asking again would be asking twice.
                finish_order(wa_id, sess, snd)
            else:
                sess["step"] = "sender"
                send_text(wa_id, "تمام ✅ اكتب رقم الموبايل اللي حوّلت منو 📱")
            return
        if rid.startswith("pay:"):
            sess = get_session(wa_id, name)
            method = rid[4:]
            if not sess.get("id_confirmed") or sess.get("step") not in ("method", "proof"):
                # A method tap before the id is confirmed must not skip it.
                if not resume_flow(wa_id, sess, name, confirm_tap=False):
                    new_session(wa_id, name)
                    send_packages(wa_id)
                return
            if pay_offered(wa_id, method):
                sess["method"] = method
                sess["step"] = "proof"
                send_payment_prompt(wa_id, sess)
            else:
                ask_payment_method(wa_id, sess)
            return
        if rid.startswith("cat:"):
            cat = rid[4:]
            if cat == "main":
                send_packages(wa_id, photo=False)
            else:
                send_category(wa_id, cat)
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
                    if mid and (mid in seen or mid[-10:] in seen_tails):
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


def _safe_face_line():
    """The pinned line, or a note that it could not be worked out."""
    try:
        return panel_face_line()
    except Exception as e:
        return "unavailable: " + repr(e)[:60]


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
        "build": BUILD_MARKER,
        # The commit this process was built from. Render injects it, so /health
        # answers "what is deployed" without anyone remembering to edit a
        # constant in the same commit they deploy.
        # Northflank stamps the deployed commit as NF_DEPLOYMENT_SHA; Render
        # used RENDER_GIT_COMMIT. Either way /health says what is really
        # running, not what someone meant to deploy.
        "commit": ((os.environ.get("NF_DEPLOYMENT_SHA")
                    or os.environ.get("RENDER_GIT_COMMIT") or "").strip()[:12]),
        "commit_source": ("NF_DEPLOYMENT_SHA" if os.environ.get("NF_DEPLOYMENT_SHA")
                          else ("RENDER_GIT_COMMIT" if os.environ.get("RENDER_GIT_COMMIT")
                                else "none")),
        # The last card this process actually built and sent: which order, in
        # which form (html carries copy-on-tap numbers), and when.
        "last_card": dict(LAST_CARD),
        # Order records on disk: a restart must not orphan a pending card.
        "orders_store": orders_store_check(),
        "late_guarantee": bool(LATE_GUARANTEE),
        "signature_enforced": bool(WA_APP_SECRET),
        "support": bool(SUP_TOKEN and SUP_PHONE_ID),
        "support_secret": bool(SUP_APP_SECRET),
        "bot_enabled": state.get("bot_enabled"),
        "auto_mode": state.get("auto_mode"),
        # Seconds since Telegram last delivered anything. None until the first
        # update of this process. A number that keeps climbing while the shop
        # is open means the bot has gone deaf, whatever the thread says.
        "last_update_age_s": (int(time.time() - LAST_TG_UPDATE["ts"])
                              if LAST_TG_UPDATE.get("ts") else None),
        # What the pinned line says right now, and when maintenance ends: the
        # shop being closed is a fact about the clock, not about the process.
        "panel_line": _safe_face_line(),
        # The buttons he ships and rejects with: proved here, not assumed.
        "order_buttons": order_buttons_check(),
        # The wallet line on the card: live, and still warning where it must.
        "wallet_warning": wallet_warning_check(),
        # Whether the quiet alert can see the site's orders: the shop is not
        # quiet while the mini app is taking orders.
        "quiet_alert_counts_site_orders": bool(ORDER_API and ORDER_TOKEN),
        # The site's own orders on the same alert clock as the bot's: how many
        # are waiting, how many can still fire, and whether the site could be
        # read at all. Zero waiting while the site has open orders means the
        # poll is not reading them.
        "site_nudges": site_nudge_summary(),
        # How the panel is written: an edit in place (no pin line) or a fresh
        # send and pin. The message id is the one a restart reads the state from.
        "panel": {"msg": state.get("panel_msg_id"),
                  "edits": PANEL_WRITES["edit"],
                  "sends": PANEL_WRITES["send"]},
        # and the read itself, proved here: true/false is the site answering,
        # null means it could not be read at all
        "quiet_alert_site_readable": quiet_site_probe(),
        # and why, when it is null
        "quiet_alert_site_error": _QUIET_SITE_LAST_ERROR["msg"],
        "maintenance_until": (state["maintenance_until"].isoformat()
                              if state.get("maintenance_until") else None),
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


@app.get("/lookup-probe")
def lookup_probe():
    """One player-name lookup on the deployed service, for diagnosis only.

    Guarded by a token derived from APP_SECRET, so it needs no new secret and
    is useless without one. It reads only: no session, no order, no message.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"lookup-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    pid = (request.args.get("pid") or "").strip()
    if not pid.isdigit() or len(pid) < 6:
        return {"ok": False, "error": "pid"}, 400
    started = time.time()
    status, name = lookup_player_name(pid)
    return {"ok": True, "status": status, "name": name,
            "ms": int((time.time() - started) * 1000)}


@app.get("/delivery-probe")
def delivery_probe():
    """Prove on the deployed service that a Telegram order's confirmation goes
    to the customer's chat. Guarded like /lookup-probe: a token derived from
    APP_SECRET, useless without it.

    It builds one throwaway order with a Telegram key, settles it through the
    same functions the button uses, sends the real confirmation to the admin's
    own chat, and removes the record so nothing is left behind. It cannot press
    a real button - it proves the handler's side of it.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"delivery-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    order_id = "TEST-" + time.strftime("%H%M%S")
    key = TG_PREFIX + str(ADMIN)
    with orders_lock:
        orders[order_id] = {"status": "open", "pkg": "60UC", "pubg": "5123456789",
                            "wa": mask(key), "amount": 55, "ts": time.strftime("%H:%M"),
                            "key": key, "paid_at": int(time.time())}
    try:
        resolved = customer_key_for(order_id)
        first = mark_delivered(order_id)
        second = mark_delivered(order_id)
        text = delivery_confirmation_text(order_id)
        marker = None
        try:
            marker = bot.send_message(ADMIN, "🧪 اختبار الإصلاح — مش طلب حقيقي، تجاهل الرسالة اللي بعدها")
        except Exception as e:
            print("probe marker failed", mask_text(e, 120))
        sent = None
        try:
            sent = send_buttons(resolved, text)
        except Exception as e:
            print("probe send failed", mask_text(e, 120))
        # What the button used to hand the handler, split the way it is split:
        # "tg" - which is the bug this fixes. Shown here so the fix is visible.
        old_key = ("wa:ok:" + str(order_id) + ":tg:" + str(ADMIN)).split(":")[3]
        return {"ok": True, "order": order_id, "key": resolved,
                "chat_id": tg_chat_id(resolved),
                "old_key_would_be": old_key,
                "settled_once": first, "settled_twice": second,
                "marker_sent": marker is not None, "confirmation_sent": sent is not None,
                "text": text}
    finally:
        with orders_lock:
            orders.pop(order_id, None)


@app.get("/order-probe")
def order_probe():
    """Prove on the deployed service what /order answers, without Telegram.

    Guarded like /lookup-probe: a token derived from APP_SECRET. It runs the
    same function the command runs and returns the same text, so the search can
    be checked on the live process for a TH- code or a phone number.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"order-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    q = (request.args.get("q") or "").strip()
    if not q:
        return {"ok": False, "error": "q"}, 400
    try:
        text, buttons = order_answer(q)
    except Exception as e:
        return {"ok": False, "error": repr(e)[:160]}, 500
    return {"ok": True, "q": q, "text": text,
            "buttons": [b[0] for b in (buttons or [])]}


# The probe that proves the unfinished-attempt card on the live service answers
# only until this moment, then it is dead: a URL that can write into the shop's
# chat must not stay live once the morning check is done.
ABANDON_PROBE_UNTIL = datetime(2027, 1, 2, 9, 30, tzinfo=CAIRO_TZ)


@app.get("/abandon-probe")
def abandon_probe():
    """Force one unfinished-attempt card, for real, into the admin chat.

    Guarded like the other probes. It plants a session that has been idle past
    the threshold and lets the real tick send the card, so what lands in the
    chat is exactly what a customer's abandoned attempt produces - with a name
    and id that say "probe" so it cannot be mistaken for a customer.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"abandon-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    if now_cairo() >= ABANDON_PROBE_UNTIL:
        return {"ok": False, "error": "disabled"}, 403
    pkg = (request.args.get("pkg") or "660UC").strip()
    if pkg not in PRICE:
        pkg = "660UC"
    uid = "tg:" + str(999000000 + int(time.time()) % 1000)
    cid = tg_chat_id(uid)
    tg_person(cid, "probe", "probe_test")
    with wa_state_lock:
        wa_state[uid] = {"step": "confirm_sender", "pkg": pkg,
                         "pubg": "570980785", "sender_pending": "01012345678",
                         "name": "probe",
                         "ts": time.time() - (ABANDON_IDLE_MIN + 1) * 60}
    try:
        sent = tick_abandoned()
        card = abandoned_text(uid, wa_state.get(uid) or {})
    finally:
        with wa_state_lock:
            wa_state.pop(uid, None)
        try:
            tg_people.pop(int(cid or 0), None)
        except Exception:
            pass
    return {"ok": True, "sent": sent, "key": uid, "card": card}


@app.get("/section-probe")
def section_probe():
    """Send one section message, for real, into the admin chat.

    Guarded like the other probes. It is the same `send_category` a customer's
    tap runs, so what lands in the chat is exactly what a customer receives.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"section-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    cat = (request.args.get("cat") or "rp").strip()
    key = TG_PREFIX + str(ADMIN)
    try:
        msg = send_category(key, cat)
    except Exception as e:
        return {"ok": False, "error": repr(e)[:160]}, 500
    return {"ok": msg is not None, "cat": cat,
            "mid": getattr(msg, "message_id", None),
            "has_photo": bool(getattr(msg, "photo", None)),
            "caption": getattr(msg, "caption", None),
            "buttons": [b.text for r in (getattr(getattr(msg, "reply_markup", None), "keyboard", None) or []) for b in r]}


@app.get("/cust-probe")
def cust_probe():
    """What the bot remembers about a customer, and whether it is archived.

    Guarded like the other probes. Nothing is written: it reports the record the
    flow would use, the document the directory was uploaded to, and whether a
    restart would read it back.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"cust-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    key = (request.args.get("key") or "").strip()
    with customers_lock:
        total = len(customers)
        rec = dict(customers.get(key) or {}) if key else {}
    return {"ok": True, "customers": total,
            "archive_chat": str(CUSTOMERS_CHAT), "file_id": customers_doc.get("file_id"),
            "msg_id": customers_doc.get("msg_id"),
            "last_upload_at": _customers_saved.get("at"),
            "saved_hash": _customers_saved.get("hash"),
            "key": key, "record": rec}


@app.get("/eta-probe")
def eta_probe():
    """The expected-delivery lines this process would send at a given hour.

    Guarded like the other probes. It calls the same eta_lines the order uses,
    with the hour handed in, so the outside-hours wording can be read off the
    running service without waiting for 2 AM or moving the shop's mode.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"eta-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    try:
        hour = int(request.args.get("hour", "-1"))
    except Exception:
        hour = -1
    out = {"ok": True, "auto_mode": bool(state.get("auto_mode")),
           "open_hour": OPEN_HOUR, "close_hour": CLOSE_HOUR}
    for label, h in (("now", now_cairo().hour), ("asked", hour)):
        if h < 0 or h > 23:
            continue
        fake = now_cairo().replace(hour=h, minute=5, second=0, microsecond=0)
        tg, wa = eta_lines(fake)
        out[label] = {"hour": h, "telegram": tg, "whatsapp": wa}
    return out


@app.get("/msg-probe")
def msg_probe():
    """Does this message id exist in the admin chat, and is it still there?

    Guarded like the other probes. It only calls editMessageReplyMarkup with an
    empty keyboard, so a message that carries no buttons is left exactly as it
    was, and a message that does carry them is never touched by this probe.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"msg-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    try:
        mid = int(request.args.get("mid") or 0)
    except Exception:
        mid = 0
    if not mid:
        return {"ok": False, "error": "mid"}, 400
    try:
        bot.edit_message_reply_markup(chat_id=ADMIN, message_id=mid, reply_markup=None)
        return {"ok": True, "mid": mid, "exists": True}
    except Exception as e:
        return {"ok": True, "mid": mid, "exists": False, "error": repr(e)[:140]}


@app.get("/del-msg")
def del_msg():
    """Remove one message from the admin chat by its id, and say whether it went.

    Guarded like the other probes: only a message the shop pointed at is ever
    touched, and nothing else in the chat is read or changed.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"del-msg", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    try:
        mid = int(request.args.get("mid") or 0)
    except Exception:
        mid = 0
    if not mid:
        return {"ok": False, "error": "mid"}, 400
    try:
        bot.delete_message(ADMIN, mid)
        return {"ok": True, "mid": mid, "deleted": True}
    except Exception as e:
        return {"ok": False, "mid": mid, "error": repr(e)[:160]}, 500


@app.get("/cards-probe")
def cards_probe():
    """Every card the shop or the customer can receive, built by its own function.

    Guarded like the other probes. Nothing is sent: each line here is the text
    the real builder produces on this running process, so a card that still
    prints a bare number is visible without waiting for an order.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"cards-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    code = (request.args.get("code") or "").strip()
    pkg = (request.args.get("pkg") or "RP100").strip()
    if pkg not in PRICE:
        pkg = "RP100"
    with orders_lock:
        rec = dict(orders.get(code) or {}) if code else {}
    if not rec:
        code = code or "T-CARDS"
        rec = {"status": "open", "pkg": pkg, "pubg": "570980785",
               "pname": "Thepulgwalk", "amount": PRICE[pkg],
               "ts": time.strftime("%H:%M"), "key": "tg:9253405832",
               "paid_at": int(time.time()), "walletNumber": "01012345678"}
    out = {"ok": True, "code": code, "pkg": pkg}
    try:
        out["order_card_bot"] = bot_order_card(code, rec)
        out["order_card_site"] = site_order_card_admin(code, bot_record_as_site(code, rec))
        out["reminder"] = nudge_card_text(code, 5, card_text_from_record(code, rec), False)
        out["delivery_telegram"] = delivery_confirmation_text(code)
        out["waiting_telegram"] = waiting_text(links=True)
        out["waiting_plain_owner"] = waiting_text()
        out["complaint"] = complaint_card("T-REF", "201204030139", "سامح", code,
                                          "570980785", "مشكلة تجريبية")
        out["reject"] = admin_reject_notice(code)
        out["take_stamp"] = "🤝 استلمها: " + hesc("سامح") + " — " + hesc(clock_ar())
        tmp = "T-WA" + str(int(time.time()) % 10000)
        with orders_lock:
            orders[tmp] = {"status": "ok", "pkg": pkg, "pubg": "570980785",
                           "key": "201204030139"}
        try:
            out["delivery_whatsapp"] = delivery_confirmation_text(tmp)
        finally:
            with orders_lock:
                orders.pop(tmp, None)
    except Exception as e:
        return {"ok": False, "error": repr(e)[:200]}, 500
    return out


@app.get("/flow-probe")
def flow_probe():
    """Walk the real Telegram order flow inside this process, sends captured.

    Guarded like the other probes. It answers one question on the live service:
    can an order be opened without the number the money came from? It drives
    the same handlers, the same finish_order and the same card builder a real
    customer drives; only the Telegram calls are captured instead of delivered,
    and the order it creates is removed before the answer goes out.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"flow-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    uid = (request.args.get("key") or "").strip() or ("tg:" + str(999000000 + int(time.time()) % 1000))
    if not is_tg(uid) or tg_chat_id(uid) is None:
        uid = "tg:" + str(999000000 + int(time.time()) % 1000)
    out = []
    PROBE.out = out
    PROBE.on = True
    created = None
    rec = {}
    blocked = None
    prompt_step = None
    try:
        pkg = (request.args.get("pkg") or "60UC").strip()
        if pkg not in PRICE:
            pkg = "60UC"
        if (request.args.get("menu") or "") == "1":
            # The real first move a customer makes: the menu, then the package
            # tap. This is where a returning customer is offered his last id.
            new_session(uid, "probe")
            handle_text(uid, "/start", "probe")
            handle_message({"id": "probe-pkg", "from": uid, "type": "interactive",
                            "profile": {"name": "probe"},
                            "interactive": {"button_reply": {"id": "pkg:" + pkg,
                                                             "title": pkg}}})
        new_session(uid, "probe")
        sess = get_session(uid, "probe")
        sess.update({"pkg": pkg, "pubg": "51433656281", "id_confirmed": True,
                     "method": "cash", "step": "confirm_sender"})
        sess.pop("sender_pending", None)
        # 1. the skip he found: confirm the number with nothing to confirm.
        before = set(orders)
        handle_text(uid, "صح", "probe")
        blocked = set(orders) == before
        # 2. the real way: the number, then the tap.
        sess["step"] = "sender"
        handle_text(uid, "01012345678", "probe")
        prompt_step = sess.get("step")
        handle_text(uid, "sndok", "probe")
        new_orders = [k for k in orders if k not in before]
        if new_orders:
            created = new_orders[0]
            with orders_lock:
                rec = dict(orders.get(created) or {})
    except Exception as e:
        return {"ok": False, "error": repr(e)[:200], "transcript": out}, 500
    finally:
        PROBE.on = False
        if created:
            try:
                with orders_lock:
                    orders.pop(created, None)
                clear_pending_order(created)
                save_orders_file()
                save_state_now()
            except Exception as e:
                rlog("flow probe cleanup failed", repr(e)[:120])
        try:
            wa_state.pop(uid, None)
        except Exception:
            pass
    card = ""
    if created:
        try:
            card = bot_order_card(created, rec)
        except Exception as e:
            card = "card build failed: " + repr(e)[:120]
    return {"ok": True,
            "blocked_without_number": blocked,
            "step_after_the_number": prompt_step,
            "order": created,
            "record": {k: rec.get(k) for k in ("walletNumber", "sender", "pkg", "pubg", "key")},
            "card": card,
            "transcript": out}


@app.get("/nudge-probe")
def nudge_probe():
    """Prove on the deployed service that the site's orders are on the alert clock.

    Guarded like /lookup-probe: a token derived from APP_SECRET. It reads the
    site the same way the minute loop does, registers what is open, and reports
    what the next line would be - without sending it. With send=1 it also sends
    one marked test line through the real send path, so the message, its buttons
    and the log are proved on the live bot.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"nudge-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    now = time.time()
    site_state, rows = site_orders_all()
    registered = []
    if site_state is True:
        for o in rows:
            code = str(o.get("code") or "").upper()
            if not code or str(o.get("status") or "").lower() not in SITE_OPEN_STATUSES:
                continue
            if register_site_nudge(code, o, now):
                registered.append(code)
    with site_pending_lock:
        site_items = [{"code": c, "age_min": int((now - int(r.get("since") or now)) / 60),
                       "sent": int(r.get("sent") or 0), "pkg": r.get("pkg"),
                       "rec": r.get("rec") or {}}
                      for c, r in site_pending.items()]
    with pending_lock:
        bot_items = [{"order": k, "sent": int(v.get("sent") or 0)}
                     for k, v in pending_orders.items()]
    due = []
    for item in site_items:
        sent = item["sent"]
        if sent >= len(NUDGE_AT_MINUTES):
            continue
        if item["age_min"] * 60 >= NUDGE_AT_MINUTES[sent] * 60:
            minutes = NUDGE_AT_MINUTES[sent]
            rec = item.get("rec") or {"packageTitle": item.get("pkg")}
            due.append({"code": item["code"], "minutes": minutes,
                        "text": nudge_card_text(item["code"], minutes,
                                                site_order_card_admin(item["code"], rec),
                                                minutes >= NUDGE_AT_MINUTES[-1])})
    test = None
    if (request.args.get("send") or "") == "1":
        code = (request.args.get("code") or "TH-TEST").strip().upper()
        minutes = int(request.args.get("minutes") or 1)
        try:
            bot.send_message(ADMIN, "🧪 اختبار تنبيه أوردرات الموقع — مش أوردر حقيقي، تجاهل الرسالة اللي بعدها")
        except Exception as e:
            print("nudge probe marker failed", mask_text(e, 120))
        probe_rec = {"code": code, "packageTitle": "30 UC", "price": 40,
                     "playerId": "-", "paymentLabel": "محفظة كاش",
                     "walletNumber": "01012345678",
                     "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())}
        test = {"code": code, "minutes": minutes,
                "sent": send_site_nudge(code, probe_rec, minutes),
                "text": nudge_card_text(code, minutes, site_order_card_admin(code, probe_rec),
                                        minutes >= NUDGE_AT_MINUTES[-1])}
    with nudge_log_lock:
        log_tail = list(nudge_log)[-8:]
    return {"ok": True, "site_read": site_state,
            "site_error": _SITE_NUDGE_READ["error"],
            "registered_now": registered, "site_pending": site_items,
            "bot_pending": bot_items, "due": due, "test": test,
            "nudge_log": log_tail, "closure": str(get_closure_status()[0])}


@app.get("/panel-probe")
def panel_probe():
    """Prove on the deployed service how a panel redraw lands.

    Guarded like /lookup-probe. A plain call redraws once and reports whether it
    was an edit in place or a fresh send. With break=1 the redraw is started from
    a message id that cannot exist, so the edit is refused and the fallback path
    runs - the one that has to leave a panel behind. The real panel is only
    replaced the way a normal redraw replaces it.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"panel-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    before = state.get("panel_msg_id")
    counts = dict(PANEL_WRITES)
    broke = (request.args.get("break") or "") == "1"
    ok = False
    if broke:
        # A message id that cannot be the panel: the edit is refused exactly as
        # it is when the panel was deleted by hand.
        state["panel_msg_id"] = 1
    try:
        ok = send_admin_panel("لوحة التحكم")
    finally:
        after = state.get("panel_msg_id")
        if broke and (not ok or after in (None, 1)):
            # Never leave the process pointing at an id that is not the panel.
            state["panel_msg_id"] = before
            after = before
    edits = PANEL_WRITES["edit"] - counts["edit"]
    sends = PANEL_WRITES["send"] - counts["send"]
    note = ""
    if ok and not edits and not sends:
        note = "the panel already said exactly this: telegram refused an identical edit"
    return {"ok": bool(ok), "broke": broke, "before": before, "after": after,
            "edits": edits, "sends": sends, "note": note,
            "pinned": _pinned_message_id()}


# One pixel, enough to carry a caption through the photo path.
TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
    "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPDIzNP/AABEIAAEAAQMBIgACEQEDEQH/xAAfAAAB"
    "BQEBAQEBAQAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIBAwMCBAMFBQQEAAABfQECAwAEEQUSITFB"
    "BhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZHSElKU1RV"
    "VldYWVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrC"
    "w8TFxsfIycrS09TV1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/aAAwDAQACEQMRAD8A/v4oooo/"
    "/9k=")


@app.get("/card-probe")
def card_probe():
    """Send one clearly-marked test card into the admin chat, for a look at it.

    Guarded like /lookup-probe. kind=card sends the order card as the shop sees
    it; kind=nudge sends the reminder card the minute loop sends. Both carry the
    same numbers, the same copy buttons and the same decision buttons, and both
    open with a line saying it is a test - nothing here can be mistaken for a
    real order, and no order record is created.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"card-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    kind = (request.args.get("kind") or "card").strip().lower()
    code = (request.args.get("code") or "TH-TEST").strip().upper()
    rec = {"code": code, "status": "received", "packageTitle": "60 UC", "price": 55,
           "playerId": "570980785", "playerName": "Thepulgwalk",
           "paymentLabel": "محفظة كاش", "paymentAddress": "01210111960",
           "walletNumber": "01012345678",
           "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
           "proof": {"at": "test"}}
    prefix = "🧪 تجربة — مش أوردر حقيقي\n\n"
    if kind == "nudge":
        body = nudge_card_text(code, 1, site_order_card_admin(code, rec), False)
        markup = site_nudge_markup(code)
    else:
        body = site_order_card_admin(code, rec)
        markup = types.InlineKeyboardMarkup()
        markup.add(btn("✅ تم الشحن", "d:" + code), btn("❌ رفض", "r:" + code))
    markup = copy_number_buttons(markup, rec.get("playerId"), rec.get("walletNumber"))
    if (request.args.get("pack") or "") == "1":
        # The whole shape of an order on the phone: the card as the transfer
        # screenshot's caption, then the pack's picture under it. Marked as a
        # test, so nothing here can be mistaken for a real order.
        pkg = (request.args.get("pkg") or "RP100").strip()
        rec2 = dict(rec)
        rec2["packageTitle"] = PRODUCT_LABEL.get(pkg, pkg)
        rec2["price"] = PRICE.get(pkg, rec.get("price"))
        card = site_order_card_admin(code, rec2)
        try:
            msg = _send_admin_photo(prefix + card, TINY_JPEG, "image/jpeg", markup,
                                    order_id=code)
        except Exception as e:
            return {"ok": False, "error": repr(e)[:160]}, 500
        pic = send_pack_photo_to_admin(pkg, code,
                                       reply_to=getattr(msg, "message_id", None))
        return {"ok": msg is not None, "kind": "pack", "code": code, "pkg": pkg,
                "mid": getattr(msg, "message_id", None),
                "pack_mid": getattr(pic, "message_id", None),
                "card": prefix + card,
                "pack_caption": getattr(pic, "caption", None)}
    if (request.args.get("photo") or "") == "1":
        # The same card sent the way an order with a transfer photo goes out:
        # as a caption on _send_admin_photo. Telegram echoes the caption with
        # the entities it parsed, so "the tags printed literally" is answerable
        # from here: code entities mean formatted, none means printed raw.
        try:
            msg = _send_admin_photo(prefix + body, TINY_JPEG, "image/jpeg", markup,
                                    order_id=code)
        except Exception as e:
            return {"ok": False, "error": repr(e)[:160]}, 500
        cap = getattr(msg, "caption", None) or ""
        ents = getattr(msg, "caption_entities", None) or []
        kinds = [getattr(e, "type", None) for e in ents]
        return {"ok": msg is not None, "kind": "photo", "code": code,
                "mid": getattr(msg, "message_id", None),
                "caption": cap,
                "caption_entity_types": kinds,
                "caption_code_entities": kinds.count("code"),
                "caption_has_literal_tags": ("<code>" in cap or "</code>" in cap),
                "sent_caption": prefix + body}
    # The experiment: the player id as a tel: anchor with parse_mode on. The
    # question it answers is whether the client still colours the two wallet
    # numbers by itself once markup is being parsed.
    if (request.args.get("tel") or "") == "1":
        pid = str(rec.get("playerId") or "")
        shown = prefix + body
        if pid:
            shown = shown.replace(pid, '<a href="tel:' + pid + '">' + pid + "</a>", 1)
        try:
            msg = bot.send_message(ADMIN, shown, reply_markup=markup,
                                   parse_mode="HTML")
        except Exception as e:
            return {"ok": False, "error": repr(e)[:160]}, 500
        return {"ok": True, "kind": "tel", "code": code,
                "mid": getattr(msg, "message_id", None), "text": shown,
                "parse_mode": "HTML", "entities_sent": None}
    try:
        msg = _send_card_html(ADMIN, prefix + body, None, markup, order_id=code)
    except Exception as e:
        return {"ok": False, "error": repr(e)[:160]}, 500
    try:
        labels = [b.text for row in (markup.keyboard if markup else []) for b in row]
    except Exception:
        labels = []
    return {"ok": True, "kind": kind, "code": code,
            "mid": getattr(msg, "message_id", None), "text": prefix + body,
            "buttons": labels}


@app.get("/nudge-test")
def nudge_test():
    """Place one real order record and let the real minute loop nudge it.

    Guarded like /lookup-probe. Nothing is faked: the order goes into the same
    records the shop uses, the same clock picks it up, and the same sender posts
    the reminder. cleanup=1 removes the record again.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"nudge-test", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    if (request.args.get("cleanup") or "") == "1":
        oid = (request.args.get("order") or "").strip()
        with orders_lock:
            orders.pop(oid, None)
        clear_pending_order(oid)
        return {"ok": True, "removed": oid}
    oid = "T" + time.strftime("%H%M%S")
    key = TG_PREFIX + str(ADMIN)
    nm = (request.args.get("name") or "").strip()
    with orders_lock:
        orders[oid] = {"status": "open", "pkg": "30UC", "pubg": "570980785",
                       "wa": mask(key), "amount": 40, "ts": time.strftime("%H:%M"),
                       "key": key, "paid_at": int(time.time())}
        if nm:
            orders[oid]["pname"] = nm[:40]
    try:
        register_pending_order(oid, key)
    except Exception as e:
        rlog("nudge test: could not register", repr(e)[:120])
    save_orders_file()
    try:
        save_state_now()
    except Exception as e:
        rlog("nudge test: panel save failed", repr(e)[:120])
    return {"ok": True, "order": oid,
            "card": card_text_from_record(oid, orders.get(oid) or {})}


@app.get("/press-probe")
def press_probe():
    """Drive a real button press through the same handler the bot uses.

    Guarded like the other probes. It builds the callback the way Telegram
    delivers one and runs all_cb, then reports what changed - the state, the
    alert he would have seen, and the edits made to the card. Nothing is faked
    except the envelope: it is the same function, the same state, the same
    Telegram calls.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"press-probe", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    data = (request.args.get("data") or "").strip()
    if not data:
        return {"ok": False, "error": "data"}, 400
    mid = request.args.get("mid")
    text = request.args.get("text") or "🧪 كارت تجربة — مش أوردر حقيقي"

    class _Chat:
        def __init__(self):
            self.id = ADMIN

    class _Msg:
        def __init__(self):
            self.message_id = int(mid) if mid else 0
            self.chat = _Chat()
            self.text = text
            self.caption = None
            self.reply_markup = None

    class _User:
        def __init__(self):
            self.id = ADMIN
            self.first_name = "press-probe"

    class _Cb:
        def __init__(self):
            self.id = "probe-" + str(int(time.time()))
            self.data = data
            self.from_user = _User()
            self.message = _Msg()

    before = {"auto_mode": state.get("auto_mode"), "bot_enabled": state.get("bot_enabled"),
              "maintenance_until": str(state.get("maintenance_until"))}
    alerts = []
    edits = []
    real_answer = getattr(bot, "answer_callback_query", None)
    real_edit_text = getattr(bot, "edit_message_text", None)
    real_edit_cap = getattr(bot, "edit_message_caption", None)

    def _answer(cid, text=None, show_alert=False, **kw):
        alerts.append({"text": text, "alert": bool(show_alert)})
        return True

    def _edit_text(text, chat_id=None, message_id=None, reply_markup=None, **kw):
        edits.append({"kind": "text", "tail": str(text)[-120:],
                      "buttons": reply_markup is not None})
        return None

    def _edit_cap(text, chat_id=None, message_id=None, reply_markup=None, **kw):
        edits.append({"kind": "caption", "tail": str(text)[-120:],
                      "buttons": reply_markup is not None})
        return None

    err = ""
    try:
        bot.answer_callback_query = _answer
        bot.edit_message_text = _edit_text
        bot.edit_message_caption = _edit_cap
        all_cb(_Cb())
    except Exception as e:
        err = repr(e)[:200]
    finally:
        if real_answer is not None:
            bot.answer_callback_query = real_answer
        if real_edit_text is not None:
            bot.edit_message_text = real_edit_text
        if real_edit_cap is not None:
            bot.edit_message_caption = real_edit_cap
    after = {"auto_mode": state.get("auto_mode"), "bot_enabled": state.get("bot_enabled"),
             "maintenance_until": str(state.get("maintenance_until"))}
    return {"ok": not err, "data": data, "before": before, "after": after,
            "alerts": alerts, "edits": edits, "error": err}


@app.get("/card-edit")
def card_edit():
    """Rewrite one order card where it already stands, and report what Telegram
    made of it.

    An edit sends no notification, so the shop can be shown a corrected card
    without another buzz at night. The reply carries the entities Telegram
    parsed - phone_number and hashtag are what render blue and copy on a tap -
    so "the numbers are links now" is answered by the API, not by the code.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"card-edit", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    code = (request.args.get("code") or "").strip().upper()
    if not code:
        return {"ok": False, "error": "code"}, 400
    mid = (request.args.get("mid") or "").strip() or card_msg_of(code)
    if not mid:
        return {"ok": False, "error": "no card id for " + code}, 404
    body = None
    if code.startswith("TH"):
        state, rec = site_order_record(code)
        if state is True:
            body = site_order_card_admin(code, rec or {})
        markup = site_nudge_markup(code)
    if body is None:
        with orders_lock:
            brec = dict(orders.get(code) or {})
        if not brec:
            return {"ok": False, "error": "no record for " + code}, 404
        body = card_text_from_record(code, brec)
        markup = order_card_markup(code)
    payload = {"chat_id": ADMIN, "message_id": int(mid), "text": body}
    # Telegram only auto-detects phone numbers and hashtags on a message it is
    # not parsing markup for. plain=1 sends the card exactly as the website's
    # card went out at 20:48, which is the one he called correct.
    if (request.args.get("plain") or "") != "1":
        payload["parse_mode"] = "HTML"
    try:
        payload["reply_markup"] = json.dumps(markup.to_dict())
    except Exception:
        pass
    try:
        req = urllib.request.Request(
            "https://api.telegram.org/bot" + TOKEN + "/editMessageText",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            j = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        # Telegram answers a refusal with the reason in the body; without this
        # the caller only sees "400 Bad Request" and learns nothing.
        try:
            j = json.loads(e.read().decode())
        except Exception:
            j = {"ok": False, "description": repr(e)[:160]}
    res = j.get("result") or {}
    ents = res.get("entities") or []
    return {"ok": bool(j.get("ok")), "mid": res.get("message_id"),
            "types": [e.get("type") for e in ents],
            "entities": [{"type": e.get("type"), "offset": e.get("offset"),
                          "length": e.get("length"),
                          "value": (res.get("text") or "")[e.get("offset", 0):
                                    e.get("offset", 0) + e.get("length", 0)]}
                         for e in ents],
            "text": body,
            "stored_text_has_literal_tags": "<code>" in (res.get("text") or ""),
            "error": j.get("description")}


@app.get("/order-restore")
def order_restore():
    """Put one order record back into the register, for a card that outlived it.

    Guarded like every other probe. Only the fields the card itself carries are
    accepted; the record is written to the panel at once, so the restored order
    is durable from the moment it exists.
    """
    if not WA_APP_SECRET:
        return {"ok": False, "error": "no secret"}, 403
    want = hmac.new(WA_APP_SECRET.encode(), b"order-restore", hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(request.args.get("k", ""), want):
        return {"ok": False, "error": "forbidden"}, 403
    oid = (request.args.get("code") or "").strip().upper()
    if not oid:
        return {"ok": False, "error": "code"}, 400
    key = (request.args.get("wa") or "").strip()
    amount = request.args.get("amount")
    with orders_lock:
        rec = orders.setdefault(oid, {})
        rec["status"] = (request.args.get("status") or "open").strip()
        rec["pkg"] = (request.args.get("pkg") or "").strip()
        rec["pubg"] = (request.args.get("pubg") or "").strip()
        rec["wa"] = mask(key) if key else rec.get("wa", "")
        rec["key"] = key[:24]
        try:
            rec["amount"] = int(amount) if amount not in (None, "") else rec.get("amount")
        except ValueError:
            pass
        rec["ts"] = (request.args.get("ts") or time.strftime("%H:%M")).strip()
        rec["paid_at"] = int(rec.get("paid_at") or time.time())
        if request.args.get("name"):
            rec["pname"] = request.args.get("name").strip()[:40]
        if (request.args.get("pending") or "") == "1":
            register_pending_order(oid, key)
    save_orders_file()
    try:
        save_state_now()
    except Exception as e:
        rlog("panel save after a restore failed:", str(oid), repr(e)[:120])
    return {"ok": True, "order": oid, "card": card_text_from_record(oid, dict(orders.get(oid) or {}))}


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
SEEN_PERSIST_MAX = 12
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


def boot_state_fallback(status):
    """What the process runs on when the panel could not be read.

    The panel is the record; the disk copy is the last thing it said. When the
    panel is unreadable the disk copy stands, and when there is no disk copy the
    store runs manual. Either way it is said out loud, because the one outcome
    that must never happen quietly is the store opening itself.
    """
    if STATE_FROM_FILE.get("ok"):
        rlog("state recovery FAILED (" + str(status) + ") - keeping the last state from disk:",
             "auto_mode", state["auto_mode"], "bot_enabled", state["bot_enabled"])
    else:
        state["auto_mode"] = False
        rlog("state recovery FAILED (" + str(status) + ") and no readable state file -",
             "running MANUAL until the panel is readable again")
    try:
        save_bot_state()
    except Exception as e:
        rlog("boot state save failed", repr(e)[:120])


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
        try:
            save_bot_state()
        except Exception as e:
            rlog("boot state save after recovery failed", repr(e)[:120])
        try:
            customers_load()
        except Exception as e:
            rlog("customer memory load crashed:", repr(e)[:160])
        # The document is the archive now, not a leftover: it is never deleted
        # at boot. Deleting it after a failed download is how a directory is
        # lost for good.
    elif status == "no_pin":
        boot_state_fallback(status)
    elif status == "no_state_line":
        boot_state_fallback(status)
    else:
        boot_state_fallback(status)
    # The counter is settled before the first order of this process can be
    # created: a number must never repeat one already printed.
    try:
        counter_boot(status)
    except Exception as e:
        rlog("order counter boot crashed:", repr(e)[:160])
    # A deploy must not silence the alerts on an order that is still waiting.
    try:
        resume_pending_orders()
        with pending_lock:
            rlog("nudge list at boot:", {k: {"sent": v.get("sent"),
                                             "card": card_msg_of(k)}
                                         for k, v in pending_orders.items()})
        rlog("order cards on record for the nudges:", len(card_msgs))
    except Exception as e:
        rlog("pending nudge resume crashed:", repr(e)[:200])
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
    threading.Thread(target=panel_face_loop, daemon=True).start()
    threading.Thread(target=reminder_loop, daemon=True).start()
    # The site's orders are read once a minute and alerted on the same clock.
    threading.Thread(target=site_nudge_loop, daemon=True).start()

if os.environ.get("WA_QUIET_ALERT", "1").strip().lower() not in ("0", "false", "no"):
    threading.Thread(target=quiet_alert_loop, daemon=True).start()

if LATE_GUARANTEE:
    threading.Thread(target=late_loop, daemon=True).start()

# ---------------------------------------------------------------- support desk
# A second WhatsApp number, on its own Meta app, for complaints, suggestions
# and order questions. It runs inside this same process so it costs nothing
# new, and it is kept apart from the shop: its own app secret, its own token,
# its own webhook path and its own session state. Nothing here can create an
# order or move one - it only reads the shop's records and writes to the admin
# chat.
#
# Its number is a Meta test number, so it reaches only the few numbers on that
# app's recipient list. That is the point: it is the support line, not a sales
# line, and it can never answer a customer on the shop's own number.

SUP_TOKEN = os.environ.get("SUPPORT_WA_TOKEN", "").strip()
SUP_PHONE_ID = os.environ.get("SUPPORT_PHONE_ID", "").strip()
SUP_VERIFY_TOKEN = os.environ.get("SUPPORT_VERIFY_TOKEN", "").strip()
SUP_APP_SECRET = os.environ.get("SUPPORT_APP_SECRET", "").strip()
SUP_TEXT_MAX = 1500
import urllib.error

sup_state = {}
sup_lock = threading.Lock()
sup_seen = []
sup_seen_lock = threading.Lock()
sup_seq = {"n": 0}
sup_seq_lock = threading.Lock()
SUP_IDLE = ("menu", "done")


def sup_on():
    return bool(SUP_TOKEN and SUP_PHONE_ID)


def sup_graph(payload):
    r = requests.post(
        f"{GRAPH}/{SUP_PHONE_ID}/messages",
        headers={"Authorization": f"Bearer {SUP_TOKEN}", "Content-Type": "application/json"},
        json=payload,
        timeout=20,
    )
    if r.status_code >= 300:
        log("support send failed", r.status_code, r.text[:300])
    return r


def sup_text(to, body):
    return sup_graph({
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": body[:4096], "preview_url": False},
    })


def sup_buttons(to, body, buttons):
    """Three quick replies, the only way in. Falls back to plain text so a
    refused interactive message never leaves the customer without an answer."""
    r = sup_graph({
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body[:1024]},
            "action": {"buttons": [
                {"type": "reply", "reply": {"id": i, "title": t[:20]}}
                for i, t in buttons[:3]
            ]},
        },
    })
    if getattr(r, "status_code", 200) >= 300:
        sup_text(to, body)
    return r


def sup_media(media_id):
    """(bytes, content_type) for an inbound image on the support number."""
    try:
        r = requests.get(f"{GRAPH}/{media_id}",
                         headers={"Authorization": f"Bearer {SUP_TOKEN}"}, timeout=20)
        if r.status_code >= 300:
            log("support media lookup failed", r.status_code)
            return None, None
        url = (r.json() or {}).get("url")
        if not url:
            return None, None
        r2 = requests.get(url, headers={"Authorization": f"Bearer {SUP_TOKEN}"}, timeout=60)
        if r2.status_code >= 300:
            log("support media download failed", r2.status_code)
            return None, None
        return r2.content, r2.headers.get("Content-Type", "image/jpeg")
    except Exception as e:
        log("support media error", mask_text(e, 120))
        return None, None


def sup_ref():
    """A reference the customer can quote back. Date and minute make a repeat
    after a restart impossible, so the counter only has to be unique per minute."""
    with sup_seq_lock:
        sup_seq["n"] = (sup_seq["n"] + 1) % 100
        n = sup_seq["n"]
    return "SUP-" + now_cairo().strftime("%d%m-%H%M") + "-%02d" % n


def sup_clock():
    return now_cairo().strftime("%I:%M %p").replace("AM", "ص").replace("PM", "م")


def sup_closed_line():
    """One line to open the reply with when the shop is shut. The message is
    still taken and still reaches the admin chat - the line only tells the
    customer when a human will look at it."""
    try:
        closed, reason, left, prayer = get_closure_status()
    except Exception as e:
        log("support closure check failed", repr(e)[:120])
        return None
    if not closed:
        return None
    if reason == "night":
        return "🌙 إحنا قافلين دلوقتي، وبنفتح الساعة ٩ الصبح."
    if reason == "prayer":
        return "🕌 إحنا في وقت صلاة، وراجعين بعد شوية."
    return "⏳ إحنا مشغولين دلوقتي وراجعين بعد شوية."


def send_admin_html(text, photo=None):
    """A card into the admin chat with its links drawn, plain if HTML is refused."""
    sent = None
    if photo:
        try:
            sent = bot.send_photo(ADMIN, photo, caption=text[:1024], parse_mode="HTML")
        except Exception as e:
            log("admin card photo (html) failed", mask_text(e, 120))
    if sent is None:
        try:
            return bot.send_message(ADMIN, text[:4096], parse_mode="HTML")
        except Exception as e:
            log("admin card html refused, sending plain", mask_text(e, 160))
            try:
                return bot.send_message(ADMIN, strip_tags(text)[:4096])
            except Exception as e2:
                log("support card failed", mask_text(e2, 160))
    return sent


def sup_admin(text, photo=None):
    """Post one card into the admin chat, the same chat the orders land in."""
    return send_admin_html(text, photo)


SUP_WELCOME = ("أهلاً بيك في دعم TAHAWY STORE 🛟\n\nاختار تحب تعمل إيه:")
SUP_BUTTONS = [("sup:complaint", "🛟 شكوى"),
               ("sup:suggest", "💡 اقتراح"),
               ("sup:order", "📦 استفسار أوردر")]


def sup_menu(wa_id, lead=""):
    s = sup_session(wa_id)
    s["step"] = "menu"
    body = (lead + "\n\n" if lead else "") + SUP_WELCOME
    sup_buttons(wa_id, body, SUP_BUTTONS)


def sup_session(wa_id):
    with sup_lock:
        s = sup_state.get(wa_id)
        if s is None:
            s = {"step": "menu"}
            sup_state[wa_id] = s
        s["ts"] = int(time.time())
        return s


# The shop's own statuses, in the words a customer understands.
SUP_SITE_STATES = {
    "delivered": "تم الشحن ✅",
    "completed": "تم الشحن ✅",
    "done": "تم الشحن ✅",
    "cancelled": "الطلب مرفوض ❌",
    "canceled": "الطلب مرفوض ❌",
    "rejected": "الطلب مرفوض ❌",
    "refused": "الطلب مرفوض ❌",
    "pending": "تحت المراجعة ⏳",
    "new": "تحت المراجعة ⏳",
    "open": "تحت المراجعة ⏳",
    "paid": "تحت المراجعة ⏳",
    "processing": "قيد التنفيذ ⏳",
    "in_progress": "قيد التنفيذ ⏳",
}


def sup_state_word(raw):
    return SUP_SITE_STATES.get(str(raw or "").strip().lower(), "")


def sup_order_card(code, rec):
    """The reply for one order record. Reads only what the record has."""
    lines = ["🧾 أوردر " + code]
    st = sup_state_word(rec.get("status") or rec.get("state"))
    if st:
        lines.append("الحالة: " + st)
    elif rec.get("status") or rec.get("state"):
        lines.append("الحالة: " + str(rec.get("status") or rec.get("state")))
    pkg = rec.get("pkg") or rec.get("package") or rec.get("product") or ""
    if pkg:
        lines.append("الباقة: " + str(pkg))
    amt = rec.get("amount") or rec.get("price") or ""
    if amt:
        lines.append("المبلغ: " + str(amt))
    return "\n".join(lines)


def sup_site_order(code):
    """The shop's record for a TH- code. True with a card, False when the shop
    says there is no such order, None when the shop could not be asked."""
    if not ORDER_API:
        return None, ""
    tries = [(ORDER_API + "/api/admin/orders/" + code, {"x-admin-token": ORDER_TOKEN}),
             (ORDER_API + "/api/orders/" + code, {})]
    for url, hdrs in tries:
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=12) as r:
                j = json.loads(r.read().decode())
            rec = j.get("order") if isinstance(j.get("order"), dict) else j
            return True, sup_order_card(code, rec if isinstance(rec, dict) else {})
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False, ""
            continue
        except Exception as e:
            log("support order lookup failed", mask_text(e, 120))
            continue
    return None, ""


def sup_bot_order(code):
    with orders_lock:
        rec = orders.get(code)
        return dict(rec) if rec else None


def sup_lookup(code):
    """(found, reply) for whatever code the customer typed."""
    code = (code or "").strip().upper().replace(" ", "")
    if not code:
        return False, ""
    if code.startswith("TH-") or (code.startswith("TH") and any(ch.isdigit() for ch in code)):
        ok, card = sup_site_order(code)
        if ok is True:
            return True, card
        if ok is False:
            return False, ""
        return None, ""
    rec = sup_bot_order(code)
    if rec:
        return True, sup_order_card(code, rec)
    # A customer may type the number with the WA- prefix the cards use.
    if code.startswith("WA-"):
        rec = sup_bot_order(code[3:])
        if rec:
            return True, sup_order_card(code[3:], rec)
    return False, ""


def sup_ask_complaint(wa_id, s, lead=""):
    s["step"] = "c_order"
    s["closed"] = sup_closed_line()
    body = (lead + "\n\n" if lead else "")
    if s.get("closed"):
        body += s["closed"] + "\n\n"
    body += "تمام، هنحل المشكلة 🛟\n\nابعتلي رقم الأوردر (زي TH-1234 أو 1001):"
    sup_text(wa_id, body)


def sup_ask_suggest(wa_id, s):
    s["step"] = "s_text"
    s["closed"] = sup_closed_line()
    body = ""
    if s.get("closed"):
        body += s["closed"] + "\n\n"
    body += "تمام، بنسمعك 💡\n\nاكتب اقتراحك في رسالة واحدة:"
    sup_text(wa_id, body)


def sup_ask_order(wa_id, s):
    s["step"] = "o_code"
    s["closed"] = sup_closed_line()
    body = ""
    if s.get("closed"):
        body += s["closed"] + "\n\n"
    body += "ابعتلي رقم الأوردر وهقولك حالته (زي TH-1234 أو 1001):"
    sup_text(wa_id, body)


def sup_finish_complaint(wa_id, s, desc, photo=None):
    ref = sup_ref()
    sup_admin(complaint_card(ref, wa_id, s.get("name"), s.get("order_code"),
                             s.get("pubg"), desc, s.get("closed")), photo=photo)
    s["step"] = "menu"
    lead = ""
    if s.get("closed"):
        lead = s["closed"] + "\n"
    lead += "اتسجلت شكوتك ✅\nرقم المرجع: " + ref + "\nهنراجعها ونرد عليك."
    sup_buttons(wa_id, lead, SUP_BUTTONS)


def complaint_card(ref, wa_id, name, order_code, pubg, desc, closed=None):
    """One complaint as the shop reads it: the numbers are links, the words are
    the customer's own and are escaped so nothing in them can break the card."""
    card = [
        "🛟 شكوى جديدة (واتساب الدعم)",
        "🔖 المرجع: " + ref,
        "📱 العميل: " + htel(wa_id),
        "👤 الاسم: " + hesc(name or "-"),
        "🧾 الأوردر: " + htel(order_code or "-"),
        "🎮 ID اللاعب: " + htel(pubg or "-"),
        "🕒 " + sup_clock(),
    ]
    if closed:
        card.append("⏰ وصلت والشغل مقفول — تتشاف أول ما نفتح")
    card.append("")
    card.append("📝 المشكلة:")
    card.append(hesc(desc[:1200]))
    return "\n".join(card)


def sup_finish_suggest(wa_id, s, text):
    ref = sup_ref()
    card = [
        "💡 اقتراح جديد (واتساب الدعم)",
        "🔖 المرجع: " + ref,
        "📱 العميل: " + htel(wa_id),
        "👤 الاسم: " + hesc(s.get("name") or "-"),
        "🕒 " + sup_clock(),
    ]
    if s.get("closed"):
        card.append("⏰ وصل والشغل مقفول — يتشاف أول ما نفتح")
    card.append("")
    card.append("📝 الاقتراح:")
    card.append(hesc(text[:1200]))
    sup_admin("\n".join(card))
    s["step"] = "menu"
    lead = ""
    if s.get("closed"):
        lead = s["closed"] + "\n"
    lead += "شكرًا ليك 🙏\nاقتراحك وصلنا ورقمه " + ref + "."
    sup_buttons(wa_id, lead, SUP_BUTTONS)


def sup_handle_text(wa_id, raw, name=""):
    text = (raw or "").strip()
    s = sup_session(wa_id)
    if name and not s.get("name"):
        s["name"] = name
    low = digits(text).lower().replace(" ", "")

    if low in ("قائمة", "القائمة", "منيو", "menu", "start", "ابدأ", "ابدا", "/start", "0",
               "رجوع", "الرجوع"):
        sup_menu(wa_id)
        return
    if low in ("شكوى", "شكوه", "عنديشكوى", "شكوي"):
        sup_ask_complaint(wa_id, s)
        return
    if low in ("اقتراح", "اقترح", "عندياقتراح"):
        sup_ask_suggest(wa_id, s)
        return
    if low in ("استفسار", "استفسارعنأوردر", "استفسارعنطلب", "حالةأوردر", "حالةطلب"):
        sup_ask_order(wa_id, s)
        return

    step = s.get("step") or "menu"

    if step == "c_order":
        code = text.upper().replace(" ", "")
        if len(code) < 3:
            sup_text(wa_id, "رقم الأوردر قصير أوي 🙏\nابعتلي رقم الأوردر زي ما هو (زي TH-1234 أو 1001):")
            return
        s["order_code"] = code
        s["step"] = "c_pid"
        sup_text(wa_id, "تمام ✅\nدلوقتي اكتب الـ ID بتاعك في ببجي:")
        return

    if step == "c_pid":
        pid = digits(text).replace(" ", "")
        if not pid.isdigit() or not (6 <= len(pid) <= 15):
            sup_text(wa_id, "الـ ID أرقام بس (من 6 لـ 15 رقم).\nاكتبه تاني 👇")
            return
        s["pubg"] = pid
        s["step"] = "c_desc"
        sup_text(wa_id, "آخر حاجة: اكتبلي المشكلة بالتفصيل، أو ابعت صورة 📸")
        return

    if step == "c_desc":
        if len(text) < 2:
            sup_text(wa_id, "اكتبلي المشكلة في كام كلمة كفاية 🙏")
            return
        sup_finish_complaint(wa_id, s, text)
        return

    if step == "s_text":
        if len(text) < 2:
            sup_text(wa_id, "اكتب اقتراحك في كام كلمة 🙏")
            return
        sup_finish_suggest(wa_id, s, text)
        return

    if step == "o_code":
        code = text.upper().replace(" ", "")
        found, reply = sup_lookup(code)
        if found is True:
            s["step"] = "menu"
            lead = ""
            if s.get("closed"):
                lead = s["closed"] + "\n\n"
            sup_buttons(wa_id, lead + reply, SUP_BUTTONS)
            return
        if found is False:
            s["step"] = "menu"
            sup_buttons(wa_id, "مش لاقي أوردر بالرقم ده 🤔\nراجع الرقم تاني أو اختار:",
                        SUP_BUTTONS)
            return
        s["step"] = "menu"
        sup_text(wa_id, "مش عارف أوصل لحالة الأوردر دلوقتي 🙏\nجرّب تاني بعد شوية، أو اكتب شكوتك وهنراجعها.")
        return

    # anything else: the menu, with the shut-shop line when it applies
    sup_menu(wa_id, lead=sup_closed_line() or "")


def sup_handle_image(wa_id, media_id, mime, name=""):
    s = sup_session(wa_id)
    if name and not s.get("name"):
        s["name"] = name
    if (s.get("step") or "") != "c_desc":
        sup_menu(wa_id, lead="وصلت الصورة ✅")
        return
    data, ctype = sup_media(media_id)
    if not data:
        sup_text(wa_id, "مش عارف أستلم الصورة 🙏\nاكتب المشكلة بالكتابة وأنا هسجلها.")
        return
    sup_finish_complaint(wa_id, s, "(صورة من العميل)", photo=data)


def sup_handle(msg):
    wa_id = (msg.get("from") or "").strip()
    if not wa_id:
        return
    name = ((msg.get("profile") or {}).get("name") or "").strip()
    mtype = msg.get("type")
    if mtype == "text":
        sup_handle_text(wa_id, (msg.get("text") or {}).get("body", ""), name)
        return
    if mtype == "image":
        img = msg.get("image") or {}
        sup_handle_image(wa_id, img.get("id"), img.get("mime_type"), name)
        return
    if mtype == "interactive":
        inter = msg.get("interactive") or {}
        rid = ((inter.get("button_reply") or {}).get("id")
               or (inter.get("list_reply") or {}).get("id") or "")
        s = sup_session(wa_id)
        if name and not s.get("name"):
            s["name"] = name
        if rid == "sup:complaint":
            sup_ask_complaint(wa_id, s)
            return
        if rid == "sup:suggest":
            sup_ask_suggest(wa_id, s)
            return
        if rid == "sup:order":
            sup_ask_order(wa_id, s)
            return
        sup_menu(wa_id)
        return
    if mtype == "button":
        sup_handle_text(wa_id, (msg.get("button") or {}).get("text", ""), name)
        return
    sup_text(wa_id, "محتاج رد مكتوب أو صورة 🙏")


def sup_process(payload):
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for msg in value.get("messages") or []:
                mid = msg.get("id")
                with sup_seen_lock:
                    if mid and mid in sup_seen:
                        continue
                    if mid:
                        sup_seen.append(mid)
                        if len(sup_seen) > 300:
                            del sup_seen[:150]
                try:
                    sup_handle(msg)
                except Exception as e:
                    log("support handler error", mask((msg.get("from") or "")),
                        type(e).__name__, mask_text(e, 160))
                    traceback.print_exc()
                    try:
                        sup_text((msg.get("from") or "").strip(),
                                 "حصلت مشكلة مؤقتة عندنا 🙏\nابعت رسالتك تاني")
                    except Exception:
                        pass


@app.get("/webhook-support")
def sup_verify():
    args = request.args
    if SUP_VERIFY_TOKEN and args.get("hub.mode") == "subscribe" \
            and args.get("hub.verify_token") == SUP_VERIFY_TOKEN:
        return args.get("hub.challenge", ""), 200
    return "forbidden", 403


@app.post("/webhook-support")
def sup_webhook():
    raw = request.get_data()
    if not SUP_APP_SECRET:
        log("REJECTED support webhook: SUPPORT_APP_SECRET is not set")
        return "app secret not configured", 403
    header = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(SUP_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not header or not hmac.compare_digest(expected, header):
        log("REJECTED support webhook: bad or missing signature")
        return "forbidden", 403
    payload = request.get_json(force=True, silent=True) or {}
    threading.Thread(target=sup_process, args=(payload,), daemon=True).start()
    return "ok", 200


# Late in the module, once every store it touches exists: the card message ids
# that let a button press after a restart find the card it belongs to.
try:
    with open(ORDERS_FILE) as _f:
        _doc = json.load(_f)
    load_card_msgs((_doc or {}).get("card_msgs") or {})
except FileNotFoundError:
    pass
except Exception as _e:
    print("card msg restore failed", repr(_e)[:120], flush=True)

log("support desk:", "on" if sup_on() else "off (no token/number)",
    "| secret:", "set" if SUP_APP_SECRET else "MISSING")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
