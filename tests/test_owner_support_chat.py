"""Owner chat threads (owner order 2026-12-23): Clara answers
first, owner opens thread and replies, customer/driver see it."""
import os, sys, tempfile, unittest
_tmp = tempfile.mkdtemp(prefix="noel-owner-chat-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "owner-chat-secret"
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
                         available=True)
            d.token = "tok-chat"
            m.db.session.add(d); m.db.session.commit(); self.did = d.id
        self.c = m.app.test_client()
        self.owner = m.app.test_client()
        r = self.owner.post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(r.status_code, 200)

    def test_customer_thread_clara_first_owner_reply(self):
        r = self.c.post("/api/support-chat", json={
            "text": "Hru", "audience": "customer"})
        self.assertEqual(r.status_code, 200)
        key = r.get_json()["thread_key"]
        self.assertTrue(key.startswith("c-"))
        threads = self.owner.get("/api/owner/support-threads").get_json()["threads"]
        t = [x for x in threads if x["thread_key"] == key][0]
        self.assertEqual([x["sender"] for x in t["messages"]],
                         ["customer", "clara"])
        r = self.owner.post(
            f"/api/owner/support-threads/{key}/reply",
            json={"text": "Hello, this is the owner. How can I help?"})
        self.assertEqual(r.status_code, 200)
        msgs = self.c.get(f"/api/support-chat/thread/{key}").get_json()["messages"]
        self.assertEqual(msgs[-1]["sender"], "owner")
        self.assertIn("owner", msgs[-1]["text"])

    def test_driver_thread_and_owner_reply(self):
        with m.app.app_context():
            m.db.session.add(m.DriverSupportTicket(
                driver_id=self.did, driver_name="Muhammad a ahmed",
                category="general", status="open",
                message="I am online, no job yet"))
            m.db.session.commit()
        threads = self.owner.get("/api/owner/support-threads").get_json()["threads"]
        t = [x for x in threads if x["thread_key"] == f"d-{self.did}"][0]
        self.assertEqual(t["audience"], "driver")
        self.assertEqual(t["messages"][0]["sender"], "driver")
        self.assertEqual(t["messages"][1]["sender"], "clara")
        self.assertIn("online and active", t["messages"][1]["text"])
        r = self.owner.post(
            f"/api/owner/support-threads/d-{self.did}/reply",
            json={"text": "Muhammad, I checked personally — you are active."})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["thread"]["messages"][-1]["sender"],
                         "owner")

    def test_owner_threads_require_pin(self):
        self.assertEqual(
            self.c.get("/api/owner/support-threads").status_code, 401)

if __name__ == "__main__":
    unittest.main()
