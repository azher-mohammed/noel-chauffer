"""Tests for the driver portal redesign backend (owner approved
2026-12-10): cancelled rides, earnings statement CSV, driver support
tickets + owner triage, emergency alert, document review status,
notifications feed, and profile edit.

Rules pinned here:
- Every new driver endpoint is token-scoped: 401 without a token,
  and a driver only ever sees his own records.
- Earnings-only: no fare / miles / customer price in any new driver
  payload or the CSV.
- Document review status defaults to "approved" for documents
  stored before review existed, and never blocks going online;
  expired-document blocking is unchanged.
- Payout weeks stay anchored 2026-11-16, due start + 7 days.

Run:  python -m unittest discover -s tests -v
"""

import csv
import io
import os
import sys
import tempfile
import unittest
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

# --- test env BEFORE importing the app -------------------------------------
_tmpdir = tempfile.mkdtemp(prefix="noel-driver-portal-v2-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "test.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "driver-portal-v2-secret-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
from payouts import week_for  # noqa: E402

NY = ZoneInfo("America/New_York")
BANNED_KEYS = {"fare", "fare_total", "miles", "total", "customer_total",
               "gratuity", "tax", "toll", "booking_fee"}


def ny_dt(day, hour=12, minute=0):
    return datetime.combine(day, time(hour, minute),
                            tzinfo=NY).astimezone(timezone.utc)


def assert_no_banned_keys(case, payload):
    if isinstance(payload, dict):
        case.assertFalse(BANNED_KEYS & set(payload),
                         "banned keys in %r" % (payload,))
        for value in payload.values():
            assert_no_banned_keys(case, value)
    elif isinstance(payload, list):
        for value in payload:
            assert_no_banned_keys(case, value)


class DriverPortalV2Case(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        self._seq = 0
        self.today = app_module._today_ny()

    # -- seed helpers -------------------------------------------------------
    def make_driver(self, name="Portal Driver"):
        self._seq += 1
        token = "portal-token-%d" % self._seq
        with app_module.app.app_context():
            d = app_module.Driver(
                name=name, phone="+1555070%04d" % self._seq,
                email="portal%d@test.com" % self._seq,
                car_model="Cadillac CT6", car_colour="Black",
                plate="PV%05d" % self._seq, token=token,
                available=False)
            app_module.db.session.add(d)
            app_module.db.session.commit()
            return d.id, token

    def make_booking(self, driver_id=None, status="completed", day=None,
                     fare="999.00", driver_pay="100.00",
                     payout_paid=False, customer="Portal Customer",
                     pickup="JFK Airport", dropoff="Times Square, New York",
                     ride_time="12:00"):
        self._seq += 1
        day = day or self.today
        with app_module.app.app_context():
            b = app_module.Booking(
                customer_name=customer, phone="+1555071%04d" % self._seq,
                email="portal-customer@test.com", pickup=pickup,
                dropoff=dropoff, miles=Decimal("42.0"),
                date=day.isoformat(), time=ride_time, ride_type="one_way",
                vehicle_class="sedan", status=status,
                fare_total=Decimal(fare),
                driver_earnings=Decimal(driver_pay),
                fare=Decimal(fare), tax=Decimal("0.00"),
                toll=Decimal("0.00"), accepted_driver_id=driver_id,
                payout_paid=payout_paid,
                completed_at=(ny_dt(day, 15) if status == "completed"
                              else None),
                created_at=ny_dt(day, 9))
            app_module.db.session.add(b)
            app_module.db.session.commit()
            return b.id

    def make_doc(self, driver_id, doc_type="drivers_license",
                 expires_on=None, review_status="__default__"):
        with app_module.app.app_context():
            kwargs = {}
            if review_status != "__default__":
                kwargs["review_status"] = review_status
            doc = app_module.DriverDocument(
                driver_id=driver_id, doc_type=doc_type, file=b"photo",
                mime="image/jpeg", original_name="doc.jpg",
                expires_on=expires_on, **kwargs)
            app_module.db.session.add(doc)
            app_module.db.session.commit()
            return doc.id

    def headers(self, token):
        return {"X-Driver-Token": token}

    def owner_login(self):
        resp = self.client.post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(resp.status_code, 200)

    # -- auth ----------------------------------------------------------------
    def test_new_driver_endpoints_require_token(self):
        for method, url in (
                ("GET", "/api/drivers/me/cancelled-rides"),
                ("GET", "/api/drivers/me/earnings/statement"),
                ("GET", "/api/drivers/me/support"),
                ("POST", "/api/drivers/me/support"),
                ("POST", "/api/drivers/me/emergency"),
                ("GET", "/api/drivers/me/notifications"),
                ("POST", "/api/drivers/me/profile")):
            resp = self.client.open(url, method=method, json={})
            self.assertEqual(resp.status_code, 401, url)
            resp = self.client.open(
                url, method=method, json={},
                headers={"X-Driver-Token": "not-a-real-token"})
            self.assertEqual(resp.status_code, 401, url)

    def test_owner_driver_support_endpoints_require_owner(self):
        self.assertEqual(
            self.client.get("/api/owner/driver-support").status_code, 401)
        for url in ("/api/owner/driver-support/1/reply",
                    "/api/owner/driver-support/1/status",
                    "/api/owner/driver-support/1/read",
                    "/api/owner/documents/1/review"):
            self.assertEqual(
                self.client.post(url, json={}).status_code, 401, url)

    # -- cancelled rides ------------------------------------------------------
    def test_cancelled_rides_own_only_and_earnings_only_shape(self):
        driver_id, token = self.make_driver()
        other_id, _ = self.make_driver("Other Driver")
        mine = self.make_booking(driver_id, status="cancelled",
                                 customer="Mine Cancelled")
        self.make_booking(other_id, status="cancelled",
                          customer="Theirs Cancelled")
        self.make_booking(driver_id, status="completed")
        resp = self.client.get("/api/drivers/me/cancelled-rides",
                               headers=self.headers(token))
        self.assertEqual(resp.status_code, 200)
        rides = resp.get_json()["cancelled_rides"]
        self.assertEqual([r["id"] for r in rides], [mine])
        ride = rides[0]
        self.assertEqual(ride["passenger_name"], "Mine Cancelled")
        self.assertEqual(ride["status"], "cancelled")
        self.assertEqual(ride["route"],
                         "JFK Airport to Times Square, New York")
        self.assertEqual(ride["date"], self.today.isoformat())
        assert_no_banned_keys(self, rides)
        self.assertNotIn("earnings", ride)
        self.assertNotIn("999", resp.get_data(as_text=True))

    # -- earnings statement ---------------------------------------------------
    def test_statement_csv_all_and_week_filter_no_fare(self):
        driver_id, token = self.make_driver()
        other_id, _ = self.make_driver("Other Driver")
        old_day = self.today - timedelta(days=21)
        recent = self.make_booking(driver_id, day=self.today,
                                   driver_pay="100.00", payout_paid=True)
        old = self.make_booking(driver_id, day=old_day,
                                driver_pay="80.00")
        self.make_booking(other_id, day=self.today, driver_pay="555.00")
        self.make_booking(driver_id, status="cancelled", day=self.today)

        resp = self.client.get("/api/drivers/me/earnings/statement",
                               headers=self.headers(token))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp.content_type)
        self.assertIn("attachment", resp.headers["Content-Disposition"])
        text = resp.get_data(as_text=True)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0], ["date", "booking_id", "route",
                                   "earnings", "payout_status"])
        self.assertEqual([r[1] for r in rows[1:]],
                         [str(old), str(recent)])  # oldest first
        self.assertEqual(rows[1][3:], ["80.00", "unpaid"])
        self.assertEqual(rows[2][3:], ["100.00", "paid"])
        for banned in ("fare", "miles", "999", "555"):
            self.assertNotIn(banned, text.lower())

        week_index = week_for(self.today)["index"]
        resp = self.client.get(
            "/api/drivers/me/earnings/statement",
            query_string={"week_index": week_index},
            headers=self.headers(token))
        rows = list(csv.reader(io.StringIO(resp.get_data(as_text=True))))
        self.assertEqual([r[1] for r in rows[1:]], [str(recent)])
        self.assertIn("week-%d" % week_index,
                      resp.headers["Content-Disposition"])

        resp = self.client.get(
            "/api/drivers/me/earnings/statement",
            query_string={"week": "current"},
            headers=self.headers(token))
        rows = list(csv.reader(io.StringIO(resp.get_data(as_text=True))))
        self.assertEqual([r[1] for r in rows[1:]], [str(recent)])

        resp = self.client.get(
            "/api/drivers/me/earnings/statement",
            query_string={"week_index": "abc"},
            headers=self.headers(token))
        self.assertEqual(resp.status_code, 400)

    def test_statement_empty_is_header_only_csv(self):
        _, token = self.make_driver()
        resp = self.client.get("/api/drivers/me/earnings/statement",
                               headers=self.headers(token))
        self.assertEqual(resp.status_code, 200)
        rows = list(csv.reader(io.StringIO(resp.get_data(as_text=True))))
        self.assertEqual(rows, [["date", "booking_id", "route",
                                 "earnings", "payout_status"]])

    # -- support tickets --------------------------------------------------------
    def test_support_create_list_own_only_and_owner_reply(self):
        driver_id, token = self.make_driver()
        _, other_token = self.make_driver("Other Driver")

        resp = self.client.post(
            "/api/drivers/me/support",
            json={"category": "payment", "message": "Payout question"},
            headers=self.headers(token))
        self.assertEqual(resp.status_code, 201)
        ticket = resp.get_json()["ticket"]
        self.assertEqual(ticket["category"], "payment")
        self.assertEqual(ticket["status"], "replied")  # auto-reply 2026-12-22
        self.assertTrue(ticket["reply_text"])
        self.assertFalse(ticket["flagged"])

        resp = self.client.post(
            "/api/drivers/me/support", json={"message": "  "},
            headers=self.headers(token))
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post(
            "/api/drivers/me/support",
            json={"category": "nonsense", "message": "Hello"},
            headers=self.headers(token))
        self.assertEqual(resp.get_json()["ticket"]["category"], "other")

        mine = self.client.get("/api/drivers/me/support",
                               headers=self.headers(token)).get_json()
        self.assertEqual(len(mine["tickets"]), 2)
        theirs = self.client.get(
            "/api/drivers/me/support",
            headers=self.headers(other_token)).get_json()
        self.assertEqual(theirs["tickets"], [])

        # Owner sees it, replies, driver reads the reply.
        self.owner_login()
        owner = self.client.get("/api/owner/driver-support").get_json()
        self.assertEqual(owner["open_count"], 0)  # auto-replied
        row = [t for t in owner["tickets"] if t["id"] == ticket["id"]][0]
        self.assertEqual(row["driver_id"], driver_id)
        self.assertEqual(row["driver_name"], "Portal Driver")
        resp = self.client.post(
            "/api/owner/driver-support/%d/reply" % ticket["id"],
            json={"text": "Paid on Monday."})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["ticket"]["status"], "replied")

        mine = self.client.get("/api/drivers/me/support",
                               headers=self.headers(token)).get_json()
        row = [t for t in mine["tickets"] if t["id"] == ticket["id"]][0]
        self.assertEqual(row["reply_text"], "Paid on Monday.")
        self.assertEqual(row["status"], "replied")

        resp = self.client.post(
            "/api/owner/driver-support/%d/status" % ticket["id"],
            json={"status": "closed"})
        self.assertEqual(resp.get_json()["ticket"]["status"], "closed")
        resp = self.client.post(
            "/api/owner/driver-support/%d/status" % ticket["id"],
            json={"status": "bogus"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.client.post(
            "/api/owner/driver-support/99999/reply",
            json={"text": "x"}).status_code, 404)

    # -- emergency --------------------------------------------------------------
    def test_emergency_creates_flagged_owner_visible_alert(self):
        driver_id, token = self.make_driver()
        other_id, _ = self.make_driver("Other Driver")
        booking_id = self.make_booking(driver_id, status="accepted",
                                       day=self.today + timedelta(days=1))
        other_booking = self.make_booking(
            other_id, status="accepted", day=self.today + timedelta(days=1))

        resp = self.client.post(
            "/api/drivers/me/emergency",
            json={"message": "Car broke down", "booking_id": booking_id,
                  "lat": 40.64, "lng": -73.78},
            headers=self.headers(token))
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["ticket"]["category"], "emergency")
        self.assertTrue(body["ticket"]["flagged"])
        self.assertEqual(body["ticket"]["latitude"], 40.64)

        # Another driver's booking and bad coordinates are refused.
        self.assertEqual(self.client.post(
            "/api/drivers/me/emergency",
            json={"booking_id": other_booking},
            headers=self.headers(token)).status_code, 404)
        self.assertEqual(self.client.post(
            "/api/drivers/me/emergency", json={"lat": 999},
            headers=self.headers(token)).status_code, 400)

        # Bare alert (no body fields) still works.
        resp = self.client.post("/api/drivers/me/emergency", json={},
                                headers=self.headers(token))
        self.assertEqual(resp.status_code, 201)

        self.owner_login()
        owner = self.client.get(
            "/api/owner/driver-support",
            query_string={"category": "emergency"}).get_json()
        self.assertEqual(len(owner["tickets"]), 2)
        notes = self.client.get("/api/owner/notifications").get_json()
        urgent = [n for n in notes["notifications"]
                  if n["type"] == "driver_emergency"]
        self.assertEqual(len(urgent), 2)
        self.assertTrue(all(n["priority"] == "urgent" for n in urgent))
        alerts = self.client.get("/api/owner/alerts").get_json()
        self.assertTrue(any(a["type"] == "emergency_alert"
                            and a["booking_id"] == booking_id
                            for a in alerts))

    # -- notifications ------------------------------------------------------------
    def test_notifications_feed_shape_and_sources(self):
        driver_id, token = self.make_driver()
        # One matching offer two days out.
        self.make_booking(None, status="offered",
                          day=self.today + timedelta(days=2))
        # Pickup within the hour.
        soon = datetime.now(NY) + timedelta(minutes=30)
        self.make_booking(driver_id, status="accepted", day=soon.date(),
                          ride_time=soon.strftime("%H:%M"))
        # Expiring document.
        self.make_doc(driver_id,
                      expires_on=self.today + timedelta(days=5))
        # Unpaid payout week already past due.
        self.make_booking(driver_id, day=self.today - timedelta(days=10),
                          driver_pay="120.00")
        # Owner reply on a support ticket.
        with app_module.app.app_context():
            ticket = app_module.DriverSupportTicket(
                driver_id=driver_id, category="general",
                message="Question", status="replied",
                reply_text="Here is the answer.",
                replied_at=datetime.now(timezone.utc))
            app_module.db.session.add(ticket)
            app_module.db.session.commit()

        resp = self.client.get("/api/drivers/me/notifications",
                               headers=self.headers(token))
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        types = {n["type"] for n in data["notifications"]}
        # Alerts are document expiry items only: no support chat,
        # offers, pickups or payouts in the feed.
        self.assertIn("document_expiring", types)
        self.assertTrue(all(t.startswith("document_") for t in types),
                        types)
        self.assertEqual(data["offers_count"], 1)
        self.assertEqual(data["support_reply_count"], 0)
        self.assertEqual(data["urgent_count"], 0)
        for note in data["notifications"]:
            for key in ("id", "type", "title", "message", "priority",
                        "created_at"):
                self.assertIn(key, note)
        # Urgent first.
        priorities = [n["priority"] for n in data["notifications"]]
        self.assertEqual(priorities,
                         sorted(priorities, key=lambda p: p != "urgent"))
        assert_no_banned_keys(self, data)
        self.assertNotIn("999", resp.get_data(as_text=True))

    def test_notifications_empty_for_quiet_driver(self):
        _, token = self.make_driver()
        data = self.client.get("/api/drivers/me/notifications",
                               headers=self.headers(token)).get_json()
        self.assertEqual(data["notifications"], [])
        self.assertEqual(data["urgent_count"], 0)
        self.assertEqual(data["offers_count"], 0)

    # -- profile edit ---------------------------------------------------------------
    def test_profile_edit_phone_and_emergency_contact_only(self):
        driver_id, token = self.make_driver()
        other_id, _ = self.make_driver("Other Driver")
        with app_module.app.app_context():
            other_phone = app_module.db.session.get(
                app_module.Driver, other_id).phone

        resp = self.client.post(
            "/api/drivers/me/profile",
            json={"phone": "+1 555-010-9999",
                  "emergency_contact": "Brother +1 555-010-8888",
                  "name": "Hacked Name", "plate": "HACKED"},
            headers=self.headers(token))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["driver"]["phone"],
                         "+1 555-010-9999")
        me = self.client.get("/api/drivers/me",
                             headers=self.headers(token)).get_json()["driver"]
        self.assertEqual(me["phone"], "+1 555-010-9999")
        self.assertEqual(me["emergency_contact"],
                         "Brother +1 555-010-8888")
        self.assertEqual(me["name"], "Portal Driver")  # ignored field
        self.assertNotEqual(me["plate"], "HACKED")

        # Validation: bad phone, duplicate phone, empty body, long text.
        self.assertEqual(self.client.post(
            "/api/drivers/me/profile", json={"phone": "12"},
            headers=self.headers(token)).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/drivers/me/profile", json={"phone": other_phone},
            headers=self.headers(token)).status_code, 409)
        self.assertEqual(self.client.post(
            "/api/drivers/me/profile", json={},
            headers=self.headers(token)).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/drivers/me/profile",
            json={"phone": "+1 555-010-7777",
                  "emergency_contact": "x" * 121},
            headers=self.headers(token)).status_code, 400)
        # The failed edit applied nothing.
        me = self.client.get("/api/drivers/me",
                             headers=self.headers(token)).get_json()["driver"]
        self.assertEqual(me["phone"], "+1 555-010-9999")

        # Clearing the emergency contact.
        resp = self.client.post(
            "/api/drivers/me/profile", json={"emergency_contact": ""},
            headers=self.headers(token))
        self.assertIsNone(resp.get_json()["driver"]["emergency_contact"])

    # -- document review status -------------------------------------------------------
    def test_doc_review_default_approved_and_owner_can_set(self):
        driver_id, token = self.make_driver()
        legacy = self.make_doc(driver_id, review_status=None)
        fresh = self.make_doc(driver_id, doc_type="tlc_license")
        me = self.client.get("/api/drivers/me",
                             headers=self.headers(token)).get_json()["driver"]
        self.assertEqual(me["doc_review_statuses"],
                         {"drivers_license": "approved",
                          "tlc_license": "approved"})

        self.owner_login()
        resp = self.client.post(
            "/api/owner/documents/%d/review" % legacy,
            json={"review_status": "rejected"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["document"]["review_status"],
                         "rejected")
        self.assertEqual(self.client.post(
            "/api/owner/documents/%d/review" % legacy,
            json={"review_status": "bogus"}).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/owner/documents/99999/review",
            json={"review_status": "approved"}).status_code, 404)

        me = self.client.get("/api/drivers/me",
                             headers=self.headers(token)).get_json()["driver"]
        self.assertEqual(me["doc_review_statuses"]["drivers_license"],
                         "rejected")
        owners = self.client.get("/api/owner/drivers").get_json()
        row = [d for d in owners if d["id"] == driver_id][0]
        self.assertEqual(row["doc_review_statuses"]["drivers_license"],
                         "rejected")
        self.assertEqual(row["doc_review_statuses"]["tlc_license"],
                         "approved")
        self.assertIn("emergency_contact", row)
        _ = fresh

    def test_review_status_never_blocks_but_expiry_still_does(self):
        driver_id, token = self.make_driver()
        self.make_doc(driver_id, review_status="rejected",
                      expires_on=self.today + timedelta(days=90))
        resp = self.client.post("/api/drivers/me/availability",
                                json={"available": True},
                                headers=self.headers(token))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["available"])

        expired_id, expired_token = self.make_driver("Expired Driver")
        self.make_doc(expired_id, review_status="approved",
                      expires_on=self.today - timedelta(days=1))
        resp = self.client.post("/api/drivers/me/availability",
                                json={"available": True},
                                headers=self.headers(expired_token))
        self.assertEqual(resp.status_code, 409)


if __name__ == "__main__":
    unittest.main()
