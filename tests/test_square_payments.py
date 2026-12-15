"""Square payments (owner 2026-12-13). Fake Square backend, no
network/keys/charge: hold APPROVED -> offered, decline stays
awaiting_payment, raw card rejected, free cancel releases hold,
ride-end capture, saved card reuse, config endpoint."""
import os, sys, tempfile, unittest
from unittest import mock
_tmp = tempfile.mkdtemp(prefix="noel-square-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "square-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import geo as geo_module
geo_module.distance_miles = lambda p, d: (18.0, (40.6413, -73.7781), (40.7580, -73.9855))
import app as app_module
import square_fake
import square_payments


@mock.patch.dict(os.environ, {"NOEL_PRICING": "legacy"})
class SquareCase(unittest.TestCase):
    def setUp(self):
        app_module.BOOKINGS_PAUSED = False
        with app_module.app.app_context():
            app_module.db.drop_all(); app_module.db.create_all()
        self.client = app_module.app.test_client()
        self.seq = 0
        square_fake.install(); square_fake.reset()

    def tearDown(self):
        square_fake.reset(); square_fake.uninstall()

    def book(self):
        self.seq += 1
        r = self.client.post("/api/bookings", json={
            "customer_name": "Square Customer",
            "phone": "+1555013%04d" % self.seq,
            "email": "square@test.com", "pickup": "JFK Airport",
            "dropoff": "Times Square, New York", "date": "2030-06-01",
            "time": "12:00", "ride_type": "one_way"})
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True)[:200])
        return r.get_json()["booking"]

    def test_config_square(self):
        body = self.client.get("/api/payments/config").get_json()
        self.assertEqual(body["provider"], "square")
        self.assertTrue(body["configured"])
        self.assertNotIn("access_token", str(body).lower())

    def test_hold_approved_offers_and_saves_card(self):
        b = self.book()
        r = self.client.post("/api/bookings/%d/pay" % b["id"],
                             json={"source_id": "cnon:test", "save_card": True})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        body = r.get_json()
        self.assertEqual(body["booking"]["status"], "offered")
        self.assertEqual(body["payment"]["provider"], "square")
        self.assertEqual(body["payment"]["last4"], "4242")
        self.assertIsNotNone(body["saved_card"])

    def test_decline_stays_awaiting_payment(self):
        b = self.book()
        r = self.client.post("/api/bookings/%d/pay" % b["id"],
                             json={"source_id": "cnon:decline", "save_card": False})
        self.assertEqual(r.status_code, 502)
        with app_module.app.app_context():
            bk = app_module.db.session.get(app_module.Booking, b["id"])
            self.assertEqual(bk.status, "awaiting_payment")

    def test_raw_card_rejected(self):
        b = self.book()
        r = self.client.post("/api/bookings/%d/pay" % b["id"], json={
            "card_number": "4242424242424242", "card_exp": "12/30",
            "card_cvc": "123", "card_name": "X"})
        self.assertEqual(r.status_code, 400)

    def test_free_cancel_releases_hold(self):
        b = self.book()
        self.client.post("/api/bookings/%d/pay" % b["id"],
                         json={"source_id": "cnon:test"})
        with app_module.app.app_context():
            phone = app_module.db.session.get(app_module.Booking, b["id"]).phone
        r = self.client.post("/api/bookings/%d/cancel" % b["id"],
                             json={"phone": phone})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:200])
        self.assertTrue(r.get_json()["refund"])
        statuses = [p["status"] for p in square_fake.PAYMENTS.values()]
        self.assertIn("CANCELED", statuses)

    def test_settle_captures(self):
        b = self.book()
        self.client.post("/api/bookings/%d/pay" % b["id"],
                         json={"source_id": "cnon:test"})
        with app_module.app.app_context():
            bk = app_module.db.session.get(app_module.Booking, b["id"])
            ok, _ = app_module._settle_booking_payment(bk, bk.fare_total)
            app_module.db.session.commit()
            self.assertTrue(ok)
            pay = app_module._latest_payment(b["id"])
            self.assertEqual(pay.status, "captured")

    def test_no_statement_identifier_garbles_business_name(self):
        # Statement name is the Square Dashboard business/location name
        # ("Noel Chauffer"); an identifier would be appended and truncated.
        square_fake.uninstall()
        bodies = []
        def fake_request(method, path, body=None):
            bodies.append(body)
            return {"payment": {"id": "pay_1", "status": "COMPLETED",
                                "amount_money": {"amount": 1000},
                                "approved_money": {"amount": 1000},
                                "card_details": {"card": {}}}}
        env = {"SQUARE_ACCESS_TOKEN": "test-token",
               "SQUARE_APPLICATION_ID": "sq0idp-test",
               "SQUARE_LOCATION_ID": "LTEST",
               "SQUARE_ENVIRONMENT": "production"}
        try:
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(square_payments, "_request",
                                      side_effect=fake_request):
                square_payments.create_hold(1000, "cnon:test", 1)
                square_payments.charge_saved_card(
                    1000, "ccof:test", "cus_1", 1)
        finally:
            square_fake.install()
        self.assertEqual(len(bodies), 2)
        for body in bodies:
            self.assertNotIn("statement_description_identifier", body)

    def test_unconfigured_refuses(self):
        square_fake.uninstall()
        try:
            self.assertFalse(square_payments.square_configured())
            with self.assertRaises(square_payments.SquarePaymentsError):
                square_payments.create_hold(100, "cnon:x", 1)
        finally:
            square_fake.install()


if __name__ == "__main__":
    unittest.main()
