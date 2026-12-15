"""Owner edit + cancel (owner order 2026-12-15): when a customer
asks to change or cancel a ride, the owner must have Edit and
Cancel options on the booking — in the web dashboard and the owner
app, both backed by these endpoints:

POST /api/owner/bookings/<id>/edit    (date MM/DD/YYYY, time AM/PM)
POST /api/owner/bookings/<id>/cancel  ({"refund": true|false} or
                                       policy when omitted)
"""

import os
import sys
import tempfile
import unittest
from decimal import Decimal

_tmpdir = tempfile.mkdtemp(prefix="noel-owner-edit-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "owner-edit-secret"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geo as geo_module  # noqa: E402

geo_module.distance_miles = lambda p, d: (18.0, (40.64, -73.77), (40.75, -73.98))  # noqa: E731

import app as app_module  # noqa: E402


class OwnerEditCancelCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
            booking = app_module.Booking(
                customer_name="Test Customer", phone="+15550080001",
                email="test@test.com", pickup="JFK Airport",
                dropoff="Times Square, New York", date="2030-06-01",
                time="12:00", passengers=1, ride_type="one_way",
                vehicle_class="sedan", status="offered",
                miles=Decimal("18.0"), fare_total=Decimal("111.38"),
                driver_earnings=Decimal("95.00"),
                booking_code="NC-418159")
            app_module.db.session.add(booking)
            app_module.db.session.flush()
            app_module.db.session.add(app_module.Payment(
                booking_id=booking.id, amount=Decimal("111.38"),
                status="succeeded", test=True,
                stripe_test_id="pi_test_owner_edit"))
            app_module.db.session.commit()
            self.booking_id = booking.id
        self.client = app_module.app.test_client()

    def login(self):
        resp = self.client.post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(resp.status_code, 200)

    def get_booking(self):
        with app_module.app.app_context():
            return app_module.db.session.get(
                app_module.Booking, self.booking_id)

    def test_edit_date_time_route_and_customer(self):
        self.login()
        resp = self.client.post(
            f"/api/owner/bookings/{self.booking_id}/edit", json={
                "customer_name": "New Name", "date": "06/02/2030",
                "time": "6:30 PM", "dropoff": "Brooklyn Bridge Park",
                "passengers": 3})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        booking = self.get_booking()
        self.assertEqual(booking.customer_name, "New Name")
        self.assertEqual(booking.date, "2030-06-02")
        self.assertEqual(booking.time, "18:30")
        self.assertEqual(booking.dropoff, "Brooklyn Bridge Park")
        self.assertEqual(booking.passengers, 3)

    def test_edit_rejects_bad_date(self):
        self.login()
        resp = self.client.post(
            f"/api/owner/bookings/{self.booking_id}/edit",
            json={"date": "2030-13-40"})
        self.assertEqual(resp.status_code, 400)

    def test_cancel_with_refund(self):
        self.login()
        resp = self.client.post(
            f"/api/owner/bookings/{self.booking_id}/cancel",
            json={"refund": True})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertTrue(body["refund"])
        self.assertEqual(body["booking"]["status"], "cancelled")
        self.assertEqual(self.get_booking().status, "cancelled")

    def test_cancel_keep_charge(self):
        self.login()
        resp = self.client.post(
            f"/api/owner/bookings/{self.booking_id}/cancel",
            json={"refund": False})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertTrue(resp.get_json()["charge_kept"])
        self.assertEqual(self.get_booking().status, "cancelled")

    def test_completed_cannot_edit_or_cancel(self):
        with app_module.app.app_context():
            booking = app_module.db.session.get(
                app_module.Booking, self.booking_id)
            booking.status = "completed"
            app_module.db.session.commit()
        self.login()
        self.assertEqual(self.client.post(
            f"/api/owner/bookings/{self.booking_id}/edit",
            json={"time": "7:00 PM"}).status_code, 409)
        self.assertEqual(self.client.post(
            f"/api/owner/bookings/{self.booking_id}/cancel",
            json={"refund": True}).status_code, 409)

    def test_requires_owner_login(self):
        self.assertIn(self.client.post(
            f"/api/owner/bookings/{self.booking_id}/cancel",
            json={"refund": True}).status_code, (401, 403))
        self.assertEqual(self.get_booking().status, "offered")


if __name__ == "__main__":
    unittest.main()
