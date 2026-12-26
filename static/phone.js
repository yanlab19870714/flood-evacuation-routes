"use strict";
const $ = id => document.getElementById(id);
/* Phone layout: full-screen map, bottom sheet with tabs. Same page and same elements as the desktop layout. */
const phone = matchMedia("(max-width: 800px), (max-height: 500px) and (pointer: coarse)");
const tapWord = () => phone.matches ? "tap" : "click";
const sheet = { state: "half", tab: "area" };

function sheetHeight(state = sheet.state) {
  const h = document.querySelector("main").clientHeight;
  return state === "closed" ? 0 : state === "half" ? Math.round(Math.min(h * 0.5, Math.max(h * 0.42, 260))) : h - 12;
}
function setSheet(state, tab = sheet.tab) {
  Object.assign(sheet, { state, tab });
  document.body.dataset.tab = tab;
  document.body.dataset.sheet = state;
  document.body.style.setProperty("--sheet", sheetHeight() + "px");
  document.querySelectorAll("#tabs button").forEach(b => {
    const on = b.dataset.tab === tab && state !== "closed";
    b.classList.toggle("on", on);
    b.setAttribute("aria-expanded", on);
  });
  $("grab").setAttribute("aria-label", state === "full" ? "Make panel smaller" : "Make panel larger");
}
/* Space the panels take from the map, for fitBounds. */
function mapPadding() {
  if (phone.matches) return { paddingTopLeft: [16, 16], paddingBottomRight: [16, Math.min(sheetHeight(), sheetHeight("half")) + 16] };
  const side = id => $(id).classList.contains("closed") ? 20 : 310;
  return { paddingTopLeft: [side("left"), 10], paddingBottomRight: [side("right"), 10] };
}
/* One-line message over the map: what to tap, or loading progress. */
function showBar(text, onCancel) {
  $("bar").hidden = !text;
  $("bar-text").textContent = text || "";
  $("bar-cancel").hidden = !onCancel;
  $("bar-cancel").onclick = onCancel || null;
}

document.querySelectorAll("#tabs button").forEach(b => b.onclick = () =>
  setSheet(sheet.tab === b.dataset.tab && sheet.state !== "closed" ? "closed" : "half", b.dataset.tab));

{ // Drag the handle to resize, or tap it to switch between half and full.
  const grab = $("grab");
  let start = null, moved = false;
  grab.onpointerdown = e => {
    start = { y: e.clientY, h: sheetHeight() };
    moved = false;
    grab.setPointerCapture(e.pointerId);
    document.body.classList.add("dragging");
  };
  grab.onpointermove = e => {
    if (!start) return;
    if (Math.abs(e.clientY - start.y) > 6) moved = true;
    if (moved) document.body.style.setProperty("--sheet", Math.max(0, Math.min(sheetHeight("full"), start.h + start.y - e.clientY)) + "px");
  };
  const end = e => {
    if (!start) return;
    const h = start.h + start.y - e.clientY;
    start = null;
    document.body.classList.remove("dragging");
    if (moved) setSheet(["closed", "half", "full"].reduce((a, b) => Math.abs(sheetHeight(b) - h) < Math.abs(sheetHeight(a) - h) ? b : a));
  };
  grab.onpointerup = end;
  grab.onpointercancel = end;
  grab.onclick = () => { if (!moved) setSheet(sheet.state === "full" ? "half" : "full"); moved = false; };
}
// Leave room for the on-screen keyboard while typing in the sheet.
document.addEventListener("focusin", e => {
  if (phone.matches && sheet.state === "half" && e.target.matches(".panel input:not([type=checkbox])")) setSheet("full");
});

function applyLayout() {
  // The depth control lives in the top bar on desktop and in the Layers tab on phones.
  phone.matches ? $("sec-layers").prepend($("depth")) : document.querySelector("header").append($("depth"));
  setSheet(sheet.state);
}
phone.addEventListener("change", () => { applyLayout(); showBar(); });
addEventListener("resize", () => setSheet(sheet.state));
applyLayout();
