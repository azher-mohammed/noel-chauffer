"""Tests that single-driver removal is GONE (owner decision
2026-12-10, dashboard Phase 2): POST /api/owner/drivers/<id>/remove
was removed, so the driver, his documents and his rides survive any
call to it. Clear-drivers (bulk, PIN-guarded) is kept — see
test_clear_drivers.py and test_removed_drivers.py.

Run:  python -m unittest discover -s tests -v
"""


import io
import os
import re
import sys
import tempfile
import unittest

# --- test env BEFORE importing the app -------------------------------------
_tmpdir = tempfile.mkdtemp(prefix="noel-clear-drivers-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "clear-drivers.db")
os.environ["BOOKINGS_PAUSED"] = "false"  # bookings pause is OFF in tests (owner decision 2026-11-20)
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "clear-drivers-secret-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geo as geo_module  # noqa: E402

# Deterministic geo: every one-way ride is 18.0 miles (same as the other
# API test modules).
geo_module.distance_miles = lambda p, d: (18.0, (40.6413, -73.7781), (40.7580, -73.9855))  # noqa: E731

import app as app_module  # noqa: E402
import photo_factory  # noqa: E402

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD = {"card_number": "4242424242424242", "card_exp": "12/30",
        "card_cvc": "123", "card_name": "Clear Drivers Customer"}
PHOTO_BYTES = photo_factory.VALID_PROFILE_PHOTO


def read(rel):
    with open(os.path.join(REPO_DIR, rel), encoding="utf-8") as fh:
        return fh.read()


def read_app(rel):
    """Read a file from the owner app repo (separate checkout)."""
    with open(os.path.join(os.path.expanduser(
            "~/workspace/noel-chauffer-owner-app"), rel),
            encoding="utf-8") as fh:
        return fh.read()


class ClearDriversCase(unittest.TestCase):
    def setUp(self):
        app_module.BOOKINGS_PAUSED = False  # pause OFF for booking-flow tests (owner decision 2026-11-20)
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        self._driver_seq = 0
        self._phone_seq = 0

    # -- helpers ---------------------------------------------------------
    def register_driver(self, phone=None):
        self._driver_seq += 1
        phone = phone or f"+1555009{self._driver_seq:04d}"
        resp = self.client.post("/api/drivers/register", data={
            "name": f"Clear Driver {self._driver_seq}", "phone": phone,
            "email": f"cd{self._driver_seq}@test.com",
            "car_model": "Cadillac CT6", "car_year": "2023", "car_colour": "Black",
            "plate": f"D{self._driver_seq:05d}",
            "state": "New York", "bank_account_number": "123456789", "bank_routing_number": "021000021",
            "expiry_dmv_license": "2030-01-01",
            "expiry_tlc_license": "2030-01-01",
            "expiry_fh1_insurance": "2030-01-01",
            "expiry_registration": "2030-01-01",
            "expiry_inspection": "2030-01-01",
            "expiry_vehicle_permit": "2030-01-01",
            "expiry_vehicle_registration": "2030-01-01",
            "expiry_insurance_card": "2030-01-01",
            "profile_photo": (io.BytesIO(PHOTO_BYTES), "photo.jpg"),
            "doc_dmv_license": (io.BytesIO(photo_factory.doc_photo()), "dmv.jpg"),
            "doc_tlc_license": (io.BytesIO(photo_factory.doc_photo()), "tlc.jpg"),
            "doc_fh1": (io.BytesIO(photo_factory.doc_photo()), "fh1.jpg"),
            "doc_registration": (io.BytesIO(photo_factory.doc_photo()), "reg.jpg"),
            "doc_inspection": (io.BytesIO(photo_factory.doc_photo()), "insp.jpg"),
            "doc_vehicle_permit": (io.BytesIO(photo_factory.doc_photo()), "permit.jpg"),
        }, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True)[:200])
        body = resp.get_json()
        self.client.post("/api/drivers/me/availability", json={"available": True},
                         headers={"X-Driver-Token": body["token"]})
        return body["driver"], body["token"]

    def signin(self, email, phone):
        """Compulsory customer sign-in (owner 2026-11-22): payment
        needs a sign-in with the booking's email. Signs in
        once per email per test — the session persists for later
        bookings and payments in the same test."""
        if getattr(self, "_signed_in_email", None) == email:
            return
        resp = self.client.post("/api/customers/signin",
                                json={"email": email, "phone": phone})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        self._signed_in_email = email

    def book(self, **extra):
        self._phone_seq += 1
        payload = {
            "customer_name": "Clear Drivers Customer",
            "phone": f"+1555010{self._phone_seq:04d}",
            "email": "clear-drivers@test.com",
            "pickup": "JFK Airport", "dropoff": "Times Square, New York",
            "date": "2030-06-01", "time": "12:00", "ride_type": "one_way",
        }
        payload.update(extra)
        resp = self.client.post("/api/bookings", json=payload)
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True)[:200])
        booking = resp.get_json()["booking"]
        booking["phone"] = payload["phone"]
        if "@" in (payload.get("email") or "") and payload.get("phone"):
            self.signin(payload["email"], payload["phone"])
        return booking

    def pay(self, booking_id):
        return self.client.post(f"/api/bookings/{booking_id}/pay", json=dict(CARD))

    def owner_login(self, client=None):
        resp = (client or self.client).post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])

    def counts(self):
        db = app_module.db
        with app_module.app.app_context():
            return {
                "bookings": db.session.query(app_module.Booking).count(),
                "chat_messages": db.session.query(app_module.ChatMessage).count(),
                "booking_events": db.session.query(app_module.BookingEvent).count(),
                "payments": db.session.query(app_module.Payment).count(),
                "booking_exclusions": db.session.query(app_module.BookingExclusion).count(),
                "outbox_messages": db.session.query(app_module.OutboxMessage).count(),
                "referral_codes": db.session.query(app_module.ReferralCode).count(),
                "drivers": db.session.query(app_module.Driver).count(),
                "driver_documents": db.session.query(app_module.DriverDocument).count(),
            }

    def seed_drivers_and_rides(self):
        """Two drivers, three paid bookings: one accepted by driver 1
        (with a chat exchange), one declined by driver 2 (exclusion
        row), one owner-assigned to driver 2. Returns the pieces."""
        driver1, token1 = self.register_driver()
        driver2, token2 = self.register_driver()
        first = self.book()
        self.assertEqual(self.pay(first["id"]).status_code, 200)
        resp = self.client.post(
            f"/api/drivers/me/offers/{first['id']}/accept", json={},
            headers={"X-Driver-Token": token1})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        resp = self.client.post(f"/api/drivers/me/trip/{first['id']}/messages",
                                json={"text": "On my way."},
                                headers={"X-Driver-Token": token1})
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True)[:200])
        resp = self.client.post(f"/api/bookings/{first['id']}/messages",
                                json={"phone": first["phone"], "text": "At arrivals."})
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True)[:200])
        second = self.book(time="15:00")
        self.assertEqual(self.pay(second["id"]).status_code, 200)
        resp = self.client.post(
            f"/api/drivers/me/offers/{second['id']}/decline", json={},
            headers={"X-Driver-Token": token2})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        third = self.book(time="18:00")
        self.assertEqual(self.pay(third["id"]).status_code, 200)
        self.owner_login()
        resp = self.client.post(f"/api/owner/bookings/{third['id']}/assign",
                                json={"driver_id": driver2["id"]})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        return driver1, token1, driver2, token2, first, second, third


    # -- endpoint removed (owner decision 2026-12-10) ---------------------
    def test_remove_driver_endpoint_gone_and_data_survives(self):
        driver1, token1, driver2, token2, first, second, third = \
            self.seed_drivers_and_rides()
        before = self.counts()
        self.assertEqual(before["drivers"], 2)
        url = f"/api/owner/drivers/{driver1['id']}/remove"
        resp = self.client.post(url, json={"pin": "9999"})
        self.assertIn(resp.status_code, (404, 405))
        self.owner_login()
        for payload in ({}, {"pin": "0000"}, {"pin": "9999"}):
            resp = self.client.post(url, json=payload)
            self.assertIn(resp.status_code, (404, 405))
        resp = self.client.get(url)
        self.assertIn(resp.status_code, (404, 405))
        # Both drivers, their documents and all rides survive.
        self.assertEqual(self.counts(), before)
        with app_module.app.app_context():
            kept = app_module.db.session.get(app_module.Driver, driver1["id"])
            self.assertIsNotNone(kept)
            self.assertEqual(len(kept.documents), 6)
            booking = app_module.db.session.get(app_module.Booking, first["id"])
            self.assertEqual(booking.accepted_driver_id, driver1["id"])
            self.assertEqual(app_module.RemovedDriver.query.count(), 0)


if __name__ == "__main__":
    unittest.main()
