"""Tests for driver photos in Cloudflare R2 (owner approved 2026-12-14).

R2 is tried first for reads/writes; disk then DB BLOB are fallbacks;
BLOBs are never deleted; migration is idempotent. All R2 access is
mocked with an in-memory fake S3 client — no network, no secrets.

Run:  python -m unittest tests.test_driver_photos_r2 -v
"""
import hashlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

_tmpdir = tempfile.mkdtemp(prefix="noel-photos-r2-")
_photos_dir = os.path.join(_tmpdir, "photos")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "test.db")
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "photos-r2-secret-key"
os.environ["DRIVER_PHOTOS_DIR"] = _photos_dir
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402
app_module.DRIVER_PHOTOS_DIR = _photos_dir
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeR2:
    def __init__(self):
        self.objects = {}
        self.fail_put = False

    def put_object(self, Bucket, Key, Body, ContentType=None):
        if self.fail_put:
            raise RuntimeError("r2 down")
        self.objects[(Bucket, Key)] = Body
        return {}

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise RuntimeError("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise RuntimeError("404")
        return {}


R2_ENV = {"R2_ACCOUNT_ID": "acct", "R2_ACCESS_KEY_ID": "key",
          "R2_SECRET_ACCESS_KEY": "secret", "R2_BUCKET": "noel-photos"}


class R2Case(unittest.TestCase):
    def setUp(self):
        with app_module.app.app_context():
            app_module.db.drop_all()
            app_module.db.create_all()
        self.client = app_module.app.test_client()
        self.fake = FakeR2()
        self.env = mock.patch.dict(os.environ, R2_ENV)
        self.env.start()
        self.client_patch = mock.patch.object(
            app_module, "_r2_client", return_value=self.fake)
        self.client_patch.start()

    def tearDown(self):
        self.client_patch.stop()
        self.env.stop()

    def seed(self):
        with app_module.app.app_context():
            driver = app_module.Driver(
                name="R2 Driver", phone="+15550109999",
                email="r2@test.com", password_hash="x", state="New York", city="New York City",
                car_model="Cadillac Escalade", car_year="2023",
                car_colour="Black", plate="R200001", token="r2-token",
                profile_photo=b"profile-bytes",
                profile_photo_mime="image/jpeg")
            app_module.db.session.add(driver)
            app_module.db.session.flush()
            doc = app_module.DriverDocument(
                driver_id=driver.id, doc_type="dmv_license",
                file=b"doc-bytes", mime="image/png",
                original_name="license.png",
                file_hash=hashlib.sha256(b"doc-bytes").hexdigest())
            app_module.db.session.add(doc)
            app_module.db.session.commit()
            return driver.id, doc.id

    def test_save_photo_prefers_r2(self):
        with app_module.app.app_context():
            rel = app_module.save_photo_to_disk(
                "docs", b"abc", "image/png", "a.png")
        self.assertTrue(rel.startswith("docs/"))
        self.assertEqual(self.fake.objects[("noel-photos", rel)], b"abc")
        self.assertFalse(os.path.exists(os.path.join(app_module._photos_base_dir(), rel)))

    def test_save_photo_falls_back_to_disk_when_r2_fails(self):
        self.fake.fail_put = True
        with app_module.app.app_context():
            rel = app_module.save_photo_to_disk(
                "docs", b"xyz", "image/png", "a.png")
        with open(os.path.join(app_module._photos_base_dir(), rel), "rb") as fh:
            self.assertEqual(fh.read(), b"xyz")

    def test_unconfigured_r2_is_disk_then_blob(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in R2_ENV:
                os.environ.pop(k, None)
            self.assertIsNone(app_module._r2_config())
            self.assertFalse(app_module._r2_put("docs/x.png", b"1", "image/png"))
            self.assertIsNone(app_module._r2_get("docs/x.png"))

    def test_serve_r2_first_then_disk_then_blob(self):
        driver_id, doc_id = self.seed()
        with app_module.app.app_context():
            counts = app_module.migrate_photos_to_r2()
            doc = app_module.db.session.get(app_module.DriverDocument, doc_id)
            doc.file = b""  # BLOB gone: R2 must serve
            app_module.db.session.commit()
        self.assertEqual(counts["documents_copied"], 1)
        self.client.post("/api/owner/login", json={"pin": "9999"})
        resp = self.client.get(f"/api/owner/documents/{doc_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, b"doc-bytes")
        self.assertIn("immutable", resp.headers.get("Cache-Control", ""))
        etag = resp.headers.get("ETag")
        resp = self.client.get(f"/api/owner/documents/{doc_id}",
                               headers={"If-None-Match": etag})
        self.assertEqual(resp.status_code, 304)

    def test_migrate_idempotent_and_keeps_blobs(self):
        driver_id, doc_id = self.seed()
        with app_module.app.app_context():
            first = app_module.migrate_photos_to_r2()
            second = app_module.migrate_photos_to_r2()
            driver = app_module.db.session.get(app_module.Driver, driver_id)
            doc = app_module.db.session.get(app_module.DriverDocument, doc_id)
            self.assertEqual(driver.profile_photo, b"profile-bytes")
            self.assertEqual(doc.file, b"doc-bytes")
            self.assertTrue(driver.profile_photo_path.startswith("profile/"))
            self.assertTrue(doc.file_path.startswith("docs/"))
        self.assertEqual((first["documents_copied"],
                          first["profiles_copied"]), (1, 1))
        self.assertEqual((second["documents_copied"],
                          second["profiles_copied"]), (0, 0))
        self.assertEqual(second["already_in_r2"], 2)
        self.assertEqual(second["failed"], 0)

    def test_migrate_head_403_missing_key_still_puts(self):
        # Bucket-scoped Object tokens can return 403/Unauthorized from
        # head_object for a missing key; migration must treat that as
        # missing and attempt the put, not count it failed.
        class Head403(FakeR2):
            def head_object(self, Bucket, Key):
                if (Bucket, Key) not in self.objects:
                    err = RuntimeError("Unauthorized")
                    err.response = {
                        "Error": {"Code": "Unauthorized",
                                  "Message": "Unauthorized"},
                        "ResponseMetadata": {"HTTPStatusCode": 403}}
                    raise err
                return {}
        self.fake = Head403()
        with mock.patch.object(app_module, "_r2_client",
                               return_value=self.fake):
            self.seed()
            with app_module.app.app_context():
                counts = app_module.migrate_photos_to_r2()
        self.assertEqual(counts["documents_copied"], 1)
        self.assertEqual(counts["profiles_copied"], 1)
        self.assertEqual(counts["failed"], 0)
        self.assertEqual(counts["first_error"], "")
        self.assertEqual(len(self.fake.objects), 2)

    def test_migrate_unconfigured_reports_not_configured(self):
        self.seed()
        for k in R2_ENV:
            os.environ.pop(k, None)
        with app_module.app.app_context():
            counts = app_module.migrate_photos_to_r2()
        self.assertFalse(counts["r2_configured"])
        self.assertEqual(counts["documents_copied"], 0)

    def test_owner_endpoint_requires_owner(self):
        self.seed()
        resp = self.client.post("/api/owner/migrate-photos-to-r2")
        self.assertEqual(resp.status_code, 401)
        self.client.post("/api/owner/login", json={"pin": "9999"})
        resp = self.client.post("/api/owner/migrate-photos-to-r2")
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:200])
        body = resp.get_json()
        self.assertTrue(body["migrated"])
        self.assertTrue(body["r2_configured"])
        self.assertEqual(body["documents_copied"], 1)

    def test_auto_migrate_once_no_pin(self):
        self.seed()
        app_module._R2_AUTO_MIGRATE_STARTED = False
        try:
            with mock.patch.dict(os.environ,
                                 {"NOEL_R2_AUTO_MIGRATE": "1"}):
                self.assertTrue(app_module.start_r2_auto_migrate())
                # second call is a no-op (once per process)
                self.assertFalse(app_module.start_r2_auto_migrate())
            import time
            for _ in range(100):
                if len(self.fake.objects) >= 2:
                    break
                time.sleep(0.05)
            self.assertEqual(len(self.fake.objects), 2)
        finally:
            app_module._R2_AUTO_MIGRATE_STARTED = False

    def test_auto_migrate_off_by_default(self):
        app_module._R2_AUTO_MIGRATE_STARTED = False
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NOEL_R2_AUTO_MIGRATE", None)
            self.assertFalse(app_module.start_r2_auto_migrate())

    def test_render_yaml_r2_free_no_disk(self):
        with open(os.path.join(REPO_DIR, "render.yaml"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("plan: free", text)
        self.assertNotIn("\n    disk:", text)
        self.assertNotIn("DRIVER_PHOTOS_DIR", text)
        for key in R2_ENV:
            self.assertIn("key: " + key, text)
        self.assertIn("sync: false", text)


if __name__ == "__main__":
    unittest.main()
