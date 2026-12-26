import pytest
import requests

from floodroute import geocode

BOX = (-86.7, 39.0, -86.3, 39.4)


def osm(lat, lon, name="A", **address):
    return {"display_name": name + ", United States", "lat": str(lat), "lon": str(lon),
            "boundingbox": [str(lat), str(lat), str(lon), str(lon)], "address": address}


def fake(monkeypatch, near=(), wide=(), census=()):
    calls = []

    def get(url, **p):
        calls.append(url)
        if url == geocode.CENSUS_URL:
            if isinstance(census, Exception):
                raise census
            return {"result": {"addressMatches": [
                {"matchedAddress": n, "coordinates": {"x": x, "y": y}} for y, x, n in census]}}
        return list(near) if "viewbox" in p else list(wide)
    monkeypatch.setattr(geocode, "_get", get)
    return calls


def test_exact_census_address_ranks_above_street_only_match(monkeypatch):
    fake(monkeypatch, near=[osm(39.2, -86.5, "Main St")], census=[(39.1, -86.5, "12 MAIN ST")])
    hits = geocode.search_points("12 Main St, Bloomington, IN", BOX)
    assert [(h["name"], h["approximate"]) for h in hits] == [("12 MAIN ST", False), ("Main St", True)]


def test_same_house_from_both_services_is_shown_once(monkeypatch):
    fake(monkeypatch, near=[osm(39.1, -86.5, "12 Main", house_number="12")], census=[(39.1001, -86.5, "12 MAIN ST")])
    assert [h["source"] for h in geocode.search_points("12 Main St", BOX)] == ["OpenStreetMap"]


def test_place_name_skips_census_and_falls_back_outside(monkeypatch):
    calls = fake(monkeypatch, wide=[osm(41, -87, "Far")])
    hits = geocode.search_points("Some School", BOX)
    assert geocode.CENSUS_URL not in calls
    assert hits[0]["inside"] is False


def test_one_service_down_still_answers(monkeypatch):
    fake(monkeypatch, near=[osm(39.1, -86.5, house_number="12")], census=requests.ConnectionError())
    assert len(geocode.search_points("12 Main St", BOX)) == 1


@pytest.mark.parametrize("q,yes", [("401 N Morton St", True), ("47401", False), ("IU Health", False)])
def test_house_number(q, yes):
    assert bool(geocode.HOUSE_NUMBER.match(q)) is yes
