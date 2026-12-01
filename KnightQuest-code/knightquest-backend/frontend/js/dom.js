// Small DOM helpers. Text always goes in as text nodes (never innerHTML), so a
// room name or a feedback message can't inject markup into the page.

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

const SVG_NS = "http://www.w3.org/2000/svg";
const ICONS = {
  walk: ["M12 20V5", "M6 11l6-6 6 6"],
  turn_left: ["M17 20v-7a4 4 0 0 0-4-4H6", "M10 5 6 9l4 4"],
  turn_right: ["M7 20v-7a4 4 0 0 1 4-4h7", "M14 5l4 4-4 4"],
  stairs: ["M3 20h5v-5h5v-5h5V5h3"],
  elevator: ["M6 3h12v18H6z", "M9.5 10 12 7l2.5 3z", "M9.5 14 12 17l2.5-3z"],
  arrive: ["M12 21s-6-5.6-6-11a6 6 0 1 1 12 0c0 5.4-6 11-6 11z", "M12 12.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4z"],
  shield: ["M12 3 4 6v6c0 5 3.4 8.5 8 10 4.6-1.5 8-5 8-10V6l-8-3z", "M12 8l2.5 7-2.5-1.5L9.5 15 12 8z"],
  scan: ["M4 8V5a1 1 0 0 1 1-1h3", "M16 4h3a1 1 0 0 1 1 1v3", "M20 16v3a1 1 0 0 1-1 1h-3", "M8 20H5a1 1 0 0 1-1-1v-3",
    "M9 9h2v2H9z", "M13 9h2v2h-2z", "M9 13h2v2H9z", "M13 13h2v2h-2z"],
  search: ["M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z", "M20 20l-4.2-4.2"],
  route: ["M6 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4z", "M18 7a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
    "M8 19h7.5a3.5 3.5 0 0 0 0-7h-7a3.5 3.5 0 0 1 0-7H16"],
  calendar: ["M5 5h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z", "M4 10h16", "M9 3v4", "M15 3v4"],
  // Map editor tools
  pointer: ["M6 3l12 7.5-5.5 1.5L10 18 6 3z"],
  room: ["M4 4h16v16H4z", "M10 20v-5h4v5"],
  hallway: ["M3 12h18", "M7 9v6", "M12 9v6", "M17 9v6"],
  entrance: ["M14 4h5v16h-5", "M3 12h11", "M10 8l4 4-4 4"],
  join: ["M6 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z", "M18 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4z", "M7.7 14.9l8.6-5.8"],
  map: ["M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z", "M9 4v14", "M15 6v14"],
  close: ["M6 6l12 12", "M18 6 6 18"],
};

export function icon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  for (const d of ICONS[name] ?? ICONS.walk) {
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

export function debounce(fn, ms) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

export const formatDistance = (meters) => `${Math.round(meters)} m`;

export function formatDuration(seconds) {
  if (seconds < 30) return "under 1 min";
  const halves = Math.round(seconds / 30);
  const whole = Math.floor(halves / 2);
  if (halves % 2 === 0) return `${whole} min`;
  return whole ? `${whole}½ min` : "½ min";
}

export function timeAgo(iso) {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "unknown";
  const seconds = Math.round((Date.now() - then) / 1000);
  if (seconds < 10) return "just now";
  if (seconds < 60) return `${seconds} s ago`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(then).toLocaleDateString();
}
