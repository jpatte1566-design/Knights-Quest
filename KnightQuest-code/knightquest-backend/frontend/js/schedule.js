// My schedule: the calendar from slide 26. Students add their classes, see
// what's next, and get directions to the room in one tap. The server only
// ever shows a schedule to its owner.
import * as api from "./api.js";
import { $, $$, el } from "./dom.js";
import { busy, toast } from "./ui.js";

const DAY_NAMES = [null, "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

let classes = [];
let rooms = [];
let editing = null; // the class being edited, or null when adding one
let handlers = { directions: () => {}, changed: () => {} };

/* ---------------- Times ---------------- */

export const isoDay = (date) => ((date.getDay() + 6) % 7) + 1; // Monday = 1 ... Sunday = 7

function minutesOf(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

export function clock(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  return new Date(2000, 0, 1, h, m).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** The class happening now, or else the next one to start, looking up to a week ahead. */
export function nextClass(list, now = new Date()) {
  const today = isoDay(now);
  const nowMinutes = now.getHours() * 60 + now.getMinutes();
  let best = null;
  for (const entry of list) {
    const start = minutesOf(entry.start_time);
    const end = minutesOf(entry.end_time);
    for (const day of entry.days) {
      let daysAhead = (day - today + 7) % 7;
      if (daysAhead === 0 && nowMinutes >= end) daysAhead = 7; // already over today
      const inProgress = daysAhead === 0 && nowMinutes >= start;
      const order = daysAhead * 1440 + start;
      if (!best || order < best.order) best = { entry, daysAhead, inProgress, order };
    }
  }
  return best;
}

export function describeWhen(next, now = new Date()) {
  const { entry, daysAhead, inProgress } = next;
  if (inProgress) return `Happening now, until ${clock(entry.end_time)}`;
  const start = clock(entry.start_time);
  if (daysAhead === 0) {
    const minutesLeft = minutesOf(entry.start_time) - (now.getHours() * 60 + now.getMinutes());
    return minutesLeft <= 60 ? `Starts in ${minutesLeft} min, at ${start}` : `Today at ${start}`;
  }
  if (daysAhead === 1) return `Tomorrow at ${start}`;
  const day = DAY_NAMES[((isoDay(now) - 1 + daysAhead) % 7) + 1];
  return daysAhead === 7 ? `Next ${day} at ${start}` : `${day} at ${start}`;
}

/* ---------------- Loading and showing ---------------- */

export function initSchedule(callbacks) {
  handlers = { ...handlers, ...callbacks };
  $("#add-class").addEventListener("click", () => openEditor(null));
  $("#empty-add-class").addEventListener("click", () => openEditor(null));
  $("#class-form").addEventListener("submit", saveClass);
  $("#class-cancel").addEventListener("click", () => $("#class-dialog").close());
  $("#class-delete").addEventListener("click", deleteClass);
}

export function setRooms(list) {
  rooms = list;
  fillRoomPicker();
}

export async function loadSchedule() {
  try {
    classes = await api.mySchedule();
  } catch (err) {
    classes = [];
    toast(`Couldn't load your schedule: ${err.message}`, { tone: "error" });
  }
  render();
}

export function clearSchedule() {
  classes = [];
  render();
}

export const getClasses = () => classes;

function render() {
  const empty = classes.length === 0;
  $("#schedule-empty").hidden = !empty;
  const week = $("#schedule-week");
  week.hidden = empty;
  const usedDays = new Set(classes.flatMap((c) => c.days));
  const days = [1, 2, 3, 4, 5].concat([6, 7].filter((d) => usedDays.has(d)));
  const today = isoDay(new Date());
  week.replaceChildren(...days.map((day) => {
    const list = classes
      .filter((c) => c.days.includes(day))
      .sort((a, b) => a.start_time.localeCompare(b.start_time));
    return el("section", { class: day === today ? "day today" : "day", "aria-label": DAY_NAMES[day] },
      el("h2", {}, DAY_NAMES[day], day === today ? el("span", { class: "badge tone-info" }, "Today") : null),
      list.length
        ? el("ul", { class: "class-list" }, ...list.map(classCard))
        : el("p", { class: "no-class" }, "No classes"),
    );
  }));
  handlers.changed();
}

function classCard(entry) {
  return el("li", { class: "class-card" },
    el("p", { class: "class-time" }, `${clock(entry.start_time)} – ${clock(entry.end_time)}`),
    el("p", { class: "class-course" }, entry.course),
    entry.title ? el("p", { class: "class-title" }, entry.title) : null,
    el("p", { class: "class-room" }, `Room ${entry.room.number} · Floor ${entry.room.floor_level}`),
    el("div", { class: "class-actions" },
      el("button", { type: "button", class: "secondary small", onclick: () => handlers.directions(entry.room) }, "Directions"),
      el("button", {
        type: "button", class: "link", "aria-label": `Edit ${entry.course}`, onclick: () => openEditor(entry),
      }, "Edit"),
    ),
  );
}

/* ---------------- Adding and editing ---------------- */

function fillRoomPicker() {
  const sorted = [...rooms].sort((a, b) => a.building.localeCompare(b.building)
    || a.floor_level - b.floor_level
    || a.number.localeCompare(b.number, undefined, { numeric: true }));
  const groups = new Map();
  for (const room of sorted) {
    const label = `${room.building} · Floor ${room.floor_level}`;
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label).push(room);
  }
  $("#class-room").replaceChildren(
    el("option", { value: "" }, "Choose a room"),
    ...[...groups].map(([label, list]) =>
      el("optgroup", { label }, ...list.map((room) => el("option", { value: room.id }, `${room.number} · ${room.name}`)))),
  );
}

function openEditor(entry) {
  editing = entry;
  $("#class-dialog-title").textContent = entry ? `Edit ${entry.course}` : "Add a class";
  $("#class-course").value = entry?.course ?? "";
  $("#class-title").value = entry?.title ?? "";
  $("#class-room").value = entry ? String(entry.room.id) : "";
  for (const box of $$("#class-days input")) box.checked = Boolean(entry?.days.includes(Number(box.value)));
  $("#class-start").value = entry?.start_time ?? "";
  $("#class-end").value = entry?.end_time ?? "";
  $("#class-delete").hidden = !entry;
  $("#class-form-error").textContent = "";
  showErrors({});
  $("#class-dialog").showModal();
  $("#class-course").focus();
}

function readForm() {
  return {
    course: $("#class-course").value.trim(),
    title: $("#class-title").value.trim(),
    room_id: Number($("#class-room").value) || null,
    days: $$("#class-days input").filter((box) => box.checked).map((box) => Number(box.value)),
    start_time: $("#class-start").value,
    end_time: $("#class-end").value,
  };
}

// Check each part on its own, so the user sees exactly which part needs fixing (slide 24).
function validate(form) {
  const errors = {};
  if (!form.course) errors.course = "Enter the course, like CHEM 1211.";
  if (!form.room_id) errors.room = "Choose the room.";
  if (!form.days.length) errors.days = "Pick at least one day.";
  if (!form.start_time || !form.end_time) errors.time = "Enter when the class starts and ends.";
  else if (form.end_time <= form.start_time) errors.time = "The class has to end after it starts.";
  return errors;
}

function showErrors(errors) {
  $("#class-course-error").textContent = errors.course ?? "";
  $("#class-room-error").textContent = errors.room ?? "";
  $("#class-days-error").textContent = errors.days ?? "";
  $("#class-time-error").textContent = errors.time ?? "";
  const mark = (selector, bad) => {
    if (bad) $(selector).setAttribute("aria-invalid", "true");
    else $(selector).removeAttribute("aria-invalid");
  };
  mark("#class-course", errors.course);
  mark("#class-room", errors.room);
  mark("#class-start", errors.time);
  mark("#class-end", errors.time);
  $("#class-days").classList.toggle("invalid", Boolean(errors.days));
}

async function saveClass(e) {
  e.preventDefault();
  const form = readForm();
  const errors = validate(form);
  showErrors(errors);
  const firstBad = Object.keys(errors)[0];
  if (firstBad) {
    ({ course: $("#class-course"), room: $("#class-room"), days: $("#class-days input"), time: $("#class-start") })[firstBad].focus();
    return;
  }
  $("#class-form-error").textContent = "";
  try {
    await busy($("#class-save"), () => (editing ? api.updateClass(editing.id, form) : api.addClass(form)));
    $("#class-dialog").close();
    toast(editing ? `Saved ${form.course}.` : `Added ${form.course} to your schedule.`, { tone: "ok" });
    await loadSchedule();
  } catch (err) {
    $("#class-form-error").textContent = err.message;
  }
}

async function deleteClass() {
  if (!editing || !confirm(`Remove ${editing.course} from your schedule?`)) return;
  try {
    await busy($("#class-delete"), () => api.deleteClass(editing.id));
    $("#class-dialog").close();
    toast(`Removed ${editing.course}.`, { tone: "ok" });
    await loadSchedule();
  } catch (err) {
    $("#class-form-error").textContent = err.message;
  }
}
