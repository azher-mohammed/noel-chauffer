"""Owner delete controls (2026-12-16): chat, driver, documents."""
import os, sys, tempfile, unittest
from decimal import Decimal
_tmpdir = tempfile.mkdtemp(prefix="noel-owner-delete-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "owner-delete-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import geo as geo_module
geo_module.distance_miles = lambda p, d: (18.0, (40.64, -73.78), (40.75, -73.98))
import app as m

class OwnerDeleteCase(unittest.TestCase):
    def setUp(self):
        with m.app.app_context():
            m.db.drop_all(); m.db.create_all()
            d = m.Driver(name="Del Driver", phone="+15550001111",
                         email="del@test.com", car_model="Cadillac CT6",
                         car_colour="Black", plate="DEL1", available=False, token="del-token")
            m.db.session.add(d); m.db.session.flush()
            self.driver_id = d.id
            doc = m.DriverDocument(driver_id=d.id, doc_type="dmv_license",
                                   file=b"x", mime="image/jpeg")
            m.db.session.add(doc); m.db.session.flush()
            self.doc_id = doc.id
            b = m.Booking(customer_name="C", phone="+1555", email="c@t.com",
                          pickup="A", dropoff="B", date="2026-12-20",
                          time="10:00", ride_type="one_way", status="completed",
                          fare_total=Decimal("100"), driver_earnings=Decimal("80"),
                          accepted_driver_id=d.id)
            m.db.session.add(b); m.db.session.flush()
            self.booking_id = b.id
            m.db.session.add(m.ChatMessage(booking_id=b.id, sender="driver", text="hi"))
            m.db.session.commit()
        self.client = m.app.test_client()

    def login(self):
        r = self.client.post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_unauth_and_wrong_pin_delete_nothing(self):
        r = self.client.delete("/api/owner/chat", json={"pin": "9999"})
        self.assertEqual(r.status_code, 401)
        self.login()
        r = self.client.delete("/api/owner/chat", json={"pin": "0000"})
        self.assertEqual(r.status_code, 401)
        with m.app.app_context():
            self.assertEqual(m.ChatMessage.query.count(), 1)

    def test_delete_chat_booking_then_all(self):
        self.login()
        r = self.client.delete(f"/api/owner/chat/{self.booking_id}",
                               json={"pin": "9999"})
        self.assertEqual((r.status_code, r.get_json()["deleted"]), (200, 1))
        r = self.client.delete("/api/owner/chat", json={"pin": "9999"})
        self.assertEqual(r.get_json()["deleted"], 0)

    def test_delete_one_document(self):
        self.login()
        r = self.client.delete(
            f"/api/owner/drivers/{self.driver_id}/documents/{self.doc_id}",
            json={"pin": "9999"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        with m.app.app_context():
            self.assertEqual(m.DriverDocument.query.count(), 0)
            self.assertIsNotNone(m.db.session.get(m.Driver, self.driver_id))

    def test_delete_driver_keeps_booking_snapshot(self):
        self.login()
        r = self.client.delete(f"/api/owner/drivers/{self.driver_id}",
                               json={"pin": "9999"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        with m.app.app_context():
            self.assertIsNone(m.db.session.get(m.Driver, self.driver_id))
            self.assertEqual(m.DriverDocument.query.count(), 0)
            b = m.db.session.get(m.Booking, self.booking_id)
            self.assertIsNotNone(b); self.assertIsNone(b.accepted_driver_id)
            self.assertEqual(m.RemovedDriver.query.count(), 1)

    def test_active_ride_blocks_driver_delete(self):
        with m.app.app_context():
            b = m.db.session.get(m.Booking, self.booking_id)
            b.status = "in_progress"; m.db.session.commit()
        self.login()
        r = self.client.delete(f"/api/owner/drivers/{self.driver_id}",
                               json={"pin": "9999"})
        self.assertEqual(r.status_code, 409)

if __name__ == "__main__":
    unittest.main()
