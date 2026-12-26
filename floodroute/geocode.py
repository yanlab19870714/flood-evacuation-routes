"""Place and address lookup: OpenStreetMap (Nominatim) plus the US Census geocoder for house addresses."""
import math
import re
from concurrent.futures import ThreadPoolExecutor

import requests

USER_AGENT = "floodroute/0.1"
OSM_URL = "https://nominatim.openstreetmap.org/search"
CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
HOUSE_NUMBER = re.compile(r"^\s*\d+[A-Za-z]?\s+\S*[A-Za-z]")


def _get(url, **params):
    r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=12)
    r.raise_for_status()
    return r.json()


def _osm(q, near=None):
    extra = {"viewbox": ",".join(map(str, near)), "bounded": 1} if near else {}
    out = []
    for x in _get(OSM_URL, q=q, format="jsonv2", limit=5, countrycodes="us", addressdetails=1, **extra):
        s, n, w, e = map(float, x["boundingbox"])
        out.append({"name": x["display_name"].removesuffix(", United States"), "lat": float(x["lat"]),
                    "lon": float(x["lon"]), "bbox": [w, s, e, n], "source": "OpenStreetMap",
                    "approximate": bool(HOUSE_NUMBER.match(q)) and "house_number" not in x.get("address", {})})
    return out


def _census(q):
    out = []
    for m in _get(CENSUS_URL, address=q, benchmark="Public_AR_Current", format="json")["result"]["addressMatches"]:
        lon, lat = m["coordinates"]["x"], m["coordinates"]["y"]
        out.append({"name": m["matchedAddress"], "lat": lat, "lon": lon, "bbox": [lon, lat, lon, lat],
                    "source": "US Census", "approximate": False})
    return out


def _meters(a, b):
    return 111_320 * math.hypot(a["lat"] - b["lat"], (a["lon"] - b["lon"]) * math.cos(math.radians(a["lat"])))


def inside(p, box):
    return box[0] <= p["lon"] <= box[2] and box[1] <= p["lat"] <= box[3]


def search_places(q):
    """Regions for the study-area search."""
    return _osm(q)


def search_points(q, box):
    """Addresses and places for route points. Matches inside box (w, s, e, n) come first."""
    with ThreadPoolExecutor(2) as ex:
        jobs = [ex.submit(_osm, q, box)] + ([ex.submit(_census, q)] if HOUSE_NUMBER.match(q) else [])
        found, errors = [], []
        for j in jobs:
            try:
                found.append(j.result())
            except (requests.RequestException, KeyError, ValueError) as e:
                errors.append(e)
    if len(errors) == len(jobs):
        raise requests.ConnectionError("no address service answered")
    hits = [x for part in found for x in part]
    if not hits:
        hits = _osm(q)
    exact = [x for x in hits if not x["approximate"]]
    out = []
    for x in exact + [x for x in hits if x["approximate"]]:
        # The two services often return the same house a few metres apart.
        if not any(_meters(x, y) < 60 for y in out):
            out.append({**x, "inside": inside(x, box)})
    return sorted(out, key=lambda x: not x["inside"])[:6]
