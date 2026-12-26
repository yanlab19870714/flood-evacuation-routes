import networkx as nx
import numpy as np
import pytest
from rasterio.transform import from_origin

from floodroute.flood import WATER, FloodGrid
from floodroute.network import Network
from floodroute.routing import ISOLATED, MAIN, Scenario

RES = 1 / 3600
W, N = -86.5, 39.2
STEP = 0.005  # node spacing in degrees


def build(edges, flood=(), size=5, bbox=None):
    """Grid nodes (col,row); edges: (a, b, attrs). flood: (lon0,lat0,lon1,lat1,depth)."""
    G = nx.MultiDiGraph()
    def add(p):
        G.add_node(p, x=W + 0.003 + p[0] * STEP, y=N - 0.003 - p[1] * STEP)
        return p
    for i, (a, b, d) in enumerate(edges):
        add(a); add(b)
        length = 400.0 * (abs(a[0] - b[0]) + abs(a[1] - b[1])) * d.get("slow", 1)
        base = dict(osmid=i, length=length, travel_time=length / 10, highway="residential", name=d.get("name", f"r{i}"))
        if d.get("bridge"):
            base["bridge"] = "yes"
        G.add_edge(a, b, **base)
        if not d.get("oneway"):
            G.add_edge(b, a, **base)
    n = int((size * STEP + 0.006) / RES)
    depth = np.zeros((n, n), np.int16)
    grid = FloodGrid(depth, from_origin(W, N, RES, RES))
    for x0, y0, x1, y1, mm in flood:
        c0, c1 = sorted(int((0.003 + v * STEP) / RES) for v in (x0, x1))
        r0, r1 = sorted(int((0.003 + v * STEP) / RES) for v in (y0, y1))
        depth[r0:r1 + 1, c0:c1 + 1] = mm
    net = Network.from_graph(G, bbox or (W - 1, N - 1, W + 1, N + 1))
    net.attach_flood(grid)
    return net, grid


def at(col, row):
    return N - 0.003 - row * STEP, W + 0.003 + col * STEP


def lattice(n=4, **over):
    e = []
    for r in range(n):
        for c in range(n):
            if c + 1 < n:
                e.append(((c, r), (c + 1, r), over.get(f"h{c}{r}", {})))
            if r + 1 < n:
                e.append(((c, r), (c, r + 1), over.get(f"v{c}{r}", {})))
    return e


def test_two_way_roads_are_merged_and_oneway_kept():
    net, _ = build([((0, 0), (1, 0), {}), ((1, 0), (2, 0), {"oneway": True})])
    assert len(net.roads) == 2
    assert [r.backward for r in net.roads] == [True, False]


def test_flood_cuts_road_and_detours():
    net, grid = build(lattice(), flood=[(1.4, -0.1, 1.6, 0.1, 500)])
    dry, wet = Scenario(net, grid, 600), Scenario(net, grid, 76.2)
    p = dry.routes([dry.snap(*at(0, 0)), dry.snap(*at(3, 0))], k=1)[0][0][0]
    q = wet.routes([wet.snap(*at(0, 0)), wet.snap(*at(3, 0))], k=1)[0][0][0]
    assert p.seconds == pytest.approx(120, abs=1)
    assert q.seconds == pytest.approx(200, abs=1)
    assert all(wet.passable[i] for i, _, _ in q.steps)


def test_threshold_is_inclusive_and_permanent_water_blocks():
    net, grid = build([((0, 0), (1, 0), {})], flood=[(0.4, -0.1, 0.6, 0.1, 100)])
    assert not Scenario(net, grid, 100).passable[0]
    assert Scenario(net, grid, 101).passable[0]
    grid.depth[grid.depth == 100] = WATER
    net.attach_flood(grid)
    assert not Scenario(net, grid, 3000).passable[0]


def test_bridge_stays_open_unless_asked():
    net, grid = build([((0, 0), (1, 0), {"bridge": True})], flood=[(0.4, -0.1, 0.6, 0.1, 900)])
    assert Scenario(net, grid, 76.2).passable[0]
    assert not Scenario(net, grid, 76.2, bridges_flood=True).passable[0]


def line_net(**kw):
    return build([((c, 0), (c + 1, 0), {}) for c in range(4)] + [((0, 0), (0, 1), {}), ((0, 1), (1, 1), {})],
                 flood=[(2.4, -0.2, 2.6, 0.2, 500)], **kw)


def test_isolated_fragment_and_least_depth_fallback():
    net, grid = line_net()
    sc = Scenario(net, grid, 76.2)
    trapped, out = sc.snap(*at(4, 0)), sc.snap(*at(0, 0))
    assert (trapped.status, out.status) == (ISOLATED, MAIN)
    assert sc.routes([trapped, out]) == ([], 0)
    path, depth = sc.least_depth_route(sc.snap(*at(4, 0), ignore_flood=True), sc.snap(*at(0, 0), ignore_flood=True))
    assert depth == 500 and path.meters == pytest.approx(1600, abs=5)


def test_fallback_refuses_permanent_water():
    net, grid = line_net()
    grid.depth[grid.depth == 500] = WATER
    net.attach_flood(grid)
    sc = Scenario(net, grid, 76.2)
    assert sc.least_depth_route(sc.snap(*at(4, 0), ignore_flood=True), sc.snap(*at(0, 0), ignore_flood=True)) is None


def test_fragment_touching_map_edge_is_unknown():
    east = W + 0.003 + 3.5 * STEP
    net, grid = line_net(bbox=(W - 1, N - 1, east, N + 1))
    assert Scenario(net, grid, 76.2).snap(*at(4, 0)).status == "unknown"


def test_snap_on_flooded_stretch_moves_to_dry_part():
    net, grid = build([((0, 0), (1, 0), {})], flood=[(0.4, -0.1, 0.6, 0.1, 500)])
    s = Scenario(net, grid, 76.2).snap(*at(0.55, 0))
    assert s.nearest_road_flooded and s.distance_m > 5
    assert s.pos in s.interval


def test_same_road_and_oneway():
    net, grid = build(lattice(2, h00={"oneway": True}))
    sc = Scenario(net, grid, 76.2)
    a, b = sc.snap(*at(0.2, 0)), sc.snap(*at(0.8, 0))
    assert sc.routes([a, b], k=1)[0][0][0].seconds == pytest.approx(24, abs=1)
    assert sc.routes([b, a], k=1)[0][0][0].seconds > 100


def test_alternatives_are_distinct_sorted_and_first_is_optimal():
    net, grid = build(lattice())
    sc = Scenario(net, grid, 76.2)
    a, b = sc.snap(*at(0, 0)), sc.snap(*at(3, 3))
    alts = sc.alternatives(a, b, k=3)
    assert len(alts) >= 2
    assert alts[0].seconds == pytest.approx(240, abs=1)
    used = [sc._length_by_road(p) for p in alts]
    for i in range(len(used)):
        for j in range(i):
            assert min(sc._overlap(used[i], used[j]), sc._overlap(used[j], used[i])) <= 0.7
    assert all(p.seconds <= 1.5 * alts[0].seconds + 1e-6 for p in alts)


def test_only_one_way_out_gives_one_route():
    net, grid = build([((c, 0), (c + 1, 0), {}) for c in range(3)])
    sc = Scenario(net, grid, 76.2)
    assert len(sc.alternatives(sc.snap(*at(0, 0)), sc.snap(*at(3, 0)), k=3)) == 1


def test_stops_are_visited_in_order():
    net, grid = build(lattice())
    sc = Scenario(net, grid, 76.2)
    pts = [sc.snap(*at(*p)) for p in ((0, 0), (0, 3), (3, 3))]
    routes, failed = sc.routes(pts, k=3)
    assert failed is None
    assert sum(p.seconds for p in routes[0]) == pytest.approx(240, abs=1)
    mid = sc.line(routes[0][0])[-1]
    assert mid == pytest.approx(at(0, 3), abs=1e-4)


def test_nearest_of_several_destinations():
    net, grid = build(lattice())
    sc = Scenario(net, grid, 76.2)
    j, _ = sc.shortest(sc.snap(*at(0, 0)), [sc.snap(*at(3, 3)), sc.snap(*at(1, 1)), sc.snap(*at(3, 0))])
    assert j == 1


def test_matches_networkx_on_random_floods():
    rng = np.random.default_rng(0)
    for _ in range(15):
        spots = [(x, y, x + .15, y + .15, 400) for x, y in rng.uniform(0, 4, (8, 2))]
        net, grid = build(lattice(5), flood=spots)
        sc = Scenario(net, grid, 76.2)
        G = nx.Graph()
        G.add_nodes_from(range(len(net.node_lonlat)))
        G.add_weighted_edges_from((r.u, r.v, r.seconds) for i, r in enumerate(net.roads) if sc.passable[i])
        lon, lat = net.node_lonlat.T
        a, b = 0, len(lon) - 1
        sa, sb = sc.snap(lat[a], lon[a]), sc.snap(lat[b], lon[b])
        if sa.distance_m > 1 or sb.distance_m > 1:
            continue
        hit = sc.shortest(sa, [sb])
        if nx.has_path(G, a, b):
            assert hit[1].seconds == pytest.approx(nx.dijkstra_path_length(G, a, b), abs=0.5)
        else:
            assert hit is None


def test_mosaic_and_layers(tmp_path):
    import rasterio
    for name, west, val in (("a", -87, 100), ("sub/b", -86, 200)):
        p = tmp_path / f"{name}.tif"
        p.parent.mkdir(exist_ok=True)
        with rasterio.open(p, "w", driver="GTiff", width=100, height=100, count=1, dtype="int16", crs="EPSG:4326",
                           transform=from_origin(west, 40, .01, .01)) as d:
            d.write(np.full((1, 100, 100), val, np.int16))
    g = FloodGrid.load(str(tmp_path), (-86.1, 39.4, -85.9, 39.6))
    assert g.sample([-86.05, -85.95, -80], [39.5, 39.5, 39.5]).tolist() == [100, 200, -1]
    assert g.missing_fraction == 0
    assert g.overlay_png(76.2)[:4] == b"\x89PNG"
    net, grid = line_net()
    layers, km = Scenario(net, grid, 76.2).layers()
    total = sum(v for k, v in km.items() if k != "bridge")
    assert total == pytest.approx(sum(r.length for r in net.roads) / 1000, abs=0.3)
    assert layers["isolated"] and layers["flooded"]
