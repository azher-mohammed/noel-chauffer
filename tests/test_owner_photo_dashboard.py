import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class PhotoDashboard(unittest.TestCase):
    def test_photo_layout_real_data(self):
        html = (ROOT/"static/owner.html").read_text()
        js = (ROOT/"static/js/owner.js").read_text()
        for t in ["Welcome, Azher","Drive Excellence. Deliver Luxury.","Total Bookings","Monthly Earnings","Booking Status","Quick Actions","Recent Bookings","Top Drivers","crown-noel"]:
            self.assertIn(t, html)
        for dummy in ["1,248","48,750","Mohammed Khan","John Smith","Azher Ahmed"]:
            self.assertNotIn(dummy, html)
        self.assertIn("renderBookingStatus", js)
        self.assertIn("renderTopDrivers", js)
if __name__ == "__main__":
    unittest.main()
