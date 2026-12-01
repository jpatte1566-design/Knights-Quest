// Feedback while things happen (slide 24: processing times and pop-up warnings):
// a loading bar for slow requests, pop-up messages, and busy buttons.
import { el } from "./dom.js";

let pending = 0;
let showTimer = null;

export function loadingStarted() {
  pending += 1;
  if (pending === 1) {
    // Only show the bar for requests that take a moment, so quick ones don't flicker.
    showTimer = setTimeout(() => {
      document.getElementById("loading-bar").hidden = false;
    }, 250);
  }
}

export function loadingFinished() {
  pending = Math.max(0, pending - 1);
  if (pending === 0) {
    clearTimeout(showTimer);
    document.getElementById("loading-bar").hidden = true;
  }
}

/** Show a pop-up message. tone: "info", "ok", "warn" or "error". */
export function toast(message, { tone = "info", timeout } = {}) {
  const box = document.getElementById("toasts");
  if ([...box.children].some((item) => item.dataset.message === message)) return; // already showing
  const item = el("div", { class: `toast toast-${tone}`, "data-message": message },
    el("span", { class: "toast-text" }, message),
    el("button", { type: "button", class: "toast-close", "aria-label": "Dismiss message", onclick: () => dismiss() }, "×"),
  );
  const dismiss = () => {
    item.classList.add("leaving");
    setTimeout(() => item.remove(), 200);
  };
  box.append(item);
  const ms = timeout ?? (tone === "error" || tone === "warn" ? 8000 : 4000);
  if (ms > 0) setTimeout(dismiss, ms);
}

/** Run a task while a button shows a spinner and can't be pressed twice. */
export async function busy(button, task) {
  if (!button) return task();
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    return await task();
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}
