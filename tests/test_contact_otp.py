"""Customer email OTP verification (owner order 2026-12-23:
6-digit code by email, valid 5 minutes, resend option; SMS
later). Email via Resend, phone via Twilio env credentials only;
no paid signup in code. Unconfigured channels are never required."""
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

_tmpdir = tempfile.mkdtemp(prefix="noel-otp-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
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


class ContactOtpCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        self.sent = []
        def fake_email(to, subject, body, html=None):
            self.sent.append((to, body))
            self.sent_meta = (subject, html)
            return "sent"
        p = mock.patch.object(app_module, "send_email", fake_email)
        p.start(); self.addCleanup(p.stop)
        os.environ.pop("REQUIRE_CONTACT_OTP", None)

    def code_from_email(self):
        return re.search(r"code is (\d{6})", self.sent[-1][1]).group(1)

    def test_email_code_round_trip_five_minutes_and_booking_gate(self):
        cfg = self.client.get("/api/contact-otp/config").get_json()
        self.assertEqual(cfg["required_channels"], ["email"])
        r = self.client.post("/api/contact-otp/send",
                             json={"channel": "email",
                                   "destination": "Test@Example.com"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["expires_in_minutes"], 5)
        self.assertEqual(self.sent[-1][0], "test@example.com")
        self.assertIn("expires in 5 minutes", self.sent[-1][1])
        # Blacklane-style code email (owner order 2026-12-23):
        # exact subject, code big/clear in HTML for copying.
        subject, html = self.sent_meta
        self.assertEqual(subject, "Your Noel Chauffer sign-in code")
        code = self.code_from_email()
        self.assertIn("Copy code: " + code, self.sent[-1][1])
        self.assertIn(code, html)
        self.assertIn("font-size:40px", html)
        self.assertEqual(len(code), 6)
        bad = self.client.post("/api/contact-otp/verify",
                               json={"channel": "email",
                                     "destination": "test@example.com",
                                     "code": "000000" if code != "000000" else "111111"})
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post("/api/contact-otp/verify",
                              json={"channel": "email",
                                    "destination": "test@example.com",
                                    "code": code})
        self.assertEqual(ok.status_code, 200, ok.get_json())
        self.assertTrue(ok.get_json()["verified"])
        token = ok.get_json()["verification_token"]
        payload = {"customer_name": "Test", "phone": "+15550001111",
                   "email": "test@example.com", "pickup": "JFK Airport",
                   "dropoff": "Times Square", "date": "2030-06-01",
                   "time": "12:00", "ride_type": "one_way",
                   "contact_verification_required": True}
        denied = self.client.post("/api/bookings", json=payload)
        self.assertEqual(denied.status_code, 403)
        payload["verification_tokens"] = {"email": token}
        made = self.client.post("/api/bookings", json=payload)
        self.assertIn(made.status_code, (200, 201), made.get_json())

    def test_email_resend_sends_a_new_code(self):
        for _ in range(2):
            r = self.client.post("/api/contact-otp/send",
                                 json={"channel": "email",
                                       "destination": "test@example.com"})
            self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(len(self.sent), 2)
        ok = self.client.post("/api/contact-otp/verify",
                              json={"channel": "email",
                                    "destination": "test@example.com",
                                    "code": self.code_from_email()})
        self.assertEqual(ok.status_code, 200, ok.get_json())

    def test_email_code_expires_after_five_minutes(self):
        from datetime import timedelta
        r = self.client.post("/api/contact-otp/send",
                             json={"channel": "email",
                                   "destination": "test@example.com"})
        self.assertEqual(r.status_code, 200, r.get_json())
        code = self.code_from_email()
        with app_module.app.app_context():
            row = app_module.ContactOtp.query.order_by(
                app_module.ContactOtp.id.desc()).first()
            span = row.expires_at - row.created_at
            self.assertLessEqual(span, timedelta(minutes=5, seconds=2))
            row.expires_at = app_module.utcnow() - timedelta(seconds=1)
            app_module.db.session.commit()
        expired = self.client.post("/api/contact-otp/verify",
                                   json={"channel": "email",
                                         "destination": "test@example.com",
                                         "code": code})
        self.assertEqual(expired.status_code, 400)
        self.assertIn("expired", expired.get_json()["error"])

    def test_stale_phone_setting_means_email_until_sms_live(self):
        with mock.patch.dict(os.environ, {"REQUIRE_CONTACT_OTP": "phone"}):
            cfg = self.client.get("/api/contact-otp/config").get_json()
            self.assertEqual(cfg["required_channels"], ["email"])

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
                                         "code": "000000" if code != "000000" else "111111"})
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

    def test_website_has_send_and_resend_code_ui(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "static", "index.html")) as f:
            html = f.read()
        with open(os.path.join(root, "static", "js", "customer.js")) as f:
            js = f.read()
        self.assertIn('id="otp-email-send"', html)
        self.assertIn('id="otp-email-code"', html)
        self.assertIn("Send code", html)
        self.assertIn("Resend code", js)
        self.assertIn('otpSend("email")', js)

    def test_verify_without_code_sent_is_400_not_500(self):
        # Owner screenshot 2026-12-23: typing a code showed
        # "Something went wrong" (500) when no unused code row
        # existed. It must be a plain expired-code message.
        r = self.client.post("/api/contact-otp/verify",
                             json={"channel": "email",
                                   "destination": "nobody@example.com",
                                   "code": "123456"})
        self.assertEqual(r.status_code, 400, r.get_json())
        self.assertIn("expired", r.get_json()["error"])

    def test_same_correct_code_twice_still_verifies(self):
        # Auto-verify on the 6th digit + autofill double-fire sent
        # the same good code twice; the second send must not error.
        self.client.post("/api/contact-otp/send",
                         json={"channel": "email",
                               "destination": "test@example.com"})
        code = self.code_from_email()
        for _ in range(2):
            ok = self.client.post("/api/contact-otp/verify",
                                  json={"channel": "email",
                                        "destination": "test@example.com",
                                        "code": code})
            self.assertEqual(ok.status_code, 200, ok.get_json())
            self.assertTrue(ok.get_json()["verified"])

    def test_blacklane_email_login_code_flow(self):
        # Email -> Continue (code sent) -> code -> logged in.
        r = self.client.post("/api/contact-otp/send",
                             json={"channel": "email",
                                   "destination": "Test@Example.com"})
        self.assertEqual(r.status_code, 200, r.get_json())
        code = self.code_from_email()
        bad = self.client.post("/api/customers/login-code",
                               json={"email": "test@example.com",
                                     "code": "000000" if code != "000000"
                                     else "111111"})
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(
            self.client.get("/api/customers/me").get_json()["signed_in"])
        ok = self.client.post("/api/customers/login-code",
                              json={"email": "test@example.com",
                                    "code": code})
        self.assertEqual(ok.status_code, 200, ok.get_json())
        self.assertTrue(ok.get_json()["signed_in"])
        self.assertEqual(ok.get_json()["email"], "test@example.com")
        self.assertTrue(ok.get_json()["verification_token"])
        me = self.client.get("/api/customers/me").get_json()
        self.assertTrue(me["signed_in"])
        self.assertEqual(me["email"], "test@example.com")

    def test_login_code_without_code_sent_is_400_not_500(self):
        r = self.client.post("/api/customers/login-code",
                             json={"email": "nobody@example.com",
                                   "code": "123456"})
        self.assertEqual(r.status_code, 400, r.get_json())

    def test_website_has_blacklane_login_dialog(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "static", "index.html")) as f:
            html = f.read()
        with open(os.path.join(root, "static", "js", "customer.js")) as f:
            js = f.read()
        for ident in ("menu-signin-email", "menu-signin-submit",
                      "menu-signin-code-view", "menu-signin-code",
                      "menu-signin-code-submit", "menu-signin-resend",
                      "menu-signin-back"):
            self.assertIn('id="%s"' % ident, html, ident)
        self.assertIn(">Continue</button>", html)
        self.assertIn("Resend code", html)
        self.assertIn("/api/customers/login-code", js)
        self.assertIn("/api/contact-otp/send", js)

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
