"""Tests for owner dashboard Phase 2 backend (owner decision
2026-12-10): analytics, driver stats, payout CSV statement, support
inbox triage (read/reply/category), prioritized notifications, and
the REMOVED destructive endpoints (clear-rides, single driver
remove, single ride remove — clear-drivers is KEPT).

Money rules pinned here: analytics counts only completed rides with
a succeeded/captured payment and no refund, bucketed by New York
completion date; profit reuses booking_profit(), so a toll inside
both the customer total and driver earnings never counts as profit.

Run:  python -m unittest discover -s tests -v
"""

import csv
import io
import os
import secrets
import sys
import tempfile
import unittest
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

# --- test env BEFORE importing the app -------------------------------------
_tmpdir = tempfile.mkdtemp(prefix="noel-owner-analytics-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "analytics.db")
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "owner-analytics-secret-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402

NY = ZoneInfo("America/New_York")


def ny_dt(day, hour=12, minute=0):
    return datetime.combine(day, time(hour, minute), tzinfo=NY).astimezone(timezone.utc)


class OwnerAnalyticsCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        self._seq = 0
        self.today = app_module._today_ny()

    # -- seed helpers ------------------------------------------------------
    def make_driver(self, name="Analytics Driver", available=False):
        self._seq += 1
        with app_module.app.app_context():
            d = app_module.Driver(
                name=name, phone=f"+1555060{self._seq:04d}",
                email=f"analytics{self._seq}@test.com",
                car_model="Cadillac CT6", car_colour="Black",
                plate=f"AN{self._seq:05d}", token=secrets.token_hex(16),
                available=available)
            app_module.db.session.add(d)
            app_module.db.session.commit()
            return d.id

    def make_booking(self, status="completed", completed_day=None,
                     fare="200.00", driver_pay="100.00", waiting="0.00",
                     tax="0.00", toll="0.00", driver_id=None,
                     payout_paid=False, customer="Analytics Customer"):
        self._seq += 1
        day = completed_day or self.today
        with app_module.app.app_context():
            b = app_module.Booking(
                customer_name=customer, phone=f"+1555061{self._seq:04d}",
                email="analytics@test.com", pickup="JFK Airport",
                dropoff="Times Square, New York",
                date=day.isoformat(), time="12:00", ride_type="one_way",
                status=status, fare_total=Decimal(fare),
                driver_earnings=Decimal(driver_pay),
                waiting_charge=Decimal(waiting), fare=Decimal(fare),
                tax=Decimal(tax), toll=Decimal(toll),
                accepted_driver_id=driver_id, payout_paid=payout_paid,
                completed_at=(ny_dt(day, 15)
                              if completed_day and status == "completed" else None),
                created_at=ny_dt(day, 9))
            app_module.db.session.add(b)
            app_module.db.session.commit()
            return b.id

    def pay(self, booking_id, amount, status="succeeded", captured_amount=None):
        self._seq += 1
        with app_module.app.app_context():
            app_module.db.session.add(app_module.Payment(
                booking_id=booking_id, amount=Decimal(amount),
                captured_amount=(Decimal(captured_amount)
                                 if captured_amount is not None else None),
                status=status, test=True,
                stripe_test_id=f"pi_test_analytics_{self._seq}"))
            app_module.db.session.commit()

    def owner_login(self):
        resp = self.client.post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])

    def analytics(self, **qs):
        return self.client.get("/api/owner/analytics", query_string=qs)

    # -- auth ---------------------------------------------------------------
    def test_phase2_endpoints_require_owner(self):
        for url in ("/api/owner/analytics", "/api/owner/driver-stats",
                    "/api/owner/payouts/statement?driver_id=1&week_index=0",
                    "/api/owner/notifications"):
            self.assertEqual(self.client.get(url).status_code, 401, url)
        self.assertEqual(
            self.client.post("/api/owner/support-messages/1/read",
                             json={}).status_code, 401)
        self.assertEqual(
            self.client.post("/api/owner/support-messages/1/reply",
                             json={"text": "hi"}).status_code, 401)

    # -- analytics: zero state + ranges --------------------------------------
    def test_analytics_zero_state_today(self):
        self.owner_login()
        data = self.analytics().get_json()
        self.assertEqual(data["range"], "today")
        self.assertEqual(data["from"], self.today.isoformat())
        self.assertEqual(data["to"], self.today.isoformat())
        self.assertEqual(data["totals"], {
            "revenue": 0.0, "profit": 0.0, "driver_earnings": 0.0,
            "customer_payments": 0.0, "rides": 0})
        self.assertEqual(len(data["series_daily"]), 1)
        self.assertEqual(data["series_daily"][0]["date"],
                         self.today.isoformat())
        self.assertEqual(data["series_daily"][0]["rides"], 0)
        self.assertEqual(len(data["series_weekly"]), 1)
        self.assertEqual(len(data["series_monthly"]), 1)
        self.assertEqual(data["cards"], {
            "today_revenue": 0.0, "today_profit": 0.0,
            "total_bookings": 0, "completed_rides": 0, "active_rides": 0,
            "available_drivers": 0, "pending_driver_payments": 0.0})

    def test_analytics_week_and_month_bounds(self):
        self.owner_login()
        week = app_module.week_for(self.today)
        data = self.analytics(range="week").get_json()
        self.assertEqual(data["from"], week["start"].isoformat())
        self.assertEqual(data["to"], week["end"].isoformat())
        self.assertEqual(len(data["series_daily"]), 7)
        self.assertEqual(data["series_weekly"][0]["week_start"],
                         week["start"].isoformat())
        self.assertEqual(data["series_weekly"][0]["due_date"],
                         week["due_date"].isoformat())

        import calendar as _calendar
        last = _calendar.monthrange(self.today.year, self.today.month)[1]
        data = self.analytics(range="month").get_json()
        self.assertEqual(data["from"],
                         date(self.today.year, self.today.month, 1).isoformat())
        self.assertEqual(data["to"],
                         date(self.today.year, self.today.month, last).isoformat())
        self.assertEqual(len(data["series_daily"]), last)
        self.assertEqual(data["series_monthly"][0]["month"],
                         f"{self.today.year:04d}-{self.today.month:02d}")

    def test_analytics_custom_range_and_validation(self):
        for offset in (0, 1, 40):
            bid = self.make_booking(
                completed_day=self.today - timedelta(days=offset))
            self.pay(bid, "200.00")
        self.owner_login()
        start = self.today - timedelta(days=1)
        data = self.analytics(range="custom", **{
            "from": start.isoformat(), "to": self.today.isoformat()}).get_json()
        self.assertEqual(data["totals"]["rides"], 2)
        self.assertAlmostEqual(data["totals"]["revenue"], 400.00)
        self.assertEqual(len(data["series_daily"]), 2)
        self.assertEqual(sum(r["rides"] for r in data["series_weekly"]), 2)
        self.assertEqual(sum(r["rides"] for r in data["series_monthly"]), 2)

        self.assertEqual(self.analytics(range="custom").status_code, 400)
        self.assertEqual(self.analytics(
            range="custom", **{"from": "bogus", "to": "2026-01-01"}
        ).status_code, 400)
        self.assertEqual(self.analytics(
            range="custom", **{"from": self.today.isoformat(),
                               "to": start.isoformat()}).status_code, 400)
        too_wide = self.today - timedelta(days=366)
        self.assertEqual(self.analytics(
            range="custom", **{"from": too_wide.isoformat(),
                               "to": self.today.isoformat()}).status_code, 400)
        self.assertEqual(self.analytics(range="bogus").status_code, 400)

    # -- analytics: money math ------------------------------------------------
    def test_analytics_toll_pass_through_and_captured_amount(self):
        # Toll $16.79 sits inside BOTH fare_total and driver earnings:
        # profit must be revenue - driver share with no toll counted.
        bid = self.make_booking(completed_day=self.today, fare="217.61",
                                driver_pay="119.25", waiting="12.00",
                                toll="16.79")
        # Authorized hold was higher; only the captured amount landed.
        self.pay(bid, "250.00", status="captured", captured_amount="229.61")
        self.owner_login()
        totals = self.analytics().get_json()["totals"]
        self.assertAlmostEqual(totals["revenue"], 229.61)
        self.assertAlmostEqual(totals["driver_earnings"], 119.25)
        self.assertAlmostEqual(totals["profit"], 110.36)
        self.assertAlmostEqual(totals["customer_payments"], 229.61)
        self.assertEqual(totals["rides"], 1)

    def test_analytics_only_completed_paid_not_refunded(self):
        good = self.make_booking(completed_day=self.today)
        self.pay(good, "200.00")
        cancelled = self.make_booking(status="cancelled", completed_day=None)
        self.pay(cancelled, "200.00")
        self.make_booking(completed_day=self.today, customer="Unpaid")
        held = self.make_booking(completed_day=self.today, customer="Held")
        self.pay(held, "200.00", status="authorized")
        refunded = self.make_booking(completed_day=self.today,
                                     customer="Refunded")
        self.pay(refunded, "200.00")
        self.pay(refunded, "200.00", status="refunded")
        offered = self.make_booking(status="offered", completed_day=None)
        self.pay(offered, "200.00")

        self.owner_login()
        data = self.analytics().get_json()
        self.assertEqual(data["totals"]["rides"], 1)
        self.assertAlmostEqual(data["totals"]["revenue"], 200.00)
        self.assertAlmostEqual(data["totals"]["profit"], 100.00)
        cards = data["cards"]
        self.assertEqual(cards["total_bookings"], 6)
        self.assertEqual(cards["completed_rides"], 4)
        self.assertEqual(cards["active_rides"], 1)
        self.assertAlmostEqual(cards["today_revenue"], 200.00)
        self.assertAlmostEqual(cards["today_profit"], 100.00)
        # Pending = /summary driver_owed rule: completed, not
        # refunded, not payout_paid (paid or not). Good + unpaid +
        # held = 3 x $100; refunded excluded.
        self.assertAlmostEqual(cards["pending_driver_payments"], 300.00)

    def test_analytics_cards_available_drivers_and_paid_payout(self):
        self.make_driver(available=True)
        self.make_driver(available=False)
        bid = self.make_booking(completed_day=self.today, payout_paid=True)
        self.pay(bid, "200.00")
        self.owner_login()
        cards = self.analytics().get_json()["cards"]
        self.assertEqual(cards["available_drivers"], 1)
        self.assertAlmostEqual(cards["pending_driver_payments"], 0.00)

    # -- driver stats ----------------------------------------------------------
    def test_driver_stats(self):
        driver_id = self.make_driver(name="Stats Driver")
        other_id = self.make_driver(name="Idle Driver")
        week = app_module.week_for(self.today)
        prev_week_day = week["start"] - timedelta(days=1)
        # This week: one paid-out ride. Previous week: one unpaid.
        self.make_booking(completed_day=self.today, driver_id=driver_id,
                          driver_pay="100.00", payout_paid=True)
        self.make_booking(completed_day=prev_week_day, driver_id=driver_id,
                          driver_pay="80.00")
        # Refunded and cancelled rides never count toward payout stats.
        refunded = self.make_booking(completed_day=self.today,
                                     driver_id=driver_id, driver_pay="999.00")
        self.pay(refunded, "200.00", status="refunded")
        self.make_booking(status="cancelled", completed_day=None,
                          driver_id=driver_id, driver_pay="999.00")

        self.owner_login()
        rows = self.client.get("/api/owner/driver-stats").get_json()
        by_id = {r["driver_id"]: r for r in rows}
        stats = by_id[driver_id]
        self.assertEqual(stats["completed_rides"], 2)
        self.assertAlmostEqual(stats["total_earnings"], 180.00)
        self.assertAlmostEqual(stats["paid_amount"], 100.00)
        self.assertAlmostEqual(stats["unpaid_amount"], 80.00)
        history = stats["payment_history"]
        self.assertEqual(len(history), 2)
        self.assertLess(history[0]["week_index"], history[1]["week_index"])
        self.assertFalse(history[0]["paid"])
        self.assertAlmostEqual(history[0]["total_earnings"], 80.00)
        self.assertTrue(history[1]["paid"])
        self.assertEqual(history[1]["week_start"], week["start"].isoformat())
        self.assertEqual(history[1]["due_date"], week["due_date"].isoformat())
        idle = by_id[other_id]
        self.assertEqual(idle["completed_rides"], 0)
        self.assertEqual(idle["payment_history"], [])

    # -- payout CSV statement ---------------------------------------------------
    def test_payout_statement_csv(self):
        driver_id = self.make_driver(name="Statement Driver")
        week = app_module.week_for(self.today)
        bid = self.make_booking(completed_day=self.today, driver_id=driver_id,
                                driver_pay="102.46", payout_paid=True)
        bid2 = self.make_booking(completed_day=self.today, driver_id=driver_id,
                                 driver_pay="50.00")
        self.owner_login()
        resp = self.client.get(
            "/api/owner/payouts/statement",
            query_string={"driver_id": driver_id,
                          "week_index": week["index"]})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        self.assertIn("text/csv", resp.content_type)
        self.assertIn(
            f"filename=noel-payout-driver-{driver_id}-week-{week['index']}.csv",
            resp.headers["Content-Disposition"])
        rows = list(csv.reader(io.StringIO(resp.get_data(as_text=True))))
        self.assertEqual(rows[0], ["driver_name", "Statement Driver"])
        self.assertIn(["week_start", week["start"].isoformat()], rows)
        self.assertIn(["week_end", week["end"].isoformat()], rows)
        self.assertIn(["due_date", week["due_date"].isoformat()], rows)
        header = rows.index(["booking_id", "completed_date", "route",
                             "earnings", "payout_paid"])
        ride_rows = rows[header + 1:header + 3]
        self.assertEqual({r[0] for r in ride_rows}, {str(bid), str(bid2)})
        self.assertEqual({r[3] for r in ride_rows}, {"102.46", "50.00"})
        self.assertEqual({r[4] for r in ride_rows}, {"true", "false"})
        self.assertEqual(rows[-1][0], "total")
        self.assertEqual(rows[-1][3], "152.46")

        # Unknown driver / empty week / missing params.
        self.assertEqual(self.client.get(
            "/api/owner/payouts/statement",
            query_string={"driver_id": 999999,
                          "week_index": week["index"]}).status_code, 404)
        self.assertEqual(self.client.get(
            "/api/owner/payouts/statement",
            query_string={"driver_id": driver_id,
                          "week_index": week["index"] - 52}).status_code, 404)
        self.assertEqual(self.client.get(
            "/api/owner/payouts/statement").status_code, 400)

    # -- support triage ---------------------------------------------------------
    def test_support_category_read_reply(self):
        lost = self.client.post(
            "/api/support-messages",
            json={"text": "I lost my phone in the car"}).get_json()["message"]
        complaint = self.client.post(
            "/api/support-messages",
            json={"text": "I have a complaint about my ride"}
        ).get_json()["message"]
        general = self.client.post(
            "/api/support-messages",
            json={"text": "How do I book?"}).get_json()["message"]
        # Old row with no stored category: derived on read.
        with app_module.app.app_context():
            old = app_module.SupportMessage(
                text="I forgot my bag", flagged=True, category=None)
            app_module.db.session.add(old)
            app_module.db.session.commit()
            old_id = old.id

        self.owner_login()
        rows = {r["id"]: r for r in
                self.client.get("/api/owner/support-messages").get_json()}
        self.assertEqual(rows[lost["id"]]["category"], "lost_item")
        self.assertEqual(rows[complaint["id"]]["category"], "complaint")
        self.assertEqual(rows[general["id"]]["category"], "general")
        self.assertEqual(rows[old_id]["category"], "lost_item")
        self.assertFalse(rows[lost["id"]]["read"])
        self.assertIsNone(rows[lost["id"]]["reply_text"])

        resp = self.client.post(
            f"/api/owner/support-messages/{lost['id']}/read", json={})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["message"]["read"])
        self.assertEqual(self.client.post(
            "/api/owner/support-messages/999999/read",
            json={}).status_code, 404)

        resp = self.client.post(
            f"/api/owner/support-messages/{complaint['id']}/reply",
            json={"text": "  Sorry about that, we are looking into it.  "})
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["delivered"])
        self.assertIn("no email was sent", body["note"])
        self.assertEqual(body["message"]["reply_text"],
                         "Sorry about that, we are looking into it.")
        self.assertTrue(body["message"]["read"])
        self.assertIsNotNone(body["message"]["replied_at"])
        for payload in ({}, {"text": ""}, {"text": "   "}, {"text": 5}):
            self.assertEqual(self.client.post(
                f"/api/owner/support-messages/{general['id']}/reply",
                json=payload).status_code, 400, payload)

    # -- notifications ------------------------------------------------------------
    def test_notifications_priority_and_sources(self):
        driver_id = self.make_driver(name="Notify Driver")
        with app_module.app.app_context():
            db = app_module.db
            db.session.add(app_module.DriverDocument(
                driver_id=driver_id, doc_type="dmv_license", file=b"x",
                mime="image/jpeg", original_name="dmv.jpg",
                expires_on=self.today - timedelta(days=2)))
            db.session.add(app_module.DriverDocument(
                driver_id=driver_id, doc_type="tlc_license", file=b"x",
                mime="image/jpeg", original_name="tlc.jpg",
                expires_on=self.today + timedelta(days=3)))
            db.session.add(app_module.DocumentFlag(
                name="Flagged Person", doc_type="dmv_license",
                doc_label="DMV license", reason="expired",
                detail="Document already expired"))
            db.session.commit()
        # Unpaid payout long past due.
        old_bid = self.make_booking(
            completed_day=self.today - timedelta(days=30),
            driver_id=driver_id, driver_pay="90.00")
        # Booking events: cancelled (urgent) + normal.
        with app_module.app.app_context():
            db = app_module.db
            db.session.add(app_module.BookingEvent(
                booking_id=old_bid, type="customer_cancelled",
                message="Customer cancelled booking."))
            db.session.add(app_module.BookingEvent(
                booking_id=old_bid, type="booking_received",
                message="Booking received."))
            db.session.commit()
        self.client.post("/api/support-messages",
                         json={"text": "I have a problem, escalate this"})
        self.client.post("/api/support-messages",
                         json={"text": "What areas do you cover?"})
        read_resp = self.client.post("/api/support-messages",
                                     json={"text": "Already seen question"})
        read_id = read_resp.get_json()["message"]["id"]

        self.owner_login()
        self.client.post(f"/api/owner/support-messages/{read_id}/read",
                         json={})
        data = self.client.get("/api/owner/notifications").get_json()
        notes = data["notifications"]
        self.assertEqual(data["unread_support"], 2)
        self.assertEqual(data["urgent_count"],
                         sum(1 for n in notes if n["priority"] == "urgent"))
        # Urgent first.
        priorities = [n["priority"] for n in notes]
        self.assertEqual(priorities,
                         sorted(priorities, key=lambda p: p != "urgent"))
        by_type = {}
        for n in notes:
            by_type.setdefault(n["type"], []).append(n)
        self.assertEqual(by_type["document_expired"][0]["priority"], "urgent")
        self.assertEqual(by_type["document_expiring"][0]["priority"], "normal")
        self.assertEqual(by_type["payout_overdue"][0]["priority"], "urgent")
        self.assertIn("$90.00", by_type["payout_overdue"][0]["message"])
        self.assertEqual(by_type["support_flagged"][0]["priority"], "urgent")
        self.assertEqual(by_type["support_unread"][0]["priority"], "normal")
        self.assertEqual(by_type["customer_cancelled"][0]["priority"], "urgent")
        self.assertEqual(by_type["customer_cancelled"][0]["booking_id"], old_bid)
        self.assertEqual(by_type["booking_received"][0]["priority"], "normal")
        self.assertEqual(by_type["document_flag"][0]["priority"], "normal")
        # The read support message is not a notification.
        self.assertNotIn("Already seen question",
                         [n["message"] for n in notes])

    def test_notifications_empty(self):
        self.owner_login()
        data = self.client.get("/api/owner/notifications").get_json()
        self.assertEqual(data, {"notifications": [], "urgent_count": 0,
                                "unread_support": 0})

    def test_delete_alert_card_keeps_underlying_record(self):
        # 🗑 on an alert card (owner 2026-12-22): the card leaves
        # both feeds, the booking event itself is kept.
        bid = self.make_booking(completed_day=self.today)
        with app_module.app.app_context():
            ev = app_module.BookingEvent(
                booking_id=bid, type="customer_cancelled",
                message="Customer cancelled booking.")
            app_module.db.session.add(ev)
            app_module.db.session.commit()
            event_id = ev.id
        key = f"booking-event-{event_id}"
        # Owner-only.
        self.assertEqual(self.client.post(
            "/api/owner/notifications/delete",
            json={"id": key}).status_code, 401)
        self.owner_login()
        notes = self.client.get(
            "/api/owner/notifications").get_json()["notifications"]
        self.assertIn(key, [n["id"] for n in notes])
        resp = self.client.post("/api/owner/notifications/delete",
                                json={"id": key})
        self.assertEqual(resp.status_code, 200)
        # Idempotent second delete.
        self.assertEqual(self.client.post(
            "/api/owner/notifications/delete",
            json={"id": key}).status_code, 200)
        notes = self.client.get(
            "/api/owner/notifications").get_json()["notifications"]
        self.assertNotIn(key, [n["id"] for n in notes])
        alerts = self.client.get("/api/owner/alerts").get_json()
        self.assertNotIn(event_id, [a["id"] for a in alerts])
        with app_module.app.app_context():
            self.assertIsNotNone(
                app_module.db.session.get(
                    app_module.BookingEvent, event_id))
        # Unknown keys are refused.
        self.assertEqual(self.client.post(
            "/api/owner/notifications/delete",
            json={"id": "bogus-1"}).status_code, 400)

    # -- removed destructive endpoints ---------------------------------------------
    def test_removed_endpoints_404_and_data_survives(self):
        driver_id = self.make_driver()
        bid = self.make_booking(completed_day=self.today, driver_id=driver_id)
        self.pay(bid, "200.00")
        self.owner_login()
        for url in ("/api/owner/clear-rides",
                    f"/api/owner/drivers/{driver_id}/remove",
                    f"/api/owner/bookings/{bid}/remove"):
            resp = self.client.post(url, json={"pin": "9999"})
            self.assertIn(resp.status_code, (404, 405), url)
            resp = self.client.get(url)
            self.assertIn(resp.status_code, (404, 405), url)
        with app_module.app.app_context():
            self.assertEqual(app_module.Booking.query.count(), 1)
            self.assertEqual(app_module.Driver.query.count(), 1)
            self.assertEqual(app_module.Payment.query.count(), 1)
        # clear-drivers is KEPT (PIN-guarded POST only).
        self.assertEqual(
            self.client.get("/api/owner/clear-drivers").status_code, 405)


if __name__ == "__main__":
    unittest.main()
