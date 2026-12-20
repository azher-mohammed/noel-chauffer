"""Name, phone and email are required before a booking is created
(owner order 2026-12-19: "Without name booking kyun hori")."""
import os
import sys
import tempfile
import unittest
from unittest import mock

_tmpdir = tempfile.mkdtemp(prefix="noel-booking-contact-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "contact.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "booking-contact-secret"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import geo as geo_module  # noqa: E402
geo_module.distance_miles = lambda p, d, **k: (18.0, (40.6413, -73.7781), (40.7580, -73.9855))
import app as app_module  # noqa: E402


class ContactRequiredCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        patcher = mock.patch.object(app_module, "send_email", mock.MagicMock(return_value="sent"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def payload(self, **over):
        p = {"customer_name": "Test Customer", "phone": "+15550001111",
             "email": "test@example.com", "pickup": "JFK Airport",
             "dropoff": "Times Square, New York", "date": "2030-06-01",
             "time": "12:00", "ride_type": "one_way"}
        p.update(over)
        return p

    def count(self):
        with app_module.app.app_context():
            return app_module.Booking.query.count()

    def test_missing_name_phone_or_email_rejected_no_record(self):
        for field in ("customer_name", "phone", "email"):
            p = self.payload()
            del p[field]
            r = self.client.post("/api/bookings", json=p)
            self.assertEqual(r.status_code, 400, field)
            self.assertIn(field, r.get_json()["error"])
        for field in ("customer_name", "phone", "email"):
            r = self.client.post("/api/bookings", json=self.payload(**{field: "  "}))
            self.assertEqual(r.status_code, 400, field)
        self.assertEqual(self.count(), 0)

    def test_bad_email_rejected(self):
        r = self.client.post("/api/bookings", json=self.payload(email="not-an-email"))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.count(), 0)

    def test_with_contact_booking_created(self):
        r = self.client.post("/api/bookings", json=self.payload())
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertEqual(self.count(), 1)

    def test_hourly_and_round_trip_also_require_contact(self):
        p = self.payload(ride_type="hourly", hours=2)
        del p["dropoff"], p["customer_name"]
        self.assertEqual(self.client.post("/api/bookings", json=p).status_code, 400)
        p = self.payload(ride_type="round_trip", return_date="2030-06-02", return_time="12:00")
        del p["phone"]
        self.assertEqual(self.client.post("/api/bookings", json=p).status_code, 400)
        self.assertEqual(self.count(), 0)


if __name__ == "__main__":
    unittest.main()
