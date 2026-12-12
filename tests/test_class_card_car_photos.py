"""Website class cards carry the approved car photos (owner
2026-12-12, from his screenshot of "Choose your experience" showing
name + price only): every card — Business Class, Business SUV and
First Class, on both the one-way options step and the hourly class
step — shows its approved photo above the class name and price.

Approved photos (2026-11-22, dark night / golden bokeh, no plate):
Business = black Mercedes sedan (car-business.jpg), Business SUV =
black Cadillac Escalade (car-suv.jpg), First Class = black Mercedes
S-Class (car-first.jpg). The exact photo files themselves are pinned
by hash in test_class_pricing.py; here the card -> photo wiring and
the visible, undistorted card-photo styling are pinned. No fare or
booking logic is touched.
"""

import os
import re
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(REPO_DIR, path), encoding="utf-8") as fh:
        return fh.read()


class WebsiteClassCardCarPhotosCase(unittest.TestCase):
    def setUp(self):
        self.index = read("static/index.html")
        self.css = read("static/css/customer.css")
        self.js = read("static/js/customer.js")

    def test_each_website_class_card_shows_its_approved_photo(self):
        # One-way "Choose your experience" cards and the hourly
        # "Choose your vehicle class" cards: each card's own photo,
        # class name and price slot, in that order.
        cards = (
            ("class-option-sedan", "car-business.jpg", "Business Class",
             "class-total-sedan"),
            ("class-option-suv", "car-suv.jpg", "Business SUV",
             "class-total-suv"),
            ("class-option-first", "car-first.jpg", "First Class",
             "class-total-first"),
            ("hr-class-sedan", "car-business.jpg", "Business Class",
             "hr-total-sedan"),
            ("hr-class-suv", "car-suv.jpg", "Business SUV",
             "hr-total-suv"),
            ("hr-class-first", "car-first.jpg", "First Class",
             "hr-total-first"),
        )
        for card_id, photo, name, total_id in cards:
            start = self.index.index('id="%s"' % card_id)
            card = self.index[start:start + 2500]
            img = re.search(
                r'<img class="class-option-car" '
                r'src="/static/img/%s\?v=\d+"' % re.escape(photo), card)
            self.assertIsNotNone(
                img, "%s must show %s" % (card_id, photo))
            self.assertIn(name, card, card_id)
            self.assertIn('id="%s"' % total_id, card, card_id)
            self.assertLess(img.start(), card.index(name), card_id)

    def test_approved_photo_files_exist(self):
        for photo in ("car-business.jpg", "car-suv.jpg", "car-first.jpg"):
            path = os.path.join(REPO_DIR, "static", "img", photo)
            self.assertTrue(os.path.isfile(path), photo)
            self.assertGreater(os.path.getsize(path), 10000, photo)

    def test_card_photo_is_visible_and_undistorted(self):
        bodies = re.findall(r"\.class-option-car\s*\{[^}]*\}", self.css)
        self.assertTrue(bodies)
        joined = " ".join(bodies)
        self.assertIn("display: block", joined)
        self.assertIn("object-fit: cover", joined)
        self.assertIn("width: 100%", joined)
        self.assertIn("height: 150px", joined)

    def test_highlights_photo_uses_same_approved_files(self):
        for photo in ("car-business.jpg", "car-suv.jpg", "car-first.jpg"):
            self.assertIn("/static/img/%s?v=" % photo, self.js, photo)


if __name__ == "__main__":
    unittest.main()
