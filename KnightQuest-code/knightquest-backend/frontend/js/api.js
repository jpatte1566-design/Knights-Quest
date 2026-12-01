// Talks to the KnightQuest API. Every call goes through api() so the login
// token, JSON, error messages and the loading bar are handled in one place.
import { loadingFinished, loadingStarted, toast } from "./ui.js";

const TOKEN_KEY = "knightquest-token";

// localStorage (not sessionStorage) so a new tab stays logged in: scanning a
// room sign's QR code with the iPhone camera opens the app in a new Safari tab.
let token = null;
try {
  token = localStorage.getItem(TOKEN_KEY);
} catch {
  // Storage can be blocked (private mode, strict settings); keep the token in memory only.
}

let onUnauthorized = () => {};

export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}

export function setToken(value) {
  token = value;
  try {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // memory only
  }
}

export const hasToken = () => Boolean(token);

export class ApiError extends Error {
  constructor(status, message, body = null) {
    super(message);
    this.status = status;
    this.body = body; // the server's whole reply, e.g. { password_required: true } from login
  }
}

function messageFrom(body, status) {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail.map((d) => String(d.msg).replace(/^Value error, /, "")).join("; ");
  }
  return `Something went wrong (error ${status}).`;
}

async function api(path, { method = "GET", query, body } = {}) {
  let url = path;
  if (query) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
    }
    const qs = params.toString();
    if (qs) url += `?${qs}`;
  }
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  loadingStarted();
  try {
    let response;
    try {
      response = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch {
      toast("Can't reach the KnightQuest server. Check your Wi-Fi connection.", { tone: "error" });
      throw new ApiError(0, "Can't reach the KnightQuest server. Is it running?");
    }
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      if (response.status === 401 && token) {
        setToken(null);
        onUnauthorized();
      }
      throw new ApiError(response.status, messageFrom(data, response.status), data);
    }
    return data;
  } finally {
    loadingFinished();
  }
}

// Diagram step 1.0: login
// password is only sent once the server has asked for one (admins on a shared link).
export const login = (username, password) => api("/auth/login", { method: "POST", body: { username, password } });
export const me = () => api("/auth/me");

// Steps 2.0 - 5.0: campus, map, room search
export const institutions = () => api("/institutions");
export const campusMap = (campusId) => api(`/campuses/${campusId}/map`);
export const searchRooms = (q) => api("/search", { query: { q } });

// Steps 6.0 - 7.0: locate and route
export const locate = (readings) => api("/locate", { method: "POST", body: { readings } });
export const locateBySign = (code) => api("/locate/sign", { method: "POST", body: { code } });
export const findRoutes = (request) => api("/routes", { method: "POST", body: request });

// Dev only: which tags a phone standing at (x, y) would hear.
export const simulateScan = (floorId, x, y) =>
  api("/dev/simulate-scan", { method: "POST", body: { floor_id: floorId, x, y } });

// Class schedule (slide 26's calendar)
export const mySchedule = () => api("/me/schedule");
export const addClass = (entry) => api("/me/schedule", { method: "POST", body: entry });
export const updateClass = (id, entry) => api(`/me/schedule/${id}`, { method: "PUT", body: entry });
export const deleteClass = (id) => api(`/me/schedule/${id}`, { method: "DELETE" });

// Feedback and admin
export const sendFeedback = (category, message) => api("/feedback", { method: "POST", body: { category, message } });
export const adminTags = () => api("/admin/tags");
export const setTagEnabled = (hardwareId, enabled) =>
  api(`/admin/tags/${encodeURIComponent(hardwareId)}/enabled`, { method: "POST", query: { enabled } });
export const adminFeedback = (status) => api("/admin/feedback", { query: { status } });
export const resolveFeedback = (id) => api(`/admin/feedback/${id}/resolve`, { method: "POST" });

// Admin map editor: buildings, floors, places (nodes) and walkways (edges)
export const editorMap = (campusId) => api(`/admin/campuses/${campusId}/map`);
export const addBuilding = (campusId, building) =>
  api(`/admin/campuses/${campusId}/buildings`, { method: "POST", body: building });
export const updateBuilding = (id, changes) => api(`/admin/buildings/${id}`, { method: "PATCH", body: changes });
export const deleteBuilding = (id) => api(`/admin/buildings/${id}`, { method: "DELETE" });
export const addFloor = (buildingId, floor) => api(`/admin/buildings/${buildingId}/floors`, { method: "POST", body: floor });
export const updateFloor = (id, changes) => api(`/admin/floors/${id}`, { method: "PATCH", body: changes });
export const deleteFloor = (id) => api(`/admin/floors/${id}`, { method: "DELETE" });
export const addPlace = (place) => api("/admin/nodes", { method: "POST", body: place });
export const updatePlace = (id, changes) => api(`/admin/nodes/${id}`, { method: "PATCH", body: changes });
export const deletePlace = (id) => api(`/admin/nodes/${id}`, { method: "DELETE" });
export const addTag = (nodeId, hardwareId) =>
  api(`/admin/nodes/${nodeId}/tag`, { method: "POST", body: { hardware_id: hardwareId || null } });
export const removeTag = (nodeId) => api(`/admin/nodes/${nodeId}/tag`, { method: "DELETE" });
export const addWalkway = (aId, bId) => api("/admin/edges", { method: "POST", body: { a_id: aId, b_id: bId } });
export const updateWalkway = (id, changes) => api(`/admin/edges/${id}`, { method: "PATCH", body: changes });
export const deleteWalkway = (id) => api(`/admin/edges/${id}`, { method: "DELETE" });
export const splitWalkway = (id, x, y) => api(`/admin/edges/${id}/split`, { method: "POST", body: { x, y } });
