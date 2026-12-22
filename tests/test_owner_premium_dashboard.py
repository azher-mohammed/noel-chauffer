"""Premium owner dashboard (2026-12-22): Fleet/Customers/Finance."""
import os, sys, tempfile, unittest
_tmpdir = tempfile.mkdtemp(prefix="noel-owner-premium-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "test.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "premium-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

class PremiumCase(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all(); app_module.db.create_all()
        self.client = app_module.app.test_client()
    def login(self):
        r = self.client.post("/api/owner/login", json={"pin": "9999"})
        self.assertEqual(r.status_code, 200)
    def test_tabs_and_auth(self):
        html = open(os.path.join(REPO, "static/owner.html")).read()
        for tab in ("fleet", "customers", "finance"):
            self.assertIn('data-tab="%s"' % tab, html)
            self.assertIn('id="tab-%s"' % tab, html)
        self.assertNotEqual(self.client.get("/api/owner/fleet").status_code, 200)
        self.assertNotEqual(self.client.get("/api/owner/finance").status_code, 200)
    def test_fleet_customers_finance_flow(self):
        self.login()
        r = self.client.post("/api/owner/fleet", json={
            "model": "Mercedes-Benz S-Class", "year": 2026,
            "registration": "TEST123", "colour": "Black",
            "vehicle_class": "first", "availability": "available"})
        self.assertEqual(r.status_code, 201)
        vid = r.get_json()["vehicle"]["id"]
        r = self.client.post(f"/api/owner/fleet/{vid}/maintenance",
                             json={"note": "Oil service", "cost": "120"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["vehicle"]["maintenance"][0]["note"], "Oil service")
        r = self.client.get("/api/owner/fleet")
        self.assertEqual(len(r.get_json()["vehicles"]), 1)
        r = self.client.post("/api/owner/finance/expenses", json={
            "category": "Fuel", "note": "Test", "amount": "50"})
        self.assertEqual(r.status_code, 201)
        r = self.client.get("/api/owner/finance")
        self.assertEqual(r.get_json()["monthly"]["expenses"], 50.0)
        r = self.client.get("/api/owner/finance/report?format=csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("financial report", r.get_data(as_text=True))
        r = self.client.get("/api/owner/finance/report?format=pdf")
        self.assertTrue(r.get_data().startswith(b"%PDF"))
        r = self.client.get("/api/owner/customers")
        self.assertEqual(r.get_json()["customers"], [])
        r = self.client.delete(f"/api/owner/fleet/{vid}")
        self.assertEqual(r.status_code, 200)

if __name__ == "__main__":
    unittest.main()
