"""ArcGIS/Census fallback when both OSM upstreams fail (2026-12-12).

Owner report: "Its a map issue" — 1854 Stone Ave, East Meadow and
Huntington suggested nothing live. Both Nominatim and Photon fail
fast from Render's egress; ArcGIS suggest + Census geocoder are
independent no-key US sources. Fixtures are trimmed real responses
observed 2026-12-12.
"""

import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

_tmpdir = tempfile.mkdtemp(prefix="noel-places-fallback-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmpdir, "t.db")
os.environ["OWNER_PIN"] = "9999"
os.environ["SECRET_KEY"] = "fallback-secret"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geo as geo_module  # noqa: E402

SUGGEST = {"suggestions": [{
    "text": "1854 Stone Ave, East Meadow, NY, 11554, USA",
    "magicKey": "abc", "isCollection": False}]}
FIND = {"candidates": [{
    "address": "1854 Stone Ave, East Meadow, New York, 11554",
    "location": {"x": -73.56760475485, "y": 40.723044448869},
    "score": 100,
    "attributes": {"Addr_type": "PointAddress", "City": "East Meadow",
                   "Region": "New York", "Postal": "11554",
                   "Country": "USA", "StAddr": "1854 Stone Ave"}}]}
CENSUS = {"result": {"addressMatches": [{
    "coordinates": {"x": -73.567729897252, "y": 40.723160811063},
    "addressComponents": {"zip": "11554", "streetName": "STONE",
                          "city": "EAST MEADOW", "state": "NY",
                          "suffixType": "AVE"},
    "matchedAddress": "1854 STONE AVE, EAST MEADOW, NY, 11554"}]}}


def routed(url, timeout=10):
    if "nominatim" in url or "photon" in url:
        raise urllib.error.URLError("osm blocked from render")
    if "suggest?" in url:
        return SUGGEST
    if "findAddressCandidates" in url:
        return FIND
    if "census.gov" in url:
        return CENSUS
    raise AssertionError(url)


class FallbackTest(unittest.TestCase):
    def setUp(self):
        geo_module._search_cache.clear()
        geo_module._geocode_cache.clear()
        geo_module._geocode_address_cache.clear()

    def test_search_falls_back_to_arcgis_house(self):
        with mock.patch.object(geo_module, "_http_get_json",
                               side_effect=routed):
            results = geo_module.search_places(
                "1854 Stone Ave, East Meadow, NY", 5)
        self.assertTrue(results)
        self.assertIn("1854 Stone Ave", results[0]["display_name"])
        self.assertAlmostEqual(results[0]["lat"], 40.7230, places=3)
        self.assertEqual(results[0]["address"]["house_number"], "1854")

    def test_geocode_falls_back_when_osm_down(self):
        with mock.patch.object(geo_module, "_http_get_json",
                               side_effect=routed):
            coords = geo_module.geocode("1854 Stone Ave, East Meadow, NY")
        self.assertIsNotNone(coords)
        self.assertAlmostEqual(coords[0], 40.7230, places=3)

    def test_census_items_shape(self):
        with mock.patch.object(geo_module, "_http_get_json",
                               return_value=CENSUS):
            items = geo_module._census_items(
                "1854 Stone Ave, East Meadow, NY 11554")
        self.assertEqual(items[0]["address"]["state"], "NY")
        self.assertEqual(items[0]["address"]["house_number"], "1854")

    def test_empty_search_not_cached(self):
        def boom(url, timeout=10):
            raise urllib.error.URLError("all down")
        with mock.patch.object(geo_module, "_http_get_json",
                               side_effect=boom):
            self.assertEqual(
                geo_module.search_places("East Meadow xyzzy", 5), [])
        key = geo_module._search_cache_key("East Meadow xyzzy", 5)
        self.assertNotIn(key, geo_module._search_cache)


if __name__ == "__main__":
    unittest.main()
