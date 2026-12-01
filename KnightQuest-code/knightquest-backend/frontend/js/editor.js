// Admin map editor. Slide 4 has each building mapped on site; this is where
// that map goes in. Admins draw every floor as the graph KnightQuest plans
// routes on: places (rooms, hallway points, stairs, elevators, entrances) and
// the walkways between them. Each change is saved straight away and used for
// the next route anyone plans, and the map check flags rooms nobody can reach.
import * as api from "./api.js";
import { $, $$, el, icon, formatDistance } from "./dom.js";
import { draw, ICON, ROOM_H, ROOM_W, X, Y } from "./map.js";
import { busy, toast } from "./ui.js";

const MARGIN_M = 15;          // empty space drawn around a building, to add to it
const MIN_FRAME_M = [80, 40]; // never show less than this much of the map
const GRID_M = 5;
const DRAG_START_PX = 4;      // a press that moves less than this is a click, not a drag
const AXIS_SNAP_M = 1.5;      // a new hallway point this close to straight lines up with the last one
const HALO_R = { hallway: 2.2, stairs: 4.1, elevator: 4.1, entrance: 4 };
const ROOM_NUMBER = /^[A-Za-z0-9][A-Za-z0-9 .-]*$/;
const HARDWARE_ID = /^[A-Za-z0-9_.-]+$/;
const BUILDING_CODE = /^[A-Za-z0-9-]+$/;

const PLACES = {
  room: { name: "Room", icon: "room", remove: "Delete this room" },
  hallway: { name: "Hallway point", icon: "hallway", remove: "Delete this hallway point" },
  stairs: { name: "Stairs", icon: "stairs", remove: "Delete these stairs", label: "Stairs" },
  elevator: { name: "Elevator", icon: "elevator", remove: "Delete this elevator", label: "Elevator" },
  entrance: { name: "Entrance", icon: "entrance", remove: "Delete this entrance", label: "Entrance" },
};
const ROOM_TYPES = { classroom: "Classroom", office: "Office", lab: "Lab", restroom: "Restrooms", other: "Other" };
const SEVERITY = {
  error: { label: "Fix", tone: "bad" },
  warning: { label: "Check", tone: "warn" },
  info: { label: "Tip", tone: "info" },
};
const TOOLS = [
  { id: "select", label: "Select", icon: "pointer", title: "Select and move",
    help: "Click a place or walkway to see and change its details. Drag a place to move it: its walkways stretch to follow." },
  { id: "room", label: "Room", icon: "room", title: "Add a room",
    help: "Click where the room is, then fill in its number and name." },
  { id: "hallway", label: "Hallway", icon: "hallway", title: "Draw a hallway",
    help: "Click along the hallway to add points. Each new point joins the one before it. Click a point or walkway " +
      "that's already there to join onto it. Press Esc to start a separate hallway." },
  { id: "stairs", label: "Stairs", icon: "stairs", title: "Add stairs",
    help: "Click where the stairs are on this floor. Then select them and link them to the stairs on the next floor." },
  { id: "elevator", label: "Elevator", icon: "elevator", title: "Add an elevator",
    help: "Click where the elevator is on this floor. Then select it and link it to the elevator on the other floors." },
  { id: "entrance", label: "Entrance", icon: "entrance", title: "Add an entrance",
    help: "Click where the door is. The map check makes sure every room can be reached from an entrance." },
  { id: "join", label: "Join", icon: "join", title: "Join two places",
    help: "Click a place, then another place on this floor, to add a walkway between them. To link floors, select " +
      "stairs or an elevator and use Other floors." },
];
const ADD_TOOLS = new Set(["room", "stairs", "elevator", "entrance"]); // these ask for details before adding

const ed = {
  active: false,
  campusId: null,
  data: null,             // from GET /admin/campuses/{id}/map
  version: 0,             // goes up every time the data is reloaded
  nodes: new Map(),
  edges: new Map(),
  roomsByNode: new Map(),
  floors: new Map(),      // floor id -> { ...floor, building }
  problemsByNode: new Map(),
  buildingId: null,
  floorId: null,
  frame: null,            // the part of the map in view, in meters
  tool: "select",
  selected: null,         // { type: "node" | "edge", id }
  pending: null,          // { kind, x, y }: a new place waiting for its details
  anchor: null,           // the place the next walkway starts from (Hallway and Join tools)
  drag: null,
  suppressClick: false,
  working: false,         // a change is being saved
  panelKey: null,
  panelSubject: null,
  changed: () => {},
};

/* ---------------- Start, show and hide ---------------- */

export function initEditor({ changed }) {
  ed.changed = changed;
  $("#editor-tools").replaceChildren(...TOOLS.map((tool) =>
    el("button", { type: "button", class: "tool", "data-tool": tool.id, title: tool.title, onclick: () => setTool(tool.id) },
      icon(tool.icon), el("span", {}, tool.label)),
  ));
  const svg = $("#editor-map");
  svg.addEventListener("pointerdown", onPointerDown);
  svg.addEventListener("pointermove", onPointerMove);
  svg.addEventListener("pointerup", onPointerUp);
  svg.addEventListener("pointercancel", cancelDrag);
  svg.addEventListener("pointerleave", () => {
    $("#ed-cursor").textContent = "";
    hideBand();
  });
  svg.addEventListener("click", onClick);
  svg.addEventListener("keydown", onMapKey);
  document.addEventListener("keydown", onKey);
  $("#ed-building").addEventListener("change", (e) => showBuilding(Number(e.target.value)));
  $("#ed-add-floor").addEventListener("click", addFloor);
  $("#ed-new-building").addEventListener("click", openBuildingDialog);
  $("#building-form").addEventListener("submit", addBuilding);
  $("#building-cancel").addEventListener("click", () => $("#building-dialog").close());
}

export async function showEditor(campusId) {
  ed.active = true;
  ed.campusId = campusId;
  await reload();
}

// Coming back to the editor starts fresh, with the Select tool and nothing half-done.
export function hideEditor() {
  ed.active = false;
  ed.tool = "select";
  ed.selected = null;
  ed.drag = null;
  ed.pending = null;
  ed.anchor = null;
  ed.panelKey = null;
}

/* ---------------- Loading and saving ---------------- */

async function reload(edited = false) {
  try {
    const data = await api.editorMap(ed.campusId);
    setData(data);
    if (edited) ed.changed(data);
  } catch (err) {
    toast(`Couldn't load the map: ${err.message}`, { tone: "error" });
  }
}

// Save one change, then reload the map so everything on screen (lengths, the
// map check) is what the server now has. Throws if the server refused it.
async function save(task) {
  ed.working = true;
  try {
    const result = await task();
    await reload(true);
    return result;
  } finally {
    ed.working = false;
  }
}

function setData(data) {
  ed.data = data;
  ed.version += 1;
  ed.nodes = new Map(data.nodes.map((n) => [n.id, n]));
  ed.edges = new Map(data.edges.map((e) => [e.id, e]));
  ed.roomsByNode = new Map(data.rooms.map((r) => [r.node_id, r]));
  ed.floors = new Map();
  for (const building of data.buildings) {
    for (const floor of building.floors) ed.floors.set(floor.id, { ...floor, building });
  }
  ed.problemsByNode = new Map();
  for (const problem of data.problems) {
    if (problem.node_id == null) continue;
    if (!ed.problemsByNode.has(problem.node_id)) ed.problemsByNode.set(problem.node_id, []);
    ed.problemsByNode.get(problem.node_id).push(problem);
  }
  if (!ed.floors.has(ed.floorId)) {
    const building = data.buildings.find((b) => b.id === ed.buildingId) ?? data.buildings[0];
    ed.floorId = building?.floors[0]?.id ?? null;
  }
  ed.buildingId = ed.floors.get(ed.floorId)?.building.id ?? null;
  if (ed.selected && !(ed.selected.type === "node" ? ed.nodes : ed.edges).has(ed.selected.id)) ed.selected = null;
  if (!ed.nodes.has(ed.anchor)) ed.anchor = null;
  ed.frame = frameFor(ed.buildingId);
  render();
}

// The part of the map to show: the whole building with room around it to add more.
function frameFor(buildingId) {
  const building = ed.data.buildings.find((b) => b.id === buildingId);
  const floorIds = new Set(building?.floors.map((f) => f.id) ?? []);
  const frame = { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity };
  for (const n of ed.nodes.values()) {
    if (!floorIds.has(n.floor_id)) continue;
    frame.minX = Math.min(frame.minX, n.x - MARGIN_M);
    frame.maxX = Math.max(frame.maxX, n.x + MARGIN_M);
    frame.minY = Math.min(frame.minY, n.y - MARGIN_M);
    frame.maxY = Math.max(frame.maxY, n.y + MARGIN_M);
  }
  if (frame.minX === Infinity) Object.assign(frame, { minX: -10, maxX: 110, minY: -30, maxY: 30 });
  widen(frame, "minX", "maxX", MIN_FRAME_M[0]);
  widen(frame, "minY", "maxY", MIN_FRAME_M[1]);
  return frame;
}

function widen(frame, low, high, size) {
  const extra = size - (frame[high] - frame[low]);
  if (extra > 0) {
    frame[low] -= extra / 2;
    frame[high] += extra / 2;
  }
}

/* ---------------- Looking things up ---------------- */

const currentFloor = () => ed.floors.get(ed.floorId) ?? null;
const currentBuilding = () => ed.data?.buildings.find((b) => b.id === ed.buildingId) ?? null;
const placeName = (node) => node.label || PLACES[node.kind].name;
const floorName = (floorId) => ed.floors.get(floorId)?.name ?? "another floor";
const placesOn = (floorId) => [...ed.nodes.values()].filter((n) => n.floor_id === floorId);
const byName = (a, b) => placeName(a.other).localeCompare(placeName(b.other), undefined, { numeric: true });

function linksOf(nodeId) {
  const out = [];
  for (const edge of ed.edges.values()) {
    if (edge.a !== nodeId && edge.b !== nodeId) continue;
    const other = ed.nodes.get(edge.a === nodeId ? edge.b : edge.a);
    if (other) out.push({ edge, other });
  }
  return out;
}

function nearestHallway(spot) {
  let best = null;
  for (const node of ed.nodes.values()) {
    if (node.floor_id !== ed.floorId || node.kind !== "hallway") continue;
    const distance = Math.hypot(node.x - spot.x, node.y - spot.y);
    if (!best || distance < best.distance) best = { node, distance };
  }
  return best;
}

// Keep hallways straight: a new point nearly in line with the last one lines up with it.
function lineUp(spot) {
  const anchor = ed.nodes.get(ed.anchor);
  if (!anchor || anchor.floor_id !== ed.floorId) return spot;
  return {
    x: Math.abs(spot.x - anchor.x) <= AXIS_SNAP_M ? anchor.x : spot.x,
    y: Math.abs(spot.y - anchor.y) <= AXIS_SNAP_M ? anchor.y : spot.y,
  };
}

function mapPoint(e) {
  const ctm = $("#editor-map").getScreenCTM();
  if (!ctm) return null;
  const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(ctm.inverse());
  return { x: p.x, y: -p.y };
}

// Whole meters (the `|| 0` turns -0 into 0).
const snap = (p) => ({ x: Math.round(p.x) || 0, y: Math.round(p.y) || 0 });

function targetOf(e) {
  const node = e.target.closest?.("[data-node-id]");
  if (node) return { type: "node", id: Number(node.dataset.nodeId) };
  const edge = e.target.closest?.("[data-edge-id]");
  if (edge) return { type: "edge", id: Number(edge.dataset.edgeId) };
  return null;
}

/* ---------------- Drawing ---------------- */

function render() {
  if (!ed.data) return;
  renderHead();
  renderTools();
  renderMap();
  renderPanel();
}

function renderHead() {
  const picker = $("#ed-building");
  picker.replaceChildren(...ed.data.buildings.map((b) => el("option", { value: b.id }, `${b.name} (${b.code})`)));
  picker.value = String(ed.buildingId ?? "");
  picker.disabled = ed.data.buildings.length === 0;
  const building = currentBuilding();
  $("#ed-floors").replaceChildren(...(building?.floors ?? []).map((f) =>
    el("button", { type: "button", "aria-pressed": String(f.id === ed.floorId), onclick: () => showFloor(f.id) }, f.name),
  ));
  $("#ed-add-floor").disabled = !building;
}

function renderTools() {
  for (const button of $$("#editor-tools [data-tool]")) {
    button.setAttribute("aria-pressed", String(button.dataset.tool === ed.tool));
  }
  $("#editor-map").dataset.tool = ed.tool;
}

function renderMap() {
  const svg = $("#editor-map");
  const focused = document.activeElement?.closest?.("#editor-map [data-node-id]")?.dataset.nodeId;
  svg.replaceChildren();
  svg.classList.toggle("dragging", Boolean(ed.drag?.moved));
  const floor = currentFloor();
  if (!floor) {
    svg.removeAttribute("viewBox");
    return;
  }
  const f = ed.frame;
  svg.setAttribute("viewBox", `${f.minX} ${-f.maxY} ${f.maxX - f.minX} ${f.maxY - f.minY}`);
  svg.setAttribute("aria-label", `Map editor: ${floor.building.name}, ${floor.name}`);
  drawGrid(svg, f);

  const here = new Map(placesOn(floor.id).map((n) => [n.id, n]));
  const walkways = draw(svg, "g", { class: "ed-edges" });
  for (const edge of ed.edges.values()) {
    const a = here.get(edge.a);
    const b = here.get(edge.b);
    if (edge.kind === "walk" && a && b) drawWalkway(walkways, edge, a, b);
  }
  // Rooms first, so the small hallway points drawn on top stay easy to click.
  const order = { room: 0, entrance: 1, stairs: 2, elevator: 2, hallway: 3 };
  const places = draw(svg, "g", { class: "ed-nodes" });
  for (const node of [...here.values()].sort((m, n) => order[m.kind] - order[n.kind])) drawPlace(places, node);

  if (ed.pending) drawGhost(svg);
  draw(svg, "line", { class: "ed-band", visibility: "hidden" });
  if (focused) svg.querySelector(`[data-node-id="${focused}"]`)?.focus({ preventScroll: true });
}

function drawGrid(svg, f) {
  // Reaches well past the frame, since a wide screen shows more than the frame.
  const reach = 200;
  const layer = draw(svg, "g", { class: "ed-grid", "aria-hidden": "true" });
  for (let x = Math.floor((f.minX - reach) / GRID_M) * GRID_M; x <= f.maxX + reach; x += GRID_M) {
    draw(layer, "line", { class: x % 10 === 0 ? "major" : null, x1: X(x), y1: Y(f.minY - reach), x2: X(x), y2: Y(f.maxY + reach) });
  }
  for (let y = Math.floor((f.minY - reach) / GRID_M) * GRID_M; y <= f.maxY + reach; y += GRID_M) {
    draw(layer, "line", { class: y % 10 === 0 ? "major" : null, x1: X(f.minX - reach), y1: Y(y), x2: X(f.maxX + reach), y2: Y(y) });
  }
}

function drawWalkway(layer, edge, a, b) {
  const classes = ["ed-edge", a.kind === "room" || b.kind === "room" ? "door" : "corridor"];
  if (!edge.accessible) classes.push("steps");
  if (ed.selected?.type === "edge" && ed.selected.id === edge.id) classes.push("selected");
  const g = draw(layer, "g", { class: classes.join(" "), "data-edge-id": edge.id });
  const ends = { x1: X(a.x), y1: Y(a.y), x2: X(b.x), y2: Y(b.y) };
  draw(g, "line", { class: "ed-edge-line", ...ends });
  if (!edge.accessible) draw(g, "line", { class: "ed-steps", ...ends });
  draw(g, "line", { class: "ed-edge-hit", ...ends });
}

function haloFor(node) {
  if (ed.selected?.type === "node" && ed.selected.id === node.id) return "selected";
  if (ed.anchor === node.id) return "anchor";
  const problems = ed.problemsByNode.get(node.id) ?? [];
  if (problems.some((p) => p.severity === "error")) return "problem-error";
  if (problems.some((p) => p.severity === "warning")) return "problem-warning";
  return null;
}

function drawPlace(layer, node) {
  const room = ed.roomsByNode.get(node.id);
  const x = X(node.x);
  const y = Y(node.y);
  const g = draw(layer, "g", {
    class: `ed-node kind-${node.kind}`,
    "data-node-id": node.id,
    tabindex: 0,
    role: "button",
    "aria-label": room ? `${placeName(node)}, ${room.name}` : `${placeName(node)} (${PLACES[node.kind].name.toLowerCase()})`,
  });
  draw(g, "title", {}, room ? `${placeName(node)}: ${room.name}` : placeName(node));
  const halo = haloFor(node);
  if (halo && node.kind === "room") {
    draw(g, "rect", { class: `ed-halo ${halo}`, x: x - ROOM_W / 2 - 1, y: y - ROOM_H / 2 - 1, width: ROOM_W + 2, height: ROOM_H + 2, rx: 1.8 });
  } else if (halo) {
    draw(g, "circle", { class: `ed-halo ${halo}`, cx: x, cy: y, r: HALO_R[node.kind] });
  }

  if (node.kind === "room") {
    draw(g, "rect", { class: `ed-shape ed-room type-${room?.kind ?? "other"}`, x: x - ROOM_W / 2, y: y - ROOM_H / 2, width: ROOM_W, height: ROOM_H, rx: 1 });
    draw(g, "text", { x, y, "text-anchor": "middle", "dominant-baseline": "central" }, room?.kind === "restroom" ? "WC" : room?.number ?? "?");
  } else if (node.kind === "hallway") {
    draw(g, "circle", { class: "ed-hit", cx: x, cy: y, r: 2.4 });
    draw(g, "circle", { class: "ed-shape ed-dot", cx: x, cy: y, r: 1 });
  } else if (node.kind === "entrance") {
    draw(g, "circle", { class: "ed-hit", cx: x, cy: y, r: 3.4 });
    draw(g, "rect", { class: "ed-shape door", x: x - 3, y: y - 0.8, width: 6, height: 1.6, rx: 0.8 });
    draw(g, "text", { class: "ed-caption", x, y: y + 3.6, "text-anchor": "middle" }, node.label);
  } else {
    draw(g, "rect", { class: "ed-shape box", x: x - ICON / 2, y: y - ICON / 2, width: ICON, height: ICON, rx: 1 });
    if (node.kind === "stairs") {
      draw(g, "path", { class: "glyph", d: `M${x - 1.8} ${y + 1.6}h1.2v-1.2h1.2v-1.2h1.2v-1.2h0.6` });
    } else {
      draw(g, "path", { class: "glyph-fill", d: `M${x - 1.3} ${y - 0.5}l1.3 -1.5l1.3 1.5z M${x - 1.3} ${y + 0.5}l1.3 1.5l1.3 -1.5z` });
    }
    draw(g, "text", { class: "ed-caption", x, y: y - ICON / 2 - 1.2, "text-anchor": "middle" }, node.label);
    // Beside the icon: which floors these stairs or this elevator go to.
    const floors = linksOf(node.id).filter((l) => l.edge.kind !== "walk").map((l) => floorName(l.other.floor_id));
    draw(g, "text", {
      class: floors.length ? "ed-caption ed-floors" : "ed-caption ed-floors none",
      x: x + ICON / 2 + 0.8, y, "dominant-baseline": "central",
    }, floors.length ? `↕ ${floors.join(", ")}` : "No other floor");
  }
}

function drawGhost(svg) {
  const p = ed.pending;
  const x = X(p.x);
  const y = Y(p.y);
  const g = draw(svg, "g", { class: "ed-ghost", "aria-hidden": "true" });
  const near = joinPending() ? nearestHallway(p) : null;
  if (near) draw(g, "line", { class: "ed-preview", x1: x, y1: y, x2: X(near.node.x), y2: Y(near.node.y) });
  if (p.kind === "room") draw(g, "rect", { class: "ed-shape", x: x - ROOM_W / 2, y: y - ROOM_H / 2, width: ROOM_W, height: ROOM_H, rx: 1 });
  else if (p.kind === "entrance") draw(g, "rect", { class: "ed-shape", x: x - 3, y: y - 0.8, width: 6, height: 1.6, rx: 0.8 });
  else draw(g, "rect", { class: "ed-shape", x: x - ICON / 2, y: y - ICON / 2, width: ICON, height: ICON, rx: 1 });
  draw(g, "circle", { class: "ed-ghost-dot", cx: x, cy: y, r: 0.6 });
}

function updateBand(spot) {
  const band = $("#editor-map .ed-band");
  const anchor = ed.nodes.get(ed.anchor);
  if (!band) return;
  if (!anchor || anchor.floor_id !== ed.floorId || !(ed.tool === "hallway" || ed.tool === "join")) {
    band.setAttribute("visibility", "hidden");
    return;
  }
  const to = ed.tool === "hallway" ? lineUp(spot) : spot;
  band.setAttribute("x1", X(anchor.x));
  band.setAttribute("y1", Y(anchor.y));
  band.setAttribute("x2", X(to.x));
  band.setAttribute("y2", Y(to.y));
  band.setAttribute("visibility", "visible");
}

function hideBand() {
  $("#editor-map .ed-band")?.setAttribute("visibility", "hidden");
}

/* ---------------- Mouse, touch and keyboard ---------------- */

function onPointerDown(e) {
  ed.suppressClick = false;
  if (e.button !== 0 || ed.working || ed.tool !== "select") return;
  const target = targetOf(e);
  const node = target?.type === "node" ? ed.nodes.get(target.id) : null;
  if (!node) return;
  ed.drag = { id: node.id, pointerId: e.pointerId, startX: e.clientX, startY: e.clientY, from: { x: node.x, y: node.y }, moved: false };
  try {
    e.currentTarget.setPointerCapture(e.pointerId); // keep getting moves if the pointer leaves the map
  } catch {
    // not a live pointer (e.g. a synthetic event); dragging still works inside the map
  }
}

function onPointerMove(e) {
  const point = mapPoint(e);
  if (!point) return;
  const spot = snap(point);
  $("#ed-cursor").textContent = `x ${spot.x} m, y ${spot.y} m`;
  const drag = ed.drag;
  if (drag && drag.pointerId === e.pointerId) {
    if (!drag.moved && Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) < DRAG_START_PX) return;
    drag.moved = true;
    const node = ed.nodes.get(drag.id);
    if (node && (node.x !== spot.x || node.y !== spot.y)) {
      node.x = spot.x;
      node.y = spot.y;
      renderMap();
    }
    return;
  }
  updateBand(spot);
}

async function onPointerUp(e) {
  const drag = ed.drag;
  if (!drag || drag.pointerId !== e.pointerId) return;
  ed.drag = null;
  ed.suppressClick = true; // the click that follows is part of this press
  const node = ed.nodes.get(drag.id);
  if (!node) return;
  if (!drag.moved) {
    select({ type: "node", id: node.id });
    return;
  }
  ed.selected = { type: "node", id: node.id };
  if (node.x === drag.from.x && node.y === drag.from.y) {
    render();
    return;
  }
  renderMap();
  try {
    await save(() => api.updatePlace(node.id, { x: node.x, y: node.y }));
  } catch (err) {
    toast(err.message, { tone: "error" });
    await reload(); // put it back
  }
}

function cancelDrag(e) {
  const drag = ed.drag;
  if (!drag || drag.pointerId !== e.pointerId) return;
  ed.drag = null;
  const node = ed.nodes.get(drag.id);
  if (node) Object.assign(node, drag.from);
  renderMap();
}

function onClick(e) {
  if (ed.suppressClick) {
    ed.suppressClick = false;
    return;
  }
  if (ed.working || !currentFloor()) return;
  const point = mapPoint(e);
  if (point) activate(targetOf(e), snap(point));
}

// What a click does depends on the tool. `spot` is the click rounded to whole meters.
function activate(target, spot) {
  if (ed.tool === "select") select(target);
  else if (ed.tool === "join") joinClick(target);
  else if (ed.tool === "hallway") hallwayClick(target, spot);
  else placePending(spot);
}

function onMapKey(e) {
  if ((e.key !== "Enter" && e.key !== " ") || ed.working) return;
  const target = targetOf(e);
  const node = target?.type === "node" ? ed.nodes.get(target.id) : null;
  if (node) {
    e.preventDefault();
    activate(target, { x: node.x, y: node.y });
  } else if (e.target === e.currentTarget && ADD_TOOLS.has(ed.tool)) {
    // Keyboard: put the new place in the middle, then type its exact position after adding it.
    e.preventDefault();
    const f = ed.frame;
    placePending(snap({ x: (f.minX + f.maxX) / 2, y: (f.minY + f.maxY) / 2 }));
  }
}

function onKey(e) {
  if (!ed.active || document.querySelector("dialog[open]")) return;
  const typing = e.target.closest?.("input, select, textarea");
  if (e.key === "Escape") {
    if (typing && !ed.pending) return;
    if (ed.pending) ed.pending = null;
    else if (ed.anchor !== null) ed.anchor = null;
    else if (ed.selected) ed.selected = null;
    else return;
    e.preventDefault();
    render();
  } else if ((e.key === "Delete" || e.key === "Backspace") && !typing && ed.selected) {
    e.preventDefault();
    if (ed.selected.type === "node") deletePlace(ed.nodes.get(ed.selected.id));
    else removeWalkway(ed.edges.get(ed.selected.id));
  }
}

/* ---------------- Tools ---------------- */

function setTool(tool) {
  const from = ed.selected?.type === "node" ? ed.selected.id : null;
  ed.tool = tool;
  ed.pending = null;
  // Starting a hallway or a walkway from the selected place is the natural next step.
  ed.anchor = tool === "hallway" || tool === "join" ? from : null;
  if (tool !== "select") ed.selected = null;
  render();
}

function select(target) {
  ed.selected = target;
  ed.pending = null;
  render();
}

function showFloor(floorId) {
  const floor = ed.floors.get(floorId);
  if (!floor) return;
  if (floor.building.id !== ed.buildingId) {
    ed.buildingId = floor.building.id;
    ed.frame = frameFor(ed.buildingId);
  }
  ed.floorId = floorId;
  ed.pending = null;
  ed.anchor = null;
  if (ed.selected?.type === "edge" || (ed.selected && ed.nodes.get(ed.selected.id)?.floor_id !== floorId)) ed.selected = null;
  render();
}

function showBuilding(buildingId) {
  const building = ed.data.buildings.find((b) => b.id === buildingId);
  if (building?.floors[0]) showFloor(building.floors[0].id);
}

function goToPlace(nodeId) {
  const node = ed.nodes.get(nodeId);
  if (!node) return;
  if (node.floor_id !== ed.floorId) showFloor(node.floor_id);
  select({ type: "node", id: nodeId });
}

async function hallwayClick(target, spot) {
  try {
    if (target?.type === "node") {
      // Join the hallway onto a place that's already there.
      if (ed.anchor !== null && ed.anchor !== target.id && !linksOf(ed.anchor).some((l) => l.other.id === target.id)) {
        await save(() => api.addWalkway(ed.anchor, target.id));
      }
      ed.anchor = target.id;
    } else if (target?.type === "edge") {
      // Add a point partway along a walkway that's already there (the server puts it exactly on the line).
      const node = await save(() => api.splitWalkway(target.id, spot.x, spot.y));
      if (ed.anchor !== null) await save(() => api.addWalkway(ed.anchor, node.id));
      ed.anchor = node.id;
    } else {
      const at = lineUp(spot);
      const anchor = ed.nodes.get(ed.anchor);
      if (anchor && Math.hypot(at.x - anchor.x, at.y - anchor.y) < 1) return; // that's the last point again
      const node = await save(() => api.addPlace({
        floor_id: ed.floorId, kind: "hallway", x: at.x, y: at.y, connect_to: anchor ? [anchor.id] : [],
      }));
      ed.anchor = node.id;
    }
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
  render();
}

async function joinClick(target) {
  if (target?.type !== "node") {
    ed.anchor = null;
    render();
    return;
  }
  if (ed.anchor === null || ed.anchor === target.id) {
    ed.anchor = ed.anchor === target.id ? null : target.id;
    render();
    return;
  }
  const a = ed.nodes.get(ed.anchor);
  const b = ed.nodes.get(target.id);
  ed.anchor = null;
  try {
    await save(() => api.addWalkway(a.id, b.id));
    toast(`Joined ${placeName(a)} and ${placeName(b)}.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
    render();
  }
}

function placePending(spot) {
  const sameKind = ed.pending?.kind === ed.tool;
  ed.pending = { kind: ed.tool, x: spot.x, y: spot.y };
  ed.selected = null;
  renderMap();
  renderPanel();
  if (!sameKind) $("#ed-new-form input:not([type=checkbox])")?.focus();
}

function cancelPending() {
  ed.pending = null;
  render();
}

const joinPending = () => $("#ed-new-join")?.checked ?? true;

/* ---------------- The details panel ---------------- */

function renderPanel() {
  const panel = $("#editor-panel");
  const subject = ed.pending ? `new:${ed.pending.kind}`
    : ed.selected ? `${ed.selected.type}:${ed.selected.id}`
    : `idle:${ed.tool}:${ed.anchor}:${ed.floorId}`;
  // A half-filled "new place" form survives reloads; everything else is rebuilt from fresh data.
  const key = ed.pending ? subject : `${subject}:${ed.version}`;
  if (key !== ed.panelKey) {
    const scroll = subject === ed.panelSubject ? panel.scrollTop : 0;
    ed.panelKey = key;
    ed.panelSubject = subject;
    let content;
    if (!ed.data.buildings.length) content = noBuildingsPanel();
    else if (ed.pending) content = pendingPanel();
    else if (ed.selected?.type === "node") content = placePanel(ed.nodes.get(ed.selected.id));
    else if (ed.selected?.type === "edge") content = walkwayPanel(ed.edges.get(ed.selected.id));
    else content = idlePanel();
    panel.replaceChildren(...[content].flat().filter(Boolean));
    panel.scrollTop = scroll;
  }
  if (ed.pending) updatePendingSpot();
}

function field(id, label, control, { optional = false, hint = "" } = {}) {
  control.setAttribute("aria-describedby", hint ? `${id}-hint ${id}-error` : `${id}-error`);
  return el("div", { class: "ed-field" },
    el("label", { for: id }, label, optional ? el("span", { class: "optional" }, " (optional)") : null),
    control,
    hint ? el("p", { class: "hint-text", id: `${id}-hint` }, hint) : null,
    el("p", { class: "field-error", id: `${id}-error` }),
  );
}

function textInput(id, value = "", attrs = {}) {
  return el("input", { class: "input", id, value, autocomplete: "off", spellcheck: "false", ...attrs });
}

function setFieldError(id, message) {
  const error = $(`#${id}-error`);
  if (error) error.textContent = message;
  const control = $(`#${id}`);
  if (message) control?.setAttribute("aria-invalid", "true");
  else control?.removeAttribute("aria-invalid");
}

function titleBlock(iconName, kindText, title, subtitle = "", closable = false) {
  return el("div", { class: "ed-title" },
    el("span", { class: "ed-kind", "aria-hidden": "true" }, icon(iconName)),
    el("div", { class: "ed-title-text" },
      el("p", { class: "ed-kind-name" }, kindText),
      el("h2", {}, title),
      subtitle ? el("p", { class: "ed-sub" }, subtitle) : null,
    ),
    closable
      ? el("button", { type: "button", class: "icon-btn", "aria-label": "Close details", title: "Close (Esc)", onclick: () => select(null) }, icon("close"))
      : null,
  );
}

function note(problem) {
  return el("p", { class: `ed-note tone-${SEVERITY[problem.severity].tone}` }, problem.message);
}

function placeLink(node) {
  return el("button", { type: "button", class: "link", onclick: () => goToPlace(node.id) }, placeName(node));
}

function roomFields(prefix, room = {}) {
  return [
    field(`${prefix}-number`, "Room number", textInput(`${prefix}-number`, room.number ?? "", { maxlength: 20, placeholder: "e.g. 110" })),
    field(`${prefix}-name`, "Name", textInput(`${prefix}-name`, room.name ?? "", { maxlength: 200, placeholder: "e.g. Chemistry Lab" }),
      { optional: true, hint: "Leave blank to name it after its type, like Classroom 110." }),
    field(`${prefix}-type`, "Type", el("select", { class: "input", id: `${prefix}-type` },
      ...Object.entries(ROOM_TYPES).map(([value, label]) => el("option", { value, selected: value === (room.kind ?? "classroom") }, label)))),
  ];
}

function readRoomFields(prefix) {
  return {
    number: $(`#${prefix}-number`).value.trim(),
    name: $(`#${prefix}-name`).value.trim(),
    kind: $(`#${prefix}-type`).value,
  };
}

function roomFieldsOk(prefix, room) {
  const problem = !room.number ? "Enter the room number, like 110."
    : !ROOM_NUMBER.test(room.number) ? "Use letters, numbers, spaces, dots and dashes, starting with a letter or number."
    : "";
  setFieldError(`${prefix}-number`, problem);
  if (problem) $(`#${prefix}-number`).focus();
  return !problem;
}

function readNumber(id) {
  const raw = $(`#${id}`).value.trim();
  const value = Number(raw);
  return raw === "" || !Number.isFinite(value) || Math.abs(value) > 10_000 ? null : Math.round(value * 10) / 10;
}

/* Nothing selected: the tool, the map check, and this floor and building. */

function idlePanel() {
  const tool = TOOLS.find((t) => t.id === ed.tool);
  const anchor = ed.nodes.get(ed.anchor);
  return [
    el("section", { class: "ed-section" },
      titleBlock(tool.icon, "Tool", tool.title),
      el("p", { class: "muted" }, tool.help),
      anchor
        ? el("p", { class: "ed-note tone-info" }, ed.tool === "hallway" ? "The next point joins " : "Joining from ",
            el("strong", {}, placeName(anchor)), ". Press Esc to stop.")
        : null,
    ),
    checkSection(),
    floorSection(),
    buildingSection(),
  ];
}

function checkSection() {
  const list = ed.data.problems.filter((p) => p.building_id === ed.buildingId);
  const serious = list.filter((p) => p.severity !== "info").length;
  return el("section", { class: "ed-section" },
    el("div", { class: "ed-section-head" },
      el("h2", {}, "Map check"),
      el("span", { class: `badge tone-${serious ? "bad" : "ok"}` }, serious ? `${serious} to fix` : "All good"),
    ),
    list.length
      ? el("ul", { class: "ed-problems" }, ...list.map((problem) => el("li", {}, problemItem(problem))))
      : el("p", { class: "muted" }, "Every room can be reached from an entrance, with a step-free route too."),
  );
}

function problemItem(problem) {
  const severity = SEVERITY[problem.severity];
  const parts = [el("span", { class: `badge tone-${severity.tone}` }, severity.label), el("span", {}, problem.message)];
  return problem.node_id == null
    ? el("div", { class: "ed-problem" }, ...parts)
    : el("button", { type: "button", class: "ed-problem", onclick: () => goToPlace(problem.node_id) }, ...parts);
}

function floorSection() {
  const floor = currentFloor();
  if (!floor) return null;
  const count = placesOn(floor.id).length;
  const deletable = count === 0 && floor.building.floors.length > 1;
  return el("section", { class: "ed-section" },
    el("h2", {}, "This floor"),
    el("p", { class: "muted" }, count
      ? `${count} place${count === 1 ? "" : "s"} on ${floor.name}.`
      : `Nothing on ${floor.name} yet. Pick a tool above and click the map.`),
    el("form", { class: "ed-form", novalidate: true, onsubmit: (e) => saveFloor(e, floor) },
      el("div", { class: "ed-pair" },
        field("ed-floor-name", "Name", textInput("ed-floor-name", floor.name, { maxlength: 100 })),
        field("ed-floor-level", "Level", textInput("ed-floor-level", floor.level, { type: "number", step: 1, min: -10, max: 200 })),
      ),
      el("p", { class: "hint-text" }, "Levels say which floor is above which, for “up” and “down” in directions."),
      el("p", { class: "form-error", id: "ed-floor-error", role: "alert" }),
      el("div", { class: "ed-actions" },
        el("button", { type: "submit", class: "secondary", id: "ed-floor-save" }, "Save floor"),
        deletable ? el("button", { type: "button", class: "link danger", onclick: () => deleteFloor(floor) }, `Delete ${floor.name}`) : null,
      ),
    ),
  );
}

function buildingSection() {
  const building = currentBuilding();
  if (!building) return null;
  const count = building.floors.reduce((sum, f) => sum + placesOn(f.id).length, 0);
  return el("section", { class: "ed-section" },
    el("h2", {}, "This building"),
    el("form", { class: "ed-form", novalidate: true, onsubmit: (e) => saveBuilding(e, building) },
      field("ed-building-name", "Name", textInput("ed-building-name", building.name, { maxlength: 200 })),
      field("ed-building-code", "Short code", textInput("ed-building-code", building.code, { maxlength: 20 }),
        { hint: `Used in new tag IDs, like KT-${building.code}-1-R110.` }),
      el("p", { class: "form-error", id: "ed-building-error", role: "alert" }),
      el("div", { class: "ed-actions" },
        el("button", { type: "submit", class: "secondary", id: "ed-building-save" }, "Save building"),
        count === 0
          ? el("button", { type: "button", class: "link danger", onclick: () => deleteBuilding(building) }, `Delete ${building.name}`)
          : null,
      ),
    ),
  );
}

function noBuildingsPanel() {
  return el("section", { class: "ed-section" },
    el("h2", {}, "No buildings yet"),
    el("p", { class: "muted" }, "Add a building to start drawing its floors."),
    el("button", { type: "button", class: "primary", onclick: openBuildingDialog }, "Add a building"),
  );
}

/* Adding a room, stairs, an elevator or an entrance. */

function pendingPanel() {
  const kind = PLACES[ed.pending.kind];
  const thing = ed.pending.kind === "stairs" ? "stairs" : kind.name.toLowerCase();
  return el("form", { class: "ed-form", id: "ed-new-form", novalidate: true, onsubmit: addPending },
    titleBlock(kind.icon, "Adding", ed.pending.kind === "stairs" ? "New stairs" : `New ${thing}`),
    el("p", { class: "muted", id: "ed-new-spot" }),
    ...(ed.pending.kind === "room"
      ? roomFields("ed-new")
      : [field("ed-new-label", "Name", textInput("ed-new-label", kind.label, { maxlength: 100 }),
          { hint: ed.pending.kind === "stairs" ? "Like West stairs, if the building has more than one." : "" })]),
    el("label", { class: "toggle" },
      el("input", { type: "checkbox", id: "ed-new-join", checked: true, onchange: renderMap }),
      el("span", { id: "ed-new-join-text" })),
    el("label", { class: "toggle" },
      el("input", { type: "checkbox", id: "ed-new-tag", checked: true, onchange: (e) => { $("#ed-new-tag-id").disabled = !e.target.checked; } }),
      "It has a Knights Tag"),
    field("ed-new-tag-id", "Tag ID", textInput("ed-new-tag-id", "", { maxlength: 50, placeholder: "Leave blank to make one up" }), { optional: true }),
    el("p", { class: "form-error", id: "ed-new-error", role: "alert" }),
    el("div", { class: "ed-actions end" },
      el("button", { type: "button", class: "secondary", onclick: cancelPending }, "Cancel"),
      el("button", { type: "submit", class: "primary", id: "ed-new-save" }, `Add ${thing}`)),
  );
}

function updatePendingSpot() {
  const spot = $("#ed-new-spot");
  if (!spot) return;
  spot.textContent = `At x ${ed.pending.x} m, y ${ed.pending.y} m. Click the map to move it.`;
  const near = nearestHallway(ed.pending);
  const box = $("#ed-new-join");
  box.disabled = !near;
  if (!near) box.checked = false;
  $("#ed-new-join-text").textContent = near
    ? `Join it to the nearest hallway point (${formatDistance(near.distance)} away)`
    : "Join it to the nearest hallway point (none on this floor yet)";
}

async function addPending(e) {
  e.preventDefault();
  const pending = ed.pending;
  if (!pending) return;
  const body = { floor_id: ed.floorId, kind: pending.kind, x: pending.x, y: pending.y, connect_to: [], tag: $("#ed-new-tag").checked };
  if (pending.kind === "room") {
    const room = readRoomFields("ed-new");
    if (!roomFieldsOk("ed-new", room)) return;
    body.room = room;
  } else {
    body.label = $("#ed-new-label").value.trim();
  }
  const tagId = $("#ed-new-tag-id").value.trim();
  setFieldError("ed-new-tag-id", body.tag && tagId && !HARDWARE_ID.test(tagId) ? "Use letters, numbers, dashes, dots and underscores." : "");
  if (body.tag && tagId) {
    if (!HARDWARE_ID.test(tagId)) return;
    body.tag_hardware_id = tagId;
  }
  const near = nearestHallway(pending);
  if (near && $("#ed-new-join").checked) body.connect_to = [near.node.id];
  $("#ed-new-error").textContent = "";
  try {
    const node = await busy($("#ed-new-save"), () => save(() => api.addPlace(body)));
    ed.pending = null;
    ed.selected = { type: "node", id: node.id };
    render();
    toast(`Added ${node.label}${node.tag ? ` with tag ${node.tag}` : ""}.`, { tone: "ok" });
  } catch (err) {
    $("#ed-new-error").textContent = err.message;
  }
}

/* A place is selected. */

function placePanel(node) {
  const room = ed.roomsByNode.get(node.id);
  const kind = PLACES[node.kind];
  const floor = ed.floors.get(node.floor_id);
  const links = linksOf(node.id);
  const betweenFloors = node.kind === "stairs" || node.kind === "elevator";
  return [
    titleBlock(kind.icon, room ? ROOM_TYPES[room.kind] ?? "Room" : kind.name, placeName(node),
      `${floor.building.name}, ${floor.name}`, true),
    ...(ed.problemsByNode.get(node.id) ?? []).map(note),
    placeForm(node, room),
    betweenFloors ? floorsSection(node, links.filter((l) => l.edge.kind !== "walk")) : null,
    walkwaysSection(links.filter((l) => l.edge.kind === "walk").sort(byName)),
    tagSection(node),
    el("div", { class: "ed-section" },
      el("button", { type: "button", class: "link danger", onclick: () => deletePlace(node) }, kind.remove)),
  ];
}

function placeForm(node, room) {
  return el("form", { class: "ed-form", novalidate: true, onsubmit: (e) => savePlace(e, node, room) },
    ...(room
      ? roomFields("ed-place", room)
      : [field("ed-place-label", "Name", textInput("ed-place-label", node.label, { maxlength: 100 }),
          node.kind === "hallway" ? { hint: "Shown when someone is located here, like “Near Floor 1 hallway”." } : {})]),
    el("div", { class: "ed-pair" },
      field("ed-place-x", "X (m)", textInput("ed-place-x", node.x, { type: "number", step: 0.1, inputmode: "decimal" })),
      field("ed-place-y", "Y (m)", textInput("ed-place-y", node.y, { type: "number", step: 0.1, inputmode: "decimal" })),
    ),
    el("p", { class: "hint-text" }, "Meters east and north. Drag the place on the map, or type exact numbers."),
    el("p", { class: "form-error", id: "ed-place-error", role: "alert" }),
    el("div", { class: "ed-actions" }, el("button", { type: "submit", class: "primary", id: "ed-place-save" }, "Save changes")),
  );
}

function linkRow(other, text, edge) {
  const detail = edge.kind !== "walk" ? `counts as ${formatDistance(edge.distance_m)}`
    : edge.accessible ? formatDistance(edge.distance_m) : `${formatDistance(edge.distance_m)}, has steps`;
  return el("li", {},
    el("button", { type: "button", class: "link ed-link-name", onclick: () => goToPlace(other.id) }, text),
    el("button", { type: "button", class: "link ed-link-detail", title: "See this walkway", onclick: () => select({ type: "edge", id: edge.id }) }, detail),
    el("button", {
      type: "button", class: "icon-btn", title: "Remove",
      "aria-label": `Remove the ${edge.kind === "walk" ? "walkway" : "link"} to ${text}`,
      onclick: () => removeWalkway(edge),
    }, icon("close")),
  );
}

function walkwaysSection(walkways) {
  return el("section", { class: "ed-section" },
    el("h3", {}, walkways.length ? `Walkways (${walkways.length})` : "Walkways"),
    walkways.length
      ? el("ul", { class: "ed-links" }, ...walkways.map(({ edge, other }) => linkRow(other, placeName(other), edge)))
      : el("p", { class: "muted" }, "Not joined to anything yet. Use the Join or Hallway tool to add a walkway."),
  );
}

function floorsSection(node, links) {
  const building = ed.floors.get(node.floor_id).building;
  const linked = new Set(links.map((l) => l.other.id));
  const level = (n) => ed.floors.get(n.floor_id).level;
  const options = [...ed.nodes.values()]
    .filter((n) => n.kind === node.kind && n.floor_id !== node.floor_id && !linked.has(n.id)
      && ed.floors.get(n.floor_id)?.building.id === building.id)
    .sort((m, n) => level(m) - level(n) || placeName(m).localeCompare(placeName(n)));
  const these = node.kind === "stairs" ? "these stairs" : "this elevator";
  return el("section", { class: "ed-section" },
    el("h3", {}, "Other floors"),
    links.length
      ? el("ul", { class: "ed-links" }, ...links.map(({ edge, other }) => linkRow(other, `${floorName(other.floor_id)}: ${placeName(other)}`, edge)))
      : el("p", { class: "muted" }, `Not linked to another floor yet, so routes can't use ${these} to change floors.`),
    options.length
      ? el("form", { class: "ed-inline", onsubmit: (e) => linkFloors(e, node) },
          el("label", { class: "sr-only", for: "ed-link-to" }, `Link ${these} to`),
          el("select", { class: "input", id: "ed-link-to" },
            ...options.map((n) => el("option", { value: n.id }, `${floorName(n.floor_id)}: ${placeName(n)}`))),
          el("button", { type: "submit", class: "secondary", id: "ed-link-save" }, "Link"))
      : links.length ? null
      : el("p", { class: "hint-text" }, `Add ${node.kind === "stairs" ? "stairs" : "an elevator"} on another floor of ${building.name}, then link them here.`),
  );
}

function tagSection(node) {
  return el("section", { class: "ed-section" },
    el("h3", {}, "Knights Tag"),
    node.tag
      ? [el("div", { class: "ed-tag" }, el("code", {}, node.tag),
          el("button", { type: "button", class: "link danger", onclick: () => removeTag(node) }, "Remove")),
        el("p", { class: "hint-text" }, "Its battery and signal show on the Tags and feedback page.")]
      : [el("p", { class: "muted" }, node.kind === "room" ? "No tag here, so nobody can scan this room's sign." : "No tag at this spot."),
        el("form", { class: "ed-inline", onsubmit: (e) => addTag(e, node) },
          el("label", { class: "sr-only", for: "ed-tag-id" }, "Tag ID (optional)"),
          textInput("ed-tag-id", "", { maxlength: 50, placeholder: "Tag ID (optional)" }),
          el("button", { type: "submit", class: "secondary", id: "ed-tag-save" }, "Add tag"))],
  );
}

/* A walkway is selected. */

function walkwayPanel(edge) {
  const a = ed.nodes.get(edge.a);
  const b = ed.nodes.get(edge.b);
  const walk = edge.kind === "walk";
  const kindText = walk ? "Walkway" : edge.kind === "stairs" ? "Stairs between floors" : "Elevator between floors";
  return [
    titleBlock(walk ? "hallway" : edge.kind, kindText, `${placeName(a)} to ${placeName(b)}`,
      walk ? `${formatDistance(edge.distance_m)} long` : `Counts as ${formatDistance(edge.distance_m)} of walking`, true),
    el("p", { class: "ed-ends" }, "Joins ", placeLink(a), " and ", placeLink(b), "."),
    walk
      ? el("section", { class: "ed-section" },
          el("label", { class: "toggle" },
            el("input", { type: "checkbox", checked: edge.accessible, onchange: (e) => setStepFree(edge, e.target) }),
            "Step-free (no steps, fine for wheelchairs)"),
          el("p", { class: "hint-text" }, "Untick if this walkway has steps. Accessible routes only use step-free walkways."))
      : el("p", { class: "hint-text" }, edge.kind === "stairs" ? "Accessible routes never use stairs." : "Accessible routes can use elevators."),
    el("p", { class: "hint-text" }, "Its length comes from the map, so moving either end changes it."),
    el("div", { class: "ed-section" },
      el("button", { type: "button", class: "link danger", onclick: () => removeWalkway(edge) }, walk ? "Delete this walkway" : "Remove this link")),
  ];
}

/* ---------------- Changes ---------------- */

async function savePlace(e, node, room) {
  e.preventDefault();
  const x = readNumber("ed-place-x");
  const y = readNumber("ed-place-y");
  setFieldError("ed-place-x", x === null ? "Enter a number of meters." : "");
  setFieldError("ed-place-y", y === null ? "Enter a number of meters." : "");
  const changes = { x, y };
  if (room) {
    changes.room = readRoomFields("ed-place");
    if (!roomFieldsOk("ed-place", changes.room)) return;
  } else {
    changes.label = $("#ed-place-label").value.trim();
  }
  if (x === null || y === null) return;
  $("#ed-place-error").textContent = "";
  try {
    const saved = await busy($("#ed-place-save"), () => save(() => api.updatePlace(node.id, changes)));
    toast(`Saved ${saved.label}.`, { tone: "ok" });
  } catch (err) {
    $("#ed-place-error").textContent = err.message;
  }
}

async function deletePlace(node) {
  if (!node || ed.working) return;
  const name = placeName(node);
  const extras = [];
  if (linksOf(node.id).length) extras.push("its walkways");
  if (node.tag) extras.push(`its Knights Tag (${node.tag})`);
  if (!confirm(`Delete ${name}?${extras.length ? ` This also removes ${extras.join(" and ")}.` : ""}`)) return;
  try {
    await save(() => api.deletePlace(node.id));
    toast(`Deleted ${name}.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

async function addTag(e, node) {
  e.preventDefault();
  const tagId = $("#ed-tag-id").value.trim();
  if (tagId && !HARDWARE_ID.test(tagId)) {
    toast("Tag IDs use letters, numbers, dashes, dots and underscores.", { tone: "error" });
    return;
  }
  try {
    const saved = await busy($("#ed-tag-save"), () => save(() => api.addTag(node.id, tagId)));
    toast(`Added tag ${saved.tag}. It shows as never seen until it reports in.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

async function removeTag(node) {
  if (!confirm(`Remove tag ${node.tag} from ${placeName(node)}? The server will stop recognizing it.`)) return;
  try {
    await save(() => api.removeTag(node.id));
    toast(`Removed tag ${node.tag}.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

async function removeWalkway(edge) {
  if (!edge || ed.working) return;
  const a = ed.nodes.get(edge.a);
  const b = ed.nodes.get(edge.b);
  try {
    await save(() => api.deleteWalkway(edge.id));
    toast(`Removed the ${edge.kind === "walk" ? "walkway" : "link"} between ${placeName(a)} and ${placeName(b)}.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

async function setStepFree(edge, box) {
  box.disabled = true;
  try {
    await save(() => api.updateWalkway(edge.id, { accessible: box.checked }));
    toast(box.checked ? "Marked as step-free." : "Marked as having steps. Accessible routes will avoid it.", { tone: "ok" });
  } catch (err) {
    box.checked = !box.checked;
    box.disabled = false;
    toast(err.message, { tone: "error" });
  }
}

async function linkFloors(e, node) {
  e.preventDefault();
  const otherId = Number($("#ed-link-to").value);
  const other = ed.nodes.get(otherId);
  if (!other) return;
  try {
    await busy($("#ed-link-save"), () => save(() => api.addWalkway(node.id, otherId)));
    toast(`Linked ${floorName(node.floor_id)} and ${floorName(other.floor_id)}.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

async function addFloor() {
  const building = currentBuilding();
  if (!building) return;
  const level = Math.max(0, ...building.floors.map((f) => f.level)) + 1;
  try {
    const floor = await busy($("#ed-add-floor"), () => save(() => api.addFloor(building.id, { level })));
    showFloor(floor.id);
    toast(`Added ${floor.name}. Draw it, then link its stairs and elevators to the floor below.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

async function saveFloor(e, floor) {
  e.preventDefault();
  const name = $("#ed-floor-name").value.trim();
  const levelText = $("#ed-floor-level").value.trim();
  const level = Number(levelText);
  const levelOk = levelText !== "" && Number.isInteger(level) && level >= -10 && level <= 200;
  setFieldError("ed-floor-name", name ? "" : "Enter a name, like Floor 2.");
  setFieldError("ed-floor-level", levelOk ? "" : "Enter a whole number from -10 to 200.");
  if (!name || !levelOk) return;
  $("#ed-floor-error").textContent = "";
  try {
    await busy($("#ed-floor-save"), () => save(() => api.updateFloor(floor.id, { name, level })));
    toast(`Saved ${name}.`, { tone: "ok" });
  } catch (err) {
    $("#ed-floor-error").textContent = err.message;
  }
}

async function deleteFloor(floor) {
  if (!confirm(`Delete ${floor.name} from ${floor.building.name}?`)) return;
  try {
    await save(() => api.deleteFloor(floor.id));
    toast(`Deleted ${floor.name}.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

async function saveBuilding(e, building) {
  e.preventDefault();
  const name = $("#ed-building-name").value.trim();
  const code = $("#ed-building-code").value.trim();
  setFieldError("ed-building-name", name ? "" : "Enter the building's name.");
  setFieldError("ed-building-code", !code ? "Enter a short code, like PSC."
    : BUILDING_CODE.test(code) ? "" : "Use only letters, numbers and dashes.");
  if (!name || !code || !BUILDING_CODE.test(code)) return;
  $("#ed-building-error").textContent = "";
  try {
    await busy($("#ed-building-save"), () => save(() => api.updateBuilding(building.id, { name, code })));
    toast(`Saved ${name}.`, { tone: "ok" });
  } catch (err) {
    $("#ed-building-error").textContent = err.message;
  }
}

async function deleteBuilding(building) {
  if (!confirm(`Delete ${building.name}? It has no places on it, so nothing else is lost.`)) return;
  try {
    await save(() => api.deleteBuilding(building.id));
    toast(`Deleted ${building.name}.`, { tone: "ok" });
  } catch (err) {
    toast(err.message, { tone: "error" });
  }
}

/* ---------------- New building dialog ---------------- */

function openBuildingDialog() {
  for (const id of ["bd-name", "bd-code"]) {
    $(`#${id}`).value = "";
    setFieldError(id, "");
  }
  $("#bd-error").textContent = "";
  $("#building-dialog").showModal();
  $("#bd-name").focus();
}

async function addBuilding(e) {
  e.preventDefault();
  const name = $("#bd-name").value.trim();
  const code = $("#bd-code").value.trim();
  setFieldError("bd-name", name ? "" : "Enter the building's name.");
  setFieldError("bd-code", !code ? "Enter a short code, like PSC."
    : BUILDING_CODE.test(code) ? "" : "Use only letters, numbers and dashes.");
  if (!name) {
    $("#bd-name").focus();
    return;
  }
  if (!code || !BUILDING_CODE.test(code)) {
    $("#bd-code").focus();
    return;
  }
  $("#bd-error").textContent = "";
  try {
    const building = await busy($("#building-save"), () => save(() => api.addBuilding(ed.campusId, { name, code })));
    $("#building-dialog").close();
    showBuilding(building.id);
    toast(`Added ${building.name}. Start with its entrance and hallways.`, { tone: "ok" });
  } catch (err) {
    $("#bd-error").textContent = err.message;
  }
}
