// Admin view: Knights Tag health (slide 42) and the feedback inbox (slide 24).
import * as api from "./api.js";
import { $, $$, el, timeAgo } from "./dom.js";
import { toast } from "./ui.js";

const REFRESH_MS = 15000;
const STATUS = {
  online: { label: "Online", tone: "ok" },
  offline: { label: "Offline", tone: "bad" },
  never_seen: { label: "Never seen", tone: "off" },
  disabled: { label: "Disabled", tone: "off" },
};
const CATEGORY = {
  wrong_directions: { label: "Wrong directions", tone: "warn" },
  bug: { label: "Bug", tone: "bad" },
  question: { label: "Question", tone: "info" },
  suggestion: { label: "Suggestion", tone: "ok" },
};

let timer = null;
let feedbackStatus = "open";

export function initAdmin() {
  $("#refresh-admin").addEventListener("click", refresh);
  $("#problems-only").addEventListener("change", loadTags);
  for (const button of $$("#fb-filter button")) {
    button.addEventListener("click", () => {
      feedbackStatus = button.dataset.status;
      for (const b of $$("#fb-filter button")) b.setAttribute("aria-pressed", String(b === button));
      loadFeedback();
    });
  }
}

export function showAdmin() {
  refresh();
  clearInterval(timer);
  timer = setInterval(() => {
    if (!document.hidden) refresh();
  }, REFRESH_MS);
}

export function hideAdmin() {
  clearInterval(timer);
  timer = null;
}

function refresh() {
  loadTags();
  loadFeedback();
}

function setAdminStatus(text) {
  const status = $("#admin-status");
  status.textContent = text;
  status.hidden = !text;
}

/* ---------- Tags ---------- */

async function loadTags() {
  try {
    const tags = await api.adminTags();
    const count = (test) => tags.filter(test).length;
    $("#tag-stats").replaceChildren(
      stat(count((t) => t.status === "online"), "online", "ok"),
      stat(count((t) => t.status === "offline"), "offline", "bad"),
      stat(count((t) => t.status === "never_seen"), "never seen", "off"),
      stat(count((t) => t.low_battery), "low battery", "warn"),
      stat(count((t) => t.status === "disabled"), "disabled", "off"),
    );
    const problemsOnly = $("#problems-only").checked;
    const shown = problemsOnly ? tags.filter((t) => t.status !== "online" || t.low_battery) : tags;
    $("#tag-rows").replaceChildren(...shown.map(tagRow));
    if (!shown.length) {
      $("#tag-rows").append(el("tr", {}, el("td", { colspan: 8, class: "empty" }, "No problems: every tag is reporting in.")));
    }
    $("#tags-updated").textContent = `Last updated ${new Date().toLocaleTimeString()}.`;
    setAdminStatus("");
  } catch (err) {
    setAdminStatus(err.message);
  }
}

function stat(number, label, tone) {
  return el("div", { class: `stat tone-${tone}` }, el("strong", {}, String(number)), el("span", {}, label));
}

function tagRow(tag) {
  const status = STATUS[tag.status] ?? { label: tag.status, tone: "off" };
  const disabled = tag.status === "disabled";
  return el("tr", {},
    el("td", {}, el("code", {}, tag.hardware_id)),
    el("td", {}, tag.location, el("small", {}, `Floor ${tag.floor_level}`)),
    el("td", {}, el("span", { class: `badge tone-${status.tone}` }, status.label)),
    el("td", { class: tag.low_battery ? "warn-text" : null }, tag.battery_percent == null ? "–" : `${tag.battery_percent}%`),
    el("td", {}, tag.last_seen ? timeAgo(tag.last_seen) : "–"),
    el("td", {}, tag.last_rssi == null ? "–" : `${tag.last_rssi} dBm`),
    el("td", {}, tag.last_access_point ?? "–"),
    el("td", {},
      el("button", {
        type: "button",
        class: "secondary small",
        title: disabled ? "Trust this tag again" : "Stop trusting this tag (e.g. suspected tampering)",
        onclick: async (e) => {
          e.currentTarget.disabled = true;
          try {
            await api.setTagEnabled(tag.hardware_id, disabled);
            toast(disabled ? `${tag.hardware_id} is trusted again.` : `${tag.hardware_id} is disabled. The server won't trust it.`,
              { tone: "ok" });
          } catch (err) {
            setAdminStatus(err.message);
          }
          loadTags();
        },
      }, disabled ? "Enable" : "Disable"),
    ),
  );
}

/* ---------- Feedback ---------- */

async function loadFeedback() {
  try {
    const items = await api.adminFeedback(feedbackStatus);
    const list = $("#feedback-list");
    list.replaceChildren(...items.map(feedbackItem));
    if (!items.length) {
      list.append(el("li", { class: "empty" }, feedbackStatus === "open" ? "No open feedback." : "Nothing resolved yet."));
    }
  } catch (err) {
    setAdminStatus(err.message);
  }
}

function feedbackItem(item) {
  const category = CATEGORY[item.category] ?? { label: item.category, tone: "info" };
  return el("li", { class: "fb-item" },
    el("div", { class: "fb-meta" },
      el("span", { class: `badge tone-${category.tone}` }, category.label),
      el("time", { datetime: item.created_at, title: new Date(item.created_at).toLocaleString() }, timeAgo(item.created_at)),
    ),
    el("p", {}, item.message),
    item.status === "open"
      ? el("button", {
          type: "button",
          class: "secondary small",
          onclick: async (e) => {
            e.currentTarget.disabled = true;
            try {
              await api.resolveFeedback(item.id);
              toast("Marked as resolved.", { tone: "ok" });
            } catch (err) {
              setAdminStatus(err.message);
            }
            loadFeedback();
          },
        }, "Mark resolved")
      : null,
  );
}
