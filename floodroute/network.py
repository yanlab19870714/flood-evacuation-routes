"""Road network: OSM download, cache, and flood depth sampled along every road."""
import gzip
import hashlib
import pickle
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import osmnx as ox
import pyproj
import requests
from osmnx._errors import InsufficientResponseError, ResponseStatusCodeError
from shapely import STRtree
from shapely.geometry import LineString

CELL_M = 10.0  # spacing of depth samples along a road
CACHE_VERSION = 1
# Used where OSM has no maxspeed tag (km/h), typical US values.
DEFAULT_KPH = {
    "motorway": 105, "motorway_link": 64, "trunk": 88, "trunk_link": 56, "primary": 80, "primary_link": 48,
    "secondary": 72, "secondary_link": 48, "tertiary": 64, "tertiary_link": 40, "unclassified": 56,
    "residential": 40, "living_street": 16,
}


@dataclass
class Road:
    """One physical stretch of road between two graph nodes."""
    u: int
    v: int
    lonlat: np.ndarray
    length: float
    seconds: float
    name: str
    highway: str
    bridge: bool
    forward: bool = True
    backward: bool = False
    depth: np.ndarray = field(default=None, repr=False)  # max-depth sample per cell

    @property
    def cells(self):
        return max(1, int(np.ceil(self.length / CELL_M)))


def _first(x):
    return x[0] if isinstance(x, list) else x


def _is_bridge(d):
    b = d.get("bridge")
    return any(x not in (None, "no") for x in (b if isinstance(b, list) else [b]))


# Public road servers, tried in order: (url, seconds to wait first). They refuse connections now and then.
OVERPASS = [("https://overpass-api.de/api", 0), ("https://overpass-api.de/api", 5),
            ("https://overpass.private.coffee/api", 0)]


# OSMnx pins the server name to one IP address. When that machine is down it never tries the
# others behind the same name, so leave address choice to the normal connection code.
ox._http._config_dns = lambda url: None


class RoadServerError(Exception):
    """No road server answered."""


def _fetch_osm(bbox, report):
    ox.settings.use_cache = False
    ox.settings.overpass_rate_limit = False  # its status polling can stall for a minute
    for i, (url, wait) in enumerate(OVERPASS):
        if i:
            report(f"Road server did not answer, trying again ({i + 1} of {len(OVERPASS)})")
        time.sleep(wait)
        ox.settings.overpass_url = url
        try:
            return ox.graph_from_bbox(tuple(bbox), network_type="drive", simplify=False, retain_all=True,
                                      truncate_by_edge=True)
        except InsufficientResponseError:
            raise ValueError("OpenStreetMap has no drivable roads in this area.")
        except (requests.RequestException, ResponseStatusCodeError) as e:
            print(f"road server {url} failed: {e!r}"[:300], flush=True)
    raise RoadServerError("The OpenStreetMap road servers are not answering. Wait a minute, then choose Reload.")


def download_graph(bbox, report=lambda message: None):
    G = _fetch_osm(bbox, report)
    # Keep bridges as their own edges: they are treated differently from roads in flood water.
    G = ox.simplify_graph(G, edge_attrs_differ=["bridge"])
    G = ox.add_edge_speeds(G, hwy_speeds=DEFAULT_KPH, fallback=40)
    return ox.add_edge_travel_times(G)


class Network:
    def __init__(self, node_lonlat, roads, bbox):
        self.node_lonlat = node_lonlat
        self.roads = roads
        self.bbox = bbox
        w, s, e, n = bbox
        zone = int(((w + e) / 2 + 180) // 6) + 1
        self.to_m = pyproj.Transformer.from_crs(4326, (32600 if (s + n) / 2 >= 0 else 32700) + zone, always_xy=True)
        self.lines = [LineString(np.column_stack(self.to_m.transform(r.lonlat[:, 0], r.lonlat[:, 1]))) for r in roads]
        self.tree = STRtree(self.lines)
        # Nodes past the download edge: whatever touches them may continue outside the map.
        x, y = node_lonlat[:, 0], node_lonlat[:, 1]
        self.boundary = (x <= w) | (x >= e) | (y <= s) | (y >= n)

    @classmethod
    def from_graph(cls, G, bbox):
        ids = {n: i for i, n in enumerate(G.nodes)}
        nodes = np.array([(d["x"], d["y"]) for _, d in G.nodes(data=True)], float).reshape(-1, 2)
        roads, seen = [], {}
        for u, v, d in G.edges(data=True):
            osm = d.get("osmid")
            key = (frozenset((u, v)), tuple(sorted(osm)) if isinstance(osm, list) else (osm,), round(d["length"]))
            if key in seen:  # the opposite direction of a two-way road
                r = roads[seen[key]]
                if u != v and r.u == ids[v]:
                    r.backward = True
                    continue
                if u == v:
                    r.backward = True
                    continue
            geom = d.get("geometry")
            xy = np.array(geom.coords) if geom is not None else nodes[[ids[u], ids[v]]]
            name = d.get("name") or d.get("ref") or ""
            seen[key] = len(roads)
            roads.append(Road(ids[u], ids[v], xy, max(float(d["length"]), 0.1), float(d["travel_time"]),
                              " / ".join(name) if isinstance(name, list) else str(name),
                              str(_first(d.get("highway", ""))), _is_bridge(d)))
        return cls(nodes, roads, tuple(bbox))

    @classmethod
    def fetch(cls, bbox, cache_dir, report=lambda message: None):
        """Network for bbox from the local cache, or from OpenStreetMap."""
        key = hashlib.sha1(repr((CACHE_VERSION, [round(x, 5) for x in bbox])).encode()).hexdigest()[:16]
        path = Path(cache_dir) / f"roads_{key}.pkl.gz"
        if path.exists():
            with gzip.open(path) as f:
                nodes, roads = pickle.load(f)
            return cls(nodes, roads, tuple(bbox))
        net = cls.from_graph(download_graph(bbox, report), bbox)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wb", compresslevel=4) as f:
            pickle.dump((net.node_lonlat, net.roads), f)
        tmp.replace(path)
        return net

    def attach_flood(self, grid):
        """Sample flood depth along every road once; thresholds are applied later."""
        back = pyproj.Transformer.from_crs(self.to_m.target_crs, 4326, always_xy=True)
        pts, counts = [], []
        for r, line in zip(self.roads, self.lines):
            n = r.cells
            pts.append(np.array([line.interpolate((i + 0.5) / n, normalized=True).coords[0] for i in range(n)]))
            counts.append(n)
        xy = np.concatenate(pts)
        lon, lat = back.transform(xy[:, 0], xy[:, 1])
        self.cell_lonlat = np.column_stack((lon, lat))
        self.cell_offsets = np.cumsum(counts)[:-1]
        depth = grid.sample(lon, lat)
        for r, d in zip(self.roads, np.split(depth, self.cell_offsets)):
            r.depth = d
