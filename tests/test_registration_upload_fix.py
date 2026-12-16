"""Driver registration "unable to complete your request" fix (2026-12-16).

A real driver (Amandeep Singh, via Messenger 2026-12-15) could not
register: the form kept saying "unable to complete your request" --
Werkzeug's default 500 wording. Reproduced live: the first
DB-touching request after idle 500'd (Neon closes idle connections,
Render free sleeps, and the pool had no pre-ping), and phone photos
(HEIC / over the 5MB-per-file limit) were rejected with raw field
names that told the driver nothing.

Fixes pinned here:
- SQLAlchemy pool_pre_ping + pool_recycle (stale connections are
  checked and replaced instead of 500ing the first request).
- API 500/413 answers are plain words with a next step, never the
  Werkzeug default.
- Upload errors name the document ("Your DMV driving license photo
  is too large ..."), never the multipart field name.
- The web form re-encodes images to JPEG (max 1800px) before
  upload, converting HEIC and shrinking oversize phone photos;
  the document re-upload path does the same.
"""

import os
import sys
import tempfile
import unittest

_tmpdir = tempfile.mkdtemp(prefix="noel-regfix-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "regfix-secret-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(REPO_DIR, rel), encoding="utf-8") as fh:
        return fh.read()


class RegistrationUploadFixCase(unittest.TestCase):
    def test_pool_pre_ping_configured(self):
        opts = app_module.app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {}
        self.assertTrue(opts.get("pool_pre_ping"))
        self.assertTrue(opts.get("pool_recycle"))

    def test_api_413_is_plain_words(self):
        client = app_module.app.test_client()
        big = b"x" * (51 * 1024 * 1024)
        resp = client.post(
            "/api/drivers/register",
            data={"name": "T", "profile_photo": (__import__("io").BytesIO(big), "p.jpg")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 413)
        self.assertIn("too large together", resp.get_json()["error"])
        self.assertNotIn("unable to complete", resp.get_json()["error"])

    def test_upload_errors_name_the_document(self):
        src = read("app.py")
        self.assertIn("Your {label} photo is too large", src)
        self.assertIn("Your {label} photo is not a JPG or PNG", src)
        self.assertNotIn("{field_name} exceeds the 5MB limit", src)
        self.assertNotIn("{field_name} must be one of:", src)

    def test_api_500_handler_is_plain_words(self):
        src = read("app.py")
        self.assertIn("@app.errorhandler(500)", src)
        self.assertIn("Something went wrong on our side", src)

    def test_web_form_prepares_photos_before_upload(self):
        js = read("static/js/driver.js")
        self.assertIn("function prepareUploadFile", js)
        self.assertIn("1800 / Math.max", js)
        self.assertIn('"image/jpeg", 0.82', js)
        # Both registration and document re-upload use it.
        self.assertGreaterEqual(js.count("prepareUploadFile("), 3)
        html = read("static/driver.html")
        self.assertIn("driver.js?v=20261216-regfix", html)


if __name__ == "__main__":
    unittest.main()
