// SPDX-License-Identifier: AGPL-3.0-only
// Our own calendar and clock for every date and time field. The field stays a normal one: it can be typed in, and a phone opens its own.
import {h, icon} from "./ui.js";

const DAY = 864e5,
  pad = n => String(n).padStart(2, "0"),
  iso = d => d.toISOString().slice(0, 10),
  utc = text => new Date(text + "T00:00:00Z"),
  add = (d, n) => new Date(d.getTime() + n * DAY);
const named = (d, how) => d.toLocaleDateString([], {timeZone: "UTC", ...how}),
  byTouch = matchMedia("(hover:none) and (pointer:coarse)");
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};
/** The same day n months later, or the last day of a shorter month. */
const months = (d, n) => {
  const last = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n + 1, 0));
  return new Date(Math.min(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, d.getUTCDate()), last));
};
let box = null,
  owner = null,
  closed = {at: 0, owner: null};

const mine = node =>
  node instanceof HTMLInputElement &&
  ["date", "time"].includes(node.type) &&
  !node.disabled &&
  !node.readOnly &&
  !byTouch.matches;
const name = field =>
  field.getAttribute("aria-label") ||
  field.labels?.[0]?.firstChild?.textContent ||
  (field.type === "time" ? "Time" : "Date");
const allowed = (field, value) => !(field.min && value < field.min) && !(field.max && value > field.max);

function set(field, value) {
  if (field.value === value) return;
  field.value = value;
  field.dispatchEvent(new Event("input", {bubbles: true}));
  field.dispatchEvent(new Event("change", {bubbles: true}));
}
function close(back) {
  const field = owner;
  box?.hidePopover();
  if (back) field?.focus();
}
function place() {
  const at = owner.getBoundingClientRect(),
    wide = box.offsetWidth,
    high = box.offsetHeight,
    below = at.bottom + 6 + high <= innerHeight || at.top < high + 6;
  box.style.setProperty("left", Math.max(8, Math.min(at.left, innerWidth - wide - 8)) + "px");
  box.style.setProperty(
    "top",
    Math.max(8, below ? Math.min(at.bottom + 6, innerHeight - high - 8) : at.top - high - 6) + "px",
  );
}
function open(field, byKey) {
  close();
  owner = field;
  box = h("div", {class: "picker", popover: "auto", role: "dialog", "aria-label": name(field)});
  (field.closest("dialog") || document.body).append(box); // a page behind a dialog cannot be used
  const here = box;
  box.addEventListener("toggle", event => {
    if (event.newState === "closed") {
      closed = {at: Date.now(), owner: field};
      here.remove();
      if (box === here) box = owner = null;
    }
  });
  (field.type === "date" ? days : hours)(field, byKey);
  box.showPopover();
  place();
  if (byKey) box.querySelector("[tabindex='0']")?.focus();
}

function days(field, byKey) {
  const now = today(),
    start = field.value || (allowed(field, now) ? now : field.min || field.max);
  let at = utc(start),
    whole = false; // the day that the arrow keys stand on, and whether all months are shown
  const pick = value => {
    set(field, value);
    close(true);
  };
  const step = (symbol, label, work) =>
    h("button", {type: "button", class: "icon-btn", "aria-label": label, onclick: work}, icon(symbol, true));
  const draw = focus => {
    const first = new Date(Date.UTC(at.getUTCFullYear(), at.getUTCMonth(), 1)),
      begin = add(first, -((first.getUTCDay() + 6) % 7)),
      year = at.getUTCFullYear();
    const go = n => {
      at = months(at, whole ? n * 12 : n);
      draw();
    };
    const day = d => {
      const value = iso(d);
      return h(
        "button",
        {
          type: "button",
          role: "gridcell",
          class: "picker-day",
          "data-day": value,
          "data-other": d.getUTCMonth() !== at.getUTCMonth() ? "" : null,
          "data-today": value === now ? "" : null,
          "aria-current": value === now ? "date" : null,
          "aria-selected": String(value === field.value),
          "aria-label": named(d, {dateStyle: "full"}),
          tabindex: value === iso(at) ? "0" : "-1",
          disabled: !allowed(field, value),
          onclick: () => pick(value),
        },
        String(d.getUTCDate()),
      );
    };
    const quick = [
      ["Today", now],
      ["Tomorrow", iso(add(utc(now), 1))],
      ["Next Monday", iso(add(utc(now), (8 - utc(now).getUTCDay()) % 7 || 7))],
    ].filter(([, value]) => allowed(field, value));
    box.replaceChildren(
      h(
        "div",
        {class: "picker-head"},
        h(
          "button",
          {
            type: "button",
            class: "picker-title",
            "aria-expanded": String(whole),
            "aria-label": `${named(first, {month: "long", year: "numeric"})}. ${whole ? "Show the days" : "Choose a month"}`,
            onclick: () => {
              whole = !whole;
              draw();
            },
          },
          whole ? String(year) : named(first, {month: "long", year: "numeric"}),
          icon("chevron-right", true),
        ),
        step("chevron-left", whole ? "The year before" : "The month before", () => go(-1)),
        step("chevron-right", whole ? "The next year" : "The next month", () => go(1)),
      ),
      whole
        ? h(
            "div",
            {class: "picker-months"},
            Array.from({length: 12}, (_, n) =>
              h(
                "button",
                {
                  type: "button",
                  class: "picker-month",
                  "aria-pressed": String(n === at.getUTCMonth()),
                  "data-today": now.slice(0, 7) === `${year}-${pad(n + 1)}` ? "" : null,
                  onclick: () => {
                    at = months(at, n - at.getUTCMonth());
                    whole = false;
                    draw(true);
                  },
                },
                named(new Date(Date.UTC(year, n, 1)), {month: "short"}),
              ),
            ),
          )
        : h(
            "div",
            {
              class: "picker-days",
              role: "grid",
              "aria-label": named(first, {month: "long", year: "numeric"}),
              onkeydown: move,
            },
            h(
              "div",
              {role: "row", class: "picker-row"},
              Array.from({length: 7}, (_, n) =>
                h(
                  "span",
                  {role: "columnheader", class: "picker-week", "aria-label": named(add(begin, n), {weekday: "long"})},
                  named(add(begin, n), {weekday: "narrow"}),
                ),
              ),
            ),
            Array.from({length: 6}, (_, week) =>
              h(
                "div",
                {role: "row", class: "picker-row"},
                Array.from({length: 7}, (_, n) => day(add(begin, week * 7 + n))),
              ),
            ),
          ),
      h(
        "div",
        {class: "picker-foot"},
        quick.map(([label, value]) => h("button", {type: "button", class: "chip", onclick: () => pick(value)}, label)),
        h("span", {class: "grow"}),
        field.value && !field.required
          ? h("button", {type: "button", class: "link-btn small", onclick: () => pick("")}, "Clear")
          : null,
      ),
    );
    if (focus) box.querySelector(".picker-day[tabindex='0']")?.focus();
  };
  const move = event => {
    const week = (at.getUTCDay() + 6) % 7,
      to = {
        ArrowLeft: () => add(at, -1),
        ArrowRight: () => add(at, 1),
        ArrowUp: () => add(at, -7),
        ArrowDown: () => add(at, 7),
        Home: () => add(at, -week),
        End: () => add(at, 6 - week),
        PageUp: () => months(at, event.shiftKey ? -12 : -1),
        PageDown: () => months(at, event.shiftKey ? 12 : 1),
      }[event.key];
    if (!to) return;
    event.preventDefault();
    const next = to();
    if (allowed(field, iso(next))) {
      at = next;
      draw(true);
    }
  };
  draw(byKey);
}

function hours(field) {
  let [hour, minute] = (field.value || "").split(":");
  const half = new Intl.DateTimeFormat([], {hour: "numeric"}).resolvedOptions().hour12,
    label = n => (half ? `${n % 12 || 12} ${n < 12 ? "am" : "pm"}` : pad(n));
  const draw = focus => {
    const one = (value, text, on, work, words) =>
      h(
        "button",
        {
          type: "button",
          class: "picker-time",
          "aria-pressed": String(on),
          "aria-label": words,
          "data-time": value,
          tabindex: on ? "0" : "-1",
          onclick: work,
        },
        text,
      );
    const group = (title, className, items) => {
      if (!items.some(b => b.tabIndex === 0)) items[title === "Hour" ? 9 : 0].tabIndex = 0;
      return h(
        "div",
        {
          role: "group",
          "aria-label": title,
          class: className,
          onkeydown: event => around(event, items, className.includes("picker-hours") ? (half ? 4 : 6) : 4),
        },
        items,
      );
    };
    box.replaceChildren(
      h("p", {class: "picker-label"}, "Hour"),
      group(
        "Hour",
        `picker-hours${half ? " half" : ""}`,
        Array.from({length: 24}, (_, n) =>
          one(
            pad(n),
            label(n),
            pad(n) === hour,
            () => {
              hour = pad(n);
              minute ||= "00";
              set(field, `${hour}:${minute}`);
              draw(`[data-time=":${minute}"]`);
            },
            `${label(n)}${half ? "" : " hours"}`,
          ),
        ),
      ),
      h("p", {class: "picker-label"}, "Minute"),
      group(
        "Minute",
        "picker-minutes",
        Array.from({length: 12}, (_, n) => pad(n * 5)).map(m =>
          one(
            ":" + m,
            ":" + m,
            m === minute,
            () => {
              minute = m;
              hour ||= "09";
              set(field, `${hour}:${minute}`);
              close(true);
            },
            `${m} minutes`,
          ),
        ),
      ),
    );
    if (focus) box.querySelector(focus)?.focus();
  };
  draw();
}
function around(event, items, wide) {
  const n = items.indexOf(document.activeElement),
    to = {ArrowLeft: n - 1, ArrowRight: n + 1, ArrowUp: n - wide, ArrowDown: n + wide, Home: 0, End: items.length - 1}[
      event.key
    ];
  if (to === undefined) return;
  event.preventDefault();
  if (items[to]) {
    items[n].tabIndex = -1;
    items[to].tabIndex = 0;
    items[to].focus();
  }
}

document.addEventListener("click", event => {
  const field = event.target;
  if (!mine(field)) return;
  event.preventDefault(); // the picker of the browser stays closed
  if (closed.owner === field && Date.now() - closed.at < 250) return; // the same click closed it
  open(field);
});
document.addEventListener(
  "keydown",
  event => {
    if (box && event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      return close(true);
    } // only the picker, and not the dialog behind it
    if (
      !mine(event.target) ||
      !(event.key === "F4" || event.key === " " || (event.altKey && event.key === "ArrowDown"))
    )
      return;
    event.preventDefault();
    open(event.target, true);
  },
  true,
);
addEventListener("resize", () => close());
document.addEventListener(
  "scroll",
  event => {
    if (box && !box.contains(event.target)) close();
  },
  true,
);

/** The end moves with the start, so that an event keeps its length. */
export function together(starts, ends) {
  const minutes = text => {
    const [hour, minute] = text.split(":").map(Number);
    return hour * 60 + minute;
  };
  let before = starts.value;
  starts.addEventListener("change", () => {
    if (starts.value && ends.value && before) {
      const long = Math.max(5, minutes(ends.value) - minutes(before)),
        end = Math.min(1439, minutes(starts.value) + long);
      ends.value = `${pad(Math.floor(end / 60))}:${pad(end % 60)}`;
    }
    before = starts.value || before;
  });
}
