"""No email verification (owner order 2026-12-23: email
verification removed). Booking needs only name + phone + email
typed in the form; menu Sign in is email + Continue with no code
emailed or typed. The phone (SMS) code path remains for later
and is required only when REQUIRE_CONTACT_OTP=phone AND SMS is
configured."""
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

_tmpdir = tempfile.mkdtemp(prefix="noel-otp-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "test.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "otp-secret"
os.environ["RESEND_API_KEY"] = "test-key"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import geo as geo_module  # noqa: E402
geo_module.distance_miles = lambda p, d, **k: (18.0, (40.64, -73.77), (40.75, -73.98))
import app as app_module  # noqa: E402


class NoEmailVerificationCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        self.sent = []
        def fake_email(to, subject, body, html=None):
            self.sent.append((to, subject, body))
            return "sent"
        p = mock.patch.object(app_module, "send_email", fake_email)
        p.start(); self.addCleanup(p.stop)
        os.environ.pop("REQUIRE_CONTACT_OTP", None)

    def test_no_channel_required_by_default(self):
        cfg = self.client.get("/api/contact-otp/config").get_json()
        self.assertEqual(cfg["required_channels"], [])

    def test_stale_email_setting_never_requires_email(self):
        for value in ("email", "phone", "email,phone"):
            with mock.patch.dict(os.environ,
                                 {"REQUIRE_CONTACT_OTP": value}):
                cfg = self.client.get(
                    "/api/contact-otp/config").get_json()
                self.assertNotIn("email", cfg["required_channels"])

    def test_email_code_send_and_verify_refused_no_email_sent(self):
        r = self.client.post("/api/contact-otp/send",
                             json={"channel": "email",
                                   "destination": "test@example.com"})
        self.assertEqual(r.status_code, 400, r.get_json())
        r = self.client.post("/api/contact-otp/verify",
                             json={"channel": "email",
                                   "destination": "test@example.com",
                                   "code": "123456"})
        self.assertEqual(r.status_code, 400, r.get_json())
        self.assertEqual(self.sent, [])

    def test_login_code_endpoint_gone(self):
        r = self.client.post("/api/customers/login-code",
                             json={"email": "test@example.com",
                                   "code": "123456"})
        self.assertEqual(r.status_code, 404)

    def test_signin_email_only_no_code_no_email_sent(self):
        r = self.client.post("/api/customers/signin",
                             json={"email": "Test@Example.com"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(r.get_json()["signed_in"])
        self.assertEqual(r.get_json()["email"], "test@example.com")
        me = self.client.get("/api/customers/me").get_json()
        self.assertTrue(me["signed_in"])
        self.assertEqual(me["email"], "test@example.com")
        self.assertEqual(self.sent, [])

    def test_booking_without_any_code(self):
        payload = {"customer_name": "Test", "phone": "+15550001111",
                   "email": "test@example.com", "pickup": "JFK Airport",
                   "dropoff": "Times Square", "date": "2030-06-01",
                   "time": "12:00", "ride_type": "one_way"}
        made = self.client.post("/api/bookings", json=payload)
        self.assertIn(made.status_code, (200, 201), made.get_json())
        # Even an old cached page claiming verification is
        # required cannot block the booking: no channel is
        # required, so no code is ever asked for.
        payload["contact_verification_required"] = True
        made = self.client.post("/api/bookings", json=payload)
        self.assertIn(made.status_code, (200, 201), made.get_json())

    def test_website_has_no_code_ui(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "static", "index.html")) as f:
            html = f.read()
        with open(os.path.join(root, "static", "js", "customer.js")) as f:
            js = f.read()
        for marker in ('id="otp-email-send"', 'id="otp-email-code"',
                       'id="menu-signin-code"', "Send code",
                       "Resend code", "6-digit", "Email verified"):
            self.assertNotIn(marker, html, marker)
            self.assertNotIn(marker, js, marker)
        self.assertNotIn("/api/contact-otp/", js)
        self.assertNotIn("/api/customers/login-code", js)
        self.assertIn('"/api/customers/signin"', js)


class PhoneOtpLaterCase(unittest.TestCase):
    """SMS code path kept for later; never required until the
    owner turns it on with SMS configured."""

    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        os.environ.pop("REQUIRE_CONTACT_OTP", None)

    def test_sms_otp_round_trip_and_booking_gate(self):
        sent = []
        with mock.patch.dict(os.environ, {"REQUIRE_CONTACT_OTP": "phone"}), \
             mock.patch.object(app_module, "sms_is_configured", lambda: True), \
             mock.patch.object(app_module, "send_sms",
                               lambda to, body: sent.append((to, body)) or "sent"):
            r = self.client.post("/api/contact-otp/send",
                                 json={"channel": "phone",
                                       "destination": "5550001111"})
            self.assertEqual(r.status_code, 200, r.get_json())
            code = re.search(r"code is (\d{6})", sent[-1][1]).group(1)
            bad = self.client.post("/api/contact-otp/verify",
                                   json={"channel": "phone",
                                         "destination": "+15550001111",
                                         "code": "000000" if code != "000000"
                                         else "111111"})
            self.assertEqual(bad.status_code, 400)
            ok = self.client.post("/api/contact-otp/verify",
                                  json={"channel": "phone",
                                        "destination": "+15550001111",
                                        "code": code})
            self.assertEqual(ok.status_code, 200, ok.get_json())
            token = ok.get_json()["verification_token"]
            payload = {"customer_name": "Test", "phone": "+15550001111",
                       "email": "test@example.com", "pickup": "JFK Airport",
                       "dropoff": "Times Square", "date": "2030-06-01",
                       "time": "12:00", "ride_type": "one_way",
                       "contact_verification_required": True}
            denied = self.client.post("/api/bookings", json=payload)
            self.assertEqual(denied.status_code, 403)
            payload["verification_tokens"] = {"phone": token}
            made = self.client.post("/api/bookings", json=payload)
            self.assertIn(made.status_code, (200, 201), made.get_json())

    def test_phone_not_configured_not_required(self):
        cfg = self.client.get("/api/contact-otp/config").get_json()
        self.assertFalse(cfg["phone_configured"])
        self.assertNotIn("phone", cfg["required_channels"])
        r = self.client.post("/api/contact-otp/send",
                             json={"channel": "phone",
                                   "destination": "+15550001111"})
        self.assertEqual(r.status_code, 503)

    def test_phone_otp_when_sms_configured(self):
        sent = []
        with mock.patch.dict(os.environ, {"REQUIRE_CONTACT_OTP": "phone"}), \
             mock.patch.object(app_module, "sms_is_configured", lambda: True), \
             mock.patch.object(app_module, "send_sms",
                               lambda to, body: sent.append((to, body)) or "sent"):
            cfg = self.client.get("/api/contact-otp/config").get_json()
            self.assertEqual(cfg["required_channels"], ["phone"])
            r = self.client.post("/api/contact-otp/send",
                                 json={"channel": "phone",
                                       "destination": "5550001111"})
            self.assertEqual(r.status_code, 200, r.get_json())
            code = re.search(r"code is (\d{6})", sent[-1][1]).group(1)
            ok = self.client.post("/api/contact-otp/verify",
                                  json={"channel": "phone",
                                        "destination": "+15550001111",
                                        "code": code})
            self.assertEqual(ok.status_code, 200, ok.get_json())

    def test_send_rate_limit(self):
        with mock.patch.object(app_module, "sms_is_configured", lambda: True), \
             mock.patch.object(app_module, "send_sms", lambda to, body: "sent"):
            for _ in range(3):
                r = self.client.post("/api/contact-otp/send",
                                     json={"channel": "phone",
                                           "destination": "+15550001111"})
                self.assertEqual(r.status_code, 200)
            r = self.client.post("/api/contact-otp/send",
                                 json={"channel": "phone",
                                       "destination": "+15550001111"})
            self.assertEqual(r.status_code, 429)


if __name__ == "__main__":
    unittest.main()
