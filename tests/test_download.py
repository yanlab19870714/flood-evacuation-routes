import pytest
import requests

from floodroute import network


@pytest.fixture
def servers(monkeypatch):
    monkeypatch.setattr(network.time, "sleep", lambda s: None)
    used = []

    def install(outcomes):
        def fake(bbox, **kw):
            used.append(network.ox.settings.overpass_url)
            x = outcomes[len(used) - 1]
            if isinstance(x, Exception):
                raise x
            return x
        monkeypatch.setattr(network.ox, "graph_from_bbox", fake)
        return used
    return install


def test_retries_then_uses_backup_server(servers):
    down, notes = requests.ConnectionError("refused"), []
    used = servers([down, down, "graph"])
    assert network._fetch_osm((0, 0, 1, 1), notes.append) == "graph"
    assert used[0] == used[1] != used[2] and len(notes) == 2


def test_reports_when_all_servers_are_down(servers):
    servers([requests.ConnectionError()] * 3)
    with pytest.raises(network.RoadServerError):
        network._fetch_osm((0, 0, 1, 1), lambda m: None)


def test_empty_area_is_not_retried(servers):
    used = servers([network.InsufficientResponseError("none")])
    with pytest.raises(ValueError, match="no drivable roads"):
        network._fetch_osm((0, 0, 1, 1), lambda m: None)
    assert len(used) == 1


def test_server_name_is_not_pinned_to_one_address():
    import socket
    before = socket.getaddrinfo
    network.ox._overpass._http._config_dns("https://overpass-api.de/api")
    assert socket.getaddrinfo is before
