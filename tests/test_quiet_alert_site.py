"""The quiet alert must not fire while the shop is taking site orders.

Run from the repo root:  python3 -m unittest discover -s tests -v

The alert exists for one thing: the WhatsApp line going deaf. A site order is
the shop working, so it counts as activity. The site is only asked when the
alert is about to fire, and a site that cannot be reached never silences the
alert - a check that fails must not swallow the warning it was meant to make
sharper.

app.py runs its startup work at import, so the switches are set before it is
imported: no polling, no background loops, no network.
"""

import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="tahawy-quiet-test-"))

os.environ["BOT_TOKEN"] = "123456:test-token"
os.environ["POLL_TELEGRAM"] = "0"
os.environ["WA_REMINDERS"] = "0"
os.environ["WA_QUIET_ALERT"] = "0"
os.environ["LATE_GUARANTEE"] = "0"
os.environ["APP_SECRET"] = "probe-test-secret"

import app  # noqa: E402


class FakeBot:
    def __init__(self):
        self.messages = []

    def send_message(self, chat_id, text, **kwargs):
        self.messages.append(text)
        return SimpleNamespace(message_id=100 + len(self.messages))


class Base(unittest.TestCase):
    def setUp(self):
        self.bot = FakeBot()
        self._orig = {
            "bot": app.bot,
            "get_closure_status": app.get_closure_status,
            "site_order_activity_since": app.site_order_activity_since,
            "state": dict(app.state),
        }
        app.bot = self.bot
        app.get_closure_status = lambda: (False, None, None, None)
        app.state["bot_enabled"] = True
        app.state["auto_mode"] = True
        app.state["maintenance_until"] = None
        # three hours and five minutes of quiet, nothing alerted yet
        with app.quiet_lock:
            app.quiet_state["last_activity"] = time.time() - (3 * 3600 + 300)
            app.quiet_state["alerted"] = False

    def tearDown(self):
        for name in ("bot", "get_closure_status", "site_order_activity_since"):
            setattr(app, name, self._orig[name])
        app.state.clear()
        app.state.update(self._orig["state"])
        with app.quiet_lock:
            app.quiet_state["alerted"] = False


class TheQuietAlert(Base):
    def test_it_still_fires_when_nothing_came_in_anywhere(self):
        app.site_order_activity_since = lambda ts: False
        self.assertTrue(app.quiet_alert_tick())
        self.assertEqual(len(self.bot.messages), 1)
        self.assertIn("مفيش أوردر جديد", self.bot.messages[0])

    def test_a_site_order_holds_the_alert_and_resets_the_stretch(self):
        app.site_order_activity_since = lambda ts: True
        self.assertFalse(app.quiet_alert_tick())
        self.assertEqual(self.bot.messages, [], "the alert must not go out")
        idle = time.time() - app.quiet_state["last_activity"]
        self.assertLess(idle, 60, "the quiet stretch starts again from the order")

    def test_a_site_that_cannot_be_read_does_not_silence_the_alert(self):
        app.site_order_activity_since = lambda ts: None
        self.assertTrue(app.quiet_alert_tick())
        self.assertEqual(len(self.bot.messages), 1)

    def test_it_is_still_one_message_per_quiet_stretch(self):
        app.site_order_activity_since = lambda ts: False
        self.assertTrue(app.quiet_alert_tick())
        self.assertFalse(app.quiet_alert_tick())
        self.assertEqual(len(self.bot.messages), 1)

    def test_a_held_alert_can_fire_again_after_a_new_quiet_stretch(self):
        app.site_order_activity_since = lambda ts: True
        self.assertFalse(app.quiet_alert_tick())
        with app.quiet_lock:
            app.quiet_state["last_activity"] = time.time() - (3 * 3600 + 300)
        app.site_order_activity_since = lambda ts: False
        self.assertTrue(app.quiet_alert_tick())
        self.assertEqual(len(self.bot.messages), 1)

    def test_the_wording_is_unchanged(self):
        self.assertEqual(
            app.quiet_alert_text(5),
            "⏰ مفيش أوردر جديد من 5 ساعات\n"
            "المتجر فاتح والبوت شغال، يعني ده مش وقت مقفول.\n"
            "يبقى محتاج تتأكد إن رسايل الواتساب واصلة.")


class TheSiteCheck(Base):
    def test_no_site_configured_means_no_check(self):
        orig = (app.ORDER_API, app.ORDER_TOKEN)
        app.ORDER_API, app.ORDER_TOKEN = "", ""
        try:
            self.assertIsNone(app.site_order_activity_since(time.time() - 60))
        finally:
            app.ORDER_API, app.ORDER_TOKEN = orig

    def test_an_order_after_the_last_activity_counts(self):
        now = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 30))
        # the same parsing the site check uses, without the network
        self.assertTrue(app._site_orders_have_newer([{"createdAt": stamp}], now - 600))
        self.assertFalse(app._site_orders_have_newer([{"createdAt": stamp}], now))


if __name__ == "__main__":
    unittest.main()
