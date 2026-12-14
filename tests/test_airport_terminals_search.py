import unittest
import geo as geo_module

class TestAirportTerminalsSearch(unittest.TestCase):
    def test_jfk_limit12_includes_terminals(self):
        names=[r["display_name"] for r in geo_module.search_places("Jfk",12)]
        for t in ["Terminal 1 Arrivals","Terminal 4 Departures","Terminal 5 Arrivals","Terminal 7 Departures","Terminal 8 Arrivals"]:
            self.assertTrue(any(t in n for n in names),t)
    def test_lga_ewr_terminals(self):
        self.assertTrue(any("Terminal B" in r["display_name"] for r in geo_module.search_places("LGA",12)))
        self.assertTrue(any("Terminal C" in r["display_name"] for r in geo_module.search_places("EWR",12)))
if __name__=="__main__":
    unittest.main()
