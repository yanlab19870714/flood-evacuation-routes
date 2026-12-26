"""Flood scenario (threshold applied to the network) and evacuation routing.

Positions on a road are fractions 0..1 from road.u to road.v.
"""
import heapq
import itertools
from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from shapely.geometry import Point
from shapely.ops import substring

from .flood import WATER

INF = float("inf")
MAIN, UNKNOWN, ISOLATED = "main", "unknown", "isolated"


@dataclass
class Snap:
    road: int
    pos: float
    interval: tuple
    lonlat: tuple
    distance_m: float
    status: str
    comp: int
    nearest_road_flooded: bool


@dataclass
class Path:
    steps: list  # (road, from_pos, to_pos)
    seconds: float
    meters: float


def _components(net, keep):
    n = len(net.node_lonlat)
    u = np.array([r.u for r in net.roads])[keep]
    v = np.array([r.v for r in net.roads])[keep]
    return connected_components(coo_matrix((np.ones(len(u)), (u, v)), shape=(n, n)), directed=False)[1]


class Scenario:
    def __init__(self, net, grid, threshold_mm, bridges_flood=False, safe_m=150.0):
        self.net, self.threshold, self.bridges_flood, self.safe_m = net, threshold_mm, bridges_flood, safe_m
        roads = net.roads
        self.wet = [(r.depth >= threshold_mm) if (bridges_flood or not r.bridge) else np.zeros(len(r.depth), bool)
                    for r in roads]
        self.passable = np.array([not w.any() for w in self.wet], bool)
        self.max_depth = np.array([0 if (r.bridge and not bridges_flood) else int(r.depth.max()) for r in roads])
        self.dry = [self._dry_runs(w) for w in self.wet]
        self.comp = _components(net, self.passable)
        base = _components(net, np.ones(len(roads), bool))
        base_main = np.bincount(base).argmax()
        main = np.bincount(self.comp).argmax()
        # A fragment is "isolated by the flood" only if it was connected before and does
        # not reach the map edge, where it could continue on roads we did not download.
        k = self.comp.max() + 1
        unknown = np.zeros(k, bool)
        unknown[self.comp[net.boundary | (base != base_main)]] = True
        self.comp_status = np.where(unknown, UNKNOWN, ISOLATED).astype(object)
        self.comp_status[main] = MAIN
        self.base_main_nodes = base == base_main
        self.flood_dist = grid.distance_to_flood(threshold_mm)
        self.grid = grid
        self.adj = [[] for _ in net.node_lonlat]
        for i, r in enumerate(roads):
            if r.forward:
                self.adj[r.u].append((r.v, i, r.seconds, 0))
            if r.backward:
                self.adj[r.v].append((r.u, i, r.seconds, 1))

    @staticmethod
    def _dry_runs(wet):
        n = len(wet)
        if not wet.any():
            return [(0.0, 1.0)]
        edges = np.flatnonzero(np.diff(np.concatenate(([True], wet, [True])).astype(np.int8)))
        return [(a / n, b / n) for a, b in zip(edges[::2], edges[1::2])]

    # ---- fragments -------------------------------------------------------

    def piece_component(self, road, interval):
        """(component id, status) of a dry stretch; -1 for a stretch cut off at both ends."""
        r = self.net.roads[road]
        if interval[0] == 0:
            c = self.comp[r.u]
        elif interval[1] == 1:
            c = self.comp[r.v]
        else:
            return -1, ISOLATED if self.base_main_nodes[r.u] else UNKNOWN
        return int(c), self.comp_status[c]

    def _coords(self, road, a, b):
        r = self.net.roads[road]
        if a == 0 and b == 1:
            return r.lonlat
        if a == 1 and b == 0:
            return r.lonlat[::-1]
        g = substring(self.net.lines[road], a, b, normalized=True)
        xy = np.array(g.coords)
        if len(xy) == 1:
            xy = np.repeat(xy, 2, axis=0)
        return np.column_stack(self.net.to_m.transform(xy[:, 0], xy[:, 1], direction="INVERSE"))

    def layers(self):
        """Road stretches grouped by status, as lists of [lat, lon] lines, plus km totals."""
        out = {k: [] for k in ("safe", "near", "unknown", "isolated", "flooded", "bridge")}
        km = dict.fromkeys(out, 0.0)

        def add(kind, i, a, b):
            c = self._coords(i, a, b)
            out[kind].append(np.round(c[:, ::-1], 5).tolist())
            km[kind] += self.net.roads[i].length * (b - a) / 1000

        for i, r in enumerate(self.net.roads):
            n = len(r.depth)
            wet = self.wet[i]
            if r.bridge and not self.bridges_flood and (r.depth >= self.threshold).any():
                out["bridge"].append(np.round(r.lonlat[:, ::-1], 5).tolist())
                km["bridge"] += r.length / 1000
            for a, b in self.dry[i]:
                status = self.piece_component(i, (a, b))[1]
                if status != MAIN:
                    add(status, i, a, b)
                    continue
                near = self.near[i][round(a * n):round(b * n)]
                start = 0
                for j in range(1, len(near) + 1):
                    if j == len(near) or near[j] != near[start]:
                        add("near" if near[start] else "safe", i, a + start / n if start else a,
                            b if j == len(near) else a + j / n)
                        start = j
            if wet.any():
                for a, b in self._dry_runs(~wet):
                    add("flooded", i, a, b)
        return out, {k: round(float(v), 1) for k, v in km.items()}

    @property
    def near(self):
        if not hasattr(self, "_near"):
            net = self.net
            d = self.grid.sample_array(self.flood_dist, net.cell_lonlat[:, 0], net.cell_lonlat[:, 1])
            self._near = np.split(d < self.safe_m, net.cell_offsets)
        return self._near

    # ---- snapping --------------------------------------------------------

    def snap(self, lat, lon, ignore_flood=False, max_m=5000):
        """Nearest dry position on a road, or None within max_m."""
        net = self.net
        p = Point(net.to_m.transform(lon, lat))
        first = None
        for radius in (150, 600, max_m):
            cand = net.tree.query(p, predicate="dwithin", distance=radius)
            best = None
            for d, i in sorted((net.lines[i].distance(p), int(i)) for i in cand):
                if best and d >= best[0]:
                    break
                line = net.lines[i]
                s = line.project(p, normalized=True)
                runs = [(0.0, 1.0)] if ignore_flood else self.dry[i]
                if first is None:
                    first = not any(a <= s <= b for a, b in runs)
                for a, b in runs:
                    t = min(max(s, a), b)
                    q = line.interpolate(t, normalized=True)
                    dist = q.distance(p)
                    if best is None or dist < best[0]:
                        best = (dist, i, t, (a, b), q)
            if best and best[0] <= radius:
                dist, i, t, iv, q = best
                comp, status = self.piece_component(i, iv)
                x, y = net.to_m.transform(q.x, q.y, direction="INVERSE")
                return Snap(i, t, iv, (x, y), dist, status, comp, bool(first))
        return None

    # ---- shortest paths --------------------------------------------------

    def _exits(self, s, arriving):
        """[(node, seconds, step)] linking a snapped point to the ends of its road."""
        r = self.net.roads[s.road]
        out = []
        if s.interval[0] == 0 and (r.forward if arriving else r.backward):
            out.append((r.u, s.pos * r.seconds, (s.road, 0.0, s.pos) if arriving else (s.road, s.pos, 0.0)))
        if s.interval[1] == 1 and (r.backward if arriving else r.forward):
            out.append((r.v, (1 - s.pos) * r.seconds,
                        (s.road, 1.0, s.pos) if arriving else (s.road, s.pos, 1.0)))
        return out

    def _path(self, steps):
        roads = self.net.roads
        steps = [x for x in steps if x[1] != x[2]]
        return Path(steps, sum(abs(b - a) * roads[i].seconds for i, a, b in steps),
                    sum(abs(b - a) * roads[i].length for i, a, b in steps))

    def shortest(self, src, dsts, allowed=None, factor=None):
        """Fastest path from src to the cheapest of several destinations.

        Returns (index of destination, Path) or None. Several destinations is what
        "nearest shelter" needs. factor maps road index to a search-only penalty.
        """
        allowed = self.passable if allowed is None else allowed
        factor = factor or {}
        goal, direct = {}, None
        for j, d in enumerate(dsts):
            for node, sec, step in self._exits(d, True):
                c = sec * factor.get(d.road, 1)
                if c < goal.get(node, (INF,))[0]:
                    goal[node] = (c, j, step)
            if d.road == src.road and d.interval == src.interval:
                r = self.net.roads[src.road]
                if d.pos == src.pos or (r.forward if d.pos > src.pos else r.backward):
                    c = abs(d.pos - src.pos) * r.seconds * factor.get(src.road, 1)
                    if direct is None or c < direct[0]:
                        direct = (c, j, [(src.road, src.pos, d.pos)])
        dist, prev, heap = {}, {}, []
        for node, sec, step in self._exits(src, False):
            c = sec * factor.get(src.road, 1)
            if c < dist.get(node, INF):
                dist[node], prev[node] = c, (None, step)
                heapq.heappush(heap, (c, node))
        best = (direct[0], direct[1], None, direct[2]) if direct else (INF, None, None, None)
        done = set()
        while heap:
            c, n = heapq.heappop(heap)
            if c >= best[0]:
                break
            if n in done:
                continue
            done.add(n)
            if n in goal and c + goal[n][0] < best[0]:
                best = (c + goal[n][0], goal[n][1], n, [goal[n][2]])
            for m, i, sec, rev in self.adj[n]:
                if allowed[i]:
                    nc = c + sec * factor.get(i, 1)
                    if nc < dist.get(m, INF):
                        dist[m] = nc
                        prev[m] = (n, (i, 1.0, 0.0) if rev else (i, 0.0, 1.0))
                        heapq.heappush(heap, (nc, m))
        if best[1] is None:
            return None
        steps, n = list(best[3])[::-1], best[2]
        while n is not None:
            n, step = prev[n]
            steps.append(step)
        return best[1], self._path(steps[::-1])

    def _length_by_road(self, path, tag=None):
        out = {}
        for i, a, b in path.steps:
            out[(tag, i)] = out.get((tag, i), 0) + abs(b - a) * self.net.roads[i].length
        return out

    @staticmethod
    def _overlap(a, b):
        """Share of route a (by length) that also lies on route b."""
        total = sum(a.values())
        return sum(min(x, b.get(k, 0)) for k, x in a.items()) / total if total else 1.0

    def alternatives(self, src, dst, k=3, penalty=1.4, max_overlap=0.7, max_stretch=1.5, tries=20):
        """Fastest path, then distinct ones found by making used roads dearer and searching again."""
        factor, kept, used = {}, [], []
        for _ in range(tries if k > 1 else 1):
            hit = self.shortest(src, [dst], factor=factor)
            if hit is None:
                break
            path = hit[1]
            mine = self._length_by_road(path)
            if not kept or (path.seconds <= max_stretch * kept[0].seconds
                            and all(self._overlap(mine, u) <= max_overlap for u in used)):
                kept.append(path)
                used.append(mine)
                if len(kept) == k:
                    break
            for i in {s[0] for s in path.steps}:
                factor[i] = factor.get(i, 1) * penalty
        return sorted(kept, key=lambda p: p.seconds)

    def routes(self, points, k=3, max_overlap=0.7, max_stretch=1.5, **kw):
        """Up to k distinct routes through points in order: (routes, index of first failed leg)."""
        legs = []
        for j, (a, b) in enumerate(zip(points, points[1:])):
            alts = self.alternatives(a, b, k, max_overlap=max_overlap, max_stretch=max_stretch, **kw)
            if not alts:
                return [], j
            legs.append(alts)
        # Legs are independent, so the fastest combination is each leg's fastest path.
        # Keep only the best k**2 partial combinations so many stops stay cheap.
        combos = [()]
        for alts in legs:
            combos = sorted((c + (p,) for c, p in itertools.product(combos, alts)),
                            key=lambda c: sum(p.seconds for p in c))[:max(k * k, 9)]
        kept, used = [], []
        for c in combos:
            mine = {}
            for j, p in enumerate(c):
                mine.update(self._length_by_road(p, j))
            if not kept or (sum(p.seconds for p in c) <= max_stretch * sum(p.seconds for p in kept[0])
                            and all(self._overlap(mine, u) <= max_overlap for u in used)):
                kept.append(c)
                used.append(mine)
            if len(kept) == k:
                break
        return kept, None

    def least_depth_route(self, src, dst):
        """When no dry route exists: the path whose deepest water is shallowest, then fastest.

        src and dst must be snapped with ignore_flood=True. Returns (Path, depth_mm) or None
        if every path crosses permanent water.
        """
        def step_depth(i, a, b):
            r = self.net.roads[i]
            if r.bridge and not self.bridges_flood:
                return 0
            n = len(r.depth)
            lo, hi = sorted((a, b))
            first = min(int(lo * n), n - 1)
            return int(r.depth[first:max(int(np.ceil(hi * n)), first + 1)].max())

        goal = {n: step_depth(*st) for n, _, st in self._exits(dst, True)}
        heap = [(step_depth(*st), n) for n, _, st in self._exits(src, False)]
        heapq.heapify(heap)
        best, done = INF, set()
        if src.road == dst.road:
            r = self.net.roads[src.road]
            if r.forward if dst.pos >= src.pos else r.backward:
                best = step_depth(src.road, src.pos, dst.pos)
        while heap:
            c, n = heapq.heappop(heap)
            if c >= best:
                break
            if n in done:
                continue
            done.add(n)
            if n in goal:
                best = min(best, max(c, goal[n]))
            for m, i, _, _ in self.adj[n]:
                if m not in done:
                    heapq.heappush(heap, (max(c, int(self.max_depth[i])), m))
        if best >= WATER:
            return None
        hit = self.shortest(src, [dst], allowed=self.max_depth <= best)
        if hit is None:
            return None
        return hit[1], max((step_depth(*s) for s in hit[1].steps), default=0)

    # ---- output ----------------------------------------------------------

    def line(self, path):
        """[lat, lon] coordinates of a path."""
        pts = []
        for i, a, b in path.steps:
            c = np.round(self._coords(i, min(a, b), max(a, b))[:, ::-1], 6).tolist()
            c = c if b >= a else c[::-1]
            pts.extend(c[1:] if pts and pts[-1] == c[0] else c)
        return pts

    def streets(self, path):
        """Consecutive street names with distance and time."""
        out = []
        for i, a, b in path.steps:
            r = self.net.roads[i]
            name = r.name or f"unnamed {r.highway.replace('_', ' ')} road"
            if not out or out[-1]["name"] != name:
                out.append({"name": name, "meters": 0.0, "seconds": 0.0})
            out[-1]["meters"] += abs(b - a) * r.length
            out[-1]["seconds"] += abs(b - a) * r.seconds
        return out

    def flood_distance(self, lat, lon):
        return float(self.grid.sample_array(self.flood_dist, [lon], [lat])[0])
