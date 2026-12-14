import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class OwnerUSDates(unittest.TestCase):
    def test_us_format(self):
        js = (ROOT/"static/js/owner.js").read_text()
        self.assertIn('return m[2] + "/" + m[3] + "/" + m[1];', js)
        self.assertIn('span = j.from === j.to ? fmtDate(j.from)', js)
        self.assertNotIn('Dec 10, 2026', js)
    def test_lang_us(self):
        self.assertIn('<html lang="en-US">', (ROOT/"static/owner.html").read_text())
if __name__ == "__main__":
    unittest.main()
