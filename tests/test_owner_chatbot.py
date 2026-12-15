import os, sys, tempfile, unittest
from decimal import Decimal
_tmpdir = tempfile.mkdtemp(prefix="noel-owner-bot-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "bot-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module

class OwnerBotCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all(); app_module.db.create_all()
            d = app_module.Driver(name="Test Chauffeur", phone="+15550001111",
                email="d@test.com", car_model="Cadillac CT6", car_year=2023,
                car_colour="Black", plate="ABC123", token="tok-owner-bot")
            app_module.db.session.add(d); app_module.db.session.flush()
            b = app_module.Booking(customer_name="Cust Name", phone="+15550002222",
                email="c@test.com", pickup="350 5th Ave, New York",
                dropoff="JFK Airport", pickup_lat=40.7484, pickup_lng=-73.9857,
                date="2030-06-01", time="10:00", passengers=2,
                ride_type="one_way", vehicle_class="sedan", status="en_route",
                fare_total=Decimal("111.38"), driver_earnings=Decimal("80"),
                booking_code="NC-418159", accepted_driver_id=d.id,
                driver_lat=40.7580, driver_lng=-73.9855)
            app_module.db.session.add(b); app_module.db.session.commit()
            self.bid = b.id
        self.client = app_module.app.test_client()

    def login(self):
        r = self.client.post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def ask(self, text, **kw):
        r = self.client.post("/api/owner/chatbot", json={"text": text, **kw})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["answer"]

    def test_requires_owner_login(self):
        r = self.client.post("/api/owner/chatbot",
                             json={"text": "Where is driver NC-418159"})
        self.assertEqual(r.status_code, 401)

    def test_where_is_driver_owner_detail(self):
        self.login()
        a = self.ask("Where is the driver? NC-418159")
        self.assertIn("Cust Name", a); self.assertIn("Test Chauffeur", a)
        self.assertIn("miles", a); self.assertIn("$111.38", a)

    def test_customer_and_payment(self):
        self.login()
        a = self.ask("Customer phone and payment?", booking_id=self.bid)
        self.assertIn("+15550002222", a); self.assertIn("driver pay $80.00", a)

    def test_cancel_guidance(self):
        self.login()
        a = self.ask("Customer wants to cancel NC-418159")
        self.assertIn("Cancel + refund", a)

    def test_active_rides_list(self):
        self.login()
        a = self.ask("active rides")
        self.assertIn("NC-418159", a)

    def test_suggested_reply(self):
        self.login()
        a = self.ask("What reply should I send? Where is my driver NC-418159")
        self.assertIn("Suggested reply", a)

if __name__ == "__main__":
    unittest.main()
