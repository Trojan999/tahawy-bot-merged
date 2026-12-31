"""A restart must not silence the alerts on an order that is still waiting.

The nudge list is memory-only, so at boot it is rebuilt from the open orders, and
each order resumes at the count its own clock says. Checks:
  1. an order paid 4 minutes ago comes back with 4 nudges already spent,
  2. nothing is sent at the moment of the resume (no burst),
  3. the next nudge lands on the next mark, once,
  4. an order past the 30th mark is not put back on the list,
  5. a settled order is never put back,
  6. an order with no clock starts at zero instead of bursting,
  7. the resumed nudge still replies to the order's card when the id is known.
"""
import os, sys, time, json, types as pytypes

tb = pytypes.ModuleType("telebot"); tt = pytypes.ModuleType("telebot.types")
class _M:
    def __init__(self, *a, **k): self.rows = []
    def add(self, *a, **k): self.rows.append(a); return self
    def row(self, *a, **k): self.rows.append(a); return self
class InlineKeyboardMarkup(_M): pass
class InlineKeyboardButton(_M):
    def __init__(self, text="", callback_data=None, url=None, **k):
        self.text = text; self.callback_data = callback_data; self.url = url
tt.InlineKeyboardMarkup = InlineKeyboardMarkup
tt.InlineKeyboardButton = InlineKeyboardButton
tt.BotCommand = lambda *a, **k: None


class FakeBot:
    def __init__(self, token=None, *a, **k):
        self.sent = []; self.photos = []; self._mid = 9000
    def message_handler(self, *a, **k): return lambda f: f
    def callback_query_handler(self, *a, **k): return lambda f: f
    def infinity_polling(self, *a, **k): return None
    def get_chat(self, *a, **k): return pytypes.SimpleNamespace(pinned_message=None)
    def delete_message(self, *a, **k): return True
    def send_message(self, chat_id, text, **k):
        self._mid += 1
        self.sent.append({"chat": chat_id, "text": text, "mid": self._mid, **k})
        if k.get("reply_to_message_id"):
            return pytypes.SimpleNamespace(
                message_id=self._mid,
                reply_to_message=pytypes.SimpleNamespace(message_id=k["reply_to_message_id"]))
        return pytypes.SimpleNamespace(message_id=self._mid)
    def send_photo(self, chat_id, photo=None, caption=None, **k):
        self._mid += 1
        self.photos.append({"chat": chat_id, "caption": caption, "mid": self._mid, **k})
        return pytypes.SimpleNamespace(message_id=self._mid)
    def edit_message_text(self, **k):
        self._mid += 1
        return True
    def send_document(self, chat_id, doc, **k):
        self._mid += 1
        return pytypes.SimpleNamespace(message_id=self._mid,
                                       document=pytypes.SimpleNamespace(file_id="F"))
    def get_file(self, fid, **k): return pytypes.SimpleNamespace(file_path="x/y.jpg")
    def edit_message_reply_markup(self, *a, **k): return True
    def pin_chat_message(self, *a, **k): return True
    def answer_callback_query(self, *a, **k): return True
    def set_my_commands(self, *a, **k): return True
    def send_chat_action(self, *a, **k): return True


tb.TeleBot = FakeBot; tb.types = tt
sys.modules["telebot"] = tb; sys.modules["telebot.types"] = tt

os.environ.update({"BOT_TOKEN": "123456:AAHtest", "ADMIN_ID": "5350498285", "POLL_TELEGRAM": "0",
                   "APP_SECRET": "0123456789abcdef0123456789abcdef", "VERIFY_TOKEN": "t",
                   "PHONE_NUMBER_ID": "1", "WHATSAPP_TOKEN": "t", "PORT": "10000",
                   "WA_NAME_LOOKUP": "0", "WA_CONFIRM_ID": "1", "WA_CHECK_AMOUNT": "1",
                   "WA_OFFER_LAST": "0", "WA_REMINDERS": "0"})
os.environ.pop("WA_TEST_NUMBERS", None)
WORK = "/tmp/resume_nudges"
os.makedirs(WORK, exist_ok=True)
os.chdir(WORK)
for f in os.listdir(WORK):
    os.remove(os.path.join(WORK, f))
sys.path.insert(0, "/workspace/tahawy-prod")

import app
app.POLL_TELEGRAM = False
app.time.sleep = lambda s: None
app.get_closure_status = lambda *a, **k: (False, None, None, None)

fails = []
def check(name, cond, evidence=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(evidence)) if evidence else ""))
    if not cond:
        fails.append(name)

BOT = app.bot
NOW = 1_800_000_000.0          # a fixed clock, so the countdown is arithmetic

def order(oid, minutes_ago, status="open", key="201000000001", paid=True):
    with app.orders_lock:
        app.orders[oid] = {"status": status, "pkg": "30UC", "pubg": "77777777",
                           "wa": "2010…", "amount": 30, "ts": "10:00",
                           "key": key, "paid_at": int(NOW - minutes_ago * 60) if paid else 0}

def nudges():
    return [s for s in BOT.sent if s["text"].startswith("⏰ تنبيه")]

# ---------------------------------------------------------------- case 1
print("== case 1: an order paid 4 minutes ago resumes with 4 nudges already spent")
order("1003", 4)
order("1004", 45)               # past the window
order("1005", 2, status="ok")   # settled
order("1006", 10, paid=False)   # no clock on the record
BOT.sent.clear()
resumed = app.resume_pending_orders(now=NOW)
check("three orders put back on the list", resumed == 2, resumed)
check("the 4-minute order knows it has had 4", app.pending_orders["1003"]["sent"] == 4,
      app.pending_orders["1003"]["sent"])
check("the order past the window is not on the list", "1004" not in app.pending_orders)
check("the settled order is not on the list", "1005" not in app.pending_orders)
check("the order with no clock starts at zero", app.pending_orders["1006"]["sent"] == 0,
      app.pending_orders["1006"]["sent"])
check("the countdown keeps the order's own start time",
      abs(app.pending_orders["1003"]["since"] - (NOW - 4 * 60)) < 1,
      app.pending_orders["1003"]["since"])

# ---------------------------------------------------------------- case 2
print("== case 2: the resume itself sends nothing (no burst)")
check("no nudge at the moment of the resume", len(nudges()) == 0, len(nudges()))

# ---------------------------------------------------------------- case 3
print("== case 3: the next nudge lands on the next mark, once")
app.tick_reminders(now=NOW)
check("nothing fires before the 5th minute", len(nudges()) == 0, len(nudges()))
app.tick_reminders(now=NOW + 61)          # 1003 reaches its 5th minute
fired = nudges()
check("one nudge per waiting order, no duplicates", len(fired) == 2,
      [f["text"] for f in fired])
check("the 4-minute order says 5",
      any(f["text"].startswith("⏰ تنبيه 5") and "1003" in f["text"] for f in fired),
      [f["text"] for f in fired])
check("the count moved to 5", app.pending_orders["1003"]["sent"] == 5,
      app.pending_orders["1003"]["sent"])
check("the order with no clock gets its first mark, once",
      sum(1 for f in fired if "1006" in f["text"]) == 1, [f["text"] for f in fired])
check("and that first mark says 1 minute",
      any(f["text"].startswith("⏰ تنبيه 1") and "1006" in f["text"] for f in fired),
      [f["text"] for f in fired])
app.tick_reminders(now=NOW + 61)
check("a second tick at the same moment sends nothing", len(nudges()) == 2, len(nudges()))

# ---------------------------------------------------------------- case 4
print("== case 4: an order already on the list is not reset by a second resume")
app.pending_orders["1003"]["sent"] = 12
app.resume_pending_orders(now=NOW + 120)
check("a live countdown is left alone", app.pending_orders["1003"]["sent"] == 12,
      app.pending_orders["1003"]["sent"])

# ---------------------------------------------------------------- case 5
print("== case 5: a resumed nudge still replies to the order's card")
with app.orders_lock:
    app.orders["2000"] = {"status": "open", "pkg": "RP50", "pubg": "55555555",
                          "wa": "2010…", "amount": 300, "ts": "10:00",
                          "key": "201000000002", "paid_at": int(NOW - 3 * 60)}
app.card_msgs["2000"] = 654321
app.resume_pending_orders(now=NOW)
app.tick_reminders(now=NOW + 61)          # 2000 reaches its 4th minute
last = BOT.sent[-1]
check("the resumed nudge replies to the card", last.get("reply_to_message_id") == 654321,
      (last.get("reply_to_message_id"), 654321))
check("and it is the 2000 order", "2000" in last["text"], last["text"])

# ---------------------------------------------------------------- case 6
print("== case 6: the boot path itself rebuilds the list")
app.pending_orders.clear()
app.load_state_from_panel = lambda *a, **k: "recovered"
app.counter_boot = lambda *a, **k: True
app.cleanup_panels = lambda *a, **k: True
app.send_admin_panel = lambda *a, **k: True
app.register_commands = lambda *a, **k: True
app.customers_load = lambda *a, **k: True
app.customers_cleanup_old = lambda *a, **k: True
app.POLL_TELEGRAM = True
app.startup_panel_cleanup()
check("boot rebuilt the nudge list", len(app.pending_orders) > 0, list(app.pending_orders))
check("boot kept the order's own clock on the record",
      all(v.get("since") for v in app.pending_orders.values()),
      {k: v.get("since") for k, v in app.pending_orders.items()})

# ---------------------------------------------------------------- case 7
print("== case 7: the card id rides on the panel state line and comes back")
app.card_msgs.clear(); app.pending_orders.clear()
with app.orders_lock:
    app.orders.clear()
ids = []
for i in range(6):
    oid = "30%02d" % i
    ids.append(oid)
    order(oid, 5, key="20100000000%d" % i)
    app.card_msgs[oid] = 100000 + i
payload = app.state_payload(0)
line = app.STATE_PREFIX + " " + json.dumps(payload, ensure_ascii=False)
check("the state line still fits one Telegram message", len(line) < 3500, len(line))
check("every card id is on the line",
      all(v.get("m") for v in payload["orders"].values()),
      {k: v.get("m") for k, v in payload["orders"].items()})

# A fresh process: memory is empty, the panel is the only thing left.
app.card_msgs.clear()
with app.orders_lock:
    app.orders.clear()
app.apply_state_payload(payload)
check("the six card ids came back", len(app.card_msgs) == 6, dict(app.card_msgs))
check("and they are the right ones", app.card_msg_of("3003") == 100003, app.card_msg_of("3003"))
check("the orders came back too", len(app.orders) == 6, list(app.orders))

app.resume_pending_orders(now=NOW)
BOT.sent.clear()
app.tick_reminders(now=NOW + 61)          # every order reaches its 6th minute
fired = [f for f in BOT.sent if f["text"].startswith("⏰ تنبيه")]
check("one nudge per restored order", len(fired) == 6, [f["text"] for f in fired])
def _id_in(text):
    return next((i for i in ids if str(i) in text), None)


check("every restored nudge is a reply to its own card",
      all(f.get("reply_to_message_id") == 100000 + ids.index(_id_in(f["text"]))
          for f in fired),
      [(_id_in(f["text"]), f.get("reply_to_message_id")) for f in fired])

# ---------------------------------------------------------------- case 8
print("== case 8: no card id -> the card is posted again and the nudge replies to it")
app.card_msgs.clear(); app.pending_orders.clear()
with app.orders_lock:
    app.orders.clear()
order("4000", 6, key="201000000099")
check("no card id on record", app.card_msg_of("4000") is None)
app.register_pending_order("4000", "201000000099")
BOT.sent.clear(); BOT.photos.clear()
app.nudge_log.clear()
saves = []
_real_save = app.save_state_now
app.save_state_now = lambda *a, **k: (saves.append(1), _real_save(*a, **k))[1]
app.tick_reminders(now=NOW)
cards = [s for s in BOT.sent if s["text"].startswith("\U0001f9fe")]
nudges_now = [s for s in BOT.sent if s["text"].startswith("\u23f0")]
check("the card was posted again", len(cards) == 1, [c["text"][:40] for c in cards])
check("the card carries the order's buttons", bool(cards) and cards[0].get("reply_markup") is not None,
      bool(cards and cards[0].get("reply_markup")))
check("the nudge is a reply to the fresh card",
      bool(nudges_now) and nudges_now[-1].get("reply_to_message_id") == cards[0]["mid"],
      (nudges_now[-1].get("reply_to_message_id") if nudges_now else None,
       cards[0]["mid"] if cards else None))
check("the new card id was written to the panel at once", len(saves) == 1, len(saves))
outcomes = [(e["order"], e["outcome"]) for e in app.nudge_log]
check("the repost and the reply are both logged",
      ("4000", "card reposted") in outcomes and ("4000", "reply") in outcomes, outcomes)
app.tick_reminders(now=NOW + 61)
nudges_now = [s for s in BOT.sent if s["text"].startswith("\u23f0")]
check("the next nudge reuses the card instead of posting another",
      len([s for s in BOT.sent if s["text"].startswith("\U0001f9fe")]) == 1,
      len([s for s in BOT.sent if s["text"].startswith("\U0001f9fe")]))
check("and it is still a reply", nudges_now[-1].get("reply_to_message_id") == cards[0]["mid"],
      nudges_now[-1].get("reply_to_message_id"))
check("no second panel write for a nudge that already had a card", len(saves) == 1, len(saves))
app.save_state_now = _real_save

print("== case 9: an order with no creation time gets one, and it sticks")
app.card_msgs.clear(); app.pending_orders.clear()
with app.orders_lock:
    app.orders.clear()
order("5000", 0, key="201000000111", paid=False)
check("no creation time to start with", int(app.orders["5000"].get("paid_at") or 0) == 0)
app.resume_pending_orders(now=NOW)
check("a creation time was written on the order", int(app.orders["5000"].get("paid_at") or 0) == int(NOW),
      app.orders["5000"].get("paid_at"))
check("its countdown starts at zero", app.pending_orders["5000"]["sent"] == 0,
      app.pending_orders["5000"]["sent"])

payload = app.state_payload(0)
check("the creation time rides on the panel", int(payload["orders"]["5000"].get("pa") or 0) == int(NOW),
      payload["orders"]["5000"].get("pa"))
app.card_msgs.clear(); app.pending_orders.clear()
with app.orders_lock:
    app.orders.clear()
app.apply_state_payload(payload)
app.resume_pending_orders(now=NOW + 5 * 60)
check("after the restart the count continues instead of restarting",
      app.pending_orders["5000"]["sent"] == 5, app.pending_orders["5000"]["sent"])
check("and the clock was not overwritten",
      int(app.orders["5000"].get("paid_at") or 0) == int(NOW), app.orders["5000"].get("paid_at"))

with app.orders_lock:
    app.orders["5001"] = {"status": "open", "pkg": "60UC", "key": "201000000112", "paid_at": 0}
    app.orders["5002"] = {"status": "open", "pkg": "60UC", "key": "201000000113", "paid_at": 0}
app.resume_pending_orders(now=NOW)
check("both clockless open orders were fixed",
      int(app.orders["5001"].get("paid_at") or 0) == int(NOW)
      and int(app.orders["5002"].get("paid_at") or 0) == int(NOW),
      (app.orders["5001"].get("paid_at"), app.orders["5002"].get("paid_at")))

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
