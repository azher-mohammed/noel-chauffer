"""Merge Long Island town/ZIP entries into geo_places_snapshot.json.

Owner order 2026-12-12: complete Long Island map search. Bare town
queries live-ranked same-name places in other states first
(Southampton -> Pennsylvania) or came back empty/slow, so each
Nassau/Suffolk town in geo._LONG_ISLAND_QUERIES is seeded from
ArcGIS World Geocoder locality data (real provider data, nothing
invented), validated to the Long Island bounding box and a
name match, and stored under the bare town name so the exact
query answers from snapshot with zero upstream calls.

Existing snapshot entries are preserved; Long Island entries are
replaced. Run from repo root: python3 scripts/generate_long_island_snapshot.py
"""

import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geo as geo_module

OUT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "geo_places_snapshot.json",
)

# Long Island bounding box (Nassau + Suffolk, incl. Shelter Island).
_LAT = (40.5, 41.3)
_LON = (-73.95, -71.8)


def _norm(text):
    return re.sub(r"[^a-z0-9 ]", "", (text or "").lower())


def _valid(town, item):
    try:
        lat, lon = float(item["lat"]), float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return False
    if not (_LAT[0] <= lat <= _LAT[1] and _LON[0] <= lon <= _LON[1]):
        return False
    display = item.get("display_name") or ""
    if town.isdigit():
        return town in display
    return _norm(town) in _norm(display) and "New York" in display


def main():
    with open(OUT_PATH, encoding="utf-8") as fh:
        payload = json.load(fh)
    queries = payload.setdefault("queries", {})
    ok, skipped = 0, []
    for town in geo_module._LONG_ISLAND_QUERIES:
        query = town if town.isdigit() else f"{town}, NY"
        try:
            items = geo_module._arcgis_items(query, 5, timeout=10)
        except Exception as exc:
            print(f"SKIP {town!r}: {exc}")
            skipped.append(town)
            continue
        good = [i for i in items if _valid(town, i)][:3]
        if not good:
            print(f"SKIP {town!r}: no valid Long Island result "
                  f"({[i.get('display_name') for i in items]})")
            skipped.append(town)
            continue
        # Normalise to the snapshot result shape.
        results = []
        for item in good:
            results.append({
                "display_name": item["display_name"],
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
                "address": dict(item.get("address") or {}),
                "airport": False,
            })
        queries[town.lower()] = {"results": results}
        ok += 1
        print(f"OK   {town!r}: {results[0]['display_name']}")
        time.sleep(0.3)
    payload["generated"] = "2026-12-12"
    payload["notes"] = (
        "Popular places: scripts/generate_places_snapshot.py; "
        "Long Island towns/ZIPs: scripts/generate_long_island_snapshot.py "
        "(ArcGIS locality data)."
    )
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"\n{ok} Long Island entries written, skipped: {skipped}")


if __name__ == "__main__":
    main()
