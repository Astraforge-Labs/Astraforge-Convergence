// SPDX-License-Identifier: AGPL-3.0-only
// Charts. Each one has one axis, can be read with the arrow keys, and stands beside the same numbers as a table or as text.
import {h, table} from "./ui.js";

const NS = "http://www.w3.org/2000/svg",
  W = 420,
  H = 150,
  LEFT = 38,
  BOTTOM = 22,
  TOP = 8;
function s(tag, props, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(props)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}
const UNIT = {share: "%", average: " days"};
export const amount = (measure, value) =>
  value === null ? "No data" : value.toLocaleString([], {maximumFractionDigits: 1}) + (UNIT[measure.kind] || "");
export const short = at =>
  new Date(at + "T00:00:00Z").toLocaleDateString([], {day: "numeric", month: "short", timeZone: "UTC"});
function ceiling(top) {
  if (top <= 4) return 4;
  const step = 10 ** Math.floor(Math.log10(top));
  return [1, 2, 2.5, 4, 5, 10].map(n => n * step).find(n => n >= top && Number.isInteger((n / 4) * 2)) || 10 * step;
}
/** Bars for things that add up, a line for a state or a rate. One colour, because there is one measure. */
export function chart(measure, points) {
  const values = points.map(p => p.value).filter(v => v !== null);
  if (!values.length) return h("p", {class: "muted chart-none"}, "No data in this period.");
  const top = measure.kind === "share" ? 100 : ceiling(Math.max(...values)),
    slot = (W - LEFT) / points.length,
    x = i => LEFT + slot * (i + 0.5),
    y = v => TOP + (H - TOP - BOTTOM) * (1 - v / top);
  const svg = s("svg", {viewBox: `0 0 ${W} ${H}`, class: "chart", "aria-hidden": "true"});
  for (const part of [0, 0.5, 1]) {
    svg.append(
      s("line", {x1: LEFT, x2: W, y1: y(top * part), y2: y(top * part), class: part ? "chart-grid" : "chart-base"}),
    );
    const label = s("text", {x: LEFT - 6, y: y(top * part) + 4, class: "chart-text", "text-anchor": "end"});
    label.textContent = (top * part).toLocaleString([], {notation: "compact"});
    svg.append(label);
  }
  const every = Math.ceil(points.length / 5);
  points.forEach((p, i) => {
    if (i % every === 0 && (i === 0 || W - x(i) > 24)) {
      const label = s("text", {
        x: i ? x(i) : LEFT,
        y: H - 5,
        class: "chart-text",
        "text-anchor": i ? "middle" : "start",
      });
      label.textContent = short(p.at);
      svg.append(label);
    }
  });
  if (measure.kind === "flow") {
    const wide = Math.max(1, Math.min(24, slot - 2));
    points.forEach((p, i) => {
      if (!p.value) return;
      const a = x(i) - wide / 2,
        b = a + wide,
        t = y(p.value),
        r = Math.min(4, wide / 2, y(0) - t);
      svg.append(
        s("path", {
          class: "chart-bar",
          d: `M${a} ${y(0)}V${t + r}Q${a} ${t} ${a + r} ${t}H${b - r}Q${b} ${t} ${b} ${t + r}V${y(0)}Z`,
        }),
      );
    });
  } else {
    let d = "",
      pen = false;
    points.forEach((p, i) => {
      if (p.value === null) {
        pen = false;
        return;
      }
      const alone = !pen && (points[i + 1]?.value ?? null) === null;
      d += `${pen ? "L" : "M"}${x(i)} ${y(p.value)}`;
      pen = true;
      if (alone) svg.append(s("circle", {cx: x(i), cy: y(p.value), r: 4, class: "chart-dot"}));
    });
    svg.append(s("path", {class: "chart-line", d}));
    const end = points.findLastIndex(p => p.value !== null);
    svg.append(s("circle", {cx: x(end), cy: y(points[end].value), r: 4, class: "chart-dot"}));
  }
  const mark = s("line", {y1: TOP, y2: H - BOTTOM, class: "chart-cross", visibility: "hidden"}),
    spot = s("circle", {r: 5, class: "chart-dot", visibility: "hidden"}),
    tip = h("div", {class: "chart-tip", role: "status", hidden: true});
  svg.append(mark, spot);
  let now = -1;
  const show = i => {
    now = Math.max(0, Math.min(points.length - 1, i));
    const p = points[now];
    mark.setAttribute("x1", x(now));
    mark.setAttribute("x2", x(now));
    mark.setAttribute("visibility", "visible");
    if (p.value !== null) {
      spot.setAttribute("cx", x(now));
      spot.setAttribute("cy", y(p.value));
    }
    spot.setAttribute("visibility", p.value === null || measure.kind === "flow" ? "hidden" : "visible");
    tip.hidden = false;
    tip.replaceChildren(h("strong", {}, amount(measure, p.value)), h("span", {}, `from ${short(p.at)}`));
    tip.style.setProperty("--at", `${(x(now) / W) * 100}%`);
    tip.classList.toggle("left", x(now) > W * 0.6);
  };
  const hide = () => {
    tip.hidden = true;
    mark.setAttribute("visibility", "hidden");
    spot.setAttribute("visibility", "hidden");
  };
  return h(
    "div",
    {
      class: "chart-box",
      tabindex: "0",
      role: "group",
      "aria-label": `${measure.name}, ${points.length} values. Use the arrow keys to read them.`,
      onblur: hide,
      onpointerleave: hide,
      onpointermove: e => {
        const box = svg.getBoundingClientRect();
        show(Math.floor((((e.clientX - box.left) / box.width) * W - LEFT) / slot));
      },
      onkeydown: e => {
        const step = {ArrowLeft: -1, ArrowRight: 1}[e.key];
        if (step) {
          e.preventDefault();
          show(now < 0 ? points.length - 1 : now + step);
        }
      },
    },
    svg,
    tip,
  );
}

/** The same numbers as a table. */
export const chartTable = (measure, points) =>
  table(
    ["From", measure.name],
    points.map(p => h("tr", {}, h("td", {}, short(p.at)), h("td", {class: "num"}, amount(measure, p.value)))),
  );

const number = value => value.toLocaleString([], {maximumFractionDigits: 1}),
  DAY = 864e5,
  time = at => Date.parse(at + "T00:00:00Z");
/** Groups with their counts, longest first or in the order that people know. */
export function bars(list, unit) {
  const top = Math.max(1, ...list.map(b => b[1]));
  return h(
    "ul",
    {class: "bars", "aria-label": unit},
    list.map(([name, n]) =>
      h(
        "li",
        {},
        h("span", {class: "bar-name", title: name}, name),
        h(
          "span",
          {class: "bar-track", "aria-hidden": "true"},
          h("span", {class: "bar-fill", vars: {"--part": n / top}}),
        ),
        h("span", {class: "num"}, number(n)),
      ),
    ),
  );
}
const legend = items =>
  h(
    "ul",
    {class: "legend", "aria-hidden": "true"},
    items.map(([name, kind]) => h("li", {"data-line": kind}, name)),
  );
/** Two bars for each sprint: what was planned and what was done. */
export function pairs(list, names) {
  const top = Math.max(1, ...list.flatMap(p => [p.planned, p.done]));
  return h(
    "div",
    {},
    legend([
      [names[0], "quiet"],
      [names[1], "main"],
    ]),
    h(
      "ul",
      {class: "bars pairs"},
      list.map(p =>
        h(
          "li",
          {},
          h("span", {class: "bar-name", title: p.name}, p.name),
          h(
            "span",
            {class: "bar-track", "aria-hidden": "true"},
            h("span", {class: "bar-fill quiet", vars: {"--part": p.planned / top}}),
            h("span", {class: "bar-fill", vars: {"--part": p.done / top}}),
          ),
          h(
            "span",
            {class: "num"},
            h("span", {class: "sr-only"}, "planned "),
            number(p.planned),
            h("span", {class: "sr-only"}, ", done "),
            h("strong", {}, " " + number(p.done)),
          ),
        ),
      ),
    ),
  );
}
/** All work and what is left on each day, the deadline, and where the work ends if it goes on like this. */
export function burndown(b, wide) {
  const W = wide ? 900 : 420,
    H = wide ? 280 : 220,
    first = time(b.days[0]),
    today = time(b.days.at(-1)),
    {likely, late} = b.forecast,
    ends = [today, b.deadline && time(b.deadline), likely && time(likely), late && time(late)].filter(Boolean);
  const last = Math.max(first + DAY, Math.min(Math.max(...ends), today + Math.max(60 * DAY, 2 * (today - first)))),
    top = ceiling(Math.max(...b.all, ...b.left)),
    x = at => LEFT + ((W - LEFT - 12) * (at - first)) / (last - first),
    y = v => TOP + 14 + (H - TOP - 14 - BOTTOM) * (1 - v / top);
  const svg = s("svg", {viewBox: `0 0 ${W} ${H}`, class: "chart", "aria-hidden": "true"}),
    words = (at, high, text, end) => {
      const t = s("text", {x: at, y: high, class: "chart-text", "text-anchor": end});
      t.textContent = text;
      svg.append(t);
    };
  for (const part of [0, 0.5, 1]) {
    svg.append(
      s("line", {x1: LEFT, x2: W, y1: y(top * part), y2: y(top * part), class: part ? "chart-grid" : "chart-base"}),
    );
    words(LEFT - 6, y(top * part) + 4, number(top * part), "end");
  }
  for (const part of wide ? [0, 0.2, 0.4, 0.6, 0.8, 1] : [0, 0.5, 1])
    words(
      x(first + (last - first) * part),
      H - 5,
      short(new Date(first + (last - first) * part).toISOString().slice(0, 10)),
      part ? (part === 1 ? "end" : "middle") : "start",
    );
  const line = (values, kind) =>
    svg.append(
      s("path", {
        class: "chart-line " + kind,
        d: values.map((v, i) => `${i ? "L" : "M"}${x(time(b.days[i])).toFixed(1)} ${y(v).toFixed(1)}`).join(""),
      }),
    );
  line(b.all, "quiet");
  line(b.left, "");
  const now = b.left.at(-1);
  if (late && time(late) <= last)
    svg.append(s("path", {class: "chart-line guess-late", d: `M${x(today)} ${y(now)}L${x(time(late))} ${y(0)}`}));
  if (likely && time(likely) <= last)
    svg.append(s("path", {class: "chart-line guess", d: `M${x(today)} ${y(now)}L${x(time(likely))} ${y(0)}`}));
  svg.append(s("circle", {cx: x(today), cy: y(now), r: 4, class: "chart-dot"}));
  if (b.deadline && time(b.deadline) >= first && time(b.deadline) <= last) {
    const at = x(time(b.deadline));
    svg.append(s("line", {x1: at, x2: at, y1: TOP + 10, y2: y(0), class: "chart-end"}));
    words(at, TOP + 4, "Deadline", at > W - 60 ? "end" : at < LEFT + 60 ? "start" : "middle");
  }
  const mark = s("line", {y1: TOP + 14, y2: y(0), class: "chart-cross", visibility: "hidden"}),
    tip = h("div", {class: "chart-tip", role: "status", hidden: true});
  svg.append(mark);
  let chosen = -1;
  const show = i => {
    chosen = Math.max(0, Math.min(b.days.length - 1, i));
    const at = x(time(b.days[chosen]));
    mark.setAttribute("x1", at);
    mark.setAttribute("x2", at);
    mark.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.replaceChildren(
      h("strong", {}, `${number(b.left[chosen])} left`),
      h("span", {}, `of ${number(b.all[chosen])} on ${short(b.days[chosen])}`),
    );
    tip.style.setProperty("--at", `${(at / W) * 100}%`);
    tip.classList.toggle("left", at > W * 0.6);
  };
  const hide = () => {
    tip.hidden = true;
    mark.setAttribute("visibility", "hidden");
  };
  return h(
    "div",
    {},
    legend([
      ["Left", "main"],
      ["All work", "quiet"],
      ...(likely ? [["If it goes on like this", "guess"]] : []),
      ...(b.deadline ? [["Deadline", "end"]] : []),
    ]),
    h(
      "div",
      {
        class: "chart-box",
        tabindex: "0",
        role: "group",
        "aria-label": `Work left on ${b.days.length} days. Use the arrow keys to read them.`,
        onblur: hide,
        onpointerleave: hide,
        onpointermove: e => {
          const box = svg.getBoundingClientRect(),
            at = first + ((((e.clientX - box.left) / box.width) * W - LEFT) / (W - LEFT - 12)) * (last - first);
          show(b.days.findLastIndex(d => time(d) <= at));
        },
        onkeydown: e => {
          const step = {ArrowLeft: -1, ArrowRight: 1}[e.key];
          if (step) {
            e.preventDefault();
            show(chosen < 0 ? b.days.length - 1 : chosen + step);
          }
        },
      },
      svg,
      tip,
    ),
  );
}
/** Sprints, epics, freezes and releases as bars over the same days. */
export function timeline(b, name) {
  const from = time(b.from),
    whole = time(b.to) - from,
    part = at => Math.max(0, Math.min(1, (time(at) - from) / whole));
  return h(
    "div",
    {class: "timeline"},
    h(
      "div",
      {class: "timeline-head muted small", "aria-hidden": "true"},
      h("span", {}, short(b.from)),
      h("span", {class: "timeline-today", vars: {"--from": part(b.today)}}, "Today"),
      h("span", {}, short(b.to)),
    ),
    h(
      "ul",
      {},
      b.lines.map(x =>
        h(
          "li",
          {},
          h("span", {class: "timeline-name"}, h("span", {class: "muted small"}, x.kind + " "), name(x)),
          h(
            "span",
            {class: "timeline-track", "aria-hidden": "true", vars: {"--today": part(b.today)}},
            h("span", {
              class: "timeline-bar",
              "data-kind": x.kind,
              vars: {"--from": part(x.from), "--long": Math.max(0.008, part(x.to) - part(x.from))},
            }),
          ),
          h(
            "span",
            {class: "small muted timeline-date"},
            x.from === x.to ? short(x.to) : `${short(x.from)} to ${short(x.to)}`,
          ),
        ),
      ),
    ),
  );
}
