"""Geocoding + routing + USA place search for Noel Chauffer.

Public no-key endpoints only: Nominatim for geocoding and address
suggestions, OSRM demo server for driving routes. When an address
cannot be resolved to coordinates, distance_miles returns miles=None
— the fare is NEVER computed from an invented distance (there is no
default-miles fallback: a booking with an unresolvable address is
rejected with a clear error instead of being priced on a guess).
Route fallback: haversine distance * 1.3, used only when the routing
service itself fails after coordinates are known. Suggestions return
an empty list on failure. Nothing here raises to the caller on geo
failure.
"""

from __future__ import annotations

import base64
import http.client
import json
import logging
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError

log = logging.getLogger(__name__)
try:
    from apple_maps import apple_items as _apple_items
except Exception:  # Apple optional; free providers remain
    def _apple_items(*a, **k):
        return []

USER_AGENT = "NoelChauffer/1.0"
TIMEOUT = 10
# Autocomplete search budget (owner report 2026-12-03: /api/places/search
# takes 5-20s for queries that miss the snapshot, because a 10s
# Nominatim call stacks a 10s Photon call and then 3 more 10s terminal
# calls from Render's slow shared egress IP). Live search calls use
# this short timeout and a single attempt, so a slow upstream fails
# fast instead of stacking slow fallbacks. Geocoding and routing keep
# the 10s TIMEOUT: a fare must not fail on one slow lookup.
_SEARCH_TIMEOUT = 2
METERS_PER_MILE = 1609.344

# Words stripped on the single retry when a geocode query returns no
# result: typed airport-terminal phrasing such as "JFK Terminal 1
# Arrivals" matches nothing in Nominatim, while "JFK Terminal 1"
# resolves to the terminal. Only whole-word matches are stripped, and
# only when the stripped query is still non-empty. The retry runs
# only on an empty result — never on a request error — and never
# replaces a result the original query already returned.
_RETRY_STRIP_WORDS = ("arrivals", "departures")

_geocode_cache: dict = {}
_geocode_address_cache: dict = {}
# Route cache: key -> (miles, geometry). Geometry is a list of
# (lat, lng) pairs from the same OSRM call, or None when the route
# came from the haversine fallback. Keeping both in one entry means
# clearing _route_cache clears geometry too (tests rely on this).
_route_cache: dict = {}
_search_cache: dict = {}
# Snapshot geocode index: snapshot query (lowercased) -> ((lat, lng),
# address details) from the first result of that query's snapshot
# entry. Built by load_places_snapshot() from the same committed
# Nominatim data that seeds the autocomplete cache, so the most-typed
# places resolve with NO network at all (see snapshot_coords).
_SNAPSHOT_GEOCODE: dict = {}
_CACHE_LIMIT = 500

# Address-detail keys passed through to autocomplete suggestions.
_ADDRESS_KEYS = (
    "house_number", "road", "neighbourhood", "suburb", "city", "town",
    "village", "county", "state", "postcode", "country", "country_code",
)


_tls = threading.local()


def _proxy_for(host: str):
    """Egress proxy for a host, or None when direct is right.

    Mirrors what urllib does with the environment: HTTPS_PROXY (or
    https_proxy) wins, no_proxy bypasses. The proxy URL may carry
    credentials, which are sent as a Proxy-Authorization header (the
    same thing urllib/curl do with these variables). Returns
    (proxy_host, proxy_port, auth_header_or_None). Production (Render)
    sets no proxy variables, so this is a no-op there.
    """
    proxies = urllib.request.getproxies()
    proxy_url = proxies.get("https")
    if not proxy_url:
        return None
    if urllib.request.proxy_bypass(host):
        return None
    parsed = urllib.parse.urlparse(proxy_url)
    if not parsed.hostname:
        return None
    auth = None
    if parsed.username:
        creds = urllib.parse.unquote(parsed.username)
        if parsed.password:
            creds += ":" + urllib.parse.unquote(parsed.password)
        auth = "Basic " + base64.b64encode(creds.encode("utf-8")).decode("ascii")
    return (parsed.hostname, parsed.port or 3128, auth)


def _connection_for(host: str, timeout=TIMEOUT):
    """One reused HTTPS connection per thread per host (keep-alive).

    Each thread keeps its own connections, so no lock is needed and the
    sync and threaded gunicorn workers are both safe. A connection is
    dropped (and recreated on the next call) when a request on it fails.
    When an egress proxy is configured (this dev VM), the connection
    goes through it with a CONNECT tunnel; direct otherwise.
    Connections are keyed by (host, timeout): the short-timeout
    autocomplete connections never disturb the 10s geocode/route ones.
    """
    conns = getattr(_tls, "connections", None)
    if conns is None:
        conns = _tls.connections = {}
    conn = conns.get((host, timeout))
    if conn is None:
        proxy = _proxy_for(host)
        if proxy is not None:
            proxy_host, proxy_port, auth = proxy
            # HTTPSConnection to the proxy: connect() opens the CONNECT
            # tunnel to the target host, then wraps the socket in TLS
            # (SNI = the tunnel host). A plain HTTPConnection here
            # would send the request unencrypted down the tunnel.
            conn = http.client.HTTPSConnection(
                proxy_host, proxy_port, timeout=timeout
            )
            headers = {"Proxy-Authorization": auth} if auth else None
            conn.set_tunnel(host, 443, headers=headers)
        else:
            conn = http.client.HTTPSConnection(host, timeout=timeout)
        conns[(host, timeout)] = conn
    return conn


def _drop_connection(host: str, timeout=None):
    conns = getattr(_tls, "connections", None)
    if not conns:
        return
    if timeout is None:
        for key in [k for k in conns if k[0] == host]:
            conns.pop(key, None)
    else:
        conns.pop((host, timeout), None)


def _http_get_json(url: str, timeout=TIMEOUT):
    """GET a URL and parse its JSON body, reusing a keep-alive connection.

    Same contract as the old urllib version: the custom User-Agent, the
    10s timeout, and raising on any failure (HTTP errors included) so
    callers keep their fail-soft behaviour. A stale server-closed
    connection raises a connection error, which is retried once on a
    fresh connection; a real HTTP error (e.g. Nominatim 403) is NOT
    retried. This removes one TLS handshake (~0.2–0.5s) from every
    Nominatim / OSRM / Photon call.

    timeout: socket timeout in seconds. Callers that pass a short
    timeout (autocomplete, _SEARCH_TIMEOUT) get a single attempt: a
    slow upstream must fail fast, not double the wait with a retry.
    """
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc
    path = parsed.path or "/"
    if parsed.params:  # urlparse splits ';' coords (OSRM routes) into params
        path += ";" + parsed.params
    if parsed.query:
        path += "?" + parsed.query
    retry = timeout >= TIMEOUT
    for attempt in (0, 1):
        conn = _connection_for(host, timeout)
        try:
            # Origin-form path with an explicit Host header for the
            # TARGET host. (putrequest would otherwise take Host from
            # the proxy host on a tunneled connection — OSRM rejects
            # that with 400 — and an absolute-form target makes
            # Nominatim drop the connection.)
            conn.putrequest("GET", path, skip_host=True)
            conn.putheader("Host", host)
            conn.putheader("User-Agent", USER_AGENT)
            conn.endheaders()
            resp = conn.getresponse()
            body = resp.read()
        except (http.client.HTTPException, OSError) as exc:
            # Stale keep-alive connection the server already closed:
            # drop it and retry once on a fresh one.
            _drop_connection(host, timeout)
            if retry and attempt == 0:
                continue
            raise
        if resp.status != 200:
            raise HTTPError(url, resp.status, resp.reason, resp.getheaders(), None)
        return json.loads(body.decode("utf-8"))
    raise RuntimeError("unreachable")  # pragma: no cover


# --------------------------------------------------------------------------
# Photon fallback (Komoot, free, no key): used when a Nominatim request
# itself fails (network error, 403/429 block) OR when Nominatim
# answers with no match at all. A Nominatim empty list is NOT proof
# the address does not exist: from Render it answers empty for
# ordinary US streets (verified 2026-11-21 — "180 Green Acres Road,
# East Valley Stream" matches nothing there), while Photon holds the
# house. Photon results are normalized to Nominatim-shaped items and
# flow through the same parsing, so the public result shape is
# unchanged. Airports rank first and duplicate names collapse, so a
# "JFK" fallback still shows the airport before JFK Expressway.
# --------------------------------------------------------------------------

_PHOTON_URL = "https://photon.komoot.io/api/"

# USA-only bounding box for the Photon fallback (minlon,minlat,
# maxlon,maxlat): continental US + Alaska + Hawaii in one box. Photon
# has no countrycodes parameter like Nominatim, so the box is the
# request-side restriction — the countrycode filter below is the real
# gate, since the box also covers slivers of Canada, Mexico and the
# Caribbean. Noel Chauffer operates in the USA only (owner order
# 2026-11-21): no non-US result may ever reach the caller.
_USA_BBOX = "-171.79,18.91,-66.95,71.36"


def _photon_items(query: str, limit: int = 5, lat=None, lon=None, timeout=TIMEOUT):
    """Photon search results as Nominatim-shaped items, or [].

    USA-only: the request carries the USA bbox and every feature
    whose countrycode is not "us" (or is missing) is dropped, so a
    worldwide Photon answer can never leak a France/Germany/etc.
    result into autocomplete or geocoding. Raises on any request
    failure. Never invents data: only live Photon features, with the
    airport (aeroway/aerodrome) first.

    lat/lon bias the ranking toward the customer's location when
    known (Photon's own lat/lon parameters); without them Photon
    ranks by its own relevance. The caller (search_places) re-ranks
    by distance afterwards, so this is a hint, not a filter.

    House numbers: Photon house/building features carry housenumber
    + street but usually NO name. They used to be skipped for that
    reason, so a typed house address suggested only its road ("180
    Green Acres Road" lost its "180") or nothing at all ("1854 Stone
    Ave" suggested nothing). The display name is therefore
    synthesized from the feature's own housenumber + street when no
    name is present — the address itself, never invented.
    """
    url = (
        _PHOTON_URL + "?q=" + urllib.parse.quote(query)
        + "&limit=" + str(max(1, min(10, int(limit))))
        + "&bbox=" + _USA_BBOX
    )
    try:
        bias_lat = float(lat)
        bias_lon = float(lon)
    except (TypeError, ValueError):
        bias_lat = bias_lon = None
    if (bias_lat is not None and bias_lon is not None
            and -90.0 <= bias_lat <= 90.0 and -180.0 <= bias_lon <= 180.0):
        url += "&lat=%f&lon=%f" % (bias_lat, bias_lon)
    data = _http_get_json(url, timeout)
    features = data.get("features") if isinstance(data, dict) else None
    if not features:
        return []
    items = []
    for feature in features:
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        coords = geometry.get("coordinates") or []
        if len(coords) != 2:
            continue
        name = props.get("name")
        housenumber = props.get("housenumber")
        street = props.get("street")
        if not name:
            # Photon house/building features have housenumber +
            # street but no name (verified live 2026-11-21: the
            # "180 Green Acres Road" house and the "1854 Stone
            # Avenue" house both arrive nameless). Skipping them
            # stripped the house number from suggestions or left
            # the field with no suggestions at all, so synthesize
            # the name from the feature's own address.
            if housenumber and street:
                name = str(housenumber) + " " + str(street)
            elif street:
                name = str(street)
            else:
                continue
        elif (housenumber and street
              and str(name).strip() == str(housenumber).strip()):
            # A bare house-number name ("180") would read as a
            # duplicate of the road below it; show the full street
            # address instead.
            name = str(housenumber) + " " + str(street)
        # USA-only gate: Photon answers worldwide, and in production
        # (Render) Nominatim is blocked so this fallback is the live
        # path — without this, "Paris" would suggest Paris, France.
        # countrycode is the ISO 3166-1 alpha-2 code, lowercased
        # below when the address dict is built.
        if str(props.get("countrycode") or "").lower() != "us":
            continue
        address = {}
        if housenumber:
            address["house_number"] = str(housenumber)
        road = street
        if road:
            if housenumber:
                road = str(housenumber) + " " + road
            address["road"] = road
        city = (props.get("city") or props.get("locality")
                or props.get("district"))
        if city:
            address["city"] = city
        if props.get("state"):
            address["state"] = props["state"]
        if props.get("postcode"):
            address["postcode"] = str(props["postcode"])
        if props.get("country"):
            address["country"] = props["country"]
        if props.get("countrycode"):
            address["country_code"] = str(props["countrycode"]).lower()
        display_parts = [name]
        for key in ("road", "city", "state", "postcode", "country"):
            if address.get(key) and address[key] not in display_parts:
                display_parts.append(address[key])
        items.append({
            "display_name": ", ".join(display_parts),
            "lat": str(coords[1]),
            "lon": str(coords[0]),
            "class": props.get("osm_key"),
            "type": props.get("osm_value"),
            "address": address,
        })
    seen = set()
    deduped = []
    for item in items:
        first = item["display_name"].split(",")[0].strip().lower()
        if first in seen:
            continue
        seen.add(first)
        deduped.append(item)
    deduped.sort(key=lambda it: (
        0 if (it.get("class") == "aeroway" and it.get("type") == "aerodrome") else 1
    ))
    return deduped


# --------------------------------------------------------------------------
# Third fallback (owner report 2026-12-12: "Its a map issue" — typing
# "1854 Stone Ave, East Meadow" or "Huntington" suggested NOTHING live,
# and a typed East Meadow -> Huntington fare was rejected). Verified
# live 2026-12-12: /api/places/search answered [] in ~0.6s for East
# Meadow / Huntington / Stamford while snapshot places (JFK, Times
# Square) worked, and both Nominatim and Photon answer fine (~1s)
# from elsewhere — so BOTH OSM upstreams are now failing fast from
# Render's shared egress IP, not just Nominatim. Two independent
# no-key US sources are therefore consulted after Photon:
#   * ArcGIS World Geocoder suggest + findAddressCandidates (partial
#     typing works: "1854 Stone" -> the East Meadow house; location
#     bias ranks NY first), USA-restricted via countryCode=USA.
#   * US Census Bureau geocoder (federal, unrestricted) for full
#     house addresses — exact matched address + coordinates.
# Results are normalized to the same Nominatim-shaped items; nothing
# is invented, non-US results are dropped, failures return [].
# --------------------------------------------------------------------------

_ARCGIS_URL = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/"
_CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"


def _arcgis_item(candidate):
    """One ArcGIS candidate as a Nominatim-shaped item, or None."""
    if not isinstance(candidate, dict):
        return None
    loc = candidate.get("location") or {}
    attrs = candidate.get("attributes") or {}
    try:
        lat = float(loc["y"])
        lon = float(loc["x"])
    except (KeyError, TypeError, ValueError):
        return None
    if str(attrs.get("Country") or "").upper() not in ("USA", "US", ""):
        return None
    display = (candidate.get("address") or "").strip()
    if not display:
        return None
    if not display.lower().endswith("united states"):
        display += ", United States"
    address = {"country": "United States", "country_code": "us"}
    if attrs.get("City"):
        address["city"] = attrs["City"]
    if attrs.get("Region"):
        address["state"] = attrs["Region"]
    if attrs.get("Postal"):
        address["postcode"] = str(attrs["Postal"])
    if attrs.get("StAddr"):
        address["road"] = attrs["StAddr"]
        m = re.match(r"^\s*(\d+)\s+", str(attrs["StAddr"]))
        if m:
            address["house_number"] = m.group(1)
    return {
        "display_name": display,
        "lat": str(lat),
        "lon": str(lon),
        "class": None,
        "type": attrs.get("Addr_type"),
        "address": address,
    }


def _arcgis_items(query: str, limit: int = 5, lat=None, lon=None,
                  timeout=TIMEOUT):
    """ArcGIS suggestions (with coordinates) as Nominatim-shaped items.

    suggest() handles partial typing; findAddressCandidates catches
    what suggest misses (verified 2026-12-12: Washington DC and
    Marriott Marquis Times Square). Both run in parallel, suggestion
    resolves in parallel too, so calls do not stack. Individual
    failures are skipped; raises only if suggest itself fails and
    find returns nothing usable by the caller.
    """
    from concurrent.futures import ThreadPoolExecutor

    bias_lat, bias_lon = _bias_coords(lat, lon)
    suggest_url = (
        _ARCGIS_URL + "suggest?f=json&countryCode=USA"
        + "&maxSuggestions=" + str(max(1, min(10, int(limit))))
        + "&location=%f,%f" % (bias_lon, bias_lat)
        + "&text=" + urllib.parse.quote(query)
    )
    find_url = (
        _ARCGIS_URL + "findAddressCandidates?f=json&countryCode=USA"
        "&maxLocations=" + str(max(1, min(10, int(limit))))
        + "&outFields=Addr_type,City,Region,Postal,Country,StAddr"
        + "&location=%f,%f" % (bias_lon, bias_lat)
        + "&singleLine=" + urllib.parse.quote(query)
    )

    def resolve(suggestion):
        text = (suggestion or {}).get("text") or ""
        magic = (suggestion or {}).get("magicKey") or ""
        if not text:
            return None
        url = (
            _ARCGIS_URL + "findAddressCandidates?f=json&countryCode=USA"
            "&maxLocations=1"
            "&outFields=Addr_type,City,Region,Postal,Country,StAddr"
            "&singleLine=" + urllib.parse.quote(text)
        )
        if magic:
            url += "&magicKey=" + urllib.parse.quote(magic)
        try:
            found = _http_get_json(url, timeout)
        except Exception:
            return None
        candidates = found.get("candidates") if isinstance(found, dict) else None
        return _arcgis_item(candidates[0]) if candidates else None

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_suggest = pool.submit(_http_get_json, suggest_url, timeout)
        fut_find = pool.submit(_http_get_json, find_url, timeout)
        try:
            data = fut_suggest.result()
        except Exception:
            data = {}
        try:
            found = fut_find.result()
        except Exception:
            found = {}
    suggestions = data.get("suggestions") if isinstance(data, dict) else None
    suggestions = suggestions or []
    # Skip suggestion resolves when direct find already has a strong
    # match: resolves are a second round-trip (~seconds from Render)
    # and find alone answers full addresses / cities / POIs.
    _cands = found.get("candidates") if isinstance(found, dict) else []
    if any(float(c.get("score") or 0) >= 85 for c in (_cands or [])):
        suggestions = []
    items = []
    if suggestions:
        with ThreadPoolExecutor(
                max_workers=max(1, min(5, len(suggestions)))) as pool:
            items = [i for i in pool.map(resolve, suggestions) if i]
    candidates = found.get("candidates") if isinstance(found, dict) else []
    seen = {i["display_name"].lower() for i in items}
    for candidate in candidates or []:
        if float(candidate.get("score") or 0) < 80:
            continue
        item = _arcgis_item(candidate)
        if item and item["display_name"].lower() not in seen:
            seen.add(item["display_name"].lower())
            items.append(item)
    return items


def _census_items(query: str, limit: int = 5, timeout=TIMEOUT):
    """US Census geocoder matches as Nominatim-shaped items, or [].

    Full house addresses only (the Census geocoder needs street +
    city + state/zip); partial typing simply matches nothing.
    """
    url = (
        _CENSUS_URL + "?benchmark=Public_AR_Current&format=json&address="
        + urllib.parse.quote(query)
    )
    data = _http_get_json(url, timeout)
    matches = []
    if isinstance(data, dict):
        matches = ((data.get("result") or {}).get("addressMatches")) or []
    items = []
    for match in matches[: max(1, min(10, int(limit)))]:
        coords = match.get("coordinates") or {}
        comps = match.get("addressComponents") or {}
        try:
            lat = float(coords["y"])
            lon = float(coords["x"])
        except (KeyError, TypeError, ValueError):
            continue
        matched = (match.get("matchedAddress") or "").strip()
        if not matched:
            continue
        address = {"country": "United States", "country_code": "us"}
        if comps.get("city"):
            address["city"] = str(comps["city"]).title()
        if comps.get("state"):
            address["state"] = comps["state"]
        if comps.get("zip"):
            address["postcode"] = str(comps["zip"])
        street = " ".join(
            str(comps.get(k) or "").strip()
            for k in ("preDirection", "streetName", "suffixType")
        ).strip()
        house = re.match(r"^\s*(\d+)\s+", matched)
        if house:
            address["house_number"] = house.group(1)
            street = house.group(1) + " " + street.title()
        if street:
            address["road"] = street
        items.append({
            "display_name": matched.title() + ", United States",
            "lat": str(lat),
            "lon": str(lon),
            "class": "building",
            "type": "house",
            "address": address,
        })
    return items


def _fallback_items(query: str, limit: int = 5, lat=None, lon=None,
                    timeout=TIMEOUT):
    """ArcGIS + Census items in parallel, [] when both fail/empty.

    Census exact house match in the typed city goes first; other
    same-street towns stay below ArcGIS results. Never raises.
    """
    from concurrent.futures import ThreadPoolExecutor

    def _arcgis():
        try:
            return _arcgis_items(query, limit, lat, lon, timeout)
        except Exception as exc:
            log.warning("place search ArcGIS failed for %r: %s", query, exc)
            return []

    def _census():
        if not re.match(r"^\s*\d+\s+", query or ""):
            return []
        try:
            return _census_items(query, limit, timeout)
        except Exception as exc:
            log.warning("place search Census failed for %r: %s", query, exc)
            return []

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(_arcgis)
        fut_c = pool.submit(_census)
        items = fut_a.result()
        census = fut_c.result()
    if census:
        qlow = (query or "").lower()
        first = [i for i in census
                 if str((i.get("address") or {}).get("city") or "")
                 .lower() in qlow]
        rest = [i for i in census if i not in first]
        seen = {i["display_name"].lower() for i in first}
        items = first + [
            i for i in items if i["display_name"].lower() not in seen
        ] + rest
    return items


def _geocode_query(address: str):
    """One USA-only Nominatim lookup.

    Returns (coords, address_details, errored): coords is a (lat, lng)
    tuple or None when the query matched nothing; errored is True only
    when the request itself failed. Never raises.
    """
    # Apple Maps primary (owner 2026-12-12), free providers fallback.
    _apple = _apple_items(address, 1, timeout=3)
    if _apple:
        try:
            return (float(_apple[0]["lat"]), float(_apple[0]["lon"])), _apple[0].get("address"), False
        except Exception:
            pass
    try:
        url = (
            "https://nominatim.openstreetmap.org/search?format=json&limit=1"
            "&addressdetails=1&countrycodes=us&q="
            + urllib.parse.quote(address)
        )
        data = _http_get_json(url)
        if data:
            coords = (float(data[0]["lat"]), float(data[0]["lon"]))
            raw_address = data[0].get("address")
            details = raw_address if isinstance(raw_address, dict) else None
            return coords, details, False
        # Nominatim answered but matched nothing: fall through to
        # the Photon fallback below instead of returning a miss.
        # An empty Nominatim answer is not proof the address does
        # not exist — from Render it matches nothing for ordinary
        # US streets (verified 2026-11-21: "180 Green Acres Road,
        # East Valley Stream" matches nothing there), while Photon
        # holds the house.
    except Exception as exc:  # Nominatim request failed: Photon fallback
        log.warning("geocode Nominatim failed for %r, trying Photon: %s",
                    address, exc)
    try:
        items = _photon_items(address, 1)
    except Exception as exc2:
        log.warning("geocode Photon failed for %r, trying ArcGIS/Census: %s",
                    address, exc2)
        items = []
    if not items:
        # Both OSM upstreams fail fast from Render (2026-12-12):
        # ArcGIS/Census are independent sources (see _fallback_items).
        items = _fallback_items(address, 1)
    if not items:
        return None, None, False
    item = items[0]
    # Defense in depth: _photon_items already drops non-US
    # features, but never let a non-US address resolve even if
    # that filter is ever bypassed — a France address must be a
    # miss, never a geocoded point.
    item_address = item.get("address") or {}
    if item_address.get("country_code") not in (None, "us"):
        return None, None, False
    try:
        coords = (float(item["lat"]), float(item["lon"]))
    except (KeyError, TypeError, ValueError):
        return None, None, True
    return coords, item.get("address"), False


def _strip_retry_words(address: str):
    """Query with standalone arrivals/departures words removed, or None.

    Returns None when nothing was stripped or nothing is left, so the
    caller only retries with a genuinely different, non-empty query.
    """
    words = re.split(r"\s+", (address or "").strip())
    kept = [w for w in words if w.strip(",.").lower() not in _RETRY_STRIP_WORDS]
    if len(kept) == len(words):
        return None
    stripped = " ".join(kept).strip(" ,")
    return stripped or None


def geocode(address: str):
    """Return (lat, lng) floats, or None when the address cannot be resolved.

    Cached on success only: failures and empty results are NEVER
    cached, so a transient outage cannot poison the process cache and
    keep mispricing or rejecting that address until a restart.

    The response's address details are cached alongside the
    coordinates (see geocode_state): the booking flow reads the US
    state from them without a second upstream request.

    When live geocoding answers nothing, the committed places
    snapshot is the last resort (see snapshot_coords): the
    most-typed places resolve from real Nominatim coordinates, so
    the booking flow no longer rejects a typed snapshot address
    just because Render's Nominatim answers empty. A place outside
    the snapshot still returns None, exactly as before.
    """
    key = (address or "").strip().lower()
    if not key:
        return None
    if key in _geocode_cache:
        return _geocode_cache[key]
    result, address_details, errored = _geocode_query(address)
    if result is None and not errored:
        stripped = _strip_retry_words(address)
        if stripped is not None and stripped.strip().lower() != key:
            result, address_details, _errored = _geocode_query(stripped)
    if result is None:
        # Live geocoding answered nothing — on Render, Nominatim
        # returns empty for the shared egress IPs, so typed
        # addresses resolve to nothing and the booking flow rejects
        # them (owner report 2026-12-06: "View options" never
        # advances past a typed home address). Fall back to the
        # committed places snapshot for the most-typed places
        # (same offline data the fare preview already uses):
        # real Nominatim coordinates, so no distance is invented.
        # A place outside the snapshot still returns None and the
        # caller rejects it, exactly as before. The snapshot
        # resolution is cached like a live success, so the state /
        # address details are warm for the booking flow below.
        snap_coords, snap_details = snapshot_coords(address)
        if snap_coords is not None:
            result, address_details = snap_coords, snap_details
    if result is not None:
        if len(_geocode_cache) < _CACHE_LIMIT:
            _geocode_cache[key] = result
        if len(_geocode_address_cache) < _CACHE_LIMIT:
            _geocode_address_cache[key] = address_details
    return result


def geocode_state(address: str):
    """Return the US state string for an address, or None.

    Cache-only on purpose: it reads the address details stored by
    geocode() and NEVER makes an upstream request itself. The booking
    flow geocodes each address it has no coordinates for
    (distance_miles), so the cache is warm exactly when the state is
    needed for a geocoded address; when the customer picked a
    suggestion, its coordinates arrive with the booking, no geocode
    runs, and the cache stays cold — callers then fall back to
    matching the address display text. Returns None when the address
    was never geocoded or its lookup failed. Never raises.
    """
    key = (address or "").strip().lower()
    if not key:
        return None
    try:
        details = _geocode_address_cache.get(key)
    except Exception:
        return None
    if not isinstance(details, dict):
        return None
    state = details.get("state")
    if state:
        return str(state)
    iso = details.get("ISO3166-2-lvl4")
    if iso:
        return str(iso)
    return None


def geocode_address(address: str):
    """Return the cached geocoder address-details dict for an address, or None.

    Cache-only on purpose (same contract as geocode_state): it reads
    the address details stored by geocode() and NEVER makes an
    upstream request itself. The Blacklane pricing engine reads the
    state/county/city from it to apply the fee rules; when the cache
    is cold (picked-suggestion coordinates, or a failed lookup) the
    caller falls back to matching the address display text. Returns
    a copy so callers cannot mutate the cache. Never raises.
    """
    key = (address or "").strip().lower()
    if not key:
        return None
    try:
        details = _geocode_address_cache.get(key)
    except Exception:
        return None
    if not isinstance(details, dict):
        return None
    return dict(details)


def _parse_place(item):
    """Normalize one Nominatim item to (result dict, class, type) or None.

    The result dict is the public shape: display_name, lat, lon,
    address, airport, kind. Class/type are internal only
    (airport/terminal detection) and are never included in API
    responses. "kind" is the suggestion's type for the booking form
    — "airport", "hotel", "terminal" (set by the terminal merge, see
    search_places) or "address" — so the form can draw the right
    icon (plane / hotel / pin) and show the flight-number field for
    airport picks.
    """
    if not isinstance(item, dict):
        return None
    try:
        lat = float(item["lat"])
        lon = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    display_name = item.get("display_name")
    if not display_name:
        return None
    raw_address = item.get("address") or {}
    address = {}
    if isinstance(raw_address, dict):
        for k in _ADDRESS_KEYS:
            if raw_address.get(k):
                address[k] = raw_address[k]
    # USA-only choke point: search_places and the terminal lookup both
    # flow through here. Nominatim is already asked with
    # countrycodes=us, but a non-US item must never survive even if an
    # upstream ever returns one (e.g. via the Photon fallback).
    if address.get("country_code") not in (None, "us"):
        return None
    cls = item.get("class")
    typ = item.get("type")
    is_airport = cls == "aeroway" and typ == "aerodrome"
    if is_airport:
        kind = "airport"
    elif cls == "tourism" and typ in ("hotel", "motel", "hostel", "guest_house"):
        kind = "hotel"
    else:
        kind = "address"
    return (
        {
            "display_name": display_name,
            "lat": lat,
            "lon": lon,
            "address": address,
            # True only for the airport itself (aeroway/aerodrome), so
            # the booking form can tell an airport suggestion apart
            # from a terminal or street address.
            "airport": is_airport,
            "kind": kind,
            "source": item.get("source"),
        },
        cls,
        typ,
    )


# Terminal lookup: when a search result is an airport (aeroway/aerodrome),
# the airport's terminals are fetched with viewbox-bounded Nominatim
# searches around the airport and merged into the suggestions. Every
# terminal entry comes from live OpenStreetMap/Nominatim data — a terminal
# is never invented. The same mechanism runs for every US airport;
# airports whose terminals OSM does not map simply show fewer entries.
# The three queries are needed because Nominatim ranks generic terms by
# importance: a bare "Terminal" search alone misses arrivals/departures
# roads at some airports (e.g. LaGuardia) while the dedicated "Arrivals"
# and "Departures" searches find them. Results are cached per airport,
# so a first uncached airport query makes 4 upstream calls (base + 3)
# and repeat queries make none. Nominatim's usage policy asks for at
# most 1 request/second; the caches keep normal typing well under that.
_TERMINAL_QUERIES = ("Terminal", "Arrivals", "Departures")
_TERMINAL_VIEWBOX_DEG = 0.06
_TERMINAL_MAX_KM = 6.0
_TERMINAL_LIMIT = 25
_MERGED_CAP = 12
_TERMINAL_CLASSES = ("aeroway", "highway", "building")
_TERMINAL_DROP_TYPES = ("bus_stop", "taxi", "tower", "construction")
_terminal_cache: dict = {}


def _is_terminal_candidate(result, cls, typ, airport_lat, airport_lon):
    """True if a bounded-search hit is a real terminal feature.

    The first name component must mention "terminal" (so freight
    terminals and unrelated roads near an airport are kept only when
    they are actually named for a terminal), parking areas are
    excluded, and only terminal buildings plus the arrivals /
    departures roadways count. Distance is measured from the airport
    centre so a neighbouring airport's or freight terminal's features
    do not leak in.
    """
    name = (result["display_name"] or "").split(",")[0].strip().lower()
    if "terminal" not in name:
        return False
    if "parking" in name:
        return False
    if cls not in _TERMINAL_CLASSES:
        return False
    if typ in _TERMINAL_DROP_TYPES:
        return False
    distance_km = haversine_miles(
        airport_lat, airport_lon, result["lat"], result["lon"]
    ) * 1.609344
    return distance_km <= _TERMINAL_MAX_KM


def _airport_terminals(airport_lat, airport_lon, timeout=TIMEOUT):
    """Terminals around an airport, from live Nominatim data. Never raises.

    Returns result dicts sorted by terminal name, deduplicated by name
    (one entry per terminal road/building). Any upstream failure yields
    an empty list so the caller falls back to the base search results.
    """
    key = (round(airport_lat, 3), round(airport_lon, 3))
    if key in _terminal_cache:
        return [
            dict(item, address=dict(item["address"]))
            for item in _terminal_cache[key]
        ]
    found = {}
    try:
        left = airport_lon - _TERMINAL_VIEWBOX_DEG
        right = airport_lon + _TERMINAL_VIEWBOX_DEG
        bottom = airport_lat - _TERMINAL_VIEWBOX_DEG
        top = airport_lat + _TERMINAL_VIEWBOX_DEG
        box = "&viewbox=%f,%f,%f,%f&bounded=1" % (left, top, right, bottom)
        for term in _TERMINAL_QUERIES:
            url = (
                "https://nominatim.openstreetmap.org/search?format=json"
                "&addressdetails=1&countrycodes=us&limit=" + str(_TERMINAL_LIMIT)
                + "&q=" + urllib.parse.quote(term) + box
            )
            data = _http_get_json(url, timeout)
            if not isinstance(data, list):
                continue
            for raw in data:
                parsed = _parse_place(raw)
                if not parsed:
                    continue
                result, cls, typ = parsed
                if not _is_terminal_candidate(
                    result, cls, typ, airport_lat, airport_lon
                ):
                    continue
                name_key = result["display_name"].split(",")[0].strip().lower()
                if name_key not in found:
                    found[name_key] = result
    except Exception as exc:
        log.warning(
            "terminal lookup failed near %s,%s: %s", airport_lat, airport_lon, exc
        )
        return []
    terminals = sorted(
        found.values(),
        key=lambda item: item["display_name"].split(",")[0].strip().lower(),
    )
    # Terminals are airport facilities: the booking form draws them
    # with the plane icon and shows the flight-number field for them,
    # same as the airport itself.
    for terminal in terminals:
        terminal["kind"] = "terminal"
    if len(_terminal_cache) < _CACHE_LIMIT:
        _terminal_cache[key] = terminals
    return terminals


# --------------------------------------------------------------------------
# Suggestion bias (owner 2026-11-22): suggestions rank nearest-first
# from the customer's location when the browser shares it; when it
# does not, the bias defaults to New York City, Noel's home base.
# "Sabse pehle New York ke aana chahiye" when the customer is in New
# York — "agar main New Jersey pe hoon to New Jersey ka aana
# chahiye". Other states are NEVER removed: they rank below the
# local results ("uske baad phir doosre states ke hain neeche to chal
# jata"). This is a ranking, NOT a state lock — the owner said
# explicitly: "State pe lock nahi karna hai."
# --------------------------------------------------------------------------

_DEFAULT_BIAS_LAT = 40.7128  # New York City
_DEFAULT_BIAS_LON = -74.0060
_BIAS_VIEWBOX_LAT_DEG = 1.0
_BIAS_VIEWBOX_LON_DEG = 1.5


def _bias_coords(lat=None, lon=None):
    """(lat, lon) bias point: explicit coords when valid, else NYC.

    Never raises; anything unparseable or out of range falls back to
    the New York City default.
    """
    try:
        la = float(lat)
        lo = float(lon)
    except (TypeError, ValueError):
        return _DEFAULT_BIAS_LAT, _DEFAULT_BIAS_LON
    if not (-90.0 <= la <= 90.0 and -180.0 <= lo <= 180.0):
        return _DEFAULT_BIAS_LAT, _DEFAULT_BIAS_LON
    return la, lo


def _bias_viewbox(lat, lon):
    """Nominatim viewbox= string around the bias point.

    A soft bias, never a hard bound: results outside the box can
    still appear, ranked lower. Format is left,top,right,bottom
    (minlon,maxlat,maxlon,minlat), same order as the terminal
    lookup below.
    """
    left = lon - _BIAS_VIEWBOX_LON_DEG
    right = lon + _BIAS_VIEWBOX_LON_DEG
    top = lat + _BIAS_VIEWBOX_LAT_DEG
    bottom = lat - _BIAS_VIEWBOX_LAT_DEG
    return "%f,%f,%f,%f" % (left, top, right, bottom)


def _search_cache_key(query, limit, lat=None, lon=None):
    """Cache key for a search: the bias is part of it, because the
    same typed query ranks differently from different locations."""
    bias_lat, bias_lon = _bias_coords(lat, lon)
    return (query.lower(), limit, round(bias_lat, 2), round(bias_lon, 2))


def _dedup_key(item):
    """Normalized display name: the same place must never appear
    twice in one list (Nominatim returned the "180 Green Acres"
    West Virginia entry three times as three OSM objects)."""
    return re.sub(r"[^a-z0-9]", "", (item.get("display_name") or "").lower())


def _place_key(item):
    """Dedupe key for one suggestion, or None when the item has
    nothing to key on (never deduped). Two items are the same place
    when they share house number + road + postcode, else when their
    display names match after normalization."""
    address = item.get("address") or {}
    house = str(address.get("house_number") or "").strip().lower()
    postcode = re.sub(
        r"[^a-z0-9]", "", str(address.get("postcode") or "").lower())
    road = re.sub(
        r"[^a-z0-9]", "", str(address.get("road") or "").lower())
    road = re.sub(r"^\d+", "", road)
    if house and postcode and road:
        return ("addr", house, road, postcode)
    name = _dedup_key(item)
    return ("name", name) if name else None


def _dedupe_places(results):
    """The same place must never appear twice in one list.

    Nominatim returns several OSM objects for one address (the "180
    Green Acres" West Virginia entry arrived three times live), and
    the snapshot house can duplicate an upstream result for the same
    house under a different display string. Keeps the first
    occurrence in the given order.
    """
    seen = set()
    out = []
    for item in results:
        key = _place_key(item)
        if key is not None and key in seen:
            continue
        if key is not None:
            seen.add(key)
        out.append(item)
    return out


_STATE_TOKENS = {
    "new york": "new york", "ny": "new york",
    "new jersey": "new jersey", "nj": "new jersey",
    "connecticut": "connecticut", "ct": "connecticut",
    "pennsylvania": "pennsylvania", "pa": "pennsylvania",
    "massachusetts": "massachusetts", "ma": "massachusetts",
    "rhode island": "rhode island", "ri": "rhode island",
    "delaware": "delaware", "de": "delaware",
    "maryland": "maryland", "md": "maryland",
    "virginia": "virginia", "va": "virginia",
    "vermont": "vermont", "vt": "vermont",
    "district of columbia": "district of columbia",
    "dc": "district of columbia", "washington dc": "district of columbia",
}


def _explicit_state(query):
    q = " " + re.sub(r"[^a-z ]", " ", (query or "").lower()) + " "
    q = re.sub(r"\s+", " ", q)
    for token, state in sorted(_STATE_TOKENS.items(),
                               key=lambda kv: -len(kv[0])):
        if " " + token + " " in q:
            return state
    return None


def _rank_places(results, lat, lon, query=""):
    """Airports first (existing behaviour), then nearest-first from
    the bias point. Items without usable coords sort last. Distance
    is rounded to whole miles so near-ties (a house and the mall
    next door, metres apart) keep the upstream order instead of
    flipping on sub-mile differences."""
    wanted_state = _explicit_state(query)
    q_tokens = [t for t in re.findall(r"[a-z0-9]+", (query or "").lower())
                if len(t) > 1 and t not in _STATE_TOKENS]
    q_norm = " ".join(q_tokens)

    def sort_key(item):
        airport = 0 if item.get("airport") else 1
        # Explicit state in the typed query ("Washington, DC",
        # "Boston, MA") beats nearest-first: a same-street Brooklyn
        # match must not outrank the typed DC address (300-mile
        # check 2026-12-12).
        state_match = 1
        if wanted_state:
            item_state = str((item.get("address") or {}).get("state")
                             or "").lower()
            item_state = _STATE_TOKENS.get(item_state, item_state)
            if item_state == wanted_state or wanted_state in (
                    item.get("display_name") or "").lower():
                state_match = 0
        try:
            dist = round(
                haversine_miles(lat, lon, float(item["lat"]), float(item["lon"])))
        except (KeyError, TypeError, ValueError):
            dist = float("inf")
        display = (item.get("display_name") or "").lower()
        first = display.split(",")[0].strip()
        exact = 0 if first == q_norm else 1
        # Locality form "Boston, Massachusetts" beats hamlet form
        # "Boston, Redding, Connecticut" for a bare city query.
        parts = [x.strip() for x in display.split(",")]
        locality = 0 if (exact == 0 and len(parts) > 1
                         and (parts[1] in _STATE_TOKENS or parts[1] in _STATE_TOKENS.values())) else 1
        overlap = -sum(1 for t in q_tokens if t in display)
        return (airport, exact, locality, state_match, overlap,
                0 if item.get('source') == 'apple' else 1, dist)
    return sorted(results, key=sort_key)


def _free_provider_items(q, limit, bias_lat, bias_lon):
    """Nominatim + Photon + ArcGIS/Census in parallel (Apple-empty
    fallback only). Hard deadline _SEARCH_TIMEOUT + 0.5s: a slow
    provider must not hold suggestions hostage. Never raises."""
    def _nominatim():
        url = (
            "https://nominatim.openstreetmap.org/search?format=json"
            "&addressdetails=1&countrycodes=us&limit=" + str(limit)
            + "&viewbox=" + _bias_viewbox(bias_lat, bias_lon)
            + "&q=" + urllib.parse.quote(q)
        )
        data = _http_get_json(url, timeout=_SEARCH_TIMEOUT)
        return data if isinstance(data, list) else []

    def _photon():
        return _photon_items(q, limit, bias_lat, bias_lon, _SEARCH_TIMEOUT)

    def _fallback():
        return _fallback_items(q, limit, bias_lat, bias_lon, _SEARCH_TIMEOUT)

    from concurrent.futures import ThreadPoolExecutor, wait as _wait

    data = []
    pool = ThreadPoolExecutor(max_workers=3)
    futures = [pool.submit(fn) for fn in (_nominatim, _photon, _fallback)]
    done, _pending = _wait(futures, timeout=_SEARCH_TIMEOUT + 0.5)
    for fut in done:
        try:
            items = fut.result()
        except Exception as exc:
            log.warning("place search provider failed for %r: %s", q, exc)
            items = []
        if items:
            data.extend(items)
    pool.shutdown(wait=False)
    return data


def search_places(query: str, limit: int = 5, lat=None, lon=None):
    """USA-only address suggestions for booking-form autocomplete.

    Returns a list of {display_name, lat, lon, address} dicts, or [] on
    any failure. Never raises. Uses Nominatim with countrycodes=us and
    addressdetails=1; no API key. Address text + coordinates only — no
    fare, miles, or pricing data of any kind. When Nominatim fails or
    answers with no match, the Photon fallback is consulted (same real
    map data, USA-only) — a Nominatim empty list is not proof the
    address does not exist, and house numbers survive in Photon
    results because nameless house features are named from their own
    housenumber + street (see _photon_items).

    Ranking (owner 2026-11-22): nearest-first from the bias point —
    the browser's location when shared, else New York City. The
    Nominatim request carries a viewbox around the bias point, and
    results are then deduplicated and re-ranked by distance, so the
    local match comes first and other states follow below it. The
    same place never appears twice. A partial house address also
    surfaces the committed snapshot house first (see
    _snapshot_subset_match). Nothing is ever removed for being in
    another state — this is a ranking, not a lock.

    Queries that name a snapshot place answer from the snapshot with
    zero upstream calls (see _snapshot_smart_match): "JFK Airport"
    is JFK, "JFK Terminal 1 Arrivals" is Terminal 1 — no live call
    at all, so the 5-20s waits those queries had from Render's slow
    egress are gone. Live calls that do run use a short timeout
    (_SEARCH_TIMEOUT): a slow upstream fails fast instead of stacking
    a slow Photon call and slow terminal lookups after it.

    When a result is an airport, the airport's terminals — including
    arrivals and departures entries where OpenStreetMap maps them —
    are merged in directly below the airport, from live Nominatim data.
    """
    q = (query or "").strip()
    if not q:
        return []
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 5
    limit = max(1, min(12, limit))
    bias_lat, bias_lon = _bias_coords(lat, lon)
    key = _search_cache_key(q, limit, bias_lat, bias_lon)
    if key in _search_cache:
        return [dict(item, address=dict(item["address"])) for item in _search_cache[key]]
    # Exact airport snapshot (owner 2026-12-14): snapshot is seeded
    # under limit=5, but booking form asks limit=12 so terminals show.
    # Without this, exact "JFK" fell through to Apple (airport only)
    # and terminals disappeared in drop-off. Snapshot already has
    # airport + Terminal 1/4/5/7/8 Arrivals/Departures (LGA/EWR too).
    load_places_snapshot()
    exact = _SNAPSHOT_RESULTS.get(q.strip().lower())
    if exact and any(item.get("airport") for item in exact):
        out = []
        for item in exact:
            copied = dict(item, address=dict(item.get("address") or {}))
            if "kind" not in copied:
                name = (copied.get("display_name") or "").lower()
                copied["kind"] = ("airport" if copied.get("airport")
                                  else "terminal" if "terminal" in name
                                  else "address")
            out.append(copied)
        return out[:max(limit, len(out))]
    # Smart snapshot match: a query naming a snapshot place ("JFK
    # Airport", "JFK Terminal 1 Arrivals") answers from the snapshot
    # with zero upstream calls. The snapshot entries already contain
    # the merged terminals, so no live terminal lookup runs either.
    # Exact snapshot keys never reach here (see _snapshot_smart_match).
    snapshot_results = _snapshot_smart_match(q)
    if snapshot_results is not None:
        if len(_search_cache) < _CACHE_LIMIT:
            _search_cache[key] = [
                dict(item, address=dict(item["address"]))
                for item in snapshot_results
            ]
        return [
            dict(item, address=dict(item["address"]))
            for item in snapshot_results
        ]
    results = []
    # Apple FIRST and alone (owner 2026-12-13: "Maps taking like
    # 30 sec"). The old fan-out ran Apple + Nominatim + Photon +
    # ArcGIS/Census on every keystroke and waited for the slowest,
    # so each search held a gunicorn thread ~3.5s; with only 2
    # threads, typing queued searches behind each other and the
    # last one answered after 10-30s (verified live: 8 parallel
    # house searches took 5-14s, some connections dropped). Apple
    # answers house addresses correctly in ~0.3-1s with its access
    # token cached (apple_maps._access_token), so a good Apple
    # answer returns immediately and the free providers only run
    # when Apple is empty/unconfigured/failed.
    try:
        data = _apple_items(q, limit, bias_lat, bias_lon, timeout=2)
    except Exception as exc:  # apple_items already fails soft
        log.warning("place search Apple failed for %r: %s", q, exc)
        data = []
    if not data:
        data = _free_provider_items(q, limit, bias_lat, bias_lon)
    for raw in data:
        parsed = _parse_place(raw)
        if not parsed:
            continue
        result, cls, typ = parsed
        results.append(result)
    if not results:
        # Total upstream failure/empty: answer from the committed
        # snapshot instead of an empty list (owner report 2026-12-06:
        # any typed address returns no suggestions when Nominatim
        # answers empty from Render). Only snapshot-seeded places
        # can answer — an unseeded place falls through to the empty
        # list below, exactly as before.
        fallback = _snapshot_fallback_match(q, limit)
        if fallback:
            if len(_search_cache) < _CACHE_LIMIT:
                _search_cache[key] = [
                    dict(item, address=dict(item["address"]))
                    for item in fallback
                ]
            return [
                dict(item, address=dict(item["address"]))
                for item in fallback
            ]
    # A partial house address surfaces the committed snapshot house
    # first (e.g. "180 green acres" -> "180 Green Acres Road, East
    # Valley Stream, NY 11581"): Nominatim ranks by importance, not
    # proximity, and the local house may not be in its top results
    # at all. The snapshot holds real Nominatim data, nothing
    # invented; ranking below still orders by distance, so from
    # another state the snapshot house sorts below local matches.
    # Only when live results exist (a total upstream failure is
    # answered by the snapshot fallback above instead). And only
    # when no upstream result already covers the same house (same
    # house+road+postcode under a different display string) — the
    # live upstream wording wins then.
    results = _dedupe_places(_rank_places(results, bias_lat, bias_lon, q))
    snapshot_hit = _snapshot_subset_match(q) if results else None
    if snapshot_hit is not None:
        hit_key = _place_key(snapshot_hit)
        existing = {_place_key(r) for r in results}
        if hit_key is None or hit_key not in existing:
            results.insert(0, snapshot_hit)
            results = _rank_places(results, bias_lat, bias_lon, q)
    # Nearest-first from the bias point (airports first), and the
    # same place never twice: Nominatim returns several OSM objects
    # for one address (the "180 Green Acres" West Virginia entry
    # arrived three times in the live list).
    results = results[:limit]
    airport = next((r for r in results if r.get("airport")), None)
    if airport is not None:
        terminals = _airport_terminals(
            airport["lat"], airport["lon"], _SEARCH_TIMEOUT)
        if terminals:
            seen = {airport["display_name"]}
            merged = [airport]
            for terminal in terminals:
                if terminal["display_name"] not in seen:
                    seen.add(terminal["display_name"])
                    merged.append(terminal)
            for result in results:
                if result["display_name"] not in seen:
                    seen.add(result["display_name"])
                    merged.append(result)
            results = merged[:_MERGED_CAP]
    # Never cache an empty result: a transient upstream outage must
    # not poison this query until restart (same rule as geocode()).
    for _r in results:
        _r.pop("source", None)
    if results and len(_search_cache) < _CACHE_LIMIT:
        _search_cache[key] = results
    return results


# --------------------------------------------------------------------------
# Popular-places warm cache.
#
# Why a committed snapshot: the live Render service's Nominatim calls
# currently return NOTHING (every /api/places/search returns an empty
# list — verified 2026-11-18; direct Nominatim calls from elsewhere
# work fine, so the shared Render egress IP is being throttled or
# blocked). A background thread that seeds from live Nominatim alone
# would therefore seed nothing. The snapshot is real Nominatim data —
# the exact search_places output for these queries, captured with
# scripts/generate_places_snapshot.py — frozen in
# geo_places_snapshot.json, so the most-typed queries answer instantly
# with zero upstream calls. Nothing here is invented: airports and
# landmarks do not move. Regenerate after any terminal changes with:
#   python scripts/generate_places_snapshot.py
# A background refresh (start_popular_places_refresh, production only)
# re-fetches the same queries from live data when the upstream answers
# and replaces an entry only when the live result is non-empty, so a
# failed refresh never clobbers the snapshot values.
# --------------------------------------------------------------------------

_POPULAR_SEARCH_QUERIES = (
    "JFK", "JFK Airport", "JFK Terminal 1", "JFK Terminal 4", "JFK Terminal 5",
    "JFK Terminal 8", "LaGuardia", "LaGuardia Airport", "LGA",
    "LaGuardia Terminal B",
    "Newark Airport", "Newark Liberty Airport", "EWR", "Times Square",
    "Penn Station",
    "Grand Central", "Empire State Building", "Central Park",
    "Wall Street", "Brooklyn Bridge", "Grand Central Terminal",
    "Port Authority Bus Terminal",
    # The owner's home address (Valley Stream) and town, so the fare
    # preview resolves Valley Stream <-> JFK with no live geocoding
    # (Render's Nominatim answers come back empty): the snapshot
    # subset matcher pairs the typed "180 Green Acres Road, East
    # Valley Stream, NY" with the "180 green acres road, valley
    # stream, ny" entry — "East" matches nothing in Nominatim, so
    # the entry is keyed without it.
    "180 Green Acres Road, Valley Stream, NY", "Valley Stream",
    # Major cities within 300 miles (owner every-street check
    # 2026-12-12: bare "Boston"/"Philadelphia"/"Albany" ranked a
    # same-name hamlet/street first live).
    "Boston", "Philadelphia", "Albany", "Huntington", "Baltimore",
    "Washington DC", "New Haven", "Hartford", "Providence",
    "Atlantic City", "Stamford",
)

# Every Long Island town/village (Nassau + Suffolk), owner order
# 2026-12-12 "Bas long island ka complete": bare town queries ranked
# same-name places in other states first live (Southampton ->
# Pennsylvania) or returned empty/slow under typing load, so each
# town is snapshot-seeded (ArcGIS locality data, see
# scripts/generate_long_island_snapshot.py) and answers instantly
# with zero upstream calls. Kept OUT of _POPULAR_SEARCH_QUERIES so
# the startup background refresh does not re-fetch ~100 towns and
# hammer the providers; towns do not move.
_LONG_ISLAND_QUERIES = (
    "Long Island",
    # Nassau County
    "Valley Stream", "East Meadow", "Hempstead", "Freeport",
    "Long Beach", "Glen Cove", "Garden City", "Mineola", "Hicksville",
    "Levittown", "Massapequa", "Westbury", "Syosset", "Jericho",
    "Great Neck", "Port Washington", "Roslyn", "Manhasset",
    "New Hyde Park", "Floral Park", "Elmont", "Franklin Square",
    "Lynbrook", "Rockville Centre", "Oceanside", "Baldwin", "Merrick",
    "Bellmore", "Wantagh", "Seaford", "Bethpage", "Plainview",
    "Woodbury", "Cold Spring Harbor", "Oyster Bay", "Farmingdale",
    # Suffolk County
    "Huntington", "Babylon", "Islip", "Smithtown", "Brookhaven",
    "Riverhead", "Southampton", "East Hampton", "Montauk",
    "Port Jefferson", "Patchogue", "Hauppauge", "Commack",
    "Dix Hills", "Melville", "Amityville", "Lindenhurst", "Bay Shore",
    "Brentwood", "Central Islip", "Ronkonkoma", "Holbrook", "Medford",
    "Coram", "Selden", "Centereach", "Stony Brook", "Setauket",
    "Kings Park", "Northport", "Greenlawn", "Centerport",
    "Huntington Station", "Deer Park", "Wyandanch", "Copiague",
    "Sayville", "Oakdale", "Bohemia", "West Islip", "East Islip",
    "Nesconset", "Lake Grove", "Port Jefferson Station",
    "Miller Place", "Rocky Point", "Wading River", "Manorville",
    "Center Moriches", "East Moriches", "Westhampton",
    "Hampton Bays", "Bridgehampton", "Sag Harbor", "Amagansett",
    "Greenport", "Mattituck", "Cutchogue", "Southold", "Orient",
    "Shelter Island",
    # Long Island ZIP codes (most-typed)
    "11580", "11554", "11743", "11550", "11001", "11901", "11968",
    "11788", "11746", "11772", "11561", "11530", "11729", "11753",
    "11954", "11520",
)
_SNAPSHOT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "geo_places_snapshot.json"
)
_REFRESH_GAP_SECONDS = 1.1
_refresh_started = False
_SNAPSHOT_LOADED = False


def _seed_snapshot_geocode(query, results):
    """Seed _SNAPSHOT_GEOCODE for one query from its first result.

    The first result is the place itself for every seeded query
    (the airport for "jfk", Terminal 1 for "jfk terminal 1", Times
    Square for "times square"). No network, never raises.
    """
    qkey = (query or "").strip().lower()
    if not qkey or not isinstance(results, list) or not results:
        return
    first = results[0] if isinstance(results[0], dict) else None
    if first is None:
        return
    try:
        lat = float(first["lat"])
        lon = float(first["lon"])
    except (KeyError, TypeError, ValueError):
        return
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return
    _SNAPSHOT_GEOCODE[qkey] = ((lat, lon), dict(first.get("address") or {}))


def load_places_snapshot():
    """Load the committed popular-places snapshot into _search_cache.

    No network, never raises. Safe to call repeatedly (no-op after the
    first load). Entries use the same keys as a live search (see
    _search_cache_key), so a seeded query is indistinguishable from a
    cached live one. Tests clear _search_cache in setUp, so they are
    unaffected. The same entries also seed _SNAPSHOT_GEOCODE (see
    snapshot_coords), which tests never clear, and _SNAPSHOT_RESULTS
    (see _snapshot_subset_match).
    """
    global _SNAPSHOT_LOADED
    if _SNAPSHOT_LOADED:
        return
    _SNAPSHOT_LOADED = True
    try:
        with open(_SNAPSHOT_PATH, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        queries = payload.get("queries") or {}
        for query, entry in queries.items():
            results = (entry or {}).get("results") or []
            if not isinstance(results, list) or not results:
                continue
            _seed_snapshot_geocode(query, results)
            cleaned = [
                dict(item, address=dict(item.get("address") or {}))
                for item in results
                if isinstance(item, dict)
            ]
            if not cleaned:
                continue
            _SNAPSHOT_RESULTS[str(query).strip().lower()] = cleaned
            key = _search_cache_key(str(query).strip().lower(), 5)
            if key in _search_cache or len(_search_cache) >= _CACHE_LIMIT:
                continue
            _search_cache[key] = [dict(item, address=dict(item["address"]))
                                  for item in cleaned]
    except Exception as exc:  # missing/corrupt file: live search still works
        log.warning("places snapshot failed to load: %s", exc)


# Full snapshot results by query (lowercased), for the subset match
# below. Populated by load_places_snapshot(); tests never clear it.
_SNAPSHOT_RESULTS: dict = {}


def _snapshot_subset_match(query):
    """First snapshot result whose query contains every word of the
    typed query, or None.

    Only for queries carrying a house number (a digit): a partial
    house address ("180 green acres") must surface the snapshot's
    exact house ("180 Green Acres Road, East Valley Stream, NY
    11581") first instead of same-named streets in other states —
    Nominatim ranks by importance, not proximity, and the local
    house may not be in its top results at all. Longest snapshot
    query wins (most specific). Never invents data: only committed
    snapshot results, and the caller still re-ranks by distance, so
    from another state this house sorts below local matches.
    """
    load_places_snapshot()  # no-op after the first load
    words = set(re.findall(r"[a-z0-9]+", (query or "").lower()))
    if len(words) < 2 or not any(w.isdigit() for w in words):
        return None
    best = None
    best_len = 0
    for snap_query, results in _SNAPSHOT_RESULTS.items():
        qwords = set(re.findall(r"[a-z0-9]+", snap_query))
        if words and words <= qwords and len(qwords) > best_len:
            best, best_len = results, len(qwords)
    if not best:
        return None
    first = dict(best[0], address=dict(best[0].get("address") or {}))
    # Snapshot entries predate the "kind" field: fill it from the
    # airport flag so the form draws the right icon.
    if "kind" not in first:
        first["kind"] = "airport" if first.get("airport") else "address"
    return first


# Filler words that add no distinguishing information when matching
# a typed query to a snapshot place: "JFK Airport" means JFK, "JFK
# Terminal 1 Arrivals" means Terminal 1. Only these generic words are
# stripped — a real place word (e.g. "liberty") is never stripped, so
# "Newark Liberty Airport" does not collapse onto "Newark Airport".
_SNAPSHOT_FILLER_WORDS = frozenset(
    {"airport", "airports", "international", "arrivals", "departures"})


def _snapshot_smart_match(query):
    """Snapshot results for a query naming a snapshot place, or None.

    The typed query, with filler words stripped, must equal a snapshot
    query word-for-word: "JFK Airport" -> "JFK", "LaGuardia Airport"
    -> "LaGuardia", "JFK Terminal 1 Arrivals" -> "JFK Terminal 1".
    Equality (not subset) is deliberate: a query carrying extra real
    words ("jfk-airport-kind", "Kennedy Airport") must NOT match, so
    the live path — and the tests that mock it — keep working. Exact
    snapshot keys never reach here: the cache / live path above serves
    them, so tests that clear the cache still exercise the upstream
    and the background refresh still refreshes from live data.
    Terminals come from the snapshot entry itself (it is the exact
    search_places output for that place, terminals merged), so no live
    terminal lookup runs for a snapshot-served airport. Returns copies
    with "kind" filled when the entry predates it, so the public shape
    matches live results. Never raises.
    """
    load_places_snapshot()  # no-op after the first load
    qkey = (query or "").strip().lower()
    if not qkey or qkey in _SNAPSHOT_RESULTS:
        return None
    words = set(re.findall(r"[a-z0-9]+", qkey))
    words -= _SNAPSHOT_FILLER_WORDS
    if not words:
        return None
    for snap_query, results in _SNAPSHOT_RESULTS.items():
        if set(re.findall(r"[a-z0-9]+", snap_query)) == words:
            out = []
            for item in results:
                copied = dict(item, address=dict(item.get("address") or {}))
                if "kind" not in copied:
                    copied["kind"] = (
                        "airport" if copied.get("airport") else "address")
                out.append(copied)
            return out
    return None


def _snapshot_match_tokens(text):
    """Word tokens of a query with snapshot filler words stripped."""
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
            if w not in _SNAPSHOT_FILLER_WORDS]


def _snapshot_token_matches(typed, seeded):
    """True when typed word t names seeded word s: equal, or t is a
    prefix of s (at least 2 chars, so a bare "j" cannot match
    everything starting with j). Partial typing ("term") must match
    the full word ("terminal") for autocomplete."""
    return typed == seeded or (len(typed) >= 2 and seeded.startswith(typed))


def _snapshot_fallback_match(query, limit):
    """Snapshot results for a typed query when live search is empty.

    Scans the committed snapshot entries already in _search_cache
    (seeded by load_places_snapshot; tests clear the cache, so they
    see no snapshot here and keep exercising the live path). A
    seeded entry matches when every typed word names a word of the
    entry (partial typing: "180 Green Acres Road", "JFK Term") or
    every word of the entry is named by the typed query (extra
    words: "106 Green Acres Road, Valley Stream, NY" -> the
    "Valley Stream" entry). Best match first: most typed words
    matched, then most specific (longest) entry, then snapshot
    order. Returns copies, deduplicated, truncated to limit — or []
    when nothing in the snapshot matches, so an unseeded place
    ("Madison Square Garden", "Jamaica Station") still returns [],
    exactly as before. Never raises, never touches the network.
    """
    load_places_snapshot()  # no-op after the first load
    typed = _snapshot_match_tokens(query)
    if not typed:
        return []
    order = {q.lower(): i for i, q in enumerate(
        _POPULAR_SEARCH_QUERIES + _LONG_ISLAND_QUERIES)}
    scored = []
    for (key_query, key_limit, _blat, _blon), results in _search_cache.items():
        if key_limit != 5 or key_query not in order:
            continue
        seeded = _snapshot_match_tokens(key_query)
        if not seeded:
            continue
        typed_set = set(typed)
        # Direction A: every typed word names a seeded word
        # (partial typing: "180 Green Acres Road", "JFK Term").
        if all(any(_snapshot_token_matches(t, s) for s in seeded)
               for t in typed):
            matched = len(typed)
        # Direction B: every seeded word appears exactly in the
        # typed query (extra words: "106 Green Acres Road, Valley
        # Stream, NY" -> the "Valley Stream" entry). Exact only —
        # a prefix must not count here, or a typed fragment such
        # as "new" would match the seeded "newark".
        elif set(seeded) <= typed_set:
            matched = sum(1 for t in typed if t in set(seeded))
        else:
            continue
        scored.append((matched, len(seeded), order[key_query], results))
    if not scored:
        return []
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    out = []
    for _matched, _seeded_len, _order, results in scored:
        for item in results:
            copied = dict(item, address=dict(item.get("address") or {}))
            if "kind" not in copied:
                copied["kind"] = (
                    "airport" if copied.get("airport") else "address")
            out.append(copied)
    return _dedupe_places(out)[:limit]


def snapshot_coords(address: str):
    """Coordinates + address details from the committed places snapshot.

    Returns ((lat, lng), details) or (None, None). No network, never
    raises. Matches a snapshot query exactly ("Times Square"), or
    when every word of a snapshot query appears in the typed address
    ("JFK Airport Terminal 1" matches the "jfk terminal 1" entry);
    the longest matching query wins, so "jfk terminal 1" beats "jfk".
    The details dict is a copy, so callers cannot mutate the index.
    This is the offline fallback for the fare preview when live
    geocoding answers nothing (see app.fare_preview), and — since
    2026-12-06 — for geocode() itself, so the booking flow also
    resolves typed snapshot addresses instead of rejecting them
    when Render's Nominatim answers empty. A place outside the
    snapshot still returns (None, None).
    """
    load_places_snapshot()  # no-op after the first load
    key = (address or "").strip().lower()
    if not key or not _SNAPSHOT_GEOCODE:
        return None, None
    entry = _SNAPSHOT_GEOCODE.get(key)
    if entry is not None:
        coords, details = entry
        return coords, dict(details)
    words = set(re.findall(r"[a-z0-9]+", key))
    best = None
    best_len = 0
    for query, value in _SNAPSHOT_GEOCODE.items():
        qwords = set(re.findall(r"[a-z0-9]+", query))
        if qwords and qwords <= words and len(qwords) > best_len:
            best, best_len = value, len(qwords)
    if best is None:
        return None, None
    coords, details = best
    return coords, dict(details)


def refresh_popular_places(search_fn=None, sleep_fn=None):
    """Re-fetch popular queries from live data, one shot, in order.

    An entry is replaced only when the live result is non-empty; on a
    failed or empty live result the previous (snapshot or live) value
    is restored, so a refresh can never leave a popular query empty.
    search_fn/sleep_fn are injectable for tests. Never raises.
    """
    search = search_fn or search_places
    sleep = sleep_fn or time.sleep
    for query in _POPULAR_SEARCH_QUERIES:
        key = _search_cache_key(query, 5)
        previous = _search_cache.get(key)
        _search_cache.pop(key, None)
        try:
            fresh = search(query, 5)
        except Exception:
            fresh = []
        if fresh:
            # Cache explicitly: refresh must not depend on search_fn
            # caching (the real search_places does, a test double may
            # not). Storing copies keeps the cache immutable to callers.
            _search_cache[key] = [
                dict(item, address=dict(item.get("address") or {}))
                for item in fresh
                if isinstance(item, dict)
            ]
            # Keep the offline geocode index in step with the
            # refreshed search entry (same first result).
            _seed_snapshot_geocode(query, fresh)
        elif previous:
            _search_cache[key] = previous
        # Pace every iteration: Nominatim's usage policy asks for at
        # most 1 request/second, and a search can make several.
        sleep(_REFRESH_GAP_SECONDS)


def start_popular_places_refresh():
    """Start the one-shot background refresh thread (daemon, no-op twice).

    Called from app.py only when NOEL_SEARCH_WARMUP=1 (production).
    The thread sleeps briefly first so boot is never blocked.
    """
    global _refresh_started
    if _refresh_started:
        return
    _refresh_started = True

    def _run():
        # 120s: keep the wake-up window free for sign-in/first
        # requests on the free tier's small CPU (2026-12-19).
        time.sleep(120)
        refresh_popular_places()

    thread = threading.Thread(target=_run, name="places-refresh", daemon=True)
    thread.start()


# The snapshot loads at import so the very first request after a
# (free-tier) restart already has the popular queries warm.
load_places_snapshot()


def haversine_miles(lat1, lng1, lat2, lng2) -> float:
    r = 3958.8  # Earth radius in miles
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _route_key(lat1, lng1, lat2, lng2):
    return (round(lat1, 5), round(lng1, 5), round(lat2, 5), round(lng2, 5))


def _fetch_route(lat1, lng1, lat2, lng2):
    """One OSRM call returning (miles, geometry). Never raises.

    Geometry is a list of (lat, lng) pairs in travel order, or None
    when OSRM fails (the haversine fallback has no geometry).
    """
    key = _route_key(lat1, lng1, lat2, lng2)
    if key in _route_cache:
        return _route_cache[key]
    miles = None
    geometry = None
    try:
        url = (
            "https://router.project-osrm.org/route/v1/driving/"
            f"{lng1},{lat1};{lng2},{lat2}?overview=full&geometries=geojson"
        )
        data = _http_get_json(url)
        routes = data.get("routes") or []
        if routes:
            miles = routes[0]["distance"] / METERS_PER_MILE
            coords = (routes[0].get("geometry") or {}).get("coordinates") or []
            geometry = [(lat, lng) for lng, lat in coords]
            if len(geometry) < 2:
                geometry = None
    except Exception as exc:
        log.warning("OSRM route failed: %s", exc)
    if miles is None:
        miles = haversine_miles(lat1, lng1, lat2, lng2) * 1.3
        geometry = None
    miles = round(float(miles), 1)
    entry = (miles, geometry)
    if len(_route_cache) < _CACHE_LIMIT:
        _route_cache[key] = entry
    return entry


def route_miles(lat1, lng1, lat2, lng2) -> float:
    """Driving miles via OSRM; falls back to haversine * 1.3. Never raises."""
    miles, _geometry = _fetch_route(lat1, lng1, lat2, lng2)
    return miles


def route_geometry(lat1, lng1, lat2, lng2):
    """Route polyline for a previously fetched route, or None.

    Cache-only on purpose: this never fetches upstream itself (same
    contract as geocode_state). The booking flow always calls
    distance_miles/route_miles first, which warms the cache; callers
    must treat None as "no geometry" (toll $0 — owner rule
    2026-12-12: toll only when the route goes through a toll).
    Returns a list of (lat, lng) pairs in travel order, or None.
    """
    entry = _route_cache.get(_route_key(lat1, lng1, lat2, lng2))
    if entry is None:
        return None
    return entry[1]


def _valid_coords(coords):
    """True for a (lat, lng) pair of finite numbers in range."""
    try:
        lat, lng = coords
        lat = float(lat)
        lng = float(lng)
    except (TypeError, ValueError):
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0


def distance_miles(pickup: str, dropoff: str, pickup_coords=None, dropoff_coords=None):
    """Return (miles, pickup_coords, dropoff_coords). Never raises.

    Coords are (lat, lng) tuples or None. Caller-supplied coordinates
    (from a picked autocomplete suggestion) are used as-is and never
    re-geocoded, so the priced route is exactly the place the customer
    picked; a side without coordinates is geocoded from its text. If
    either address cannot be resolved to coordinates, miles is None —
    the caller must reject the booking. There is deliberately NO
    default-miles fallback: a fare must never be computed from an
    invented distance.
    """
    try:
        if _valid_coords(pickup_coords):
            pickup_coords = (float(pickup_coords[0]), float(pickup_coords[1]))
        else:
            pickup_coords = geocode(pickup)
        if _valid_coords(dropoff_coords):
            dropoff_coords = (float(dropoff_coords[0]), float(dropoff_coords[1]))
        else:
            dropoff_coords = geocode(dropoff)
        if pickup_coords and dropoff_coords:
            miles = route_miles(
                pickup_coords[0], pickup_coords[1], dropoff_coords[0], dropoff_coords[1]
            )
            return miles, pickup_coords, dropoff_coords
        return None, pickup_coords, dropoff_coords
    except Exception as exc:  # absolute safety net
        log.warning("distance_miles failed: %s", exc)
        return None, None, None
