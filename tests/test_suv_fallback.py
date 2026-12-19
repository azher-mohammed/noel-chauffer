"""SUV fallback (owner rule 2026-12-18): if the customer did not
get a Business Class driver, send an SUV at the same Business price.
Customer fare_total and stored Business driver_earnings never change.
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

_tmpdir = tempfile.mkdtemp(prefix="noel-suv-fallback-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "suv-fallback-secret"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402


def booking(created_minutes_ago=0, pickup_hours=48, cls="sedan",
            status="offered"):
    now = datetime.now(timezone.utc)
    pickup = now + timedelta(hours=pickup_hours)
    # Pickup stored as NY wall time; approximate with UTC date/time is
    # fine here because the urgent window is hours wide.
    return SimpleNamespace(
        ride_type="one_way", vehicle_class=cls, status=status,
        date=pickup.strftime("%Y-%m-%d"), time=pickup.strftime("%H:%M"),
        created_at=now - timedelta(minutes=created_minutes_ago),
        assigned_driver_id=None, id=1, miles=18, hours=None)


def driver(model):
    return SimpleNamespace(car_model=model, vehicle_class=None, id=99)


class SuvFallbackTest(unittest.TestCase):
    def setUp(self):
        self.ctx = app_module.app.app_context()
        self.ctx.push()
        app_module.db.create_all()

    def tearDown(self):
        self.ctx.pop()

    def test_opens_after_delay(self):
        self.assertTrue(app_module.suv_fallback_open(
            booking(created_minutes_ago=16)))

    def test_opens_when_pickup_urgent(self):
        self.assertTrue(app_module.suv_fallback_open(
            booking(created_minutes_ago=0, pickup_hours=1)))

    def test_not_for_suv_or_first_booking(self):
        self.assertFalse(app_module.suv_fallback_open(
            booking(created_minutes_ago=60, cls="suv")))
        self.assertFalse(app_module.suv_fallback_open(
            booking(created_minutes_ago=60, cls="first")))

    def test_not_when_not_offered(self):
        self.assertFalse(app_module.suv_fallback_open(
            booking(created_minutes_ago=60, status="accepted")))

    def test_suv_driver_matches_after_delay(self):
        suv = driver("Cadillac Escalade")
        self.assertEqual(app_module.driver_vehicle_class(suv), "suv")
        self.assertTrue(app_module.driver_matches_booking_class(
            suv, booking(created_minutes_ago=16)))

    def test_owner_assign_allows_suv_immediately(self):
        suv = driver("Cadillac Escalade")
        self.assertTrue(app_module.driver_matches_booking_class(
            suv, booking(created_minutes_ago=0), allow_suv_fallback=True))


if __name__ == "__main__":
    unittest.main()
