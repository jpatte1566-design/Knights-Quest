// Help: the first-time tour (slide 26's tutorials). The Help page itself is
// plain HTML in index.html.
import { $, el, icon } from "./dom.js";

const TOUR_KEY = "knightquest-tour-done";
const STEPS = [
  {
    icon: "shield",
    title: "Welcome to KnightQuest",
    text: "Room-to-room directions for the Macon campus, even between floors. Here's how it works.",
  },
  {
    icon: "scan",
    title: "Find where you are",
    text: "Scan the QR code on any room sign with your phone's camera, or type the room you're starting from.",
  },
  {
    icon: "search",
    title: "Choose where you're going",
    text: "Search for a room, or tap one on the map. Tick Accessible route to skip the stairs.",
  },
  {
    icon: "route",
    title: "Follow the steps",
    text: "Tap Start, then Next step. The map highlights each step and switches floors for you.",
  },
  {
    icon: "calendar",
    title: "Never be late",
    text: "Add your classes under Schedule, and your next class is always one tap from directions.",
  },
];

let step = 0;

export function initHelp() {
  $("#replay-tour").addEventListener("click", openTour);
  $("#tour-skip").addEventListener("click", () => $("#tour").close());
  $("#tour-back").addEventListener("click", () => go(step - 1));
  $("#tour-next").addEventListener("click", () => (step === STEPS.length - 1 ? $("#tour").close() : go(step + 1)));
}

/** Show the tour the first time someone uses KnightQuest on this device. It can be replayed from Help. */
export function maybeShowTour() {
  try {
    if (localStorage.getItem(TOUR_KEY) === "1") return;
    localStorage.setItem(TOUR_KEY, "1");
  } catch {
    // storage blocked: the tour just shows again next time
  }
  openTour();
}

export function openTour() {
  go(0);
  if (!$("#tour").open) $("#tour").showModal();
  $("#tour-next").focus();
}

function go(index) {
  step = Math.max(0, Math.min(STEPS.length - 1, index));
  const current = STEPS[step];
  $("#tour-art").replaceChildren(icon(current.icon));
  $("#tour-title").textContent = current.title;
  $("#tour-text").textContent = current.text;
  $("#tour-dots").replaceChildren(...STEPS.map((_, i) => el("span", { class: i === step ? "dot active" : "dot" })));
  $("#tour-back").hidden = step === 0;
  $("#tour-next").textContent = step === STEPS.length - 1 ? "Get started" : "Next";
  $("#tour-progress").textContent = `Step ${step + 1} of ${STEPS.length}`;
}
