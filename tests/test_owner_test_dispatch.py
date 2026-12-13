"""Owner test-dispatch + tracking deep link (owner order 2026-12-13).

The owner demos driver accept + live tracking with NO real payment:
POST /api/owner/bookings/<id>/test-dispatch (owner PIN session only)
records a $0 test payment, accepts as the named driver and sets
en_route with a location. /?booking=<id> reopens the status panel.
"""
import os
import sys
import tempfile
import unittest
from decimal import Decimal

_tmpdir = tempfile.mkdtemp(prefix="noel-test-dispatch-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "test-dispatch-secret"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402


class TestDispatch(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()
        with app_module.app.app_context():
            app_module.db.create_all()
            app_module.Booking.query.delete()
            app_module.Payment.query.delete()
            app_module.Driver.query.delete()
            d = app_module.Driver(name="Azher Mohammed", phone="929-385-7597",
                                  car_model="Mercedes-Benz E-Class",
                                  car_colour="Black", plate="TEST", token="test-token")
            b = app_module.Booking(
                customer_name="Azher Mohammed", phone="929-385-7597",
                email="m.azherahmed1@gmail.com", pickup="JFK Airport",
                dropoff="Times Square", date="2026-12-14", time="10:00",
                ride_type="one_way", vehicle_class="sedan",
                status="awaiting_payment", fare_total=Decimal("200.36"),
                driver_earnings=Decimal("95"), gratuity=Decimal("0"),
                booking_fee=Decimal("0"), fare=Decimal("200.36"),
                tax=Decimal("0"), toll=Decimal("0"))
            app_module.db.session.add_all([d, b])
            app_module.db.session.commit()
            self.bid = b.id

    def test_requires_owner(self):
        r = self.client.post(f"/api/owner/bookings/{self.bid}/test-dispatch",
                             json={"driver_name": "Azher", "lat": 40.64, "lng": -73.78})
        self.assertEqual(r.status_code, 401)

    def test_dispatch_en_route_tracking(self):
        self.client.post("/api/owner/login", json={"pin": "9999"})
        r = self.client.post(f"/api/owner/bookings/{self.bid}/test-dispatch",
                             json={"driver_name": "Azher", "lat": 40.6413, "lng": -73.7781})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["booking"]["status"], "en_route")
        g = self.client.get(f"/api/bookings/{self.bid}").get_json()["booking"]
        self.assertEqual(g["driver"]["name"], "Azher Mohammed")
        self.assertTrue(g["tracking"]["visible"])
        self.assertAlmostEqual(g["tracking"]["lat"], 40.6413)
        with app_module.app.app_context():
            p = app_module.Payment.query.filter_by(booking_id=self.bid).one()
            self.assertTrue(p.test)
            self.assertEqual(Decimal(str(p.amount)), Decimal("0.00"))


if __name__ == "__main__":
    unittest.main()
