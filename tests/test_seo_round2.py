"""SEO round 2 (2026-12-13 audit): canonical-URL hygiene + image weight.

- Trailing-slash variants of public pages 301 to the canonical route
  (they used to 404).
- Raw /static/*.html duplicates 301 to their canonical page routes.
- /static/img/* responses carry a 7-day public cache lifetime.
- Class-card car photos keep the exact approved originals as src and
  offer a smaller 800w derivative via srcset (originals untouched).
No fare or booking logic is touched.
"""

import os
import sys
import tempfile
import unittest

_tmpdir = tempfile.mkdtemp(prefix="noel-seo2-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["BOOKINGS_PAUSED"] = "false"
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "seo2-secret-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SeoRound2Case(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()

    def test_trailing_slash_redirects_to_canonical(self):
        resp = self.client.get("/jfk-airport-transfers/")
        self.assertEqual(resp.status_code, 301)
        self.assertTrue(resp.headers["Location"].endswith("/jfk-airport-transfers"))

    def test_trailing_slash_keeps_query_string(self):
        resp = self.client.get("/guides/?utm_source=x")
        self.assertEqual(resp.status_code, 301)
        self.assertIn("/guides?utm_source=x", resp.headers["Location"])

    def test_static_html_duplicates_redirect(self):
        for path, target in (
            ("/static/index.html", "/"),
            ("/static/customer-app.html", "/app"),
            ("/static/driver.html", "/driver"),
            ("/static/jfk-airport-transfers.html", "/jfk-airport-transfers"),
            ("/static/guides/jfk-vs-laguardia-vs-newark.html",
             "/guides/jfk-vs-laguardia-vs-newark"),
            ("/static/robots.txt", "/robots.txt"),
            ("/static/sitemap.xml", "/sitemap.xml"),
        ):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 301, path)
            self.assertTrue(
                resp.headers["Location"].endswith(target),
                (path, resp.headers["Location"]))

    def test_canonical_pages_still_serve(self):
        for path in ("/", "/jfk-airport-transfers", "/guides", "/robots.txt"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_api_post_not_redirected(self):
        resp = self.client.post("/api/quote/", json={})
        self.assertNotEqual(resp.status_code, 301)

    def test_static_images_get_cache_lifetime(self):
        resp = self.client.get("/static/img/car-business.jpg")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("max-age=604800", resp.headers.get("Cache-Control", ""))

    def test_car_photo_derivatives_exist_and_are_smaller(self):
        for name in ("car-business", "car-suv", "car-first"):
            orig = os.path.join(REPO_DIR, "static", "img", name + ".jpg")
            small = os.path.join(REPO_DIR, "static", "img", name + "-800.jpg")
            self.assertTrue(os.path.isfile(small), small)
            self.assertLess(os.path.getsize(small), os.path.getsize(orig) // 2)

    def test_class_cards_offer_srcset(self):
        with open(os.path.join(REPO_DIR, "static", "index.html"),
                  encoding="utf-8") as fh:
            index = fh.read()
        for name in ("car-business", "car-suv", "car-first"):
            self.assertIn("/static/img/%s-800.jpg" % name, index)


if __name__ == "__main__":
    unittest.main()
