"""GEO / AI-discovery endpoints (owner order 2026-12-20)."""
import json
import os
import re
import sys
import tempfile
import unittest

_tmpdir = tempfile.mkdtemp(prefix="noel-geo-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "test.db")
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "geo-test-secret"
from cryptography.fernet import Fernet  # noqa: E402
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402


class GeoDiscoveryCase(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()

    def test_llms_txt(self):
        r = self.client.get("/llms.txt")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertTrue(body.startswith("# Noel Chauffer"))
        self.assertIn("## Book and services", body)
        self.assertIn(
            "https://noelchauffer.com/jfk-airport-transfers", body)

    def test_llms_full_txt(self):
        r = self.client.get("/llms-full.txt")
        self.assertEqual(r.status_code, 200)
        self.assertIn("How booking works", r.get_data(as_text=True))

    def test_ai_discovery_files(self):
        self.assertEqual(
            self.client.get("/.well-known/ai.txt").status_code, 200)
        r = self.client.get("/ai/summary.json")
        self.assertEqual(r.status_code, 200)
        data = json.loads(r.get_data(as_text=True))
        self.assertEqual(data["name"], "Noel Chauffer")
        self.assertEqual(self.client.get("/ai/faq.json").status_code, 200)
        self.assertEqual(
            self.client.get("/ai/service.json").status_code, 200)

    def test_feed_and_markdown_negotiation(self):
        r = self.client.get("/feed.xml")
        self.assertEqual(r.status_code, 200)
        self.assertIn("<rss", r.get_data(as_text=True))
        r = self.client.get("/", headers={"Accept": "text/markdown"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/markdown", r.content_type)
        self.assertTrue(
            r.get_data(as_text=True).startswith("# Noel Chauffer"))

    def test_homepage_schema_and_visible_faq(self):
        body = self.client.get("/").get_data(as_text=True)
        self.assertIn('"@type": "FAQPage"', body)
        self.assertIn("How do I book a ride?", body)
        self.assertIn('"sameAs"', body)
        self.assertIn('rel="alternate" type="application/rss+xml"', body)
        for block in re.findall(
                r'<script type="application/ld\+json">(.*?)</script>',
                body, re.S):
            json.loads(block)

    def test_about_contact_aliases(self):
        self.assertEqual(self.client.get("/about").status_code, 301)
        self.assertEqual(self.client.get("/contact").status_code, 301)


if __name__ == "__main__":
    unittest.main()
