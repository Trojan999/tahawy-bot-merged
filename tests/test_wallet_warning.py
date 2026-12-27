"""The wallet line on the bot's order card.

Run from the repo root:  python3 -m unittest discover -s tests -v

The card he ships from is this one, so this is where the warning matters most.
One short line, and only when it earns its place: a buyer with no delivered
order here, or an order of 500 EGP and more. Evidence missing warns; it never
stays silent. An order already decided carries no line at all.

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
os.chdir(tempfile.mkdtemp(prefix="tahawy-wallet-test-"))

os.environ["BOT_TOKEN"] = "123456:test-token"
os.environ["POLL_TELEGRAM"] = "0"
os.environ["WA_REMINDERS"] = "0"
os.environ["WA_QUIET_ALERT"] = "0"
os.environ["LATE_GUARANTEE"] = "0"
os.environ["APP_SECRET"] = "probe-test-secret"

import app  # noqa: E402

WARN = "🚨 "
LINE_TAIL = "متضغطش «تم الشحن» قبل ما تشوف الفلوس في المحفظة"


class Base(unittest.TestCase):
    def setUp(self):
        app.orders.clear()
        app.customers.clear()
        app._issued_ids.clear()
        self._saves = []
        self._orig_save = app.customers_save
        app.customers_save = lambda: self._saves.append(1) or True

    def tearDown(self):
        app.customers_save = self._orig_save
        app.orders.clear()
        app.customers.clear()


class TheConditions(Base):
    def test_a_first_time_buyer_on_a_small_order_is_warned(self):
        line = app.wallet_warning("tg:9253405832", "52325077169", 40)
        self.assertEqual(line, WARN + "أول طلب للعميل ده — " + LINE_TAIL)

    def test_a_large_order_is_warned(self):
        app.orders["1001"] = {"status": "ok", "key": "tg:9253405832",
                              "pubg": "52325077169", "delivered_at": 1}
        line = app.wallet_warning("tg:9253405832", "52325077169", app.BIG_ORDER_EGP)
        self.assertEqual(line, WARN + "طلب كبير — " + LINE_TAIL)

    def test_both_reasons_are_said_in_one_line(self):
        line = app.wallet_warning("tg:9253405832", "52325077169", 1425)
        self.assertEqual(line, WARN + "أول طلب للعميل ده وطلب كبير — " + LINE_TAIL)

    def test_a_known_buyer_on_a_small_order_gets_no_line(self):
        app.orders["1001"] = {"status": "ok", "key": "tg:9253405832",
                              "pubg": "52325077169", "delivered_at": 1}
        self.assertEqual(app.wallet_warning("tg:9253405832", "52325077169", 55), "")

    def test_a_known_buyer_is_recognised_by_the_player_id_too(self):
        app.orders["1001"] = {"status": "ok", "key": "wa:other",
                              "pubg": "52325077169", "delivered_at": 1}
        self.assertEqual(app.wallet_warning("tg:9253405832", "52325077169", 40), "")

    def test_an_order_that_was_only_rejected_is_not_evidence(self):
        app.orders["1001"] = {"status": "no", "key": "tg:9253405832",
                              "pubg": "52325077169"}
        self.assertTrue(app.wallet_warning("tg:9253405832", "52325077169", 40))

    def test_an_order_still_open_is_not_evidence(self):
        app.orders["1001"] = {"status": "open", "key": "tg:9253405832",
                              "pubg": "52325077169"}
        self.assertTrue(app.wallet_warning("tg:9253405832", "52325077169", 40))

    def test_the_order_itself_never_counts_as_history(self):
        app.orders["1002"] = {"status": "ok", "key": "tg:9253405832",
                              "pubg": "52325077169", "delivered_at": 1}
        line = app.wallet_warning("tg:9253405832", "52325077169", 40, order_id="1002")
        self.assertEqual(line, WARN + "أول طلب للعميل ده — " + LINE_TAIL)

    def test_the_delivered_count_in_the_directory_counts(self):
        app.customers["tg:9253405832"] = {"n": 2, "d": 1}
        self.assertEqual(app.wallet_warning("tg:9253405832", "52325077169", 40), "")

    def test_an_unreadable_price_warns(self):
        app.customers["tg:9253405832"] = {"n": 2, "d": 1}
        self.assertTrue(app.wallet_warning("tg:9253405832", "52325077169", "غير معروف"))

    def test_a_decided_order_carries_no_line(self):
        self.assertEqual(app.wallet_warning("tg:9253405832", "1", 40, status="ok"), "")
        self.assertEqual(app.wallet_warning("tg:9253405832", "1", 40, status="no"), "")


class TheEvidence(Base):
    def test_shipping_an_order_counts_it_once(self):
        app.record_order("1010", "30UC", "52325077169", "tg:9253405832", 40)
        self.assertTrue(app.mark_delivered("1010"))
        self.assertFalse(app.mark_delivered("1010"))
        self.assertEqual(app.customers_get("tg:9253405832").get("d"), 1)
        # and the next order from the same buyer is no longer a first order
        self.assertEqual(app.wallet_warning("tg:9253405832", "52325077169", 40), "")

    def test_the_count_survives_a_restart(self):
        # the directory is the record that survives: a fresh process reads it back
        payload = {"v": 1, "n": 5, "c": {"tg:9253405832": {"n": 2, "d": 2}}}
        app.customers.clear()
        self.assertTrue(app.customers_apply(payload))
        self.assertEqual(app.wallet_warning("tg:9253405832", "52325077169", 40), "")


class TheCard(Base):
    def test_the_line_sits_under_the_head_line(self):
        app.customers.clear()
        text = app.card_text_from_record("1010", {"key": "tg:9253405832",
                                                  "pubg": "52325077169",
                                                  "pkg": "30UC", "amount": 40,
                                                  "status": "open"})
        lines = text.split("\n")
        self.assertTrue(lines[0].startswith("🆕 طلب جديد"))
        self.assertTrue(lines[1].startswith("🚨 "))
        self.assertIn(LINE_TAIL, lines[1])

    def test_a_delivered_card_rebuilt_carries_no_line(self):
        app.customers["tg:9253405832"] = {"n": 2, "d": 1}
        text = app.card_text_from_record("1010", {"key": "tg:9253405832",
                                                  "pubg": "52325077169",
                                                  "pkg": "30UC", "amount": 40,
                                                  "status": "ok"})
        self.assertNotIn("🚨", text)


class FakeBot:
    """Stands in for the Telegram client: keeps the text of every send."""

    def __init__(self):
        self.messages = []

    def send_message(self, chat_id, text, **kwargs):
        self.messages.append(text)
        return SimpleNamespace(message_id=900 + len(self.messages),
                               reply_markup=kwargs.get("reply_markup"))

    def send_photo(self, chat_id, photo, caption=None, **kwargs):
        self.messages.append(caption or "")
        return SimpleNamespace(message_id=900 + len(self.messages),
                               reply_markup=kwargs.get("reply_markup"))

    def edit_message_reply_markup(self, *a, **k):
        return True

    def answer_callback_query(self, *a, **k):
        return None

    def send_document(self, *a, **k):
        return None


class TheRealCard(Base):
    """The card the order flow actually posts, not a hand-built string."""

    def setUp(self):
        super().setUp()
        self.bot = FakeBot()
        self._orig = {
            "bot": app.bot,
            "send_buttons": app.send_buttons,
            "send_text": app.send_text,
            "customers_remember": app.customers_remember,
            "save_state_now": app.save_state_now,
        }
        app.bot = self.bot
        app.send_buttons = lambda *a, **k: SimpleNamespace(message_id=1)
        app.send_text = lambda *a, **k: SimpleNamespace(message_id=2)
        app.customers_remember = lambda *a, **k: True
        app.save_state_now = lambda *a, **k: True

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(app, name, value)
        super().tearDown()

    def order(self, pkg, pubg, wa_id="tg:9253405832"):
        session = {"pkg": pkg, "pubg": pubg, "proof": b"\xff\xd8\xff",
                   "proof_type": "image/jpeg", "id_confirmed": True,
                   "pending_name": "ProGamer", "name": "Sameh",
                   "ocr_amount": app.PRICE.get(pkg), "ocr_package": pkg}
        app.finish_order(wa_id, session, "01210111960")
        return self.bot.messages[-1]

    def test_a_first_order_carries_the_line_under_the_head(self):
        lines = self.order("30UC", "52325077169").split("\n")
        self.assertTrue(lines[0].startswith("🆕 طلب جديد"))
        self.assertEqual(lines[1], WARN + "أول طلب للعميل ده — " + LINE_TAIL)

    def test_a_large_first_order_says_both_reasons(self):
        lines = self.order("660UC", "52325077169").split("\n")
        self.assertEqual(lines[1], WARN + "أول طلب للعميل ده وطلب كبير — " + LINE_TAIL)

    def test_a_returning_buyer_gets_a_clean_card(self):
        self.order("30UC", "52325077169")
        for oid in list(app.orders):
            app.mark_delivered(oid)
        lines = self.order("30UC", "52325077169").split("\n")
        self.assertEqual(lines[0], "🆕 طلب جديد (تيليجرام)")
        self.assertTrue(lines[1].startswith("💳 الدفع"))

    def test_health_proves_the_rule_is_live(self):
        self.assertEqual(app.wallet_warning_check(),
                         "on (" + str(app.BIG_ORDER_EGP) + " EGP and up, or a first order)")
        # and it leaves no trace behind: the made-up customer is removed again
        self.assertIsNone(app.customers_get("health:check"))


    def test_the_card_stays_inside_the_caption_limit(self):
        # a caption over 1024 characters is refused by Telegram: the card would
        # not arrive at all, so the longest card is measured, not assumed
        longest = self.order("16680UC", "52325077169")
        self.assertLessEqual(len(longest), 1024)


if __name__ == "__main__":
    unittest.main()
