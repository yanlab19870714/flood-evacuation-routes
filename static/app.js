"use strict";
const IN = { safe: "#56616d", near: "#e0a100", isolated: "#c62828", flooded: "#1565c0", unknown: "#a08bb5", bridge: "#8e24aa" };
const LAYERS = [
  ["flood", "Flood extent (darker is deeper)", "#4292c6", true, "fill"],
  ["roads", "All roads, before the flood", "#444", false],
  ["safe", "Dry roads, away from water", IN.safe, true],
  ["near", "Dry roads, close to water", IN.near, true],
  ["isolated", "Cut-off roads (no way out)", IN.isolated, true],
  ["flooded", "Flooded road sections", IN.flooded, true],
  ["bridge", "Bridges over deep water", IN.bridge, true],
  ["unknown", "Unknown: road leaves the loaded area", IN.unknown, true],
  ["routes", "Evacuation routes", "#111", true],
];

const map = L.map("map", { preferCanvas: true, zoomControl: false }).setView([39.5, -96], 5);
L.control.zoom({ position: "bottomright" }).addTo(map);
L.control.scale({ position: "bottomleft" }).addTo(map);
const tiles = cls => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, className: cls, attribution: "© OpenStreetMap contributors" });
const osm = tiles(""), light = tiles("light-tiles");
light.addTo(map);
L.control.layers({ "Soft colors": light, "Full colors": osm, "No basemap": L.layerGroup() }, null, { position: "bottomright" }).addTo(map);
map.createPane("flood").style.zIndex = 350;
map.createPane("routes").style.zIndex = 450;
const routeRenderer = L.svg({ pane: "routes" });

const groups = Object.fromEntries(LAYERS.map(([k]) => [k, L.layerGroup()]));
for (const [key, label, color, on, fill] of LAYERS) {
  const el = document.createElement("label");
  const box = Object.assign(document.createElement("input"), { type: "checkbox", checked: on });
  const sw = Object.assign(document.createElement("span"), { className: "sw " + (fill || "") });
  sw.style.background = color;
  el.append(box, sw, label);
  $("layers").append(el);
  box.onchange = () => { box.checked ? groups[key].addTo(map) : groups[key].remove(); if (key === "roads" && box.checked) loadRoads(); };
  if (on) groups[key].addTo(map);
}

let bbox = null, boxLayer = null, coverageLayer = null, area = null, roadsLoaded = null;
let points = [{ role: "Start" }, { role: "Destination" }], active = 0, drawing = null;
let result = null, chosen = 0, scenarioSeq = 0, routeSeq = 0;

async function api(url, body) {
  const r = await fetch(url, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "The request failed. Check the values and try again.");
  return j;
}
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const miles = m => m < 160 ? Math.round(m * 3.28084) + " ft" : (m / 1609.344).toFixed(1) + " mi";
const time = s => s < 60 ? "under 1 min" : s < 3600 ? Math.round(s / 60) + " min" : Math.floor(s / 3600) + " h " + Math.round(s % 3600 / 60) + " min";
const inches = () => Math.min(120, Math.max(0.5, +$("inches").value || 3));
const safeM = () => Math.min(5000, Math.max(0, +$("safe").value || 0));

for (const side of ["left", "right"]) $("toggle-" + side).onclick = () => $(side).classList.toggle("closed");

/* ---- flood folder and study area ---- */
async function showCoverage() {
  const folder = $("folder").value;
  $("coverage").textContent = "Reading folder…";
  try {
    const { tiles } = await api("/api/coverage?folder=" + encodeURIComponent(folder));
    if (folder !== $("folder").value) return;
    coverageLayer?.remove();
    coverageLayer = L.layerGroup(tiles.map(([w, s, e, n]) => L.rectangle([[s, w], [n, e]], { color: "#1f5fa8", weight: 0.5, fillOpacity: 0.08, interactive: false })));
    if (!area) coverageLayer.addTo(map);
    $("coverage").textContent = `${tiles.length} tiles, shaded on the map until an area is loaded.`;
  } catch (e) { $("coverage").textContent = e.message; }
}
$("folder").onchange = async () => { await showCoverage(); if (bbox && area) loadArea(); };

function setBox(b, fit) {
  bbox = b;
  boxLayer?.remove();
  boxLayer = L.rectangle([[b[1], b[0]], [b[3], b[2]]], { color: "#1d2733", weight: 2, dashArray: "6 4", fill: false, interactive: false }).addTo(map);
  if (fit) fitBox();
  $("load").disabled = false;
  loadArea();
}
// A single address or building has a tiny box; widen it so there are roads to route on.
function atLeast([w, s, e, n], km) {
  const y = Math.max(0, km / 111.32 - (n - s)) / 2, x = Math.max(0, km / (111.32 * Math.cos((s + n) * Math.PI / 360)) - (e - w)) / 2;
  return [w - x, s - y, e + x, n + y];
}
function fitBox() { map.fitBounds(boxLayer.getBounds(), mapPadding()); }
$("search").onsubmit = async ev => {
  ev.preventDefault();
  const q = $("q").value.trim(), box = $("results");
  if (!q) return;
  $("q").blur();
  box.hidden = false;
  box.replaceChildren(el("p", "muted", "Searching…"));
  try {
    const found = await api("/api/geocode?q=" + encodeURIComponent(q));
    box.replaceChildren(...(found.length ? found.map(f => {
      const b = el("button", "", f.name);
      b.onclick = () => { box.hidden = true; setBox(atLeast(f.bbox, 10), true); };
      return b;
    }) : [el("p", "muted", "No match in the United States.")]));
  } catch (e) { box.replaceChildren(el("p", "muted", e.message)); }
};
addEventListener("keydown", e => { if (e.key === "Escape") { $("results").hidden = true; stopDrawing(); } });
map.on("mousedown", () => { $("results").hidden = true; });

function stopDrawing() {
  if (!drawing) return;
  drawing?.rect?.remove();
  drawing = null;
  map.dragging.enable();
  $("draw").classList.remove("on");
  $("map").classList.remove("drawing");
  showBar();
  updatePick();
}
$("draw").onclick = () => {
  if (drawing) return stopDrawing();
  drawing = {};
  map.dragging.disable();
  $("draw").classList.add("on");
  $("map").classList.add("drawing");
  $("area-status").textContent = "Drag on the map to draw the study area.";
  if (phone.matches) { setSheet("closed"); showBar("Drag across the map to draw the study area.", () => { stopDrawing(); setSheet("half", "area"); }); }
  updatePick();
};
const mapBox = $("map");
mapBox.addEventListener("pointerdown", e => {
  if (!drawing || !e.isPrimary || e.target.closest(".leaflet-control")) return;
  drawing.a = map.mouseEventToLatLng(e);
  mapBox.setPointerCapture(e.pointerId);
});
mapBox.addEventListener("pointermove", e => {
  if (!drawing?.a || !e.isPrimary) return;
  drawing.b = map.mouseEventToLatLng(e);
  const b = L.latLngBounds(drawing.a, drawing.b);
  drawing.rect ? drawing.rect.setBounds(b) : drawing.rect = L.rectangle(b, { color: "#1d2733", weight: 2, interactive: false }).addTo(map);
});
mapBox.addEventListener("pointercancel", () => { if (drawing) { drawing.rect?.remove(); drawing = {}; } });
mapBox.addEventListener("pointerup", e => {
  if (!drawing?.b || !e.isPrimary) return;
  const b = L.latLngBounds(drawing.a, drawing.b);
  stopDrawing();
  drewAt = Date.now();
  if (b.getEast() - b.getWest() > 0.002 && b.getNorth() - b.getSouth() > 0.002) setBox([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()], false);
});
let drewAt = 0;

$("load").onclick = loadArea;
let loading = false, loadAgain = false;
async function loadArea() {
  if (loading) { loadAgain = true; return; }
  loading = true;
  $("load").disabled = $("draw").disabled = $("folder").disabled = true;
  const status = $("area-status");
  if (phone.matches) { setSheet("closed"); showBar("Loading the study area…"); }
  try {
    const { job } = await api("/api/area", { folder: $("folder").value, bbox, buffer_km: Math.min(30, Math.max(0, +$("buffer").value || 0)) });
    let j;
    do {
      await new Promise(r => setTimeout(r, 700));
      j = await api("/api/job/" + job);
      status.textContent = j.message + "…";
      if (phone.matches) showBar(j.message + "…");
    } while (j.status === "running");
    if (j.status === "error") throw new Error(j.message);
    area = j.area;
    roadsLoaded = null;
    groups.roads.clearLayers();
    coverageLayer?.remove();
    status.textContent = `${area.roads.toLocaleString()} road segments loaded.` + (area.missing > 0.001 ? ` ${(area.missing * 100).toFixed(1)}% of the area has no flood data and is treated as dry.` : "");
    if (phone.matches) setSheet("half", "route");
    fitBox();
    if (map.hasLayer(groups.roads)) loadRoads();
    if (phone.matches) showBar("Working out flooded roads…");
    await refresh();
  } catch (e) { status.textContent = e.message; if (phone.matches) setSheet("half", "area"); }
  finally {
    $("load").disabled = $("draw").disabled = $("folder").disabled = false;
    loading = false;
    showBar();
    renderPoints();
    if (loadAgain) { loadAgain = false; loadArea(); }
  }
}
async function loadRoads() {
  if (!area || roadsLoaded === area.id) return;
  const id = roadsLoaded = area.id;
  const { lines } = await api(`/api/area/${id}/roads`);
  if (area.id === id) L.polyline(lines, { color: "#444", weight: 1.5, interactive: false }).addTo(groups.roads);
}

/* ---- flood scenario ---- */
async function refresh() {
  if (!area) return;
  const seq = ++scenarioSeq, qs = `inches=${inches()}&bridges_flood=${$("bridges").checked}&safe_m=${safeM()}`;
  document.querySelectorAll("#presets button").forEach(b => b.classList.toggle("on", +b.dataset.in === inches()));
  try {
    const s = await api(`/api/area/${area.id}/scenario?${qs}`);
    if (seq !== scenarioSeq) return;
    const [w, so, e, n] = area.flood_bounds;
    groups.flood.clearLayers();
    L.imageOverlay(`/api/area/${area.id}/flood.png?inches=${inches()}`, [[so, w], [n, e]], { pane: "flood", className: "flood" }).addTo(groups.flood);
    for (const k of Object.keys(IN)) {
      groups[k].clearLayers();
      const heavy = k !== "safe" && k !== "near" && k !== "unknown";
      if (s.layers[k].length) L.polyline(s.layers[k], { color: IN[k], weight: heavy ? 4 : k === "safe" ? 1.2 : 2.5, opacity: heavy ? 0.95 : k === "safe" ? 0.6 : 0.85, interactive: false }).addTo(groups[k]);
    }
    const st = $("stats");
    st.replaceChildren(el("h2", "", `At ${inches()} inches`),
      el("p", "", `${s.cut_roads.toLocaleString()} road segments are cut by water.`),
      el("p", "", `${s.isolated_fragments.toLocaleString()} pockets are cut off, with ${miles(s.km.isolated * 1000)} of road.`),
      el("p", "muted", "One flood map at its deepest point, not a forecast. Times use speed limits and ignore traffic."));
    await findRoute();
  } catch (e) { if (seq === scenarioSeq) $("area-status").textContent = e.message; }
}
let timer;
const later = () => { clearTimeout(timer); timer = setTimeout(refresh, 350); };
$("inches").oninput = $("safe").oninput = later;
$("bridges").onchange = refresh;
$("k").onchange = () => findRoute();
document.querySelectorAll("#presets button").forEach(b => b.onclick = () => { $("inches").value = b.dataset.in; refresh(); });

/* ---- points ---- */
const letter = i => i === 0 ? "S" : i === points.length - 1 ? "D" : String(i);
const label = i => i === 0 ? "Start" : i === points.length - 1 ? "Destination" : "Stop " + i;
function updatePick() { $("map").classList.toggle("pick", !!drawing || (!!area && active != null)); }
function renderPoints() {
  $("points").replaceChildren(...points.map((p, i) => {
    const li = el("li"), form = el("form", "find"), input = el("input"), pick = el("button", active === i ? "on" : "", "Map");
    Object.assign(input, { type: "search", value: p.text || "", placeholder: label(i) + ": address or place", disabled: !area });
    input.setAttribute("aria-label", label(i) + ": address or place");
    input.oninput = () => { p.text = input.value; };
    pick.type = "button";
    pick.title = "Set on the map";
    pick.setAttribute("aria-label", "Set " + label(i) + " on the map");
    pick.disabled = !area;
    pick.onclick = () => {
      active = active === i && !phone.matches ? null : i;
      renderPoints();
      if (phone.matches) { setSheet("closed"); showBar(`Tap the map to set ${label(i).toLowerCase()}.`, () => { showBar(); setSheet("half", "route"); }); }
    };
    form.onsubmit = ev => { ev.preventDefault(); findAddress(p); };
    form.append(el("span", "pin", letter(i)), input);
    if (i === 0 && isSecureContext && navigator.geolocation) {
      const here = el("button", "locate");
      here.type = "button";
      here.disabled = !area;
      here.title = "Use my location";
      here.setAttribute("aria-label", "Use my location as the start");
      here.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="6"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/></svg>';
      here.onclick = () => useLocation(p);
      form.append(here);
    }
    form.append(pick);
    if (i > 0 && i < points.length - 1) {
      const x = el("button", "", "×");
      x.type = "button";
      x.setAttribute("aria-label", "Remove " + label(i));
      x.onclick = () => { p.marker?.remove(); points.splice(points.indexOf(p), 1); nextActive(); renderPoints(); findRoute(); };
      form.append(x);
    }
    li.append(form);
    if (p.note) li.append(el("p", "muted", p.note));
    if (p.found) li.append(...p.found.map(f => {
      const b = el("button", "hit", f.name);
      b.append(el("span", "muted", f.approximate ? " Street only, not the exact address" : f.inside ? "" : " Outside the study area"));
      b.disabled = !f.inside;
      b.onclick = () => { place(p, L.latLng(f.lat, f.lon), f.name.split(",").slice(0, 2).join(",")); if (!map.getBounds().contains(p.at)) map.panTo(p.at); };
      return b;
    }));
    p.marker?.setIcon(icon(i));
    return li;
  }));
  $("add-stop").disabled = !area || points.length >= 8;
  $("clear").disabled = !points.some(p => p.at);
  $("hint").textContent = !area ? "Load a study area first." : active != null ? `Type an address and press Enter, or ${phone.matches ? "choose Map" : "click the map"} to set ${label(active).toLowerCase()}.` : "Drag a marker to change the route.";
  updatePick();
}
function useLocation(p) {
  const say = text => { p.note = text; if (points.includes(p)) renderPoints(); };
  p.found = null;
  say("Finding your location…");
  navigator.geolocation.getCurrentPosition(({ coords: c }) => {
    const [w, s, e, n] = area.bbox;
    if (c.longitude < w || c.longitude > e || c.latitude < s || c.latitude > n) return say("You are outside the study area. Load the area you are in to start from here.");
    if (points.includes(p)) place(p, L.latLng(c.latitude, c.longitude), "My location");
  }, err => say(err.code === 1 ? "Location is blocked for this page. Allow it in your browser, or type an address." : "Your location could not be found. Type an address instead."),
  { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 });
}
async function findAddress(p) {
  const q = (p.text || "").trim();
  if (!q || !area) return;
  p.found = null; p.note = "Searching…"; renderPoints();
  try {
    const hits = await api(`/api/area/${area.id}/geocode?q=${encodeURIComponent(q)}`);
    p.found = hits;
    p.note = !hits.length ? `No match. Add the city and state, or ${tapWord()} the map.`
      : hits.some(h => h.inside) ? null : "Only found outside the study area. Load a larger area to use it.";
  } catch (e) { p.note = e.message; }
  if (points.includes(p)) renderPoints();
}
function place(p, at, text) {
  p.at = at; p.text = text; p.found = p.note = null;
  if (p.marker) p.marker.setLatLng(at);
  else {
    p.marker = L.marker(at, { draggable: true, icon: icon(points.indexOf(p)) }).addTo(map);
    p.marker.on("dragend", () => place(p, p.marker.getLatLng(), "Point on the map"));
  }
  nextActive();
  renderPoints();
  if (phone.matches) { showBar(); setSheet("half", "route"); }
  findRoute(true);
}
const icon = i => L.divIcon({ className: "", html: `<span class="pin">${letter(i)}</span>`, iconSize: phone.matches ? [32, 32] : [24, 24], iconAnchor: phone.matches ? [16, 16] : [12, 12] });
function nextActive() { const i = points.findIndex(p => !p.at); active = i < 0 ? null : i; }
map.on("click", e => {
  if (drawing || !area || active == null || Date.now() - drewAt < 300) return;
  place(points[active], e.latlng, "Point on the map");
});
$("add-stop").onclick = () => { points.splice(points.length - 1, 0, {}); active = points.length - 2; renderPoints(); clearRoutes(); };
$("clear").onclick = () => { points.forEach(p => p.marker?.remove()); points = [{}, {}]; active = 0; renderPoints(); clearRoutes(); };

/* ---- routes ---- */
function clearRoutes() { routeSeq++; result = null; groups.routes.clearLayers(); $("out").replaceChildren(); }
async function findRoute(moved) {
  if (!area || !points.every(p => p.at)) return clearRoutes();
  const seq = ++routeSeq;
  if (!$("out").children.length || !phone.matches) $("out").replaceChildren(el("p", "muted", "Finding routes…"));
  try {
    const r = await api(`/api/area/${area.id}/route`, { points: points.map(p => [p.at.lat, p.at.lng]), inches: inches(), bridges_flood: $("bridges").checked, safe_m: safeM(), k: +$("k").value });
    if (seq !== routeSeq) return;
    result = r; chosen = 0; showRoutes();
    if (phone.matches && moved === true) { $("right").scrollTop = 0; fitRoutes(); }
  } catch (e) {
    if (seq !== routeSeq) return;
    groups.routes.clearLayers();
    $("out").replaceChildren(el("p", "note red", e.message));
  }
}
function fitRoutes() {
  const lines = [...result.routes, ...(result.fallback ? [result.fallback] : [])].flatMap(x => x.line);
  map.fitBounds(L.latLngBounds([...lines, ...points.map(p => p.at)]), { ...mapPadding(), maxZoom: 16 });
}
const SAFETY = {
  green: d => `Destination looks safe: ${d == null ? "no flood water in this area" : miles(d) + " from flood water"}.`,
  yellow: d => `Destination is dry but only ${miles(d)} from flood water. You may have to move again.`,
  red: () => "Destination is cut off by the flood.",
  unknown: () => "Destination is dry, but its roads leave the map. Load a larger area to check it.",
};
function showRoutes() {
  const g = groups.routes, out = $("out"), r = result;
  g.clearLayers();
  out.replaceChildren();
  r.snaps.forEach((s, i) => {
    const at = points[i].at;
    if (s.distance_m > 5) L.polyline([at, [s.lat, s.lon]], { color: "#1d2733", weight: 2, dashArray: "2 5", interactive: false, pane: "routes", renderer: routeRenderer }).addTo(g);
    L.circleMarker([s.lat, s.lon], { radius: 4, color: "#1d2733", fillColor: "#fff", fillOpacity: 1, weight: 2, interactive: false, pane: "routes", renderer: routeRenderer }).addTo(g);
    if (s.flooded_here) out.append(el("p", "note yellow", `The nearest road to ${label(i).toLowerCase()} is under water. Using a dry road ${miles(s.distance_m)} away.`));
    else if (s.distance_m > 200) out.append(el("p", "note", `${label(i)} is ${miles(s.distance_m)} from the nearest road.`));
  });
  if (r.failure) out.append(el("p", "note red", r.failure.message));
  else out.append(el("p", "note " + r.safety.level, SAFETY[r.safety.level](r.safety.flood_distance_m)));
  if (r.fallback) {
    L.polyline(r.fallback.line, { color: "#c62828", weight: 5, dashArray: "8 8", interactive: false, pane: "routes", renderer: routeRenderer }).addTo(g);
    out.append(el("p", "note yellow", `For information only: the shallowest way through still crosses ${r.fallback.depth_in} in of water (dashed red). Do not drive it.`));
  }
  const order = r.routes.map((_, i) => i).sort((a, b) => (a === chosen) - (b === chosen));
  for (const i of order) {
    const on = i === chosen;
    L.polyline(r.routes[i].line, { color: "#fff", weight: on ? 9 : 7, opacity: 0.9, interactive: false, pane: "routes", renderer: routeRenderer }).addTo(g);
    L.polyline(r.routes[i].line, { color: on ? "#111" : "#8a94a0", weight: on ? 5 : 4, pane: "routes", renderer: routeRenderer, bubblingMouseEvents: false }).on("click", () => { chosen = i; showRoutes(); }).addTo(g);
  }
  const cards = el("div", "routes");
  r.routes.forEach((x, i) => {
    const b = el("button", "route" + (i === chosen ? " on" : ""));
    b.setAttribute("aria-pressed", i === chosen);
    const main = [...x.legs.flatMap(l => l.streets)].sort((p, q) => q.meters - p.meters)[0];
    b.append(el("b", "", time(x.seconds)), ` · ${miles(x.meters)}`, el("div", "muted", main ? "via " + main.name : "You are already there"));
    b.onclick = () => { chosen = i; showRoutes(); };
    cards.append(b);
  });
  if (r.routes.length) out.append(cards);
  if (r.routes.length) {
    if (r.routes.length < +$("k").value) out.append(el("p", "muted", r.routes.length === 1 ? "No clearly different second route exists." : `Only ${r.routes.length} clearly different routes exist.`));
    const d = el("details"); d.append(el("summary", "", "Streets on this route"));
    r.routes[chosen].legs.forEach((l, j) => {
      if (r.routes[chosen].legs.length > 1) d.append(el("p", "", `To ${label(j + 1).toLowerCase()}: ${time(l.seconds)}, ${miles(l.meters)}`));
      const ol = el("ol", "streets"); l.streets.forEach(s => ol.append(el("li", "", `${s.name}, ${miles(s.meters)}`))); d.append(ol);
    });
    out.append(d);
  }
}

(async () => {
  renderPoints();
  try {
    const { root, folders } = await api("/api/folders");
    if (!folders.length) { $("coverage").textContent = `No .tif files found in ${root}. Add the flood data there, then refresh this page.`; $("search").querySelector("button").disabled = $("draw").disabled = true; return; }
    $("folder").replaceChildren(...folders.map(f => Object.assign(el("option", "", `${f.name} (${f.tifs} files)`), { value: f.path })));
    await showCoverage();
  } catch (e) { $("coverage").textContent = e.message; }
})();
