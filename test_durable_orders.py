"""A pending order must survive a restart, and a refused card must be rebuilt."""
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.abspath(__file__))
ENV = dict(os.environ, WA_NAME_LOOKUP="0", POLL_TELEGRAM="0",
           BOT_TOKEN="123456:TEST", APP_SECRET="testsecret", PYTHONPATH=REPO)
fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, " -> ", extra)
    if not cond:
        fails.append(name)


work = tempfile.mkdtemp()

# ---- process 1: an order arrives ---------------------------------------
one = """
import app
app.record_order("T-DUR1", pkg="660", pubg="660", wa_id="201210111960", amount=150)
app.remember_card_msg("T-DUR1", 4242)
app.save_orders_file()
print("STORE", app.orders_store_check())
"""
r1 = subprocess.run([sys.executable, "-c", one], cwd=work, env=ENV,
                    capture_output=True, text=True)
check("first process wrote the record", r1.returncode == 0, r1.stderr[-300:])
store_line = [l for l in r1.stdout.splitlines() if l.startswith("STORE")]
check("the disk copy is fresh", bool(store_line), store_line)
doc = json.load(open(os.path.join(work, "orders_store.json")))
check("record on disk with its full number",
      (doc["orders"].get("T-DUR1") or {}).get("key") == "201210111960",
      list(doc["orders"]))
check("card id on disk", (doc.get("card_msgs") or {}).get("T-DUR1") == 4242,
      doc.get("card_msgs"))

# ---- process 2: a restart ----------------------------------------------
two = """
import app
print("STATUS", app.order_status("T-DUR1"))
rec = dict(app.orders.get("T-DUR1") or {})
print("CARDID", app.card_msg_of("T-DUR1"))
print("CARD", app.card_text_from_record("T-DUR1", rec).replace("\\n", " | "))
print("HEALTH", app.orders_store_check())
"""
r2 = subprocess.run([sys.executable, "-c", two], cwd=work, env=ENV,
                    capture_output=True, text=True)
check("second process started", r2.returncode == 0, r2.stderr[-400:])
out = r2.stdout
check("the pending order is still open after the restart",
      "STATUS open" in out, [l for l in out.splitlines() if l.startswith("STATUS")])
check("its card id came back too", "CARDID 4242" in out,
      [l for l in out.splitlines() if l.startswith("CARDID")])
card_line = [l for l in out.splitlines() if l.startswith("CARD ")]
check("the card rebuilds from the record with the whole number (not the masked one)",
      bool(card_line) and "01210111960" in card_line[0], card_line)
check("boot says how many it restored", '"restored_on_boot": 1' in out.replace("'", '"'),
      [l for l in out.splitlines() if l.startswith("HEALTH")])

# ---- a refused HTML card is rebuilt, not sent plain ---------------------
three = r"""
import app


class Msg:
    def __init__(self, mid):
        self.message_id = mid
        self.reply_markup = None


class FakeBot:
    def __init__(self):
        self.calls = []

    def send_message(self, chat, text, **kw):
        self.calls.append((text, kw.get("parse_mode")))
        if kw.get("parse_mode") == "HTML" and len(self.calls) == 1:
            raise RuntimeError("Bad Request: can't parse entities: unexpected end tag")
        return Msg(100 + len(self.calls))


app.record_order("T-DUR2", pkg="660", pubg="660", wa_id="201210111960", amount=150)
fake = FakeBot()
app.bot = fake
msg = app._send_card_html(app.ADMIN, "card with a raw & and <angle>",
                          None, None, order_id="T-DUR2")
print("MODES", [m for _, m in fake.calls])
print("LAST", app.LAST_CARD)
print("TEXT", fake.calls[-1][0].replace("\n", " | "))
"""
r3 = subprocess.run([sys.executable, "-c", three], cwd=work, env=ENV,
                    capture_output=True, text=True)
check("refused card path ran", r3.returncode == 0, r3.stderr[-400:])
modes = [l for l in r3.stdout.splitlines() if l.startswith("MODES")]
check("the retry went out as HTML, not plain",
      bool(modes) and modes[0].count("HTML") == 2, modes)
last = [l for l in r3.stdout.splitlines() if l.startswith("LAST")]
check("health records the last card as html", bool(last) and "'html'" in last[0], last)
text = [l for l in r3.stdout.splitlines() if l.startswith("TEXT")]
check("the resent card carries the rebuilt record text",
      bool(text) and "T-DUR2" in text[0], [t[:60] for t in text])

print("FAILURES:", fails or "none")
sys.exit(1 if fails else 0)
