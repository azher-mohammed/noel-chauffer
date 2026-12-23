"""Tests for the (now optional) EMAIL-ONLY customer sign-in (owner
decision 2026-11-22, voice call, corrected the same day: NO CODES —
"Nahi bhai, no codes"): sign-in is email only — one email field +
Continue, NO password, NO Google/Apple/Facebook, NO code emailed,
NO code typed back. The customer types their email (and phone
number, which is compulsory too) and taps Continue — that is the
whole sign-in. Signed-in customers stay signed in (Flask session)
for later bookings.

REVERSED (owner decision 2026-12-05, voice call): sign-in is NO
LONGER compulsory anywhere in the customer flow — neither the
contact step nor payment needs it. The booking's own name, phone
and email are enough. Sign-in stays only as an option (menu
"Sign in" dialog, My Rides by email).

REVERSED for payment AND contact (owner decision 2026-12-05, voice
call): NEITHER payment NOR the contact step needs any sign-in —
the booking's own name, phone and email are enough. The sign-in
endpoints and session machinery stay (menu "Sign in" dialog and
My Rides by email still use them); only the gates are gone.

Server rules pinned here:
- POST /api/customers/signin needs a valid email only (email
  verification removed, owner order 2026-12-23; phone optional
  for older clients); success signs the browser in (Flask
  session). It sends NO email and stores NO code anywhere.
- POST /api/bookings/<id>/contact needs NO sign-in (owner decision
  2026-12-05 — REVERSAL of the 2026-11-22 compulsory sign-in,
  extended from payment to the contact step): the name, phone and
  email just typed are enough. Phone is still compulsory there.
- POST /api/bookings/<id>/pay (and /pay/confirm) need NO sign-in
  (owner decision 2026-12-05, voice call — REVERSAL of the
  2026-11-22 compulsory sign-in gate): the booking's own name,
  phone and email, collected at booking time, are enough. A
  booking WITHOUT contact still cannot pay (400).
- GET /api/bookings?email=... returns a signed-in customer's own
  rides; the old phone lookup still works unchanged.

Run:  python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

# --- test env BEFORE importing the app -------------------------------------
_tmpdir = tempfile.mkdtemp(prefix="noel-signin-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "test.db")
os.environ["BOOKINGS_PAUSED"] = "false"  # bookings pause is OFF in tests (owner decision 2026-11-20)
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "signin-secret-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geo as geo_module  # noqa: E402

# Deterministic geo: every one-way ride is 18.0 miles.
geo_module.distance_miles = lambda p, d: (18.0, (40.6413, -73.7781), (40.7580, -73.9855))  # noqa: E731

import app as app_module  # noqa: E402

EMAIL = "rider@example.com"
PHONE = "+1 929-385-7597"
CARD = {"card_number": "4242424242424242", "card_exp": "12/30",
        "card_cvc": "123", "card_name": "Signin Customer"}


class CustomerSigninCase(unittest.TestCase):
    def setUp(self):
        app_module.BOOKINGS_PAUSED = False
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        self._phone_seq = 0

    # -- helpers ---------------------------------------------------------
    def signin(self, email=EMAIL, phone=PHONE):
        """Email + Continue only (owner 2026-11-22: NO CODES) — one
        POST signs the browser in; nothing is emailed, no code is
        typed back."""
        resp = self.client.post("/api/customers/signin",
                                json={"email": email, "phone": phone})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        return resp.get_json()

    def book(self, email=EMAIL, phone=PHONE, name="Signin Customer"):
        """One-way booking created WITH contact, like the booking form
        submits it (hourly-style up-front contact)."""
        resp = self.client.post("/api/bookings", json={
            "customer_name": name, "phone": phone, "email": email,
            "pickup": "JFK Airport", "dropoff": "Times Square, New York",
            "date": "2030-06-01", "time": "12:00", "ride_type": "one_way"})
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True)[:200])
        return resp.get_json()["booking"]

    def book_without_contact(self):
        resp = self.client.post("/api/bookings", json={
            "pickup": "JFK Airport", "dropoff": "Times Square, New York",
            "date": "2030-06-01", "time": "12:00", "ride_type": "one_way"})
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True)[:200])
        return resp.get_json()["booking"]

    # -- sign-in ---------------------------------------------------------
    def test_signin_needs_email_only_no_code(self):
        self.assertEqual(self.client.post(
            "/api/customers/signin",
            json={"email": "", "phone": PHONE}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/customers/signin",
            json={"email": "not-an-email", "phone": PHONE}).status_code, 400)
        # Email only, no phone, no code (owner order 2026-12-23).
        self.assertEqual(self.client.post(
            "/api/customers/signin",
            json={"email": EMAIL}).status_code, 200)
        self.client.post("/api/customers/signout")
        # A phone, when sent, must still look like a phone number.
        self.assertEqual(self.client.post(
            "/api/customers/signin",
            json={"email": EMAIL, "phone": "123"}).status_code, 400)
        body = self.signin()
        self.assertTrue(body["signed_in"])
        self.assertEqual(body["email"], EMAIL)
        self.assertEqual(body["phone"], PHONE)

    def test_signin_sends_no_email_and_stores_no_code(self):
        """Owner 2026-11-22: NO CODES — sign-in must not email
        anything and must not create any code row."""
        self.signin()
        with app_module.app.app_context():
            self.assertEqual(app_module.OutboxMessage.query.count(), 0)
            self.assertFalse(hasattr(app_module, "CustomerSigninCode"))

    def test_signin_normalizes_email(self):
        body = self.signin(email="  Rider@Example.COM  ")
        self.assertEqual(body["email"], EMAIL)
        resp = self.client.get("/api/customers/me")
        self.assertEqual(resp.get_json()["email"], EMAIL)

    def test_me_and_signout(self):
        resp = self.client.get("/api/customers/me")
        self.assertFalse(resp.get_json()["signed_in"])
        self.signin()
        resp = self.client.get("/api/customers/me")
        self.assertTrue(resp.get_json()["signed_in"])
        self.assertEqual(resp.get_json()["email"], EMAIL)
        resp = self.client.post("/api/customers/signout")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(self.client.get("/api/customers/me").get_json()["signed_in"])

    # -- the contact step: NO sign-in ---------------------------------
    def test_contact_needs_no_signin(self):
        """Owner 2026-12-05 (reversal extended from payment to the
        contact step): contact saves with NO sign-in at all — the
        name, phone and email just typed are enough. Signed in as
        someone else: still fine, sign-in is irrelevant now."""
        booking = self.book_without_contact()
        # No sign-in at all: contact saves.
        resp = self.client.post(f"/api/bookings/{booking['id']}/contact",
                                json={"customer_name": "Signin Customer",
                                      "phone": PHONE, "email": EMAIL})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        # Signed in as someone else: still fine on a fresh booking.
        other = self.book_without_contact()
        self.signin(email="other@example.com", phone="+1 212-555-0100")
        resp = self.client.post(f"/api/bookings/{other['id']}/contact",
                                json={"customer_name": "Signin Customer",
                                      "phone": PHONE, "email": EMAIL})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])

    def test_contact_still_needs_phone(self):
        booking = self.book_without_contact()
        self.signin()
        resp = self.client.post(f"/api/bookings/{booking['id']}/contact",
                                json={"customer_name": "Signin Customer",
                                      "phone": "", "email": EMAIL})
        self.assertEqual(resp.status_code, 400)

    # -- payment: NO sign-in gate ---------------------------------------
    def test_pay_needs_booking_contact_only(self):
        """Owner 2026-12-05 (reversal of 2026-11-22): payment needs
        NO sign-in at all — the booking's own contact is enough.
        No sign-in, or signed in as someone else: payment still
        goes through. A booking WITHOUT contact still cannot pay."""
        booking = self.book()
        # No sign-in: payment goes through with a valid card.
        resp = self.client.post(f"/api/bookings/{booking['id']}/pay", json=CARD)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        self.assertEqual(resp.get_json()["booking"]["status"], "offered")
        # Signed in as someone else: still fine — sign-in is
        # irrelevant to payment now.
        other = self.book(name="Other Rider")
        self.signin(email="other@example.com", phone="+1 212-555-0100")
        resp = self.client.post(f"/api/bookings/{other['id']}/pay", json=CARD)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        self.assertEqual(resp.get_json()["booking"]["status"], "offered")
        # Booking without contact still cannot pay.
        bare = self.book_without_contact()
        resp = self.client.post(f"/api/bookings/{bare['id']}/pay", json=CARD)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("name, phone and email", resp.get_data(as_text=True))

    def test_signin_survives_for_next_booking(self):
        self.signin()
        first = self.book()
        resp = self.client.post(f"/api/bookings/{first['id']}/pay", json=CARD)
        self.assertEqual(resp.status_code, 200)
        # Second booking, same browser: no new sign-in needed.
        self._phone_seq += 1
        second = self.book()
        resp = self.client.post(f"/api/bookings/{second['id']}/pay", json=CARD)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])

    # -- My Rides ---------------------------------------------------------
    def test_history_by_signed_in_email_and_by_phone(self):
        self.signin()
        booking = self.book()
        self.client.post(f"/api/bookings/{booking['id']}/pay", json=CARD)
        resp = self.client.get("/api/bookings", query_string={"email": EMAIL})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.get_json()), 1)
        self.assertEqual(resp.get_json()[0]["id"], booking["id"])
        # Phone lookup still works exactly as before.
        resp = self.client.get("/api/bookings", query_string={"phone": PHONE})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.get_json()), 1)
        # Email lookup without a matching sign-in is refused.
        other = self.client  # same client, signed in as EMAIL
        resp = other.get("/api/bookings", query_string={"email": "other@example.com"})
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
