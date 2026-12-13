import os, sys, tempfile, unittest
_tmp=tempfile.mkdtemp(prefix="noel-bank-")
os.environ["DATABASE_URL"]="sqlite:///"+os.path.join(_tmp,"t.db")
os.environ["BOOKINGS_PAUSED"]="false"; os.environ["OWNER_PIN"]="9999"; os.environ["SECRET_KEY"]="bank-secret"
from cryptography.fernet import Fernet
os.environ["ENCRYPTION_KEY"]=Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as m

class TestDriverBankChange(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=m.app.test_client()
        with m.app.app_context():
            m.db.create_all()
            d=m.Driver(name="Test Driver",phone="5550001111",email="d@test.com",car_model="Mercedes-Benz E-Class",car_colour="Black",plate="TEST1",token="tok-bank-test")
            m.db.session.add(d); m.db.session.commit(); cls.driver_id=d.id
        cls.h={"X-Driver-Token":"tok-bank-test"}
    def payload(self,**kw):
        p={"bank_name":"Test Bank","account_holder_name":"Test Driver","routing_number":"021000021","account_number":"123456789","confirm_account_number":"123456789"}
        p.update(kw); return p
    def test_auth_required(self):
        self.assertEqual(self.client.post("/api/drivers/me/bank-account",json=self.payload()).status_code,401)
    def test_bad_routing_and_confirm_mismatch(self):
        r=self.client.post("/api/drivers/me/bank-account",json=self.payload(routing_number="021000022"),headers=self.h)
        self.assertEqual(r.status_code,400)
        r=self.client.post("/api/drivers/me/bank-account",json=self.payload(confirm_account_number="987654321"),headers=self.h)
        self.assertEqual(r.status_code,400)
    def test_change_masked_only_and_owner_view(self):
        r=self.client.post("/api/drivers/me/bank-account",json=self.payload(),headers=self.h)
        self.assertEqual(r.status_code,200,r.get_data(as_text=True))
        body=r.get_data(as_text=True)
        self.assertEqual(r.get_json()["bank_masked"],"••••6789"); self.assertNotIn("123456789",body); self.assertNotIn("021000021",body)
        r=self.client.get("/api/drivers/me/bank-account",headers=self.h)
        self.assertEqual(r.get_json()["bank_name"],"Test Bank")
        self.assertNotIn("123456789",r.get_data(as_text=True))
        # owner masked view
        import time
        with self.client.session_transaction() as s: s["owner"]=True; s["owner_authed_at"]=time.time()
        r=self.client.get("/api/owner/drivers")
        self.assertEqual(r.status_code,200)
        row=[d for d in r.get_json() if d["id"]==self.driver_id][0]
        self.assertEqual(row["bank_masked"],"••••6789"); self.assertEqual(row["bank_holder_name"],"Test Driver")
        self.assertNotIn("123456789",r.get_data(as_text=True))
    def test_frontend_form_present(self):
        html=open(os.path.join(os.path.dirname(__file__),"..","static","driver.html")).read()
        for x in ["bank-name","bank-holder","bank-routing","bank-account-confirm","bank-save-btn"]:
            self.assertIn(x,html)
if __name__=="__main__": unittest.main()
