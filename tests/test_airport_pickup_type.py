"""Airport pickup choice (owner order 2026-12-23): Inside pickup vs
Curbside pickup. Customer chooses in the booking form when the
pickup is an airport; the driver sees the choice automatically on
the job (offers, next-jobs, active trip) and the owner sees it in
the dashboard. No price difference.
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

_tmpdir = tempfile.mkdtemp(prefix="noel-pickup-type-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "pt.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "pickup-type-secret"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geo as geo_module  # noqa: E402
geo_module.distance_miles = lambda p, d, **k: (18.0, (40.6413, -73.7781), (40.7580, -73.9855))  # noqa: E731

import app as app_module  # noqa: E402

JFK = "John F. Kennedy International Airport (JFK), Queens, NY"
HOME = "123 Main Street, Valley Stream, NY"
FUTURE = (date.today() + timedelta(days=30)).isoformat()


def make_booking(client, pickup, dropoff, pickup_type=None, **extra):
    payload = {
        "pickup": pickup, "dropoff": dropoff, "date": FUTURE,
        "time": "10:00", "ride_type": "one_way", "passengers": 1,
        "customer_name": "Test Customer", "phone": "5165550100",
        "email": "test@example.com",
    }
    if pickup_type is not None:
        payload["pickup_type"] = pickup_type
    payload.update(extra)
    return client.post("/api/bookings", json=payload)


class PickupTypeTest(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()

    def test_inside_stored_and_returned(self):
        r = make_booking(self.client, JFK, HOME, "inside")
        self.assertEqual(r.status_code, 201, r.get_json())
        b = r.get_json()["booking"]
        self.assertEqual(b["pickup_type"], "inside")
        self.assertEqual(b["pickup_type_label"], "Inside pickup")

    def test_curbside_stored_and_same_price(self):
        r1 = make_booking(self.client, JFK, HOME, "inside")
        r2 = make_booking(self.client, JFK, HOME, "curbside")
        self.assertEqual(r2.get_json()["booking"]["pickup_type"], "curbside")
        self.assertEqual(r1.get_json()["booking"]["total"],
                         r2.get_json()["booking"]["total"])

    def test_non_airport_pickup_drops_choice(self):
        r = make_booking(self.client, HOME, JFK, "inside")
        self.assertIsNone(r.get_json()["booking"]["pickup_type"])

    def test_invalid_value_ignored_not_blocked(self):
        r = make_booking(self.client, JFK, HOME, "banana")
        self.assertEqual(r.status_code, 201)
        self.assertIsNone(r.get_json()["booking"]["pickup_type"])

    def test_driver_offer_and_trip_show_choice(self):
        r = make_booking(self.client, JFK, HOME, "inside")
        bid = r.get_json()["booking"]["id"]
        with app_module.app.app_context():
            booking = app_module.db.session.get(app_module.Booking, bid)
            booking.status = "offered"
            driver = app_module.Driver(
                name="Test Driver", email="driver-pt@example.com",
                phone="5165550101", car_model="Mercedes-Benz E-Class",
                car_colour="Black", plate="TEST123",
                token="pickup-type-test-token")
            app_module.db.session.add(driver)
            app_module.db.session.commit()
        headers = {"X-Driver-Token": "pickup-type-test-token"}
        offers = self.client.get("/api/drivers/me/offers", headers=headers)
        self.assertEqual(offers.status_code, 200)
        mine = [o for o in offers.get_json() if o["booking_id"] == bid]
        self.assertTrue(mine, offers.get_json())
        self.assertEqual(mine[0]["pickup_type"], "inside")
        self.assertEqual(mine[0]["pickup_type_label"], "Inside pickup")

    def test_frontend_has_both_options(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        html = open(os.path.join(root, "static/index.html")).read()
        self.assertIn("Inside pickup", html)
        self.assertIn("Curbside pickup", html)
        self.assertIn('id="field-pickup-type"', html)
        # Owner order 2026-12-23: the choice comes before Date.
        self.assertLess(html.index('id="field-pickup-type"'),
                        html.index('id="bk-date"'))
        # Owner order 2026-12-23: Flight number also before Date,
        # after the Inside/Curbside choice.
        self.assertLess(html.index('id="field-pickup-type"'),
                        html.index('id="field-flight"'))
        self.assertLess(html.index('id="field-flight"'),
                        html.index('id="bk-date"'))
        # Owner order 2026-12-23: tapping one option hides the
        # other; only the chosen one stays visible.
        customer_js = open(os.path.join(root, "static/js/customer.js")).read()
        self.assertIn("pickupTypeChosen", customer_js)
        self.assertIn("state.pickupTypeChosen && state.pickupType !== v",
                      customer_js)
        self.assertIn(
            "state.returnPickupTypeChosen && state.returnPickupType !== v",
            customer_js)
        driver_js = open(os.path.join(root, "static/js/driver.js")).read()
        self.assertIn("pickupTypeHtml", driver_js)
        self.assertIn("Meet the customer inside the terminal", driver_js)


if __name__ == "__main__":
    unittest.main()
