"""Stale/zero booking id on driver trip calls (owner 2026-12-15).

Screenshot: driver app on "Complete trip" showed "Booking not
found." The app held a stale id while a real active trip existed.
Trip event/chat/location must fall back to the driver's own active
trip; with no active trip they still 404.
"""
import os
import sys
import tempfile
import unittest
from decimal import Decimal

_tmpdir = tempfile.mkdtemp(prefix="noel-stale-id-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "stale-id-secret"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402


class StaleBookingIdCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
            driver = app_module.Driver(
                name="Stale Driver", phone="+15550009999",
                email="stale@test.com", car_model="Tesla Model 3",
                car_colour="White", plate="STALE1", state="New York",
                token="stale-token")
            app_module.db.session.add(driver)
            app_module.db.session.commit()
            self.driver_id = driver.id
            booking = app_module.Booking(
                customer_name="Test Customer", phone="+15550008888",
                email="cust@test.com", pickup="350 5th Ave, New York",
                dropoff="360 5th Ave, New York", date="2030-06-01",
                time="10:00", ride_type="one_way", status="in_progress",
                fare_total=Decimal("10.00"), driver_earnings=Decimal("8.00"),
                accepted_driver_id=driver.id)
            app_module.db.session.add(booking)
            app_module.db.session.commit()
            self.booking_id = booking.id
        self.client = app_module.app.test_client()
        self.headers = {"X-Driver-Token": "stale-token"}

    def test_complete_with_zero_id_completes_active_trip(self):
        resp = self.client.post("/api/drivers/me/trip/0/event",
                                json={"event": "complete"}, headers=self.headers)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:300])
        self.assertEqual(resp.get_json()["booking"]["id"], self.booking_id)
        self.assertEqual(resp.get_json()["booking"]["status"], "completed")

    def test_complete_with_deleted_id_completes_active_trip(self):
        resp = self.client.post("/api/drivers/me/trip/999999/event",
                                json={"event": "complete"}, headers=self.headers)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:300])
        self.assertEqual(resp.get_json()["booking"]["status"], "completed")

    def test_no_active_trip_still_404(self):
        with app_module.app.app_context():
            booking = app_module.db.session.get(app_module.Booking, self.booking_id)
            booking.status = "completed"
            app_module.db.session.commit()
        resp = self.client.post("/api/drivers/me/trip/0/event",
                                json={"event": "complete"}, headers=self.headers)
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
