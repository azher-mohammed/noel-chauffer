import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class MobileLeftMenu(unittest.TestCase):
    def test_left_drawer_order_dashboard_first(self):
        html = (ROOT/"static/owner.html").read_text()
        css = (ROOT/"static/css/owner.css").read_text()
        js = (ROOT/"static/js/owner.js").read_text()
        self.assertIn('id="menu-toggle"', html)
        self.assertIn('id="menu-overlay"', html)
        self.assertIn('id="owner-sidebar"', html)
        sidebar = html.split('id="owner-sidebar"')[1].split("</aside>")[0]
        order = ["Dashboard","Bookings","Drivers","Fleet","Customers",
                 "Payments","Reports","Notifications","Settings","Support",
                 "Profit","Log Out"]
        pos = [sidebar.index(x) for x in order]
        self.assertEqual(pos, sorted(pos))
        self.assertIn("body.nav-open .sidebar{transform:translateX(0)}", css)
        self.assertIn(".nav-btn.active{background:linear-gradient(90deg,#e6c98a,#c9a45c)", css)
        self.assertIn("closeMenu", js)
if __name__ == "__main__":
    unittest.main()
