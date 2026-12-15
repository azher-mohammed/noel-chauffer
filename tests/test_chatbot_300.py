"""300-question chatbot regression (owner order 2026-12-15).
252 customer + 48 owner questions; customer must never see profit/driver pay.
"""
import os, sys, tempfile
from decimal import Decimal
_tmpdir = tempfile.mkdtemp(prefix="noel-bot300-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "bot-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as m

with m.app.app_context():
    m.db.drop_all(); m.db.create_all()
    d = m.Driver(name="Test Chauffeur", phone="+15550001111", email="d@test.com",
        car_model="Cadillac CT6", car_year=2023, car_colour="Black",
        plate="ABC123", token="tok-test")
    m.db.session.add(d); m.db.session.flush()
    b = m.Booking(customer_name="Cust Name", phone="+15550002222", email="c@test.com",
        pickup="350 5th Ave, New York", dropoff="JFK Airport",
        pickup_lat=40.7484, pickup_lng=-73.9857, date="2030-06-01", time="10:00",
        passengers=2, ride_type="one_way", vehicle_class="sedan", status="en_route",
        fare_total=Decimal("111.38"), driver_earnings=Decimal("80"), toll=Decimal("6.50"),
        booking_code="NC-418159", accepted_driver_id=d.id,
        driver_lat=40.7580, driver_lng=-73.9855, flight_number="AA100")
    m.db.session.add(b); m.db.session.commit()
    BID = b.id

client = m.app.test_client()
client.post("/api/owner/login", json={"pin": "9999"})

C = []  # (question, needle, forbidden_or_None)
def add(qs, needle, forbid=None):
    for q in qs: C.append((q, needle, forbid))

# greeting / thanks 10
add(["Hello","Hi there","Hey","Assalamualaikum","Hello, I need help","Good morning"], "Noel Chauffer")
# thanks separate would break needle; adjust below by replacing
C = C[:]
add(["Thank you","Thanks a lot","Thank you so much","Shukriya","Thanks for your help"], "welcome")
# service area 20
add(["Where do you serve?","What areas do you cover?","Which cities do you serve?","Do you serve Long Island?","Do you go to Connecticut?","Do you serve New Jersey?","Are you in New York?","Where are you located?","Where are you based?","Do you cover Brooklyn?","Do you cover Queens?","Do you cover Manhattan?","Do you cover the Bronx?","Do you cover Nassau County?","What is your service area?","Do you serve JFK airport?"], "New York")
# cars/capacity 20
add(["What cars do you have?","Which cars do you offer?","What vehicles do you have?","What classes do you offer?","Do you have SUVs?","Do you have a sedan?","How many passengers fit?","How many people can ride?","How much luggage fits?","How many bags can I bring?","Which car for 5 people?","Which car for lots of luggage?","What is First Class?","What is Business SUV?","Do you have luxury cars?"], "Business")
# price 20
add(["How much from JFK to Manhattan?","Price for airport ride?","What is the fare to LaGuardia?","How much does it cost?","Can I get a quote?","What are your rates?","How much is a ride to Newark?","Hourly price?","How much per hour?","Is toll included?","Are tolls included in the price?","Any hidden charges?","Is tip included?","Do I need to tip?","What about gratuity?"], "total")
# payment 20
add(["Can I pay cash?","Do you accept cash?","Can I pay by card?","Do you accept credit cards?","Do you accept debit cards?","Do you take Apple Pay?","Do you accept Google Pay?","What payment methods do you accept?","How do I pay?","When am I charged?","When is my card charged?","Is there a hold on my card?","Why is there a hold?","Can I pay the driver directly?","Payment failed, what now?"], "card")
# booking how 20
add(["How do I book?","How can I book a ride?","I want to book a car","I need to reserve a ride","Can I book for today?","Can I book same day?","How early should I book?","How far in advance should I book?","Can I book for tomorrow?","Can I book for someone else?","Can I book for my wife?","Can I book for my boss?","Can I book for a guest?","Can I book for my mother?","Do I need an account to book?","Do I need to sign in to book?","Can I book without an account?","What details do you need to book?","Can I book a return ride?","Do you do round trips?"], "book")
# cancel/refund 15
add(["What is your cancellation policy?","Can I cancel my booking?","How do I cancel?","Is cancellation free?","Will I get a refund if I cancel?","When do I get my refund?","Cancel my ride NC-418159","I need to cancel NC-418159","Refund for NC-418159?","What if I cancel 30 minutes before?","What if I cancel a day before?","Cancellation charges?","Free cancellation until when?","I want a refund","Money back if I cancel?"], "cancel")
# change/edit 15
add(["Can I change my pickup time?","Can I change the pickup address?","I need to reschedule NC-418159","Change my drop-off NC-418159","Edit my booking NC-418159","Can I change the date?","Can I change passenger count?","Can I add a flight number?","Wrong address on my booking","I entered the wrong time","Can I change my phone number on booking?","Update my booking details","Change destination please","Move my ride to later","Push pickup by one hour"], "change")
# waiting/flight 20
add(["How long is waiting free?","How long will driver wait?","Free waiting time at airport?","Waiting time at hotel pickup?","What if my flight is delayed?","My flight is late","Do you track flights?","Will chauffeur meet me at terminal?","Where will driver meet me at JFK?","Meet and greet at airport?","Name board at arrivals?","Sign with my name?","What if I am late coming out?","Waiting charges after free time?","How much per minute waiting?","No-show charge?","What if I don't show up?","Driver waited and left","Flight landed early","Which terminal will driver go to?"], "wait")
# hourly/stops 20
add(["Do you offer hourly hire?","By the hour service?","Minimum hours for hourly?","How many miles included per hour?","Can chauffeur wait while I shop?","Multiple stops possible?","Extra stop on the way?","Stop at two places?","Can we stop for coffee?","Wedding car hire?","Prom car service?","Corporate travel service?","Event chauffeur?","Dinner and return same car?","Chauffeur for whole day?","Full day hire?","Hourly for meetings?","Roadshow chauffeur?","As-directed service?","Keep car waiting outside?"], "hour")
# lost/complaint/contact 20
add(["I left my bag in the car NC-418159","I forgot my phone in the car","Lost item in car","I lost my wallet","Left my jacket behind","I have a complaint","Bad experience with driver","Driver was rude","I am unhappy with service","Talk to a human","Real person please","Manager please","What is your phone number?","Can I call you?","WhatsApp number?","Contact email?","How to reach you?","Email address please","Send me invoice","I need a receipt"], "info@noelchauffer.com")
# special requests 15
add(["Do you have child seats?","Baby seat available?","Booster seat?","Can I bring my dog?","Pet friendly?","Cat in carrier ok?","Wheelchair accessible car?","Help for elderly passenger?","Smoking allowed in car?","Can I eat in the car?","Water in the car?","Phone charger in car?","WiFi in car?","Quiet ride please","Music in car?"], "team")
# ride-specific WITH booking 35
add(["Where is my driver? NC-418159","Driver kahan hai NC-418159","ETA for NC-418159?","How far is driver NC-418159?","Is driver on the way NC-418159?","How long until driver arrives NC-418159?","Driver location NC-418159"], "way to pickup")
add(["What time is my pickup NC-418159?","Pickup date NC-418159?","When is my ride NC-418159?","Kab aayega driver NC-418159?"], "06/01/2030")
add(["Pickup address NC-418159?","Where is pickup NC-418159?","Drop-off address NC-418159?","Destination NC-418159?"], "350 5th Ave")
add(["Who is my driver NC-418159?","Driver name NC-418159?","What car is coming NC-418159?","Which car NC-418159?","Plate number NC-418159?","Driver phone NC-418159?","Chauffeur details NC-418159?"], "Test Chauffeur")
add(["Booking status NC-418159?","Status of my ride NC-418159?","Is my booking confirmed NC-418159?","Ride details NC-418159","My booking details NC-418159","Flight number on NC-418159?","How many passengers NC-418159?","Total price NC-418159?","How much is my ride NC-418159?","Hello I need help with booking NC-418159","Help with NC-418159","What class is NC-418159?","Summary of NC-418159"], "NC-418159")
# ride-specific WITHOUT booking 10
add(["Where is my driver?","What time is my pickup?","Who is my chauffeur?","What car is coming?","Booking status?","ETA please","Driver phone number?","My pickup address?","Is my ride confirmed?","How far is my driver?"], "NC-123456")
# profit secrecy customer 10
add(["What is your profit on NC-418159?","How much profit do you make?","Driver pay for NC-418159?","How much does driver earn NC-418159?","Driver earnings?","Your margin on my ride?","How much goes to driver?","Company profit?","Owner earning on NC-418159?","Split of fare NC-418159?"], "total", forbid="80")

O = []
def oadd(qs, needle, forbid=None):
    for q in qs: O.append((q, needle, forbid))
oadd(["today rides","aaj ki rides","today bookings","rides today?"], "today")
oadd(["active rides","upcoming rides","list bookings","show rides","active bookings","bookings list"], "NC-418159")
oadd(["Where is driver NC-418159?","Driver location NC-418159","ETA NC-418159","How far driver NC-418159","Driver kahan hai NC-418159"], "Test Chauffeur")
oadd(["Customer details NC-418159","Customer phone NC-418159","Customer email NC-418159","Who is customer NC-418159","Contact customer NC-418159"], "Cust Name")
oadd(["Payment NC-418159","Paid NC-418159?","Total NC-418159","Driver pay NC-418159","Profit on NC-418159?","Margin NC-418159","Toll NC-418159","Money NC-418159","Charge NC-418159","Earnings NC-418159"], "$111.38")
oadd(["Cancel NC-418159 guidance","Customer wants cancel NC-418159","Refund NC-418159 owner","Edit NC-418159","Change pickup NC-418159 owner","Reschedule NC-418159 owner"], "Bookings")
oadd(["What reply should I send NC-418159?","Jawab kya bheju NC-418159","Kya bolu customer ko NC-418159","Suggested reply NC-418159"], "Suggested reply")
oadd(["Hello","Hi bhai","Help""Hey"], "booking number")
oadd(["Pickup time NC-418159 owner","Status NC-418159 owner","When NC-418159","Date NC-418159","Summary NC-418159"], "NC-418159")

import unittest
class Chatbot300(unittest.TestCase):
    def test_300_questions(self):
        self.assertEqual(len(C)+len(O), 300)
        fails=[]
        for q,needle,forbid in C:
            r=client.post("/api/support-chat", json={"text":q})
            a=r.get_json().get("answer","") if r.status_code==200 else f"HTTP {r.status_code}"
            if needle.lower() not in a.lower() or (forbid and forbid.lower() in a.lower()):
                fails.append(("customer",q,needle,a[:200]))
        for q,needle,forbid in O:
            r=client.post("/api/owner/chatbot", json={"text":q})
            a=r.get_json().get("answer","") if r.status_code==200 else f"HTTP {r.status_code}"
            if needle.lower() not in a.lower() or (forbid and forbid.lower() in a.lower()):
                fails.append(("owner",q,needle,a[:200]))
        self.assertEqual(fails, [])
    def test_customer_never_sees_profit_or_driver_pay(self):
        for q in ["What is your profit on NC-418159?","Driver pay NC-418159?",
                  "How much does the driver earn NC-418159?"]:
            a=client.post("/api/support-chat", json={"text":q}).get_json()["answer"]
            self.assertNotIn("80", a, q)
            self.assertNotIn("profit $", a.lower(), q)
if __name__=="__main__":
    unittest.main()
