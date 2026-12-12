"""Verify owner-dashboard maths endpoints in the preview worktree.

Seeds: one completed ride (fare 194.36, waiting 10.00, driver 132.46,
tax 0.00 -> profit 71.90) completed 2026-11-20 (week 0, due 2026-11-30),
one upcoming ride dated today, one cancelled ride. Checks:
- /api/owner/summary returns total_bookings/today/upcoming/completed/
  cancelled/total_revenue/pending_payments
- /api/owner/payouts week maths: fares/waiting/tax/profit + due_date
- per-ride profit formula: fare + waiting - driver - tax
"""
import os, sys
os.environ["DATABASE_URL"] = "sqlite:////tmp/noel-math-verify.db"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["OWNER_PIN"] = "1234"
os.environ.setdefault("BOOKINGS_PAUSED", "false")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if os.path.exists("/tmp/noel-math-verify.db"):
    os.remove("/tmp/noel-math-verify.db")

import app as app_module
from datetime import datetime, timezone
from decimal import Decimal

app = app_module.app
app.config["TESTING"] = True
with app.app_context():
    app_module.db.create_all()
    d = app_module.Driver(name="Test Driver", phone="9295550100",
                          email="d@test.com", car_model="Cadillac CT6",
                          car_year=2023, car_colour="Black", plate="T00001",
                          token="test-driver-token-1")
    app_module.db.session.add(d)
    app_module.db.session.commit()
    # Completed ride, week 0 (Nov 16-22), completed Nov 20 2026.
    b1 = app_module.Booking(
        customer_name="Math Test", phone="9295550101", email="math@test.com",
        pickup="JFK Airport", dropoff="Times Square",
        date="2026-11-20", time="10:00", status="completed",
        ride_type="one_way", vehicle_class="sedan",
        fare_total=Decimal("194.36"), waiting_charge=Decimal("10.00"),
        driver_earnings=Decimal("132.46"), tax=Decimal("0.00"),
        toll=Decimal("15.00"), accepted_driver_id=d.id)
    b1.completed_at = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)
    # Upcoming ride dated today (NY date at runtime).
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    b2 = app_module.Booking(
        customer_name="Today Rider", phone="9295550102", email="today@test.com",
        pickup="Valley Stream", dropoff="JFK Airport",
        date=today, time="18:00", status="offered",
        ride_type="one_way", vehicle_class="sedan",
        fare_total=Decimal("111.13"), waiting_charge=Decimal("0.00"),
        driver_earnings=Decimal("60.00"), tax=Decimal("0.00"))
    # Cancelled ride.
    b3 = app_module.Booking(
        customer_name="Cancel Rider", phone="9295550103", email="cancel@test.com",
        pickup="LGA Airport", dropoff="Manhattan",
        date="2026-12-10", time="09:00", status="cancelled",
        ride_type="one_way", vehicle_class="sedan",
        fare_total=Decimal("150.00"), waiting_charge=Decimal("0.00"),
        driver_earnings=Decimal("0.00"), tax=Decimal("0.00"))
    app_module.db.session.add_all([b1, b2, b3])
    app_module.db.session.commit()
    # A succeeded payment for b1 so it counts in gross/revenue.
    app_module.db.session.add(app_module.Payment(
        booking_id=b1.id, status="succeeded", amount=Decimal("204.36"), stripe_test_id="test_1"))
    app_module.db.session.commit()
    b1_id = b1.id

c = app.test_client()
import time as _time
with c.session_transaction() as s:
    s["owner"] = True
    # Main (2026-11-23) also requires a timestamped PIN session.
    s["owner_authed_at"] = int(_time.time())
summ = c.get("/api/owner/summary").get_json()
print("SUMMARY:", summ)
assert summ["total_bookings"] == 3, summ
assert summ["today_bookings"] == 1, summ
assert summ["upcoming"] == 1, summ
assert summ["completed"] == 1, summ
assert summ["cancelled"] == 1, summ
assert float(summ["total_revenue"]) == 204.36, summ
assert float(summ["pending_payments"]) == 132.46, summ

payouts = c.get("/api/owner/payouts").get_json()
print("PAYOUTS:", payouts)
assert len(payouts) == 1, payouts
w = payouts[0]
assert w["start"] == "2026-11-16" and w["end"] == "2026-11-22", w
assert w["due_date"] == "2026-11-30", w  # start + 14 days
assert float(w["total_fares"]) == 194.36, w
assert float(w["total_waiting"]) == 10.00, w
assert float(w["total_earnings"]) == 132.46, w
assert float(w["total_tax"]) == 0.00, w
assert float(w["total_profit"]) == 71.90, w  # 194.36+10-132.46-0

rows = c.get("/api/owner/bookings").get_json()
b1row = [r for r in rows if r["id"] == b1_id][0]
print("B1 ROW profit:", b1row["profit"], "tax:", b1row["tax"])
assert float(b1row["profit"]) == 71.90
print("ALL MATH CHECKS PASSED")
