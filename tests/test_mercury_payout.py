"""Mercury automatic driver payout (owner approved 2026-12-13).

Covers: Friday-before-due prepare date, Gross - bank charge = Net
(bank charge out of the DRIVER's pay; Mercury ACH $0 default),
one-request-per-driver+week lock / no double pay, test request
(no money moves, upgraded in place later), awaiting_recipient
until the driver is a Mercury recipient, owner-auth gating, and
the three lines on owner payouts + driver earnings.
"""
import os, sys, tempfile, time, unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest import mock

_tmp = tempfile.mkdtemp(prefix="noel-mercury-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp, "test.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "mercury-secret"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as m  # noqa: E402
from payouts import payout_amounts, previous_business_day, week_bounds  # noqa: E402

D = Decimal


class TestPureMath(unittest.TestCase):
    def test_prepare_date_is_friday_before_monday_due(self):
        w = week_bounds(2)  # Nov 30-Dec 6, due Mon Dec 14
        self.assertEqual(w["due_date"], date(2026, 12, 14))
        self.assertEqual(w["prepare_date"], date(2026, 12, 11))  # Friday
        self.assertEqual(previous_business_day(date(2026, 12, 14)),
                         date(2026, 12, 11))

    def test_gross_minus_bank_charge_equals_net(self):
        a = payout_amounts("190.00", "0")  # Mercury ACH $0
        self.assertEqual((a["gross_pay"], a["bank_charge"], a["net_pay"]),
                         (D("190.00"), D("0.00"), D("190.00")))
        a = payout_amounts("190.00", "2.50")  # charge out of driver pay
        self.assertEqual(a["net_pay"], D("187.50"))
        a = payout_amounts("1.00", "5.00")  # never negative
        self.assertEqual((a["bank_charge"], a["net_pay"]), (D("1.00"), D("0.00")))


class MercuryPayoutCase(unittest.TestCase):
    def setUp(self):
        with m.app.app_context():
            m.db.drop_all(); m.db.create_all()
            d = m.Driver(name="Test Driver", phone="5550002222",
                         email="d@test.com", car_model="Cadillac CT6",
                         car_colour="Black", plate="TEST2", token="tok-mercury")
            m.db.session.add(d); m.db.session.commit()
            self.driver_id = d.id
            # Two completed rides in week 2 (Nov 30-Dec 6, due Dec 14,
            # prepare Fri Dec 11): $95 + $95 = $190 gross.
            for day in (1, 2):
                m.db.session.add(m.Booking(
                    customer_name="C", phone="555", email="c@test.com",
                    pickup="JFK", dropoff="NYC", date="2026-12-01",
                    time="12:00", ride_type="one_way", status="completed",
                    fare_total=D("162.00"), driver_earnings=D("95.00"),
                    accepted_driver_id=self.driver_id,
                    completed_at=datetime(2026, 12, day, 15, 0,
                                          tzinfo=timezone.utc)))
            m.db.session.commit()
        self.client = m.app.test_client()

    def owner(self):
        with self.client.session_transaction() as s:
            s["owner"] = True; s["owner_authed_at"] = time.time()

    def test_unauthenticated_is_gated(self):
        fresh = m.app.test_client()
        self.assertEqual(fresh.post("/api/owner/prepare-payout-requests",
                                    json={}).status_code, 401)
        self.assertEqual(fresh.get("/api/owner/payout-requests").status_code, 401)
        self.assertEqual(fresh.post("/api/owner/payout-requests/test",
                                    json={"driver_id": self.driver_id,
                                          "week_index": 2}).status_code, 401)

    def test_test_request_no_money_then_upgraded_in_place(self):
        self.owner()
        r = self.client.post("/api/owner/payout-requests/test",
                             json={"driver_id": self.driver_id, "week_index": 2})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        body = r.get_json()
        self.assertTrue(body["created"]); self.assertFalse(body["money_moved"])
        req = body["payout_request"]
        self.assertTrue(req["is_test"])
        self.assertEqual(req["status"], "test_awaiting_recipient")
        self.assertEqual((req["gross_pay"], req["bank_charge"], req["net_pay"]),
                         (190.0, 0.0, 190.0))
        self.assertEqual(req["prepare_date"], "2026-12-11")
        self.assertEqual(req["due_date"], "2026-12-14")
        self.assertIsNone(req["mercury_request_id"])
        # Second test call: same row, not created again (no double).
        r = self.client.post("/api/owner/payout-requests/test",
                             json={"driver_id": self.driver_id, "week_index": 2})
        self.assertFalse(r.get_json()["created"])
        # Before Friday Dec 11 nothing prepares; on Friday the test
        # row upgrades in place to the real request (still one row).
        with m.app.app_context():
            self.assertEqual(m.prepare_payout_requests(today=date(2026, 12, 10)), [])
            prepared = m.prepare_payout_requests(today=date(2026, 12, 11))
            self.assertEqual(len(prepared), 1)
            self.assertFalse(prepared[0]["is_test"])
            self.assertEqual(prepared[0]["status"], "awaiting_recipient")
            self.assertEqual(m.PayoutRequest.query.count(), 1)
            # Idempotent: preparing again creates nothing.
            self.assertEqual(m.prepare_payout_requests(today=date(2026, 12, 12)), [])
            self.assertEqual(m.PayoutRequest.query.count(), 1)

    def test_bank_charge_deducted_from_driver(self):
        with mock.patch.dict(os.environ, {"DRIVER_PAYOUT_BANK_FEE": "2.50"}):
            with m.app.app_context():
                prepared = m.prepare_payout_requests(today=date(2026, 12, 11))
        self.assertEqual((prepared[0]["gross_pay"], prepared[0]["bank_charge"],
                          prepared[0]["net_pay"]), (190.0, 2.5, 187.5))

    def test_recipient_then_record_mercury_no_double(self):
        with m.app.app_context():
            m.prepare_payout_requests(today=date(2026, 12, 11))
        self.owner()
        r = self.client.post(
            f"/api/owner/drivers/{self.driver_id}/mercury-recipient",
            json={"mercury_recipient_id": "rec-test-123"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        rows = self.client.get("/api/owner/payout-requests").get_json()["payout_requests"]
        self.assertEqual(rows[0]["status"], "prepared")
        self.assertTrue(rows[0]["mercury_recipient_ready"])
        r = self.client.post("/api/owner/payout-requests/record-mercury",
                             json={"driver_id": self.driver_id, "week_index": 2,
                                   "mercury_request_id": "mreq-1"})
        self.assertEqual(r.get_json()["payout_request"]["status"],
                         "awaiting_owner_approval")
        # A second, different Mercury request for the same week: refused.
        r = self.client.post("/api/owner/payout-requests/record-mercury",
                             json={"driver_id": self.driver_id, "week_index": 2,
                                   "mercury_request_id": "mreq-2"})
        self.assertEqual(r.status_code, 409)

    def test_three_lines_owner_and_driver(self):
        with m.app.app_context():
            m.prepare_payout_requests(today=date(2026, 12, 11))
        self.owner()
        payouts = self.client.get("/api/owner/payouts").get_json()
        row = [p for p in payouts if p["index"] == 2][0]
        self.assertEqual((row["gross_pay"], row["bank_charge"], row["net_pay"]),
                         (190.0, 0.0, 190.0))
        self.assertEqual(row["payout_request"]["status"], "awaiting_recipient")
        self.assertFalse(row["mercury_recipient_ready"])
        body = self.client.get("/api/drivers/me/earnings",
                               headers={"X-Driver-Token": "tok-mercury"}).get_json()
        week = [w for w in body["weeks"] if w["index"] == 2][0]
        self.assertEqual((week["gross_pay"], week["bank_charge"], week["net_pay"]),
                         (190.0, 0.0, 190.0))
        self.assertNotIn("total_fares", week)

    def test_cron_bearer_secret(self):
        with mock.patch.dict(os.environ, {"PAYOUT_CRON_SECRET": "cron-test-secret"}):
            fresh = m.app.test_client()
            r = fresh.post("/api/owner/prepare-payout-requests", json={},
                           headers={"Authorization": "Bearer wrong"})
            self.assertEqual(r.status_code, 401)
            r = fresh.post("/api/owner/prepare-payout-requests", json={},
                           headers={"Authorization": "Bearer cron-test-secret"})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
