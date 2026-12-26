"""Flood depth rasters: folder index, study-area mosaic, map overlay.

Fathom tiles store depth as integers in millimetres; 9999 marks permanent water.
Any folder of georeferenced .tif files with the same convention works, so a
different return period (1in1000, ...) is just a different folder.
"""
import io
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_bounds, from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import reproject, transform_bounds
from scipy.ndimage import distance_transform_edt

WATER = 9999
NODATA = -1
MM_PER_INCH = 25.4


@dataclass(frozen=True)
class Tile:
    path: str
    bounds: tuple  # west, south, east, north (EPSG:4326)
    res: float


@lru_cache(maxsize=16)
def index_folder(folder: str) -> tuple:
    """All rasters under folder, including subfolders. Same-extent copies are kept once."""
    seen = {}
    paths = sorted(Path(folder).rglob("*.tif"), key=lambda p: (len(p.parts), str(p)))
    for p in paths:
        with rasterio.open(p) as src:
            b = tuple(src.bounds) if src.crs.to_epsg() == 4326 else transform_bounds(src.crs, 4326, *src.bounds)
            res = (b[2] - b[0]) / src.width
        seen.setdefault(tuple(round(x, 4) for x in b), Tile(str(p), b, res))
    return tuple(seen.values())


def list_folders(root: str) -> list:
    """Folders under root that hold .tif files in themselves or below them."""
    found = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("app", "node_modules")]
        n = sum(f.endswith(".tif") for f in files)
        if n:
            p = Path(d)
            while p != Path(root):
                found[str(p)] = found.get(str(p), 0) + n
                p = p.parent
    direct = [f for f in found if any(Path(f).glob("*.tif"))]
    return [{"path": f, "name": str(Path(f).relative_to(root)), "tifs": found[f]} for f in sorted(direct)]


class FloodGrid:
    """Depth mosaic for one bounding box, in EPSG:4326."""

    def __init__(self, depth, transform):
        self.depth = depth
        self.transform = transform
        self.height, self.width = depth.shape
        self.west, self.north = transform.c, transform.f
        self.east = self.west + transform.a * self.width
        self.south = self.north + transform.e * self.height

    @classmethod
    def load(cls, folder, bbox):
        w, s, e, n = bbox
        tiles = [t for t in index_folder(folder)
                 if t.bounds[0] < e and t.bounds[2] > w and t.bounds[1] < n and t.bounds[3] > s]
        if not tiles:
            raise ValueError("The selected flood folder has no data in this area.")
        res = min(t.res for t in tiles)
        # Snap to the tile grid so pixels are copied, not resampled.
        ox, oy = tiles[0].bounds[0], tiles[0].bounds[3]
        w = ox + np.floor((w - ox) / res + 1e-6) * res
        n = oy - np.floor((oy - n) / res + 1e-6) * res
        width, height = int(np.ceil((e - w) / res)), int(np.ceil((n - s) / res))
        transform = from_origin(w, n, res, res)
        out = np.full((height, width), NODATA, np.int16)
        for t in tiles:
            with rasterio.open(t.path) as src, WarpedVRT(
                src, crs="EPSG:4326", transform=transform, width=width, height=height,
                resampling=Resampling.nearest, nodata=NODATA, src_nodata=src.nodata,
            ) as vrt:
                a = vrt.read(1)
            out = np.where(out == NODATA, a, out).astype(np.int16)
        return cls(out, transform)

    @property
    def missing_fraction(self):
        return float((self.depth == NODATA).mean())

    def sample(self, lon, lat):
        """Depth at points; NODATA outside the grid."""
        c = np.floor((np.asarray(lon) - self.west) / self.transform.a).astype(int)
        r = np.floor((self.north - np.asarray(lat)) / -self.transform.e).astype(int)
        ok = (r >= 0) & (r < self.height) & (c >= 0) & (c < self.width)
        out = np.full(c.shape, NODATA, np.int32)
        out[ok] = self.depth[r[ok], c[ok]]
        return out

    def distance_to_flood(self, threshold_mm):
        """Metres from each pixel to the nearest pixel at or above threshold (or permanent water)."""
        wet = self.depth >= threshold_mm
        if not wet.any():
            return np.full(self.depth.shape, np.inf, np.float32)
        dy = -self.transform.e * 111_320
        dx = self.transform.a * 111_320 * np.cos(np.radians((self.north + self.south) / 2))
        return distance_transform_edt(~wet, sampling=(dy, dx)).astype(np.float32)

    def sample_array(self, arr, lon, lat):
        c = np.clip(((np.asarray(lon) - self.west) / self.transform.a).astype(int), 0, self.width - 1)
        r = np.clip(((self.north - np.asarray(lat)) / -self.transform.e).astype(int), 0, self.height - 1)
        return arr[r, c]

    def overlay_png(self, threshold_mm):
        """Transparent PNG in web-mercator rows, so Leaflet can stretch it without a shift."""
        b = transform_bounds(4326, 3857, self.west, self.south, self.east, self.north)
        dst = np.full((self.height, self.width), NODATA, np.int16)
        reproject(self.depth, dst, src_transform=self.transform, src_crs="EPSG:4326",
                  dst_transform=from_bounds(*b, self.width, self.height), dst_crs="EPSG:3857",
                  src_nodata=NODATA, dst_nodata=NODATA, resampling=Resampling.nearest)
        img = np.zeros(dst.shape + (4,), np.uint8)
        img[(dst > 0) & (dst < threshold_mm)] = (158, 202, 225, 110)
        for lo, color in ((threshold_mm, (66, 146, 198, 170)), (305, (33, 102, 172, 185)), (914, (8, 48, 107, 200))):
            img[(dst >= max(lo, threshold_mm)) & (dst < WATER)] = color
        img[dst == WATER] = (90, 110, 130, 170)
        buf = io.BytesIO()
        Image.fromarray(img).save(buf, "PNG")
        return buf.getvalue()
