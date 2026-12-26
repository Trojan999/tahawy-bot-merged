"""The admin panel's layout, as Sameh drew it.

Run from the repo root:  python3 -m unittest discover -s tests -v

Telegram lays a keyboard row out in the order the buttons are added, so the
button that must appear on the LEFT has to be added first. These tests pin the
row order and the left/right order so a later edit cannot quietly swap them.
"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="tahawy-panel-test-"))

os.environ["BOT_TOKEN"] = "123456:test-token"
os.environ["POLL_TELEGRAM"] = "0"
os.environ["WA_REMINDERS"] = "0"
os.environ["WA_QUIET_ALERT"] = "0"
os.environ["LATE_GUARANTEE"] = "0"
os.environ["APP_SECRET"] = "probe-test-secret"

import app  # noqa: E402


class PanelLayout(unittest.TestCase):
    def setUp(self):
        # a plain, open, automatic day: no prayer row, no maintenance row logic
        self._orig = {"get_closure_status": app.get_closure_status}
        app.get_closure_status = lambda: (False, None, None, None)
        app.state["auto_mode"] = True
        app.state["bot_enabled"] = True
        app.state["maintenance_until"] = None

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(app, name, value)

    def rows(self):
        m = app.admin_panel_markup()
        return [[(b.text, b.callback_data) for b in row] for row in m.keyboard]

    def test_row_one_is_the_store_announcement_on_its_own(self):
        rows = self.rows()
        self.assertEqual(len(rows[0]), 1)
        self.assertEqual(rows[0][0][1], "adm_status")
        self.assertEqual(rows[0][0][0], app.panel_face_line())

    def test_automatic_mode_on_the_left_off_on_the_right(self):
        rows = self.rows()
        self.assertEqual([cb for _, cb in rows[1]], ["adm_auto_on", "adm_auto_off"])
        self.assertIn("تفعيل", rows[1][0][0])
        self.assertIn("إيقاف", rows[1][1][0])

    def test_bot_state_on_the_left_stop_on_the_right(self):
        rows = self.rows()
        self.assertEqual([cb for _, cb in rows[2]], ["adm_bot_state", "adm_bot_off"])
        self.assertTrue(rows[2][0][0].startswith("⚪"))
        self.assertEqual(rows[2][1][0], "🔴 إيقاف وضع البوت")

    def test_the_stop_has_its_own_row_as_he_asked(self):
        rows = self.rows()
        self.assertEqual([cb for _, cb in rows[3]], ["adm_bot_off"])
        self.assertEqual(rows[3][0][0], "🔴 إيقاف وضع البوت")

    def test_maintenance_is_still_there(self):
        cbs = [cb for row in self.rows() for _, cb in row]
        self.assertIn("adm_maintenance_20", cbs)

    def test_a_prayer_pause_still_offers_its_skip(self):
        app.get_closure_status = lambda: (True, "prayer", 600, "asr")
        cbs = [cb for row in self.rows() for _, cb in row]
        self.assertIn("adm_skip_prayer", cbs)

    def test_the_panel_text_is_a_heading_not_a_second_status(self):
        text = app._compose_panel("لوحة تحكم البوت", 0)
        self.assertTrue(text.startswith(app.PANEL_HEADER))
        self.assertNotIn("المتجر", text)


if __name__ == "__main__":
    unittest.main()
