// KnightQuest web app: home page and login, room search, locating, routes and
// step-by-step directions, the class schedule, help, and the admin pages.
import * as api from "./api.js";
import { $, $$, el, icon, debounce, formatDistance, formatDuration } from "./dom.js";
import { FloorMap } from "./map.js";
import { initAdmin, showAdmin, hideAdmin } from "./admin.js";
import { initEditor, showEditor, hideEditor } from "./editor.js";
import { initHelp, maybeShowTour } from "./help.js";
import { initSchedule, setRooms, loadSchedule, clearSchedule, getClasses, nextClass, describeWhen } from "./schedule.js";
import { busy, toast } from "./ui.js";

const state = {
  user: null,
  campus: null,     // everything from /campuses/{id}/map
  map: null,        // FloorMap
  from: null,       // { kind: "room", room } or { kind: "here", loc, heard }
  to: null,         // { kind: "room", room }
  routes: [],
  routeIndex: 0,
  stepIndex: null,  // null until the user starts stepping through the directions
  routeRequest: 0,  // lets us ignore answers to out-of-date route requests
  pendingSign: null, // code from a scanned room sign, used once the user is logged in
  nextClassRoom: null,
  nextClassTimer: null,
  editedCampus: null, // the map as an admin left it in the map editor, used once they leave it
};

/* ---------------- Views ---------------- */

const VIEWS = ["login", "navigate", "schedule", "help", "admin", "editor"];

function show(view) {
  for (const name of VIEWS) $(`#view-${name}`).hidden = name !== view;
  const section = view === "editor" ? "admin" : view; // the map editor is part of Admin
  for (const tab of $$(".tab")) tab.setAttribute("aria-current", tab.dataset.view === section ? "page" : "false");
  for (const link of $$("[data-goto]")) link.setAttribute("aria-current", link.dataset.goto === view ? "page" : "false");
  $("main").scrollTop = 0;
  if (view === "admin") showAdmin();
  else hideAdmin();
  if (view === "editor" && state.campus) {
    showEditor(state.campus.campus.id);
  } else {
    hideEditor();
    if (state.editedCampus) applyEditedCampus();
  }
}

function setStatus(text, tone = "info") {
  const status = $("#nav-status");
  status.textContent = text;
  status.dataset.tone = tone;
  status.hidden = !text;
}

/* ---------------- Login (diagram step 1.0) ---------------- */

async function login(username, button) {
  const error = $("#login-error");
  error.textContent = "";
  if (!username) {
    error.textContent = "Enter your school username.";
    $("#username").focus();
    return;
  }
  // The password box only shows once the server has asked for one (admins on a shared link).
  const password = $("#password-field").hidden ? undefined : $("#password").value;
  try {
    await busy(button, async () => {
      const result = await api.login(username, password);
      api.setToken(result.access_token);
      hidePassword();
      await enterApp();
    });
  } catch (err) {
    error.textContent = err.message;
    if (err.body?.password_required) askForPassword(username);
  }
}

function askForPassword(username) {
  $("#username").value = username; // a demo-account button fills in the name too
  $("#password-field").hidden = false;
  $("#password").value = "";
  $("#password").focus();
}

function hidePassword() {
  $("#password").value = "";
  $("#password-field").hidden = true;
}

async function enterApp() {
  state.user = await api.me();
  $("#user-name").textContent = state.user.display_name;
  $("#user-role").textContent = state.user.role;
  $("#user-box").hidden = false;
  $("#tabs").hidden = false;
  $("#tab-admin").hidden = state.user.role !== "admin";
  if (!state.campus) await loadCampus();
  setRooms(state.campus.rooms);
  await loadSchedule();
  clearInterval(state.nextClassTimer);
  state.nextClassTimer = setInterval(renderNextClass, 30000);
  show("navigate");
  if (state.pendingSign) await checkInAtSign(state.pendingSign);
  maybeShowTour();
}

function logout(message = "") {
  api.setToken(null);
  state.user = null;
  state.pendingSign = null;
  clearInterval(state.nextClassTimer);
  clearSchedule();
  resetTrip();
  $("#user-box").hidden = true;
  $("#tabs").hidden = true;
  $("#login-error").textContent = message;
  $("#login-note").hidden = true;
  hidePassword();
  show("login");
}

/* ---------------- Room sign QR codes ---------------- */

// A room sign's QR code opens /app/#tag=<code>. Take the code and tidy the address
// bar, so reloading the page doesn't send an old code again.
function takeSignCode() {
  const code = new URLSearchParams(location.hash.slice(1)).get("tag");
  if (!code) return null;
  history.replaceState(null, "", location.pathname + location.search);
  return /^[0-9a-f]{16}$/i.test(code) ? code.toLowerCase() : null;
}

async function checkInAtSign(code) {
  state.pendingSign = null;
  setStatus("");
  try {
    const loc = await api.locateBySign(code);
    if (state.map) state.map.actual = null;
    setEndpoint("from", { kind: "here", loc, via: "sign" });
  } catch (err) {
    setStatus(err.message, "error");
  }
}

function onSignScanned(code) {
  if (!code) return;
  if (state.user) {
    show("navigate");
    checkInAtSign(code);
  } else {
    state.pendingSign = code;
    $("#login-note").hidden = false;
  }
}

/* ---------------- Campus map (steps 2.0 - 4.0) ---------------- */

async function loadCampus() {
  const institutions = await api.institutions();
  const campusId = institutions[0]?.campuses[0]?.id;
  if (campusId === undefined) throw new Error("No campus has been set up yet.");
  state.campus = await api.campusMap(campusId);
  state.map = new FloorMap($("#map"), state.campus, {
    onRoomClick: (roomId) => {
      const room = state.campus.rooms.find((r) => r.id === roomId);
      if (room) setEndpoint("to", { kind: "room", room });
    },
    onMapClick: locateAt,
  });
  drawMap();
}

// An admin changed the map in the editor: use the new one everywhere.
function applyEditedCampus() {
  const campus = state.editedCampus;
  state.editedCampus = null;
  state.campus = campus;
  state.map?.setCampus(campus);
  setRooms(campus.rooms);
  // A chosen room may have been renamed or deleted.
  for (const which of ["from", "to"]) {
    const endpoint = state[which];
    if (endpoint?.kind === "room") {
      const room = campus.rooms.find((r) => r.id === endpoint.room.id);
      state[which] = room ? { kind: "room", room } : null;
    } else if (endpoint?.kind === "here" && !campus.nodes.some((n) => n.id === endpoint.loc.node_id)) {
      state[which] = null;
    }
    syncEndpoint(which);
  }
  if (state.user) loadSchedule(); // class cards show room numbers
  updateRoute();
}

function drawMap() {
  const map = state.map;
  if (!map) return;
  const floor = map.floors.get(map.floorId);
  const route = state.routes[state.routeIndex];
  const routeFloors = new Set(route ? route.path.map((p) => p.floor_id) : []);
  renderBuildingPicker(floor);
  $("#floor-switch").replaceChildren(
    ...(floor ? floor.building.floors : []).map((f) =>
      el("button", {
        type: "button",
        class: routeFloors.has(f.id) ? "on-route" : null,
        "aria-pressed": String(f.id === map.floorId),
        onclick: () => {
          map.floorId = f.id;
          drawMap();
        },
      }, f.name, routeFloors.has(f.id) ? el("span", { class: "sr-only" }, " (on your route)") : null),
    ),
  );
  map.render();
}

// Once the campus has more than one building with places on it, let people switch between them.
function renderBuildingPicker(floor) {
  const box = $("#building-name");
  const buildings = state.campus.buildings.filter((b) =>
    b.floors.some((f) => state.campus.nodes.some((n) => n.floor_id === f.id)));
  if (!floor || buildings.length < 2) {
    box.replaceChildren(floor ? floor.building.name : "");
    return;
  }
  const picker = el("select", {
    class: "input building-picker",
    "aria-label": "Building",
    onchange: (e) => {
      const building = state.campus.buildings.find((b) => b.id === Number(e.target.value));
      if (!building?.floors.length) return;
      state.map.floorId = building.floors[0].id;
      drawMap();
    },
  }, ...buildings.map((b) => el("option", { value: b.id }, b.name)));
  picker.value = String(floor.building.id);
  box.replaceChildren(picker);
}

/* ---------------- Next class (from the schedule) ---------------- */

function renderNextClass() {
  const next = state.user ? nextClass(getClasses()) : null;
  $("#next-class").hidden = !next;
  state.nextClassRoom = next ? next.entry.room : null;
  if (!next) return;
  const { entry } = next;
  $("#next-class-when").textContent = describeWhen(next);
  $("#next-class-course").textContent = entry.title ? `${entry.course} · ${entry.title}` : entry.course;
  $("#next-class-room").textContent = `Room ${entry.room.number} · ${entry.room.building}, Floor ${entry.room.floor_level}`;
}

function directionsTo(room) {
  if (!room) return;
  show("navigate");
  setEndpoint("to", { kind: "room", room });
}

/* ---------------- Start and destination (step 5.0) ---------------- */

function endpointText(endpoint) {
  if (!endpoint) return "";
  if (endpoint.kind === "here") return "Your location";
  return `${endpoint.room.number} · ${endpoint.room.name}`;
}

// Longer wording for feedback messages.
function describeEndpoint(endpoint) {
  if (!endpoint) return "?";
  if (endpoint.kind === "here") return `my location (near ${endpoint.loc.label})`;
  return `room ${endpoint.room.number} (${endpoint.room.name})`;
}

// Make the input, clear button and details match state[which].
function syncEndpoint(which, { keepText = false } = {}) {
  const endpoint = state[which];
  const input = $(`#${which}-input`);
  if (!keepText) input.value = endpointText(endpoint);
  $(`[data-clear="${which}"]`).hidden = !input.value;
  if (which === "from") {
    const detail = $("#from-detail");
    const here = endpoint?.kind === "here";
    detail.hidden = !here;
    if (here) {
      const { heard, loc } = endpoint;
      detail.textContent = endpoint.via === "sign"
        ? `You're at ${loc.label}: you scanned its sign.`
        : `Near ${loc.label}. Your phone heard ${heard} tag${heard === 1 ? "" : "s"}; ` +
          `the strongest ${loc.tags_used} put you here with ${loc.confidence} confidence.`;
    }
    $("#swap-btn").disabled = here;
  }
}

function setEndpoint(which, endpoint) {
  state[which] = endpoint;
  syncEndpoint(which);
  const nodeId = endpoint?.kind === "room" ? endpoint.room.node_id : endpoint?.loc.node_id;
  if (nodeId !== undefined) state.map?.showNode(nodeId);
  updateRoute();
}

function swapEndpoints() {
  if (state.from?.kind === "here") return;
  [state.from, state.to] = [state.to, state.from];
  syncEndpoint("from");
  syncEndpoint("to");
  updateRoute();
}

function resetTrip() {
  state.from = null;
  state.to = null;
  syncEndpoint("from");
  syncEndpoint("to");
  stopLocating();
  setStatus("");
  updateRoute();
}

// Search-as-you-type box for picking a room.
function setupRoomSearch(which) {
  const input = $(`#${which}-input`);
  const list = $(`#${which}-list`);
  let items = [];
  let active = -1;
  let request = 0;
  let pickFirst = false;  // Enter was pressed before results arrived

  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  };

  const choose = (room) => {
    close();
    pickFirst = false;
    setEndpoint(which, { kind: "room", room });
  };

  const renderList = () => {
    list.replaceChildren(...items.map((room, i) =>
      el("li", {
        id: `${which}-option-${i}`,
        role: "option",
        "aria-selected": String(i === active),
        onmousedown: (e) => {
          e.preventDefault();  // keep focus in the input
          choose(room);
        },
      },
        el("strong", {}, room.number),
        el("span", {}, room.name),
        el("small", {}, `${room.building} · Floor ${room.floor_level}`),
      ),
    ));
    if (!items.length) list.append(el("li", { class: "none" }, "No matching rooms"));
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    if (active >= 0) input.setAttribute("aria-activedescendant", `${which}-option-${active}`);
    else input.removeAttribute("aria-activedescendant");
  };

  const search = debounce(async () => {
    const query = input.value.trim();
    const mine = ++request;
    if (!query) {
      close();
      return;
    }
    try {
      const rooms = await api.searchRooms(query);
      if (mine !== request) return;
      items = rooms;
      active = rooms.length ? 0 : -1;
      if (pickFirst && rooms.length) choose(rooms[0]);
      else renderList();
    } catch (err) {
      setStatus(err.message, "error");
    }
  }, 180);

  input.addEventListener("input", () => {
    pickFirst = false;
    if (state[which]) {
      // Typing over a chosen room un-chooses it.
      state[which] = null;
      syncEndpoint(which, { keepText: true });
      updateRoute();
    } else {
      syncEndpoint(which, { keepText: true });
    }
    search();
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (list.hidden || !items.length) return;
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      renderList();
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (!list.hidden && items[active]) choose(items[active]);
      else if (input.value.trim() && !state[which]) {
        pickFirst = true;
        search();
      }
    } else if (e.key === "Escape") {
      close();
    }
  });

  input.addEventListener("focus", () => {
    if (input.value.trim() && !state[which]) search();
  });
  input.addEventListener("blur", close);

  $(`[data-clear="${which}"]`).addEventListener("click", () => {
    request++;
    close();
    setEndpoint(which, null);
    input.focus();
  });
}

/* ---------------- Locate me (step 6.0) ---------------- */

function startLocating() {
  if (!state.map) return;
  state.map.locateMode = true;
  $("#locate-banner").hidden = false;
  $("#locate-btn").setAttribute("aria-pressed", "true");
  drawMap();
}

function stopLocating() {
  if (!state.map) return;
  state.map.locateMode = false;
  $("#locate-banner").hidden = true;
  $("#locate-btn").setAttribute("aria-pressed", "false");
  drawMap();
}

// The user clicked where they're "standing". Ask the server what a phone there
// would hear, then locate from those readings exactly like the phone app would.
async function locateAt({ x, y, floorId }) {
  stopLocating();
  setStatus("");
  try {
    const scan = await api.simulateScan(floorId, x, y);
    if (!scan.readings.length) {
      setStatus("No Knights Tags are in range there. Try a spot inside the building.", "error");
      return;
    }
    const loc = await api.locate(scan.readings);
    state.map.actual = { x, y, floor_id: floorId };
    setEndpoint("from", { kind: "here", loc, heard: scan.readings.length });
  } catch (err) {
    const devModeOff = err.status === 404 && err.message === "Not Found";
    setStatus(devModeOff ? "Location simulation is turned off on this server (KQ_DEV_MODE=0)." : err.message, "error");
  }
}

/* ---------------- Routes and directions (steps 7.0, 9.0) ---------------- */

async function updateRoute() {
  const request = ++state.routeRequest;
  state.routes = [];
  state.routeIndex = 0;
  state.stepIndex = null;
  setStatus("");

  if (state.from && state.to) {
    const body = { to_room_id: state.to.room.id, accessible_only: $("#accessible").checked };
    if (state.from.kind === "room") body.from_room_id = state.from.room.id;
    else body.from_node_id = state.from.loc.node_id;
    try {
      const result = await api.findRoutes(body);
      if (request !== state.routeRequest) return;
      state.routes = result.routes;
      state.map?.showNode(result.routes[0].path[0].node_id);
    } catch (err) {
      if (request !== state.routeRequest) return;
      setStatus(err.message, "error");
    }
  }
  renderTrip();
}

function selectRoute(index) {
  const route = state.routes[index];
  if (!route) return;
  state.routeIndex = index;
  state.stepIndex = null;
  state.map.showNode(route.path[0].node_id);
  renderTrip();
}

function focusStep(index) {
  const route = state.routes[state.routeIndex];
  const step = route?.steps[index];
  if (!step) return;
  state.stepIndex = index;
  state.map.showNode(route.path[step.start_index].node_id);
  renderTrip();
  $("#steps").children[index]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function renderTrip() {
  const route = state.routes[state.routeIndex];
  const map = state.map;
  if (map) {
    map.route = route ?? null;
    map.focus = route && state.stepIndex !== null ? route.steps[state.stepIndex] : null;
    map.startNodeId = state.from?.kind === "room" ? state.from.room.node_id : null;
    map.destNodeId = state.to ? state.to.room.node_id : null;
    map.you = state.from?.kind === "here" ? state.from.loc : null;
    if (state.from?.kind !== "here") map.actual = null;
  }
  renderHint();
  renderRouteOptions();
  renderSteps();
  drawMap();
}

function renderHint() {
  let text = "";
  if (!state.from && !state.to) text = "Choose where you're starting and where you're going. You can also click a room on the map to make it your destination.";
  else if (!state.from) text = "Now choose where you're starting, or use Locate me.";
  else if (!state.to) text = "Now choose a destination: search above, or click a room on the map.";
  const hint = $("#trip-hint");
  hint.textContent = text;
  hint.hidden = !text;
}

function routeVia(route) {
  if (route.steps.some((s) => s.maneuver === "stairs")) return "uses stairs";
  if (route.steps.some((s) => s.maneuver === "elevator")) return "uses elevator";
  return "same floor";
}

function renderRouteOptions() {
  $("#route-options").replaceChildren(...state.routes.map((route, i) =>
    el("button", {
      type: "button",
      class: "route-card",
      "aria-pressed": String(i === state.routeIndex),
      onclick: () => selectRoute(i),
    },
      el("span", { class: "route-title" }, i === 0 ? "Fastest route" : `Option ${i + 1}`),
      el("span", { class: "route-time" }, formatDuration(route.estimated_seconds)),
      el("span", { class: "route-meta" }, `${formatDistance(route.distance_m)} · ${routeVia(route)}`),
    ),
  ));
}

function stepDetails(step) {
  if (step.maneuver === "arrive") return `Floor ${step.floor_level}`;
  if (step.floor_change) return `Floor ${step.floor_level} to Floor ${step.to_floor_level}`;
  return `${formatDistance(step.distance_m)} · Floor ${step.floor_level}`;
}

function renderSteps() {
  const route = state.routes[state.routeIndex];
  $("#steps-head").hidden = !route;
  $("#report-route").hidden = !route;
  if (!route) {
    $("#steps").replaceChildren();
    return;
  }
  $("#steps").replaceChildren(...route.steps.map((step, i) =>
    el("li", {},
      el("button", {
        type: "button",
        class: "step",
        "aria-current": i === state.stepIndex ? "step" : null,
        onclick: () => focusStep(i),
      },
        el("span", { class: `maneuver m-${step.maneuver}` }, icon(step.maneuver)),
        el("span", { class: "step-body" },
          el("span", { class: "step-text" }, step.instruction),
          el("small", {}, stepDetails(step)),
        ),
      ),
    ),
  ));
  const last = route.steps.length - 1;
  $("#prev-step").disabled = state.stepIndex === null || state.stepIndex === 0;
  $("#next-step").disabled = state.stepIndex === last;
  $("#next-step").textContent = state.stepIndex === null ? "Start" : "Next step";
}

/* ---------------- Feedback ---------------- */

function reportRoute() {
  const accessible = $("#accessible").checked ? " (accessible route)" : "";
  $("#fb-category").value = "wrong_directions";
  $("#fb-message").value = `Directions from ${describeEndpoint(state.from)} to ${describeEndpoint(state.to)}${accessible}: `;
  $("#fb-result").textContent = "";
  show("help");
  $("#contact").scrollIntoView({ block: "start" });
  const message = $("#fb-message");
  message.focus({ preventScroll: true });
  message.setSelectionRange(message.value.length, message.value.length);
}

async function submitFeedback(e) {
  e.preventDefault();
  const result = $("#fb-result");
  const message = $("#fb-message").value.trim();
  if (!message) {
    result.textContent = "Please write a message first.";
    result.dataset.tone = "error";
    return;
  }
  result.textContent = "";
  try {
    const sent = await busy($("#feedback-form button[type=submit]"),
      () => api.sendFeedback($("#fb-category").value, message));
    $("#fb-message").value = "";
    toast(`Thanks! Your message (#${sent.id}) is on its way to the KnightQuest team.`, { tone: "ok" });
  } catch (err) {
    result.textContent = err.message;
    result.dataset.tone = "error";
  }
}

/* ---------------- Start up ---------------- */

function wireEvents() {
  $("#login-form").addEventListener("submit", (e) => {
    e.preventDefault();
    login($("#username").value.trim(), $("#login-submit"));
  });
  for (const chip of $$("[data-user]")) chip.addEventListener("click", () => login(chip.dataset.user, chip));
  $("#username").addEventListener("input", hidePassword); // a different name may not need one
  $("#logout").addEventListener("click", () => logout());
  for (const tab of $$(".tab")) tab.addEventListener("click", () => show(tab.dataset.view));
  for (const link of $$("[data-goto]")) link.addEventListener("click", () => show(link.dataset.goto));

  setupRoomSearch("from");
  setupRoomSearch("to");
  $("#swap-btn").addEventListener("click", swapEndpoints);
  $("#accessible").addEventListener("change", updateRoute);
  $("#locate-btn").addEventListener("click", () => (state.map?.locateMode ? stopLocating() : startLocating()));
  $("#locate-cancel").addEventListener("click", stopLocating);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.map?.locateMode) stopLocating();
  });

  $("#prev-step").addEventListener("click", () => {
    if (state.stepIndex > 0) focusStep(state.stepIndex - 1);
  });
  $("#next-step").addEventListener("click", () => focusStep(state.stepIndex === null ? 0 : state.stepIndex + 1));
  $("#report-route").addEventListener("click", reportRoute);
  $("#feedback-form").addEventListener("submit", submitFeedback);
  $("#next-class-go").addEventListener("click", () => directionsTo(state.nextClassRoom));

  // Pop-up warnings when the connection drops (slide 24).
  window.addEventListener("offline", () =>
    toast("You're offline. KnightQuest needs a connection to find you and plan routes.", { tone: "warn" }));
  window.addEventListener("online", () => toast("You're back online.", { tone: "ok" }));

  initAdmin();
  initEditor({ changed: (campus) => { state.editedCampus = campus; } });
  initHelp();
  initSchedule({ directions: directionsTo, changed: renderNextClass });
}

async function boot() {
  api.setUnauthorizedHandler(() => logout("Your session ended. Please log in again."));
  wireEvents();
  renderHint();
  state.pendingSign = takeSignCode();
  window.addEventListener("hashchange", () => onSignScanned(takeSignCode()));
  if (api.hasToken()) {
    try {
      await enterApp();
      return;
    } catch {
      api.setToken(null);
    }
  }
  $("#login-note").hidden = !state.pendingSign;
  show("login");
}

boot();
