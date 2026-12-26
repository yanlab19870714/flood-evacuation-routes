"""HTTP API and static files. Run: uv run python -m floodroute"""
import math
import os
import threading
import uuid
from collections import OrderedDict
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import flood, geocode
from .network import Network
from .routing import ISOLATED, MAIN, Scenario

APP = Path(__file__).resolve().parent.parent


def default_data_root():
    """data/ in this project, or the folder next to it when Fluvial or Pluvial sits there."""
    beside = APP.parent
    if not any((APP / "data").glob("*/")) and any((beside / x).is_dir() for x in ("Fluvial", "Pluvial")):
        return str(beside)
    return str(APP / "data")


DATA_ROOT = os.environ.get("FLOODROUTE_DATA") or default_data_root()
CACHE = os.environ.get("FLOODROUTE_CACHE", str(APP / ".cache"))
MAX_KM2 = 6000

app = FastAPI(title="floodroute")
app.add_middleware(GZipMiddleware, minimum_size=2000)

areas = OrderedDict()  # id -> Area, a few most recent
jobs = {}
lock = threading.RLock()


class Area:
    def __init__(self, folder, bbox, net, grid):
        self.folder, self.bbox, self.net, self.grid = folder, bbox, net, grid
        self.scenarios = OrderedDict()

    def scenario(self, inches, bridges_flood, safe_m):
        key = (round(inches, 2), bridges_flood, round(safe_m))
        with lock:
            if key not in self.scenarios:
                self.scenarios[key] = Scenario(self.net, self.grid, inches * flood.MM_PER_INCH, bridges_flood, safe_m)
                while len(self.scenarios) > 6:
                    self.scenarios.popitem(last=False)
            self.scenarios.move_to_end(key)
            return self.scenarios[key]


def get_area(area_id):
    if area_id not in areas:
        raise HTTPException(404, "This study area is no longer loaded. Load it again.")
    return areas[area_id]


def check_folder(folder):
    if not Path(folder).is_dir() or not flood.index_folder(folder):
        raise HTTPException(400, f"No .tif files found in {folder}")
    return folder


@app.get("/api/folders")
def folders():
    return {"root": DATA_ROOT, "folders": flood.list_folders(DATA_ROOT)}


@app.get("/api/coverage")
def coverage(folder: str):
    return {"tiles": [t.bounds for t in flood.index_folder(check_folder(folder))]}


@app.get("/api/geocode")
def geocode_region(q: str):
    try:
        return geocode.search_places(q)
    except (requests.RequestException, KeyError, ValueError):
        raise HTTPException(502, "Place search is unavailable right now. Draw a box instead.")


@app.get("/api/area/{area_id}/geocode")
def geocode_point(area_id: str, q: str):
    area = get_area(area_id)
    try:
        return geocode.search_points(q, area.bbox)
    except (requests.RequestException, KeyError, ValueError):
        raise HTTPException(502, "Address search is unavailable right now. Click the map instead.")


class AreaRequest(BaseModel):
    folder: str
    bbox: list[float] = Field(min_length=4, max_length=4)
    buffer_km: float = Field(3, ge=0, le=30)


def _load(job, req, bbox):
    try:
        job["message"] = "Reading flood depths"
        grid = flood.FloodGrid.load(req.folder, bbox)
        job["message"] = "Downloading roads from OpenStreetMap"
        net = Network.fetch(bbox, CACHE, lambda m: job.update(message=m))
        job["message"] = "Overlaying flood depth on roads"
        net.attach_flood(grid)
        area_id = uuid.uuid4().hex[:10]
        with lock:
            areas[area_id] = Area(req.folder, bbox, net, grid)
            while len(areas) > 3:
                areas.popitem(last=False)
        job.update(status="done", area={
            "id": area_id, "bbox": bbox, "roads": len(net.roads), "missing": round(grid.missing_fraction, 4),
            "flood_bounds": [grid.west, grid.south, grid.east, grid.north]})
    except Exception as e:  # reported to the browser through the job
        job.update(status="error", message=str(e) or type(e).__name__)


@app.post("/api/area")
def create_area(req: AreaRequest):
    check_folder(req.folder)
    w, s, e, n = req.bbox
    if not (-180 <= w < e <= 180 and -85 <= s < n <= 85):
        raise HTTPException(400, "Invalid area.")
    dy = req.buffer_km / 111.32
    dx = dy / math.cos(math.radians((s + n) / 2))
    bbox = [w - dx, s - dy, e + dx, n + dy]
    km2 = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) * 111.32 ** 2 * math.cos(math.radians((s + n) / 2))
    if km2 > MAX_KM2:
        raise HTTPException(400, f"That area is {km2:,.0f} km² with its margin. The limit is {MAX_KM2:,} km².")
    job_id = uuid.uuid4().hex[:10]
    jobs[job_id] = {"status": "running", "message": "Starting"}
    threading.Thread(target=_load, args=(jobs[job_id], req, bbox), daemon=True).start()
    return {"job": job_id}


@app.get("/api/job/{job_id}")
def job(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "Unknown job")
    return jobs[job_id]


@app.get("/api/area/{area_id}/roads")
def roads(area_id: str):
    import numpy as np
    return {"lines": [np.round(r.lonlat[:, ::-1], 5).tolist() for r in get_area(area_id).net.roads]}


@app.get("/api/area/{area_id}/scenario")
def scenario(area_id: str, inches: float = 3, bridges_flood: bool = False, safe_m: float = 150):
    sc = get_area(area_id).scenario(inches, bridges_flood, safe_m)
    layers, km = sc.layers()
    return {"layers": layers, "km": km, "cut_roads": int((~sc.passable).sum()),
            "isolated_fragments": int((sc.comp_status == ISOLATED).sum())}


@app.get("/api/area/{area_id}/flood.png")
def flood_png(area_id: str, inches: float = 3):
    return Response(get_area(area_id).grid.overlay_png(inches * flood.MM_PER_INCH), media_type="image/png")


class RouteRequest(BaseModel):
    points: list[tuple[float, float]] = Field(min_length=2, max_length=8)  # (lat, lon): start, stops, destination
    inches: float = Field(3, gt=0, le=120)
    bridges_flood: bool = False
    safe_m: float = Field(150, ge=0, le=5000)
    k: int = Field(3, ge=1, le=5)


def _safety(sc, snap):
    """Destination rating shown to the user."""
    d = sc.flood_distance(snap.lonlat[1], snap.lonlat[0])
    if snap.status == ISOLATED:
        level = "red"
    elif snap.status != MAIN:
        level = "unknown"
    else:
        level = "yellow" if d < sc.safe_m else "green"
    return {"level": level, "flood_distance_m": round(d) if math.isfinite(d) else None}


def _route_json(sc, legs):
    legs_out = [{"seconds": p.seconds, "meters": p.meters, "streets": sc.streets(p)} for p in legs]
    line = []
    for p in legs:
        line.extend(sc.line(p))
    return {"line": line, "seconds": sum(p.seconds for p in legs), "meters": sum(p.meters for p in legs),
            "legs": legs_out}


@app.post("/api/area/{area_id}/route")
def route(area_id: str, req: RouteRequest):
    sc = get_area(area_id).scenario(req.inches, req.bridges_flood, req.safe_m)
    snaps = [sc.snap(*p) for p in req.points]
    names = ["Start"] + [f"Stop {i}" for i in range(1, len(snaps) - 1)] + ["Destination"]
    for name, s in zip(names, snaps):
        if s is None:
            raise HTTPException(400, f"{name} has no usable road within 5 km.")
    out = {"snaps": [{"lat": s.lonlat[1], "lon": s.lonlat[0], "distance_m": round(s.distance_m), "status": s.status,
                      "flooded_here": s.nearest_road_flooded} for s in snaps],
           "safety": _safety(sc, snaps[-1]), "routes": [], "fallback": None, "failure": None}
    if snaps[-1].status == ISOLATED:
        out["failure"] = {"kind": "bad_destination",
                          "message": "The destination is cut off by the flood. Choose a place on green or yellow roads."}
        return out
    found, failed = sc.routes(snaps, k=req.k)
    if found:
        out["routes"] = [_route_json(sc, r) for r in found]
        return out
    a, b = snaps[failed], snaps[failed + 1]
    why = ("one-way streets leave no legal route" if a.comp == b.comp and a.comp >= 0
           else "flooded roads cut every route")
    out["failure"] = {"kind": "no_route", "leg": failed,
                      "message": f"No dry route from {names[failed]} to {names[failed + 1]}: {why}."}
    # Shallowest-water path, leg by leg, as information only.
    wet_snaps = [sc.snap(*p, ignore_flood=True) for p in req.points]
    legs = [sc.least_depth_route(x, y) for x, y in zip(wet_snaps, wet_snaps[1:])]
    if all(legs):
        out["fallback"] = {**_route_json(sc, [p for p, _ in legs]),
                           "depth_in": round(max(d for _, d in legs) / flood.MM_PER_INCH, 1)}
    return out


app.mount("/", StaticFiles(directory=APP / "static", html=True))
