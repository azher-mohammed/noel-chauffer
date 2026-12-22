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
        self.assertNotIn("data-audience", html)  # customer only, no driver option
        self.assertNotIn("Chat with us", html)
        self.assertNotIn("call-fab", html)
        self.assertNotIn("740", html)
        self.assertNotIn("tel:", html)
        # Restyle 2026-12-22: demo look, agent Clara Reed, no AI word.
        self.assertIn("Clara Reed · Noel Chauffer Support", html)
        self.assertIn('id="support-new-chat"', html)
        self.assertIn('id="support-mic"', html)
        self.assertIn('id="support-speaker"', html)
        panel = html[html.index('id="support-chat-panel"'):]
        panel = panel[:panel.index("</div>\n\n<script")]
        self.assertNotIn(" AI", panel)
        js = read("static/js/customer.js")
        self.assertIn("I am Clara Reed from Noel Chauffer Support", js)
        self.assertNotIn("SUPPORT_CHIPS", js)  # plain, no quick pills
        self.assertNotIn("support-chat-chips", html)
        css = read("static/css/customer.css")
        self.assertIn("#support-chat-panel .support-head", css)
        self.assertIn("Plain Clara panel", css)

    def test_customer_answers_no_rates(self):
        j = self.ask("What is the cancellation rule?", "customer")
        self.assertEqual(j["audience"], "customer")
        self.assertIn("free more than 1 hour", j["answer"])
        j = self.ask("How much is a ride to JFK?", "customer")
        self.assertIn("single total", j["answer"])
        self.assertNotIn("$", j["answer"])
        j = self.ask("What services do you offer?", "customer")
        self.assertIn("airport transfers", j["answer"])
        self.assertNotIn("$", j["answer"])
        j = self.ask("When are you open?", "customer")
        self.assertIn("24 hours", j["answer"])
        j = self.ask("I left something in the car", "customer")
        self.assertIn("within 7 days", j["answer"])


    def test_clara_answers_like_a_human(self):
        j = self.ask("How are you?", "customer")
        self.assertIn("I am good, thanks for asking", j["answer"])
        self.assertLess(len(j["answer"]), 120)
        j = self.ask("Hello", "customer")
        self.assertIn("How can I help you today?", j["answer"])
        self.assertLess(len(j["answer"]), 120)
        j = self.ask("I am worried about tomorrow", "customer")
        self.assertIn("I am sorry", j["answer"])
        j = self.ask("Something else entirely", "customer")
        self.assertNotIn("24 hours", j["answer"])
        self.assertLess(len(j["answer"]), 160)
        js = read("static/js/customer.js")
        self.assertIn("I am good, thanks for asking", js)
        self.assertNotIn("reply within 24", js)
        self.assertNotIn("replies within 24", read("app.py"))

    def test_booking_lead_saved_flagged_for_owner(self):
        resp = self.client.post("/api/support-lead", json={
            "name": "Demo Test", "phone": "5165550100",
            "pickup": "JFK Airport", "dropoff": "Times Square",
            "date": "12/25/2026", "time": "5:00 PM",
            "passengers": "2", "bags": "3", "flight": "AA100"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        j = resp.get_json()
        self.assertTrue(j["ok"])
        self.assertTrue(j["flagged"])
        with app_module.app.app_context():
            msg = app_module.db.session.get(
                app_module.SupportMessage, j["message_id"])
            self.assertTrue(msg.flagged)
            self.assertEqual(msg.category, "booking_lead")
            self.assertIn("JFK Airport", msg.text)
            self.assertIn("Times Square", msg.text)
            self.assertIn("AA100", msg.text)
        # Missing details are rejected, nothing saved as a lead.
        resp = self.client.post("/api/support-lead", json={"name": "X"})
        self.assertEqual(resp.status_code, 400)

    def test_human_escalation_flagged(self):
        j = self.ask("I want to talk to a human", "customer")
        with app_module.app.app_context():
            msg = app_module.db.session.get(
                app_module.SupportMessage, j["message_id"])
            self.assertTrue(msg.flagged)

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


class ClaraCompleteFrontDeskCase(TalkToSupportCase):
    def make_booking(self):
        resp = self.client.post("/api/bookings", json={
            "pickup": "JFK Airport", "dropoff": "Times Square, New York",
            "date": "2027-01-15", "time": "17:00", "ride_type": "one_way",
            "customer_name": "Demo Test", "phone": "5165550100",
            "email": "demo@example.com", "passengers": 2,
            "flight_number": "AA100"})
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True)[:300])
        return resp.get_json()["booking"]

    def test_clara_booking_created_with_nc_and_total(self):
        b = self.make_booking()
        self.assertTrue(b["booking_code"].startswith("NC-"))
        self.assertEqual(b["status"], "awaiting_payment")
        self.assertGreater(b["total"], 0)

    def test_cancel_by_nc_and_phone(self):
        b = self.make_booking()
        resp = self.client.post("/api/support-action", json={
            "action": "cancel", "booking_code": b["booking_code"],
            "phone": "9995550100"})
        self.assertEqual(resp.status_code, 403)
        resp = self.client.post("/api/support-action", json={
            "action": "cancel", "booking_code": b["booking_code"],
            "phone": "+1 516-555-0100"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        j = resp.get_json()
        self.assertEqual(j["status"], "cancelled")
        self.assertIn("cancelled", j["answer"])
        self.assertIn("nothing to refund", j["answer"])

    def test_change_time_by_nc_and_phone(self):
        b = self.make_booking()
        resp = self.client.post("/api/support-action", json={
            "action": "change", "booking_code": b["booking_code"],
            "phone": "5165550100", "time": "6:00 PM", "date": "01/16/2027"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        j = resp.get_json()
        self.assertIn("updated", j["answer"])
        self.assertIn("01/16/2027", j["answer"])
        self.assertIn("6:00 PM", j["answer"])

    def test_driver_details_only_when_real(self):
        b = self.make_booking()
        j = self.ask(f"Where is my driver? {b['booking_code']}", "customer")
        self.assertIn("assigned right after payment", j["answer"])
        # Assign a real (test) driver row and accept.
        with app_module.app.app_context():
            driver = app_module.Driver(
                name="Test Driver", phone="5165550199",
                email="driver@example.com", token="test-token-123", car_model="Mercedes E-Class",
                car_colour="Black", car_year="2024", plate="TEST123")
            app_module.db.session.add(driver)
            app_module.db.session.flush()
            booking = app_module.db.session.get(app_module.Booking, b["id"])
            booking.accepted_driver_id = driver.id
            booking.status = "en_route"
            app_module.db.session.commit()
        j = self.ask(f"What is the status of {b['booking_code']}?", "customer")
        self.assertIn("Test", j["answer"])
        self.assertIn("Mercedes E-Class", j["answer"])
        self.assertIn("TEST123", j["answer"])
        self.assertNotIn("Driver,", j["answer"])  # first name only

    def test_intent_reset_in_js(self):
        js = read("static/js/customer.js")
        self.assertIn("detectIntent", js)
        self.assertIn("New intent wins", js)
        self.assertIn('fetch("/api/bookings"', js)
        self.assertIn("/api/support-action", js)
        self.assertIn("showClassStep(b, d.phone)", js)
