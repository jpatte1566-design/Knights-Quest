// Floor-plan renderer: draws one floor of the campus graph as SVG, plus the
// route, the current step and the markers.
//
// Map units are meters with +y pointing north. SVG's y axis points down, so
// every y is flipped when drawn. Room boxes are schematic, not to scale.

const NS = "http://www.w3.org/2000/svg";
export const ROOM_W = 9;
export const ROOM_H = 7;
export const ICON = 5;   // stairs / elevator box
const PAD = 8;           // margin around the building
const ACCURACY_M = { high: 3, medium: 6, low: 10 };

export const X = (x) => x;
export const Y = (y) => -y;
const points = (pts) => pts.map((p) => `${X(p.x)},${Y(p.y)}`).join(" ");

export function draw(parent, tag, attrs = {}, text) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) node.setAttribute(key, value);
  }
  if (text !== undefined) node.textContent = text;
  parent.appendChild(node);
  return node;
}

export class FloorMap {
  constructor(svg, campus, { onRoomClick, onMapClick }) {
    this.svg = svg;
    this.onRoomClick = onRoomClick;
    this.onMapClick = onMapClick;
    this.floorId = null;
    this.setCampus(campus);

    // What to draw. The app sets these, then calls render().
    this.route = null;        // one route from /routes
    this.focus = null;        // the step being looked at
    this.startNodeId = null;  // starting room
    this.destNodeId = null;   // destination room
    this.you = null;          // result of /locate
    this.actual = null;       // demo only: where the user really clicked
    this.locateMode = false;

    svg.addEventListener("click", (e) => this.handleClick(e));
    svg.addEventListener("keydown", (e) => {
      const room = e.target.closest?.(".room");
      if (room && !this.locateMode && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault();
        this.onRoomClick(Number(room.dataset.roomId));
      }
    });
  }

  /** Use a new version of the campus map, e.g. after an admin edited it (call render() afterwards). */
  setCampus(campus) {
    this.nodes = new Map(campus.nodes.map((n) => [n.id, n]));
    this.roomsByNode = new Map(campus.rooms.map((r) => [r.node_id, r]));
    this.edges = campus.edges;
    this.floors = new Map();
    for (const building of campus.buildings) {
      for (const floor of building.floors) this.floors.set(floor.id, { ...floor, building });
    }
    if (!this.floors.has(this.floorId)) this.floorId = campus.buildings[0]?.floors[0]?.id ?? null;
  }

  /** Switch to whichever floor this node is on (call render() afterwards). */
  showNode(nodeId) {
    const node = this.nodes.get(nodeId);
    if (node) this.floorId = node.floor_id;
  }

  floorName(floorId) {
    return this.floors.get(floorId)?.name ?? "another floor";
  }

  handleClick(e) {
    if (this.locateMode) {
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(this.svg.getScreenCTM().inverse());
      this.onMapClick({ x: Math.round(p.x * 10) / 10, y: Math.round(-p.y * 10) / 10, floorId: this.floorId });
      return;
    }
    const room = e.target.closest?.(".room");
    if (room?.dataset.roomId) this.onRoomClick(Number(room.dataset.roomId));
  }

  // Same frame for every floor of a building, so switching floors doesn't jump.
  bounds(building) {
    const floorIds = new Set(building.floors.map((f) => f.id));
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of this.nodes.values()) {
      if (!floorIds.has(n.floor_id)) continue;
      const halfW = n.kind === "room" ? ROOM_W / 2 : ICON;
      const halfH = n.kind === "room" ? ROOM_H / 2 : ICON;
      minX = Math.min(minX, n.x - halfW);
      maxX = Math.max(maxX, n.x + halfW);
      minY = Math.min(minY, n.y - halfH);
      maxY = Math.max(maxY, n.y + halfH);
    }
    if (minX === Infinity) return { minX: 0, maxX: 100, minY: -25, maxY: 25 };  // nothing drawn yet
    return { minX: minX - PAD, maxX: maxX + PAD, minY: minY - PAD, maxY: maxY + PAD };
  }

  // Stairs/elevators where the route changes floor: node id -> { label, active }.
  transfers() {
    const out = new Map();
    const path = this.route?.path ?? [];
    for (let i = 0; i + 1 < path.length; i++) {
      const a = path[i];
      const b = path[i + 1];
      if (a.floor_id === b.floor_id) continue;
      const active = Boolean(this.focus?.floor_change && this.focus.start_index === i);
      const arrow = b.floor_level > a.floor_level ? "↑" : "↓";
      out.set(a.node_id, { label: `${arrow} ${this.floorName(b.floor_id)}`, active });
      if (!out.has(b.node_id)) out.set(b.node_id, { label: null, active });
    }
    return out;
  }

  render() {
    const svg = this.svg;
    svg.replaceChildren();
    const floor = this.floors.get(this.floorId);
    if (!floor) return;

    const b = this.bounds(floor.building);
    svg.setAttribute("viewBox", `${b.minX} ${-b.maxY} ${b.maxX - b.minX} ${b.maxY - b.minY}`);
    svg.setAttribute("aria-label", `Floor plan of ${floor.building.name}, ${floor.name}`);
    svg.classList.toggle("locating", this.locateMode);
    draw(svg, "rect", { class: "map-bg", x: b.minX, y: -b.maxY, width: b.maxX - b.minX, height: b.maxY - b.minY });

    const onFloor = (id) => this.nodes.get(id)?.floor_id === this.floorId;
    const corridors = draw(svg, "g", { class: "corridors" });
    const doors = draw(svg, "g", { class: "doors" });
    for (const e of this.edges) {
      if (e.kind !== "walk" || !onFloor(e.a) || !onFloor(e.b)) continue;
      const a = this.nodes.get(e.a);
      const c = this.nodes.get(e.b);
      const layer = a.kind === "room" || c.kind === "room" ? doors : corridors;
      draw(layer, "line", { x1: X(a.x), y1: Y(a.y), x2: X(c.x), y2: Y(c.y) });
    }

    const transfers = this.transfers();
    const rooms = draw(svg, "g", { class: "rooms" });
    const features = draw(svg, "g", { class: "features" });
    for (const n of this.nodes.values()) {
      if (n.floor_id !== this.floorId || n.kind === "hallway") continue;
      if (n.kind === "room") this.drawRoom(rooms, n);
      else this.drawFeature(features, n, transfers.get(n.id));
    }

    if (this.route) this.drawRoute(svg);
    this.drawMarkers(svg);
  }

  drawRoom(parent, n) {
    const room = this.roomsByNode.get(n.id);
    const classes = ["room", `kind-${room?.kind ?? "other"}`];
    if (n.id === this.startNodeId) classes.push("is-start");
    if (n.id === this.destNodeId) classes.push("is-dest");
    const g = draw(parent, "g", {
      class: classes.join(" "),
      tabindex: room && !this.locateMode ? 0 : null,
      role: room ? "button" : null,
      "aria-label": room ? `${room.name}, room ${room.number}. Set as destination.` : null,
      "data-room-id": room?.id,
    });
    if (room) draw(g, "title", {}, `${room.name}: click to go here`);
    draw(g, "rect", { x: X(n.x) - ROOM_W / 2, y: Y(n.y) - ROOM_H / 2, width: ROOM_W, height: ROOM_H, rx: 1 });
    const label = !room ? n.label : room.kind === "restroom" ? "WC" : room.number;
    draw(g, "text", { x: X(n.x), y: Y(n.y), "text-anchor": "middle", "dominant-baseline": "central" }, label);
  }

  drawFeature(parent, n, transfer) {
    const g = draw(parent, "g", { class: `feature ${n.kind}` });
    draw(g, "title", {}, n.label);
    const x = X(n.x);
    const y = Y(n.y);
    if (n.kind === "entrance") {
      draw(g, "rect", { class: "door", x: x - 3, y: y - 0.8, width: 6, height: 1.6, rx: 0.8 });
      draw(g, "text", { x, y: y + 3.6, "text-anchor": "middle" }, "Entrance");
      return;
    }
    if (transfer) {
      draw(g, "rect", {
        class: `ring${transfer.active ? " active" : ""}`,
        x: x - ICON / 2 - 0.9, y: y - ICON / 2 - 0.9, width: ICON + 1.8, height: ICON + 1.8, rx: 1.6,
      });
    }
    draw(g, "rect", { class: "box", x: x - ICON / 2, y: y - ICON / 2, width: ICON, height: ICON, rx: 1 });
    if (n.kind === "stairs") {
      draw(g, "path", { class: "glyph", d: `M${x - 1.8} ${y + 1.6}h1.2v-1.2h1.2v-1.2h1.2v-1.2h0.6` });
    } else if (n.kind === "elevator") {
      draw(g, "path", {
        class: "glyph-fill",
        d: `M${x - 1.3} ${y - 0.5}l1.3 -1.5l1.3 1.5z M${x - 1.3} ${y + 0.5}l1.3 1.5l1.3 -1.5z`,
      });
    }
    const name = n.kind === "stairs" ? "Stairs" : n.kind === "elevator" ? "Elevator" : n.label;
    draw(g, "text", {
      class: transfer?.label ? "transfer-label" : null,
      x, y: y - ICON / 2 - 1.2, "text-anchor": "middle",
    }, transfer?.label ?? name);
  }

  // Stop a line at the edge of a room or stairs/elevator box instead of its
  // center, so it doesn't cover the room number or the icon.
  trimToBoxes(pts) {
    const half = { room: [ROOM_W / 2, ROOM_H / 2], stairs: [ICON / 2, ICON / 2], elevator: [ICON / 2, ICON / 2] };
    const out = pts.map((p) => ({ x: p.x, y: p.y }));
    const trim = (end, next) => {
      const box = half[pts[end].kind];
      if (!box) return;
      const dx = pts[next].x - pts[end].x;
      const dy = pts[next].y - pts[end].y;
      const s = Math.min(dx ? box[0] / Math.abs(dx) : Infinity, dy ? box[1] / Math.abs(dy) : Infinity);
      if (s < 1) out[end] = { x: pts[end].x + dx * s, y: pts[end].y + dy * s };
    };
    if (pts.length > 1) {
      trim(0, 1);
      trim(pts.length - 1, pts.length - 2);
    }
    return out;
  }

  drawRoute(svg) {
    const path = this.route.path;
    const layer = draw(svg, "g", { class: "route" });

    // One line per stretch of the route on this floor.
    let run = [];
    const flush = () => {
      if (run.length > 1) {
        const line = points(this.trimToBoxes(run));
        draw(layer, "polyline", { class: "route-casing", points: line });
        draw(layer, "polyline", { class: "route-line", points: line });
      }
      run = [];
    };
    for (const p of path) {
      if (p.floor_id === this.floorId) run.push(p);
      else flush();
    }
    flush();

    // Highlight the step being looked at.
    const step = this.focus;
    if (step && !step.floor_change && step.end_index > step.start_index) {
      const segment = path.slice(step.start_index, step.end_index + 1);
      if (segment.every((p) => p.floor_id === this.floorId)) {
        draw(layer, "polyline", { class: "route-focus", points: points(this.trimToBoxes(segment)) });
      }
    }
  }

  drawMarkers(svg) {
    const layer = draw(svg, "g", { class: "markers" });

    const dest = this.nodes.get(this.destNodeId);
    if (dest && dest.floor_id === this.floorId) {
      // Pin standing on the top edge of the destination room.
      const x = X(dest.x);
      const tip = Y(dest.y) - ROOM_H / 2 + 0.3;
      draw(layer, "path", {
        class: "pin",
        d: `M${x} ${tip}c-1.3 -1.7 -2.6 -3 -2.6 -4.6a2.6 2.6 0 1 1 5.2 0c0 1.6 -1.3 2.9 -2.6 4.6z`,
      });
      draw(layer, "circle", { class: "pin-dot", cx: x, cy: tip - 4.6, r: 1 });
    }

    if (this.you && this.you.floor_id === this.floorId) {
      // Halo around the estimated position; dot on the walkable point it snapped to.
      draw(layer, "circle", {
        class: "you-accuracy", cx: X(this.you.x), cy: Y(this.you.y), r: ACCURACY_M[this.you.confidence] ?? 6,
      });
      const node = this.nodes.get(this.you.node_id);
      if (node) draw(layer, "circle", { class: "you-dot", cx: X(node.x), cy: Y(node.y), r: 1.6 });
    }

    if (this.actual && this.actual.floor_id === this.floorId) {
      const x = X(this.actual.x);
      const y = Y(this.actual.y);
      draw(layer, "path", { class: "actual", d: `M${x - 1} ${y - 1}l2 2m0 -2l-2 2` });
    }
  }
}
