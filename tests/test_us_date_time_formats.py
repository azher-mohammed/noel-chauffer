"""USA date/time display rule: every user-visible date is
MM/DD/YYYY and every time is h:mm AM/PM (homepage, customer-app
web, driver web, owner web, emails/notifications/SMS). API/DB
values stay ISO and are converted only for display."""
import os
import pathlib
import sys
import unittest
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("BOOKINGS_PAUSED", "false")

import app as app_module  # noqa: E402


class UsHelpers(unittest.TestCase):
    def test_us_date(self):
        self.assertEqual(app_module.us_date("2026-12-14"), "12/14/2026")
        self.assertEqual(app_module.us_date("2027-01-05"), "01/05/2027")
        self.assertEqual(app_module.us_date(""), "")

    def test_us_time(self):
        self.assertEqual(app_module.us_time("00:20"), "12:20 AM")
        self.assertEqual(app_module.us_time("07:10"), "7:10 AM")
        self.assertEqual(app_module.us_time("12:00"), "12:00 PM")
        self.assertEqual(app_module.us_time("18:05"), "6:05 PM")
        self.assertEqual(app_module.us_time("23:59"), "11:59 PM")

    def test_email_and_sms_text(self):
        booking = SimpleNamespace(
            date="2026-12-14", time="18:05", pickup="A", dropoff="B",
            fare_total="100.00", booking_code="NC-123456",
            ride_type="one_way", vehicle_class="sedan", hours=None)
        self.assertIn("12/14/2026 at 6:05 PM",
                      app_module.booking_received_text(booking))
        rows = dict((k, v) for k, v in
                    app_module._booking_received_rows(booking) if k)
        self.assertEqual(rows["Date"], "12/14/2026")
        self.assertEqual(rows["Time"], "6:05 PM")
        self.assertIn("12/14/2026 at 6:05 PM",
                      app_module._format_pickup_datetime(booking))
        self.assertIn("Pickup 12/14/2026 at 6:05 PM",
                      app_module.pickup_reminder_body(booking))


class UsFrontend(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text()

    def test_no_raw_date_time_display_in_js(self):
        for rel in ("static/js/customer.js", "static/js/customer-app.js",
                    "static/js/ride-history.js", "static/js/driver.js",
                    "static/js/driver-dashboard.js", "static/js/owner.js"):
            js = self.read(rel)
            for bad in ("[o.date, o.time]", "[b.date, b.time]",
                        "[t.date, t.time]", "[r.date, r.time]",
                        "parts.push(b.date)", "parts.push(b.time)",
                        "toLocaleString(undefined",
                        '" (expired " + x.expires_on',
                        '" expires " + x.expires_on',
                        "rem.date + \" at \" + rem.time"):
                self.assertNotIn(bad, js, rel + ": " + bad)

    def test_us_helpers_present(self):
        for rel in ("static/js/customer.js", "static/js/customer-app.js",
                    "static/js/ride-history.js", "static/js/driver.js",
                    "static/js/driver-dashboard.js"):
            js = self.read(rel)
            self.assertIn("function usDate(s)", js, rel)
            self.assertIn("function usTime(s)", js, rel)
        owner = self.read("static/js/owner.js")
        self.assertIn("function fmtTime(s)", owner)
        self.assertIn("fmtTime(b.time)", owner)

    def test_picker_formats(self):
        for rel in ("static/js/customer.js", "static/js/customer-app.js"):
            js = self.read(rel)
            self.assertIn('return p[1] + "/" + p[2] + "/" + p[0];', js, rel)
            self.assertIn('label: hh + ":"', js, rel)

    def test_static_pages_us(self):
        for path in sorted((ROOT / "static").rglob("*.html")):
            html = path.read_text()
            self.assertIn('<html lang="en-US">', html, str(path))
            self.assertNotIn("Last updated: 20 November 2026", html)
            self.assertNotIn("January 31, 2027", html)
            self.assertNotIn("April 15, 2027", html)


if __name__ == "__main__":
    unittest.main()
