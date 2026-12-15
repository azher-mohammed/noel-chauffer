import os, sys, tempfile, unittest
from decimal import Decimal
_tmpdir = tempfile.mkdtemp(prefix="noel-bot-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "bot-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module

class BotCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all(); app_module.db.create_all()
            d = app_module.Driver(name="Test Chauffeur", phone="+15550001111",
                email="d@test.com", car_model="Cadillac CT6", car_year=2023,
                car_colour="Black", plate="ABC123", token="test-token-1")
            app_module.db.session.add(d); app_module.db.session.flush()
            b = app_module.Booking(customer_name="Cust", phone="+15550002222",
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

    def ask(self, text, **kw):
        r = self.client.post("/api/support-chat", json={"text": text, **kw})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["answer"]

    def test_where_is_driver_by_code(self):
        a = self.ask("Where is my driver? NC-418159")
        self.assertIn("on the way to pickup", a); self.assertIn("miles", a)

    def test_pickup_time_and_details(self):
        a = self.ask("What time is my pickup?", booking_id=self.bid)
        self.assertIn("06/01/2030", a); self.assertIn("10:00 AM", a)

    def test_driver_details(self):
        a = self.ask("Who is my chauffeur and what car?", booking_id=self.bid)
        self.assertIn("Test Chauffeur", a); self.assertIn("ABC123", a)

    def test_cancel_free_window(self):
        a = self.ask("I need to cancel my ride NC-418159")
        self.assertIn("free window", a); self.assertIn("full refund", a)

    def test_company_info(self):
        a = self.ask("Tell me about your company and service area")
        self.assertIn("Noel Chauffer", a); self.assertIn("info@noelchauffer.com", a)

    def test_ride_question_without_booking_asks_code(self):
        a = self.ask("Where is my driver?")
        self.assertIn("NC-123456", a)

    def test_greeting_with_code(self):
        a = self.ask("Hello, I need help with booking NC-418159")
        self.assertIn("how can I help you with booking NC-418159", a)

    def test_general_questions_not_blocked_by_booking_gate(self):
        cases = [
            ("Where do you serve?", "Long Island"),
            ("How much from JFK to Manhattan?", "single total"),
            ("Do you accept card payment?", "card at booking"),
            ("Do you take Apple Pay?", "Apple Pay"),
            ("I left my phone in the car", "describe the item"),
            ("How long will the driver wait at the airport?", "60 minutes"),
            ("Which cars do you have?", "Business SUV"),
            ("Do you provide a child seat?", "team will confirm"),
            ("How far in advance should I book?", "pre-booked"),
            ("I have a complaint about my ride", "passed this to the owner"),
            ("What is your phone number?", "info@noelchauffer.com"),
            ("Is tip included?", "No gratuity"),
            ("Are tolls included in the price?", "toll"),
            ("Thank you so much", "welcome"),
        ]
        for q, needle in cases:
            self.assertIn(needle, self.ask(q), q)

    def test_car_and_pickup_address_questions(self):
        self.assertIn("ABC123", self.ask("What car is coming? NC-418159"))
        self.assertIn("350 5th Ave",
                      self.ask("Where is the pickup location? NC-418159"))
        self.assertIn("edit booking",
                      self.ask("Can I change my pickup address? NC-418159"))

if __name__ == "__main__":
    unittest.main()
