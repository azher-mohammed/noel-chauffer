"""Talk to Support widget (owner order 2026-12-22): customer +
driver support in place of the old Chat with us / Call buttons.
No phone number shown, no rates quoted to customers, driver
earnings wording exact, urgent messages flagged for owner Alerts.
"""
import os
import sys
import tempfile
import unittest

_tmpdir = tempfile.mkdtemp(prefix="noel-talksupport-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "test.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "talksupport-secret-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return fh.read()


class TalkToSupportCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()

    def ask(self, text, audience):
        resp = self.client.post("/api/support-chat",
                                json={"text": text, "audience": audience})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        return resp.get_json()

    def test_homepage_button_and_no_old_buttons_or_phone(self):
        html = read("static/index.html")
        self.assertIn("Talk to Support", html)
        self.assertIn('id="front-desk-fab"', html)
        self.assertIn('data-audience="customer"', html)
        self.assertIn('data-audience="driver"', html)
        self.assertNotIn("Chat with us", html)
        self.assertNotIn("call-fab", html)
        self.assertNotIn("740", html)
        self.assertNotIn("tel:", html)

    def test_customer_answers_no_rates(self):
        j = self.ask("What is the cancellation rule?", "customer")
        self.assertEqual(j["audience"], "customer")
        self.assertIn("free more than 1 hour", j["answer"])
        j = self.ask("How much is a ride to JFK?", "customer")
        self.assertIn("single total", j["answer"])
        self.assertNotIn("$", j["answer"])

    def test_driver_answers(self):
        j = self.ask("How much can I earn per week?", "driver")
        self.assertEqual(j["audience"], "driver")
        self.assertIn("You can make $2,500 per week", j["answer"])
        j = self.ask("How do I register as a driver?", "driver")
        self.assertIn("noelchauffer.com/driver", j["answer"])
        self.assertIn("24 hours", j["answer"])
        j = self.ask("When is payout sent?", "driver")
        self.assertIn("14 days", j["answer"])

    def test_driver_tlc_base_question_deflected(self):
        j = self.ask("Is your base registered with TLC?", "driver")
        self.assertIn("support team", j["answer"])
        self.assertNotIn("registered", j["answer"].lower().replace(
            "your question", ""))
        self.assertNotIn("yes", j["answer"].lower())

    def test_urgent_driver_message_flagged_for_owner(self):
        j = self.ask("Urgent: accident on the way to pickup", "driver")
        self.assertIn("passed this to the owner as urgent", j["answer"])
        with app_module.app.app_context():
            msg = app_module.db.session.get(
                app_module.SupportMessage, j["message_id"])
            self.assertTrue(msg.flagged)
            self.assertTrue(msg.text.startswith("[Driver]"))


if __name__ == "__main__":
    unittest.main()
