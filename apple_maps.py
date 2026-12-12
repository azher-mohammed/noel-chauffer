"""Apple Maps Server API provider for Noel Chauffer place search.

Owner order 2026-12-12: Apple Maps primary, free providers fallback.
Credentials come ONLY from environment variables (Render secrets):
APPLE_MAPS_KEY_ID, APPLE_MAPS_TEAM_ID, APPLE_MAPS_PRIVATE_KEY
(the .p8 contents; literal \\n escapes are accepted). For local
testing APPLE_MAPS_PRIVATE_KEY_FILE may point at the .p8 file.
The key never reaches the browser and is never logged.
"""
from __future__ import annotations
import base64, json, logging, os, threading, time, urllib.parse, urllib.request

log = logging.getLogger(__name__)
_lock = threading.Lock()
_token = {"value": None, "exp": 0}

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def _private_key_pem():
    pem = os.environ.get("APPLE_MAPS_PRIVATE_KEY") or ""
    if pem:
        return pem.replace("\\n", "\n")
    path = os.environ.get("APPLE_MAPS_PRIVATE_KEY_FILE") or ""
    if path and os.path.exists(path):
        with open(path) as f:
            return f.read()
    return ""

def configured() -> bool:
    return bool(os.environ.get("APPLE_MAPS_KEY_ID")
                and os.environ.get("APPLE_MAPS_TEAM_ID")
                and _private_key_pem())

def _jwt() -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    now = int(time.time())
    header = {"alg": "ES256", "kid": os.environ["APPLE_MAPS_KEY_ID"],
              "typ": "JWT"}
    payload = {"iss": os.environ["APPLE_MAPS_TEAM_ID"], "iat": now,
               "exp": now + 3600, "origin": "noelchauffer.com"}
    signing = _b64(json.dumps(header).encode()) + "." + _b64(json.dumps(payload).encode())
    key = serialization.load_pem_private_key(_private_key_pem().encode(), None)
    der = key.sign(signing.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return signing + "." + _b64(sig)

def _access_token(timeout=3) -> str:
    with _lock:
        if _token["value"] and _token["exp"] > time.time() + 60:
            return _token["value"]
        req = urllib.request.Request(
            "https://maps-api.apple.com/v1/token",
            headers={"Authorization": "Bearer " + _jwt()})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
        _token["value"] = data["accessToken"]
        _token["exp"] = time.time() + int(data.get("expiresInSeconds", 1800))
        return _token["value"]

def _get(path, params, timeout):
    url = "https://maps-api.apple.com" + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + _access_token(timeout)})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())

def _item(place):
    coord = place.get("coordinate") or {}
    try:
        lat, lon = float(coord["latitude"]), float(coord["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    if (place.get("countryCode") or "US").upper() != "US":
        return None
    lines = place.get("formattedAddressLines") or []
    name = place.get("name") or ""
    parts = []
    for x in [name] + lines:
        for piece in str(x).split(","):
            piece = piece.strip()
            if piece and piece.lower() not in [p.lower() for p in parts]:
                parts.append(piece)
    display = ", ".join(parts)
    if not display:
        return None
    if not display.lower().endswith("united states"):
        display += ", United States"
    address = {"country": "United States", "country_code": "us"}
    if place.get("locality"):
        address["city"] = place["locality"]
    if place.get("administrativeArea"):
        address["state"] = place["administrativeArea"]
    if place.get("postCode"):
        address["postcode"] = str(place["postCode"])
    if place.get("thoroughfare"):
        road = place["thoroughfare"]
        if place.get("subThoroughfare"):
            address["house_number"] = str(place["subThoroughfare"])
            road = str(place["subThoroughfare"]) + " " + road
        address["road"] = road
    poi = (place.get("poiCategory") or "").lower()
    cls = typ = None
    if "airport" in poi:
        cls, typ = "aeroway", "aerodrome"
    elif "hotel" in poi or "lodging" in poi:
        cls, typ = "tourism", "hotel"
    return {"display_name": display, "lat": str(lat), "lon": str(lon),
            "class": cls, "type": typ, "address": address, "source": "apple"}

def apple_items(query, limit=5, lat=None, lon=None, timeout=3):
    """Apple search results as Nominatim-shaped items; [] on any failure."""
    if not configured():
        return []
    try:
        params = {"q": query, "limitToCountries": "US",
                  "resultTypeFilter": "Poi,Address"}
        if lat is not None and lon is not None:
            params["searchLocation"] = "%s,%s" % (lat, lon)
            params["userLocation"] = "%s,%s" % (lat, lon)
        data = _get("/v1/search", params, timeout)
        items = [_item(p) for p in (data.get("results") or [])]
        return [i for i in items if i][:max(1, min(10, int(limit)))]
    except Exception as exc:
        log.warning("Apple Maps search failed for %r: %s", query, exc)
        return []
