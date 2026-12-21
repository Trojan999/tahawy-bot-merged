"""Checks for the delivery confirmation and the late-delivery rule.

Run from the repo root:  python3 -m unittest discover -s tests -v

app.py runs its startup work at import, so the switches are set before it is
imported: no polling, no background loops, no network. Everything the two
features touch (the Telegram call, the WhatsApp call, the shop's open/closed
state) is replaced per test.
"""

import os
import re
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# The bot keeps its small state files next to itself; a test run must not leave
# any of them in the repo.
os.chdir(tempfile.mkdtemp(prefix="tahawy-test-"))

os.environ["BOT_TOKEN"] = "123456:test-token"
os.environ["POLL_TELEGRAM"] = "0"
os.environ["WA_REMINDERS"] = "0"
os.environ["WA_QUIET_ALERT"] = "0"
os.environ["LATE_GUARANTEE"] = "0"
os.environ["LATE_COMP_UC"] = "0"
os.environ["APP_SECRET"] = "probe-test-secret"

import app  # noqa: E402


class FakeBot:
    """Stands in for the Telegram client: records what would be sent."""

    def __init__(self):
        self.sent = []
        self.photos = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text))
        return SimpleNamespace(message_id=len(self.sent))

    def send_photo(self, chat_id, photo, caption=None, **kwargs):
        self.photos.append((chat_id, caption or ""))
        return SimpleNamespace(message_id=100 + len(self.photos))

    def answer_callback_query(self, *args, **kwargs):
        return None

    def edit_message_reply_markup(self, *args, **kwargs):
        return None


def fake_callback(data, admin_id=None):
    return SimpleNamespace(
        id="cb-1",
        data=data,
        from_user=SimpleNamespace(id=app.ADMIN if admin_id is None else admin_id,
                                  first_name="Admin"),
        message=SimpleNamespace(chat=SimpleNamespace(id=app.ADMIN), message_id=42),
    )


class Base(unittest.TestCase):
    def setUp(self):
        app.orders.clear()
        self.bot = FakeBot()
        self._orig = {
            "bot": app.bot,
            "send_admin_panel": app.send_admin_panel,
            "forget_card": app.forget_card,
            "repost_next_order": app.repost_next_order,
            "send_text": app.send_text,
            "graph_post": app.graph_post,
            "get_closure_status": app.get_closure_status,
            "customers_remember": app.customers_remember,
            "LATE_GUARANTEE": app.LATE_GUARANTEE,
            "LATE_AFTER_MIN": app.LATE_AFTER_MIN,
            "LATE_COMP_UC": app.LATE_COMP_UC,
        }
        app.bot = self.bot
        app.send_admin_panel = lambda *a, **k: True
        app.forget_card = lambda *a, **k: None
        app.repost_next_order = lambda *a, **k: None
        self.texts = []

        def fake_send_text(key, body):
            self.texts.append((key, body))
            # Telegram hands back the message, WhatsApp the response.
            if app.is_tg(key):
                return SimpleNamespace(message_id=len(self.texts))
            return SimpleNamespace(status_code=200, text="ok")

        app.send_text = fake_send_text
        self.wa_payloads = []

        def fake_graph(payload):
            self.wa_payloads.append(payload)
            return SimpleNamespace(status_code=200, text="ok")

        app.graph_post = fake_graph
        app.get_closure_status = lambda: (False, None, None, None)
        app.customers_remember = lambda *a, **k: None
        app.LATE_GUARANTEE = True
        app.LATE_AFTER_MIN = 20
        app.LATE_COMP_UC = 0

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(app, name, value)


class DeliveryConfirmation(Base):
    def test_text_carries_number_package_id_and_time(self):
        app.record_order("1001", "325UC", "5123456789", "tg:555", 280)
        body = app.delivery_confirmation_text("1001")
        self.assertIn("1001", body)
        self.assertIn("325UC", body)
        self.assertIn("5123456789", body)
        self.assertRegex(body, r"وقت التسليم: \d{1,2}:\d{2} [صم]")
        # Nothing about suppliers, PUBG or Tencent, and nothing internal.
        for word in ("PUBG", "Tencent", "مورد", "ميتا", "WhatsApp"):
            self.assertNotIn(word, body)

    def test_telegram_customer_is_confirmed_once(self):
        app.record_order("1001", "325UC", "5123456789", "tg:555", 280)
        app.all_cb(fake_callback("wa:ok:1001:tg:555"))
        customer = [t for chat, t in self.bot.sent if chat == 555]
        self.assertEqual(len(customer), 1)
        self.assertIn("1001", customer[0])
        self.assertIn("5123456789", customer[0])
        self.assertEqual(app.order_status("1001"), "ok")

        # The same button again, and a redelivered callback, send nothing more.
        app.all_cb(fake_callback("wa:ok:1001:tg:555"))
        app.all_cb(fake_callback("wa:ok:1001:tg:555"))
        customer = [t for chat, t in self.bot.sent if chat == 555]
        self.assertEqual(len(customer), 1)

    def test_whatsapp_customer_keeps_todays_message(self):
        app.record_order("1002", "60UC", "777777", "201234567890", 55)
        app.all_cb(fake_callback("wa:ok:1002:201234567890"))
        self.assertEqual(len(self.wa_payloads), 1)
        body = self.wa_payloads[0]["interactive"]["body"]["text"]
        self.assertEqual(body, app.CONFIRM_TEXT)

    def test_rejected_order_is_never_confirmed(self):
        app.record_order("1003", "60UC", "777777", "tg:556", 55)
        app.all_cb(fake_callback("wa:no:1003:tg:556"))
        app.all_cb(fake_callback("wa:ok:1003:tg:556"))
        customer = [t for chat, t in self.bot.sent if chat == 556]
        self.assertEqual(len(customer), 1)  # the rejection only
        self.assertNotIn("تم شحن طلبك", customer[0])
        self.assertEqual(app.order_status("1003"), "no")

    def test_unknown_order_is_not_settled_and_the_admin_is_told(self):
        self.assertFalse(app.mark_delivered("9999"))
        app.all_cb(fake_callback("wa:ok:9999:tg:557"))
        self.assertEqual([t for chat, t in self.bot.sent if chat == 557], [])
        admin_lines = [t for chat, t in self.bot.sent if chat == app.ADMIN]
        self.assertTrue(any("مفيش بيانات للطلب" in t for t in admin_lines))
        self.assertIsNone(app.order_status("9999"))

    def test_mark_delivered_is_atomic(self):
        app.record_order("1004", "60UC", "1", "tg:558", 55)
        self.assertTrue(app.mark_delivered("1004"))
        self.assertFalse(app.mark_delivered("1004"))


class LateRule(Base):
    # The rule counts open minutes, so a test that used the real clock would
    # pass in the afternoon and fail after 23:00. Every case pins the moment the
    # order opened to a fixed morning.
    def paid_at(self, order_id, hour=10, minute=0):
        paid = int(datetime(2026, 12, 21, hour, minute, tzinfo=app.CAIRO_TZ).timestamp())
        with app.orders_lock:
            app.orders[order_id]["paid_at"] = paid
        return paid

    def test_fires_after_the_threshold_and_only_once(self):
        app.record_order("2001", "60UC", "123456", "tg:700", 55)
        paid = self.paid_at("2001")
        told = app.tick_late(now=paid + 21 * 60)
        self.assertEqual(told, ["2001"])
        self.assertEqual(len(self.texts), 1)
        self.assertEqual(self.texts[0][0], "tg:700")
        self.assertIn("2001", self.texts[0][1])
        self.assertIn("اتأخر", self.texts[0][1])
        admin_lines = [t for chat, t in self.bot.sent if chat == app.ADMIN]
        self.assertEqual(len(admin_lines), 1)
        self.assertIn("2001", admin_lines[0])

        # A second pass, and a restart restoring the same record, send nothing.
        self.assertEqual(app.tick_late(now=paid + 40 * 60), [])
        packed = app._pack_orders()
        app.orders.clear()
        app._unpack_orders(packed)
        self.assertEqual(app.tick_late(now=paid + 60 * 60), [])
        self.assertEqual(len(self.texts), 1)

    def test_nothing_before_the_threshold(self):
        app.record_order("2002", "60UC", "123456", "tg:701", 55)
        paid = self.paid_at("2002")
        self.assertEqual(app.tick_late(now=paid + 5 * 60), [])
        self.assertEqual(self.texts, [])

    def test_nothing_while_the_shop_is_shut(self):
        app.record_order("2003", "60UC", "123456", "tg:702", 55)
        paid = self.paid_at("2003")
        app.get_closure_status = lambda: (True, "night", 3600, None)
        self.assertEqual(app.tick_late(now=paid + 90 * 60), [])
        self.assertEqual(self.texts, [])
        # ...and it goes out when the shop opens again, not before.
        app.get_closure_status = lambda: (False, None, None, None)
        app.customers_remember = lambda *a, **k: None
        self.assertEqual(app.tick_late(now=paid + 91 * 60), ["2003"])
        self.assertEqual(len(self.texts), 1)

    def test_delivered_and_rejected_orders_are_never_late(self):
        app.record_order("2004", "60UC", "1", "tg:703", 55)
        app.mark_delivered("2004")
        app.record_order("2005", "60UC", "1", "tg:704", 55)
        app.set_order_status("2005", "no")
        now = self.paid_at("2004") + 120 * 60
        self.assertEqual(app.tick_late(now=now), [])
        self.assertEqual(self.texts, [])

    def test_order_without_a_clock_or_a_key_is_skipped(self):
        app.set_order_status("2006", "open")
        with app.orders_lock:
            app.orders["2006"].update({"pkg": "60UC", "pubg": "1"})
        now = int(datetime(2026, 12, 21, 12, 0, tzinfo=app.CAIRO_TZ).timestamp())
        self.assertEqual(app.tick_late(now=now), [])

    def test_no_compensation_by_default_and_one_line_when_configured(self):
        app.record_order("2007", "60UC", "1", "tg:705", 55)
        plain = app.late_notice_text("2007")
        self.assertNotIn("هدية", plain)
        app.LATE_COMP_UC = 60
        with_gift = app.late_notice_text("2007")
        self.assertIn("60 شدة هدية", with_gift)
        app.LATE_COMP_UC = 0

    def test_the_rule_can_be_switched_off(self):
        app.record_order("2008", "60UC", "1", "tg:706", 55)
        paid = self.paid_at("2008")
        app.LATE_GUARANTEE = False
        self.assertEqual(app.tick_late(now=paid + 120 * 60), [])
        self.assertEqual(self.texts, [])

    def test_a_send_that_comes_back_empty_is_retried_then_left(self):
        app.record_order("2010", "60UC", "1", "tg:708", 55)
        paid = self.paid_at("2010")
        tries = []

        def silent(key, body):
            tries.append(key)
            return None  # Telegram: the message did not go out

        app.send_text = silent
        for i in range(1, 6):
            app.tick_late(now=paid + (21 + i) * 60)
        self.assertEqual(len(tries), app.LATE_MAX_TRIES)
        # The admin is not told a line went out that never did.
        self.assertEqual([t for chat, t in self.bot.sent if chat == app.ADMIN], [])

    def test_a_failed_send_is_retried_a_few_times_then_left(self):
        app.record_order("2009", "60UC", "1", "tg:707", 55)
        paid = self.paid_at("2009")
        attempts = []

        def boom(key, body):
            attempts.append(key)
            raise RuntimeError("telegram down")

        app.send_text = boom
        for i in range(1, 6):
            app.tick_late(now=paid + (21 + i) * 60)
        self.assertEqual(len(attempts), app.LATE_MAX_TRIES)


class DeployProbe(Base):
    """The /delivery-probe endpoint: the only way to prove the fix on a live
    service while the shop is shut and no real customer can order."""

    def token(self, label=b"delivery-probe"):
        import hashlib
        import hmac
        return hmac.new(app.WA_APP_SECRET.encode(), label, hashlib.sha256).hexdigest()[:32]

    def test_it_needs_the_token(self):
        client = app.app.test_client()
        self.assertEqual(client.get("/delivery-probe").status_code, 403)
        self.assertEqual(client.get("/delivery-probe?k=nope").status_code, 403)

    def test_it_settles_once_and_reaches_the_telegram_chat(self):
        client = app.app.test_client()
        res = client.get("/delivery-probe?k=" + self.token())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        # The key is the customer's chat, not the "tg" the old split produced.
        self.assertEqual(body["key"], "tg:%d" % app.ADMIN)
        self.assertEqual(body["old_key_would_be"], "tg")
        self.assertTrue(body["settled_once"])
        self.assertFalse(body["settled_twice"])
        self.assertTrue(body["confirmation_sent"])
        confirmed = [t for chat, t in self.bot.sent
                     if chat == app.ADMIN and "تم شحن طلبك" in t]
        self.assertEqual(len(confirmed), 1)
        self.assertIn("60UC", confirmed[0])
        # Nothing is left behind for the panel to keep.
        self.assertNotIn(body["order"], app.orders)


class WholeFlow(Base):
    def test_a_telegram_order_is_confirmed_with_its_own_facts(self):
        s = {"pkg": "660UC", "pubg": "5123456789", "name": "Sameh"}
        app.finish_order("tg:900", s, "01000000000", "Sameh")
        order_id = s["order_id"]
        created = [t for chat, t in self.bot.sent if chat == 900]
        # Telegram keeps its two order-received messages (a buttoned one and a
        # plain one), and neither carries the number: the customer first sees it
        # on the confirmation below.
        plain = [t for key, t in self.texts if key == "tg:900"]
        self.assertEqual(len(created) + len(plain), 2)
        self.assertFalse(any(order_id in t for t in created + plain))

        app.all_cb(fake_callback("wa:ok:%s:tg" % order_id))
        confirmed = [t for chat, t in self.bot.sent if chat == 900][-1]
        self.assertIn(order_id, confirmed)
        self.assertIn("660UC", confirmed)
        self.assertIn("5123456789", confirmed)
        self.assertEqual(app.order_status(order_id), "ok")

        # And the same press again changes nothing for the customer.
        app.all_cb(fake_callback("wa:ok:%s:tg" % order_id))
        self.assertEqual(len([t for chat, t in self.bot.sent if chat == 900]), len(created) + 1)


class OpenMinutes(unittest.TestCase):
    def ts(self, y, mo, d, h, mi):
        return datetime(y, mo, d, h, mi, tzinfo=app.CAIRO_TZ).timestamp()

    def test_counts_only_open_time(self):
        start = self.ts(2026, 12, 21, 22, 55)
        end = self.ts(2026, 12, 22, 9, 15)
        self.assertEqual(app.open_minutes_between(start, end), 20)

    def test_a_normal_daytime_window(self):
        self.assertEqual(
            app.open_minutes_between(self.ts(2026, 12, 21, 10, 0), self.ts(2026, 12, 21, 10, 30)),
            30)

    def test_closed_hours_do_not_count(self):
        self.assertEqual(
            app.open_minutes_between(self.ts(2026, 12, 21, 23, 5), self.ts(2026, 12, 21, 23, 55)),
            0)
        self.assertEqual(
            app.open_minutes_between(self.ts(2026, 12, 21, 3, 0), self.ts(2026, 12, 21, 8, 59)),
            0)


class StateBudget(unittest.TestCase):
    def test_the_panel_still_fits_with_the_new_order_fields(self):
        app.orders.clear()
        base = 1001
        for i in range(app.ORDERS_PERSIST_MAX):
            oid = str(base + i)
            app.record_order(oid, "1800UC", "5123456789012", "tg:1234567890", 1425)
            with app.orders_lock:
                app.orders[oid]["late"] = int(time.time())
        payload = app.state_payload(0)
        carrier = app.carrier_encode(app.pack_state(payload))
        # The face line is short; the whole panel message must stay under the cap.
        self.assertLess(len(carrier) + 40, app.PANEL_MAX)
        self.assertIn("k", list(payload["orders"].values())[0])
        self.assertIn("pa", list(payload["orders"].values())[0])
        app.orders.clear()


if __name__ == "__main__":
    unittest.main()
