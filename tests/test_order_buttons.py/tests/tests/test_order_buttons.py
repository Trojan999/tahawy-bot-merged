"""The buttons he ships and rejects an order with.

Run from the repo root:  python3 -m unittest discover -s tests -v

Every order message - the card, a re-posted card, and the repeat reminder -
must arrive with the keyboard on it, and the keyboard must be built from the
order number alone. These tests are the guard: an edit that sends a card or a
reminder without its buttons, or that makes the buttons depend on the customer
being in memory, fails here instead of on a real order.

app.py runs its startup work at import, so the switches are set before it is
imported: no polling, no background loops, no network.
"""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="tahawy-buttons-test-"))

os.environ["BOT_TOKEN"] = "123456:test-token"
os.environ["POLL_TELEGRAM"] = "0"
os.environ["WA_REMINDERS"] = "0"
os.environ["WA_QUIET_ALERT"] = "0"
os.environ["LATE_GUARANTEE"] = "0"
os.environ["APP_SECRET"] = "probe-test-secret"

import app  # noqa: E402


class FakeBot:
    """Stands in for the Telegram client: keeps the kwargs of every send."""

    def __init__(self):
        self.messages = []
        self.copies = []
        self.edits = []

    def send_message(self, chat_id, text, **kwargs):
        self.messages.append({"text": text, "kwargs": kwargs})
        return SimpleNamespace(message_id=100 + len(self.messages),
                               reply_markup=kwargs.get("reply_markup"),
                               reply_to_message=None)

    def send_photo(self, chat_id, photo, caption=None, **kwargs):
        self.messages.append({"text": caption or "", "kwargs": kwargs})
        return SimpleNamespace(message_id=200 + len(self.messages),
                               reply_markup=kwargs.get("reply_markup"))

    def send_document(self, *a, **k):
        return None

    def copy_message(self, chat_id, from_chat_id, message_id, **kwargs):
        self.copies.append({"mid": message_id, "kwargs": kwargs})
        # A copy answers with an id only: no reply_markup to read back.
        return SimpleNamespace(message_id=300 + len(self.copies))

    def edit_message_reply_markup(self, chat_id, message_id, reply_markup=None, **kwargs):
        self.edits.append({"mid": message_id, "reply_markup": reply_markup})
        return True

    def answer_callback_query(self, *a, **k):
        return None


def callbacks(markup):
    if markup is None:
        return []
    return [b.callback_data for row in markup.keyboard for b in row]


class Base(unittest.TestCase):
    def setUp(self):
        app.orders.clear()
        app.wa_cards.clear()
        app.card_msgs.clear()
        self.bot = FakeBot()
        self._orig = {
            "bot": app.bot,
            "send_admin_panel": app.send_admin_panel,
            "forget_card": app.forget_card,
            "repost_next_order": app.repost_next_order,
            "send_text": app.send_text,
            "get_closure_status": app.get_closure_status,
        }
        app.bot = self.bot
        app.send_admin_panel = lambda *a, **k: True
        app.forget_card = lambda *a, **k: None
        app.repost_next_order = lambda *a, **k: None
        app.send_text = lambda key, body: SimpleNamespace(message_id=1)
        app.get_closure_status = lambda: (False, None, None, None)

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(app, name, value)


class TheKeyboard(Base):
    def test_it_needs_only_the_order_number(self):
        # The bug: no contact, no buttons. The order number is enough now.
        data = callbacks(app.order_card_markup("1010"))
        self.assertTrue(any(d.startswith("wa:ok:") for d in data))
        self.assertTrue(any(d.startswith("wa:no:") for d in data))
        self.assertTrue(any(d.startswith("wa:seen:") for d in data))

    def test_every_button_fits_telegram_limit(self):
        for d in callbacks(app.order_card_markup("999999")):
            self.assertLessEqual(len(str(d).encode()), 64, d)

    def test_health_says_the_buttons_are_there(self):
        self.assertEqual(app.order_buttons_check(), "ok")


class TheCard(Base):
    def test_a_card_with_no_contact_in_memory_still_has_buttons(self):
        sent = app.notify_admin("🆕 طلب جديد\n🆔 رقم الطلب: 1010", None, order_id="1010")
        self.assertIsNotNone(sent)
        self.assertIsNotNone(self.bot.messages[-1]["kwargs"].get("reply_markup"))

    def test_a_keyboard_that_did_not_land_is_put_back(self):
        # Telegram took the send but the message came back bare.
        bare = SimpleNamespace(message_id=55, reply_markup=None)
        self.assertTrue(app.ensure_order_buttons(bare, app.order_card_markup("1010"), "1010"))
        self.assertEqual(self.bot.edits[-1]["mid"], 55)
        self.assertIsNotNone(self.bot.edits[-1]["reply_markup"])

    def test_a_reposted_card_is_given_its_keyboard(self):
        app.record_order("1010", "30UC", "52325077169", "tg:9253405832", 40)
        app.remember_card("1010", "🆕 طلب جديد (تيليجرام)\n🆔 رقم الطلب: 1010",
                          wa_id="tg:9253405832")
        app.remember_card_msg("1010", 3112)
        app.repost_card("1010", "🔁 اللي عليه الدور دلوقتي: 1010", wa_id=None)
        self.assertTrue(self.bot.copies, "the card should be copied from the original")
        self.assertEqual(self.bot.copies[-1]["mid"], 3112)
        self.assertIsNotNone(self.bot.copies[-1]["kwargs"].get("reply_markup"))
        # and the copy's own message gets the keyboard too, since a copy's
        # markup cannot be read back
        self.assertTrue(any(e["mid"] == 301 for e in self.bot.edits))


class TheReminder(Base):
    def test_the_reminder_carries_the_buttons(self):
        app.record_order("1010", "30UC", "52325077169", "tg:9253405832", 40)
        app.remember_card_msg("1010", 3112)
        app.send_queue_nudge("1010", {"since": 0, "sent": 0}, 1)
        self.assertTrue(self.bot.messages, "the reminder should be sent")
        markup = self.bot.messages[-1]["kwargs"].get("reply_markup")
        self.assertIsNotNone(markup, "the reminder went out without buttons")
        data = callbacks(markup)
        self.assertTrue(any(d.startswith("wa:ok:") for d in data))
        self.assertTrue(any(d.startswith("wa:no:") for d in data))

    def test_a_reminder_with_no_card_to_reply_to_still_has_buttons(self):
        app.record_order("1010", "30UC", "52325077169", "tg:9253405832", 40)
        app.send_queue_nudge("1010", {"since": 0, "sent": 0}, 1)
        markup = self.bot.messages[-1]["kwargs"].get("reply_markup")
        self.assertIsNotNone(markup)


class ThePress(Base):
    def test_a_press_on_the_new_short_button_settles_the_order(self):
        app.record_order("1010", "30UC", "52325077169", "tg:9253405832", 40)
        cb = SimpleNamespace(id="cb", data="wa:ok:1010",
                             from_user=SimpleNamespace(id=app.ADMIN, first_name="Admin"),
                             message=SimpleNamespace(chat=SimpleNamespace(id=app.ADMIN),
                                                     message_id=3119))
        app.all_cb(cb)
        self.assertEqual(app.order_status("1010"), "ok")

    def test_seen_stops_the_nudges_and_keeps_his_buttons(self):
        app.record_order("1010", "30UC", "52325077169", "tg:9253405832", 40)
        app.register_pending_order("1010", "tg:9253405832")
        cb = SimpleNamespace(id="cb", data="wa:seen:1010",
                             from_user=SimpleNamespace(id=app.ADMIN, first_name="Admin"),
                             message=SimpleNamespace(chat=SimpleNamespace(id=app.ADMIN),
                                                     message_id=3119))
        app.all_cb(cb)
        self.assertNotIn("1010", [str(k) for k in app.pending_orders])
        self.assertEqual(self.bot.edits, [], "seen must not strip the card's buttons")
        self.assertEqual(app.order_status("1010"), "open")


if __name__ == "__main__":
    unittest.main()
