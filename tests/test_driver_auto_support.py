"""Automatic driver support replies (owner order 2026-12-22).
PIN gate unchanged: owner endpoints still require owner session."""
import os, sys, tempfile, unittest
_tmp = tempfile.mkdtemp(prefix="noel-driver-auto-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "driver-auto-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as m

class Case(unittest.TestCase):
    def setUp(self):
        with m.app.app_context():
            m.db.drop_all(); m.db.create_all()
            d = m.Driver(name="Muhammad a ahmed", phone="+15550001111",
                         email="m@test.com", car_model="Cadillac CT6",
                         car_colour="Black", plate="AA11111",
                         token="tok-auto", available=True)
            m.db.session.add(d); m.db.session.commit(); self.did = d.id
        self.c = m.app.test_client()
        self.h = {"X-Driver-Token": "tok-auto"}
    def test_online_no_job_auto_reply(self):
        r = self.c.post("/api/drivers/me/support", headers=self.h, json={
            "category": "general",
            "message": "Hi it's been two days I am online but I didn't get any job yet. can you check am i online or not"})
        self.assertEqual(r.status_code, 201)
        t = r.get_json()["ticket"]
        self.assertEqual(t["status"], "replied")
        self.assertIn("you are online and active", t["reply_text"])
        self.assertIn("Muhammad", t["reply_text"])
    def test_existing_open_ticket_backfilled_on_list(self):
        with m.app.app_context():
            m.db.session.add(m.DriverSupportTicket(
                driver_id=self.did, driver_name="Muhammad a ahmed",
                category="general", status="open",
                message="I am online, no job yet"))
            m.db.session.commit()
        t = self.c.get("/api/drivers/me/support", headers=self.h).get_json()["tickets"][0]
        self.assertTrue(t["reply_text"])
        self.assertEqual(t["status"], "replied")
    def test_tlc_base_no_status_answer(self):
        r = self.c.post("/api/drivers/me/support", headers=self.h, json={
            "message": "Is your base registered with tlc?"})
        self.assertIn("cannot confirm base", r.get_json()["ticket"]["reply_text"])
    def test_owner_pin_still_required(self):
        self.assertEqual(self.c.get("/api/owner/driver-support").status_code, 401)
        self.assertEqual(self.c.get("/api/owner/notifications").status_code, 401)
    def _reply(self, message):
        r = self.c.post("/api/drivers/me/support", headers=self.h,
                        json={"message": message})
        self.assertEqual(r.status_code, 201)
        return r.get_json()["ticket"]["reply_text"]
    def test_not_receiving_jobs_specific(self):
        reply = self._reply("Hi why still not receiving jobs")
        self.assertIn("no booking has come in for your area", reply)
        self.assertNotIn("passed to the team", reply)
    def test_each_question_own_answer(self):
        cases = [
            ("When will I get paid?", "14 days"),
            ("My license document was rejected", "clear photo"),
            ("Passenger is not here, I am waiting at pickup", "60 minutes"),
            ("I need to change my car", "new car's year"),
            ("How much can I make per week?", "$2,500 per week"),
            ("Notifications are not coming", "notifications are turned on"),
            ("Hello", "How can I help you"),
        ]
        replies = set()
        for message, expect in cases:
            reply = self._reply(message)
            self.assertIn(expect, reply, message)
            replies.add(reply)
        self.assertEqual(len(replies), len(cases))
    def test_old_generic_reply_refreshed_and_order(self):
        with m.app.app_context():
            m.db.session.add(m.DriverSupportTicket(
                driver_id=self.did, driver_name="Muhammad a ahmed",
                category="general", status="replied",
                message="Hi why still not receiving jobs",
                reply_text=("Hello Muhammad, thank you for writing. "
                            "Your message has been received and passed "
                            "to the team, who will reply here. Please "
                            "keep the app notifications turned on.\n"
                            "— Noel Chauffer Support")))
            m.db.session.commit()
        self._reply("When will I get paid?")
        tickets = self.c.get("/api/drivers/me/support",
                             headers=self.h).get_json()["tickets"]
        self.assertIn("no booking has come in for your area",
                      tickets[0]["reply_text"])
        # Chat order: oldest top, newest bottom.
        self.assertEqual([t["message"] for t in tickets],
                         ["Hi why still not receiving jobs",
                          "When will I get paid?"])
    def test_emergency_stays_open(self):
        r = self.c.post("/api/drivers/me/emergency", headers=self.h,
                        json={"message": "accident"})
        t = r.get_json()["ticket"]
        self.assertEqual(t["status"], "open")
        self.assertIn("911", t["reply_text"])
if __name__ == "__main__":
    unittest.main()
