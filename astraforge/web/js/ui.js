// SPDX-License-Identifier: AGPL-3.0-only
// Small helpers. Everything is built with DOM methods, never with HTML text.
export const $ = selector => document.querySelector(selector);

export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value") node.value = value;
    else if (key === "vars") for (const [name, text] of Object.entries(value)) node.style.setProperty(name, text);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(3).filter(c => c !== null && c !== undefined && c !== false));
  if (tag === "select" && props?.value !== undefined) node.value = props.value;
  return node;
}

export function icon(name, small) {
  const ns = "http://www.w3.org/2000/svg",
    svg = document.createElementNS(ns, "svg"),
    use = document.createElementNS(ns, "use");
  svg.setAttribute("class", small ? "icon icon-sm" : "icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "/icons.svg#i-" + name);
  svg.append(use);
  return svg;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

let home = "this PC";
/** Where data and work are: this PC, or the server of the organization. */
export const place = () => home;
/** Nobody decides about what they have asked for. On an own computer there is nobody else. */
export const askedMyself = item => item.own && home === "the server";
export function setPlace(edition) {
  home = edition === "server" ? "the server" : "this PC";
}
const allowed = new Set();
export function allow(list) {
  allowed.clear();
  list.forEach(p => allowed.add(p));
}
/** How far the AI may go by itself, from the strictest. The rules are in abilities/rules.py. */
export const FREEDOM = [
  ["look", "Look only", "It finds and explains, and changes nothing."],
  ["ask", "Ask first", "It prepares each change, and you say yes."],
  [
    "normal",
    "Normal",
    "What can be taken back happens at once. What reaches other people or other tools, what cannot be taken back, several deletions and very many changes wait for your yes.",
  ],
  [
    "auto",
    "Autonomous",
    "It works until the request is done, and also changes many things at once. It still asks before it writes to people or to other tools, and before anything that cannot be taken back.",
  ],
];
export const may = permission => allowed.has(permission); // only hides what would be refused; the server decides
let team = recall("team", ""); // the team that this person is looking at, in the server edition
const features = new Set();
export function turnOn(list) {
  features.clear();
  (list || []).forEach(f => features.add(f));
}
export const on = feature => features.has(feature);
export const chosenTeam = () => team;
export const teamHeader = () => (team ? {"AstraForge-Team": team} : {});
export function chooseTeam(id) {
  team = id;
  remember("team", id);
}
let quiet = 0;
/** What a page does by itself, such as reading what is new, does not keep someone signed in who went away. */
export async function quietly(work) {
  quiet++;
  try {
    return await work();
  } finally {
    quiet--;
  }
}
export async function api(method, path, body) {
  const named = quiet ? {...teamHeader(), "AstraForge-Background": "1"} : teamHeader();
  let response;
  try {
    response = await fetch(
      "/api" + path,
      method === "GET"
        ? {headers: named}
        : {method, headers: {"Content-Type": "application/json", ...named}, body: JSON.stringify(body ?? {})},
    );
  } catch {
    throw new ApiError(
      "AstraForge cannot be reached. If it runs on this PC, start it again with Start-Astraforge.cmd.",
      0,
    );
  }
  const data = await response.json().catch(() => ({error: "The reply could not be read."}));
  if (response.status === 401) location.reload(); // the session ended, so the sign-in page takes over
  if (response.status === 409 && data.careful && !body?.sure && (await lookFirst(data)))
    return api(method, path, {...body, sure: true});
  if (!response.ok) throw new ApiError(data.error, response.status);
  if (method !== "GET" && /^\/(models|connections)(\/[^/]+)?$/.test(path)) document.dispatchEvent(new Event("changed"));
  if (method !== "GET" && !path.startsWith("/plans/")) document.dispatchEvent(new Event("touched")); // a change by hand, so a card that offers to undo looks again
  if (data?.waits) setTimeout(() => toast(data.message), 300); // after the page's own message, because nothing was changed yet
  return data;
}
/** Something that looks like a card number and so on is about to leave. The person decides, and can say that it is none. */
export function lookFirst({error, careful}) {
  return new Promise(done => {
    let yes = false;
    const box = dialog(
      "Look at this first",
      [
        h("p", {}, error),
        h(
          "ul",
          {class: "plain-list stack"},
          careful.map(k =>
            h(
              "li",
              {class: "row"},
              h(
                "span",
                {class: "grow"},
                h("strong", {}, k.name[0].toUpperCase() + k.name.slice(1)),
                " ",
                h("span", {class: "mono muted"}, k.shape),
              ),
              button("This is none", async event => {
                await api("POST", "/careful/wrong", {kind: k.kind, shape: k.shape});
                event.target.replaceWith(h("span", {class: "muted small"}, "Reported, without the value"));
              }),
            ),
          ),
        ),
        h("p", {class: "muted small"}, "The letters and digits are not shown here, only the form."),
      ],
      {
        label: "Go on with it",
        busy: "Going on",
        submit: async () => {
          yes = true;
        },
      },
    );
    box.addEventListener("close", () => done(yes));
  });
}
export const get = path => api("GET", path);
export const post = (path, body) => api("POST", path, body);
export const put = (path, body) => api("PUT", path, body);
export const del = path => api("DELETE", path);

/** Waits for a background job. Work that finished at once is returned as it is. */
export async function settle(started) {
  if (!started.job) return started;
  for (let wait = 500; ; wait = Math.min(wait * 1.4, 4000)) {
    await new Promise(done => setTimeout(done, wait));
    const job = await get("/jobs/" + started.job);
    if (job.status === "done") return job.result;
    if (job.status === "waiting" && job.error)
      throw new ApiError(`${job.error} AstraForge tries again in the background.`, 502);
    if (job.status === "dead") throw new ApiError(job.error, 400);
  }
}

let toastTimer;
/** A short message. `undo` puts a link behind it that takes the step back. */
export function toast(text, undo) {
  const box = $("#toast");
  box.replaceChildren(
    text,
    ...(undo
      ? [
          h(
            "button",
            {
              type: "button",
              class: "link-btn",
              onclick: async () => {
                box.hidden = true;
                try {
                  await undo();
                  toast("Taken back");
                } catch (error) {
                  toast(error.message);
                }
              },
            },
            "Undo",
          ),
        ]
      : []),
  );
  box.hidden = false;
  say(text);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(
    () => {
      box.hidden = true;
    },
    undo ? 12000 : 4500,
  );
}
/** Moves something to the bin, and offers to bring it back. */
export async function bin(path, again) {
  const {id} = await del(path);
  await again();
  const here = location.hash;
  toast("Moved to the bin", async () => {
    await post(`/bin/${id}/restore`);
    if (location.hash === here) await again();
    else document.dispatchEvent(new Event("work"));
  });
}
export function say(text) {
  $("#live").textContent = "";
  requestAnimationFrame(() => {
    $("#live").textContent = text;
  });
}

/** Runs an action from a button: disables it, shows failures, and never fires twice. */
export function act(button, work, busyText) {
  return async event => {
    event?.preventDefault();
    if (button.disabled) return;
    const kept = [...button.childNodes];
    button.disabled = true;
    if (busyText) button.replaceChildren(busyText);
    try {
      await work(event);
    } catch (error) {
      toast(error.message);
      if (!(error instanceof ApiError)) console.error(error);
    } finally {
      button.disabled = false;
      if (busyText) button.replaceChildren(...kept);
    }
  };
}

export function button(label, work, {kind = "", symbol, busy, ...props} = {}) {
  const node = h(
    "button",
    {type: "button", class: `btn ${kind ? "btn-" + kind : ""}`, ...props},
    symbol && icon(symbol, true),
    label,
  );
  node.addEventListener("click", act(node, work, busy));
  return node;
}
export function iconButton(symbol, label, work, props = {}) {
  const node = h(
    "button",
    {type: "button", class: "icon-btn", "aria-label": label, title: label, ...props},
    icon(symbol),
  );
  node.addEventListener("click", act(node, work));
  return node;
}

export function field(label, control, help) {
  return h("label", {class: "field"}, label, control, help && h("small", {}, help));
}
export function input(props = {}) {
  return h("input", {class: "input", autocomplete: "off", ...props});
}
export function area(props = {}) {
  return h("textarea", {class: "input", rows: 4, ...props});
}
export function select(options, value, props = {}) {
  return h(
    "select",
    {class: "select", ...props, value},
    options.map(o => {
      const [id, label] = Array.isArray(o) ? o : [o, o];
      return h("option", {value: id, selected: String(id) === String(value)}, label);
    }),
  );
}

export {together} from "./picker.js";
/** A dialog with a form. `submit` may throw: the message is shown and the dialog stays open. */
export function dialog(title, body, {submit, label = "Save", kind = "primary", wide, busy = "Working"} = {}) {
  const error = h("p", {class: "error-text", role: "alert"}),
    opener = document.activeElement;
  const box = h("dialog", {class: wide ? "wide-dialog" : "", "aria-label": title});
  const close = h("button", {type: "button", class: "btn", onclick: () => box.close()}, submit ? "Cancel" : "Close");
  const go = submit && h("button", {class: `btn btn-${kind}`}, label);
  const form = h(
    "form",
    {class: "dialog-body", novalidate: true},
    h("h2", {}, title),
    body,
    error,
    h("div", {class: "dialog-actions"}, close, go),
  );
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!submit || go.disabled) return;
    error.textContent = "";
    go.disabled = true;
    go.textContent = busy;
    try {
      if ((await submit(box)) !== false) box.close();
    } catch (failure) {
      error.textContent = failure.message;
      error.scrollIntoView({block: "nearest"});
    } finally {
      go.disabled = false;
      go.textContent = label;
    }
  });
  box.append(form);
  box.addEventListener("close", () => {
    box.remove();
    if (opener?.isConnected) opener.focus();
  });
  document.body.append(box);
  box.showModal();
  box.querySelector("input:not([type=hidden]),select,textarea")?.focus();
  return box;
}
export function confirmDialog(title, text, label, work) {
  return dialog(title, h("p", {}, text), {submit: work, label, kind: "danger"});
}

/** Shows the exact change and runs it once, only after the person agrees. */
export function approve(ticket, body, label, done) {
  return dialog(
    ticket.summary,
    [body, h("p", {class: "note"}, icon("info", true), h("span", {}, "This works once and expires in 10 minutes."))],
    {
      label,
      wide: true,
      submit: async () => {
        const result = await post(`/approvals/${ticket.id}/confirm`);
        if (result.url) dialog("Done", h("p", {}, result.message + ". ", link(result.url, "Open it")));
        else toast(result.message);
        await done?.(result);
      },
    },
  );
}

export function facts(pairs) {
  return h(
    "dl",
    {class: "facts"},
    pairs
      .filter(p => p[1] !== "" && p[1] !== null && p[1] !== undefined)
      .flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]),
  );
}
export function link(url, text) {
  return /^https?:\/\//.test(url || "")
    ? h("a", {href: url, target: "_blank", rel: "noopener noreferrer"}, text)
    : h("span", {}, text);
}
export function empty(title, text, ...actions) {
  return h(
    "div",
    {class: "empty"},
    h("h2", {}, title),
    h("p", {}, text),
    actions.length ? h("div", {class: "btn-row"}, actions) : null,
  );
}
export function level(value) {
  return h("span", {class: "level", "data-level": value, "aria-hidden": "true"}, h("i"), h("i"), h("i"), h("i"));
}
export const SEVERITY = ["", "Low", "Medium", "High", "Critical"],
  PRIORITY = ["", "Low", "Normal", "High", "Urgent"];
export function levelLabel(value, names = SEVERITY) {
  return h("span", {class: "level-label"}, level(value), names[value]);
}
export function when(seconds) {
  return new Date(seconds * 1000).toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
}
export function table(heads, rows, props = {}) {
  return h(
    "table",
    {class: "grid-table", ...props},
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        heads.map(t => h("th", {scope: "col"}, t)),
      ),
    ),
    h("tbody", {}, rows),
  );
}
export function logo(name, title) {
  return name
    ? h("span", {class: "logo", "aria-hidden": "true", vars: {"--logo": `url("/logos/${name}.svg")`}})
    : h("span", {class: "logo-letter", "aria-hidden": "true"}, title[0]);
}
export function remember(key, value) {
  try {
    localStorage.setItem("astraforge." + key, JSON.stringify(value));
  } catch {
    /* private mode */
  }
}
/** The four sections. An administrator can give them other names in Settings, and every page uses the name from here. */
export const SECTION = {
  orchestrator: "Astra Orchestrator",
  workbench: "Astra Workbench",
  cops: "Astra Cops",
  deploy: "Astra Deploy",
};
let renamed = {};
export function renameSections(names) {
  renamed = names || {};
}
export const section = id => renamed[id] || SECTION[id] || id;
export const shortSection = id => section(id).replace(/^Astra /, "");
export function recall(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem("astraforge." + key)) ?? fallback;
  } catch {
    return fallback;
  }
}

/** Minutes from UTC to the time of this person. */
export const offset = () => -new Date().getTimezoneOffset();
/** The chat beside a page. On a window that is not wide enough for both, it takes the place of the details. */
export function showTalk(parts) {
  const box = $("#talk");
  box.replaceChildren(...[parts].flat().filter(Boolean));
  box.hidden = !parts;
  $("#app").classList.toggle("talking", !!parts);
  if (!parts) $("#app").classList.remove("side-first");
  $("#askBtn")?.setAttribute("aria-pressed", String(!!parts));
}

/** What the address asks a page to show, such as cops/issues?severity=4. A page keeps it there, so it survives a reload, Back and sharing. */
export const asked = () => new URLSearchParams(location.hash.split("?")[1] || "");
const filled = values => {
  const all = new URLSearchParams(
    Object.entries(values)
      .filter(([, v]) => v !== "" && v !== null && v !== undefined && v !== false && v !== 0)
      .map(([k, v]) => [k, v === true ? "1" : v]),
  ).toString();
  return all ? "?" + all : "";
};
export const path = () => location.hash.slice(1).split("?")[0];
export const address = (place, values) => place + filled(values);
/** The same filters at another place, for example when an item of the list is opened. */
export const alongside = place => {
  const query = asked().toString();
  return query ? place + "?" + query : place;
};
/** Says which filter is on, and one button takes it away. `parts` are the words for it. */
export function filterBar(parts, found, clear) {
  const words = parts.filter(Boolean);
  if (!words.length) return null;
  const text = words.join(", ");
  return h(
    "div",
    {class: "filter-on", role: "status"},
    h(
      "div",
      {class: "grow"},
      h("strong", {}, text[0].toUpperCase() + text.slice(1)),
      h("div", {class: "small"}, asked().get("by") === "ai" ? "The AI chose this for your question. " : "", found),
    ),
    button("Show everything", clear),
  );
}
/** A box and a choice of states above a table, both kept in the address. `parts` gets the rows that fit. */
export function askedList(base, all, {words, states, state: stateOf}) {
  let {text = "", state = "", by = ""} = Object.fromEntries(asked());
  if (state && !(states && Object.hasOwn(states, state))) state = "";
  const bar = h("div"),
    search = input({placeholder: "Filter", "aria-label": "Filter", value: text}),
    pick = states
      ? select([["", "Every state"], ...Object.entries(states)], state, {class: "pick", "aria-label": "State"})
      : null,
    box = h("tbody");
  const fits = () =>
    all.filter(
      x =>
        (!state || stateOf(x) === state) &&
        text
          .toLowerCase()
          .split(/\s+/)
          .every(w => words(x).toLowerCase().includes(w)),
    );
  let draw = () => {};
  const fill = () => {
    const shown = fits();
    keepAsked({text, state, by: text || state ? by : ""}, base);
    const line = filterBar(
      [state ? states[state].toLowerCase() : "", text && `with “${text}”`],
      `${shown.length} of ${all.length}`,
      () => {
        text = state = search.value = "";
        if (pick) pick.value = "";
        fill();
      },
    );
    bar.replaceChildren(...(line ? [line] : []));
    box.replaceChildren(...draw(shown));
  };
  search.addEventListener("input", () => {
    text = search.value;
    fill();
  });
  pick?.addEventListener("change", () => {
    state = pick.value;
    fill();
  });
  return {
    bar,
    tools: [h("span", {class: "input-icon"}, icon("search", true), search), pick],
    table: (heads, rows) => {
      draw = rows;
      fill();
      return h(
        "table",
        {class: "grid-table"},
        h(
          "thead",
          {},
          h(
            "tr",
            {},
            heads.map(t => h("th", {scope: "col"}, t)),
          ),
        ),
        box,
      );
    },
  };
}
/** Writes the filters into the address, without a new step for Back. */
export function keepAsked(values, base = "") {
  if (!path().startsWith(base)) return;
  const next = "#" + address(path(), values);
  if (location.hash !== next) history.replaceState(null, "", next);
  document.dispatchEvent(new Event("asked"));
}

/** Fills the three regions of the shell. */
export function layout({list, main, side}) {
  const app = $("#app");
  app.classList.toggle("no-list", !list);
  app.dataset.side = side ? "yes" : "";
  $("#list").replaceChildren(...[list].flat().filter(Boolean));
  $("#main").replaceChildren(...[main].flat().filter(Boolean));
  setSide(side);
  app.classList.remove("list-open");
}
export function setSide(side, open) {
  const app = $("#app");
  $("#side").replaceChildren(...[side].flat().filter(Boolean));
  app.dataset.side = side ? "yes" : "";
  if (open) {
    remember("side", true);
    app.classList.add("side-open", "side-first");
  }
  if (!side) app.classList.remove("side-first");
  if (!side) app.classList.remove("side-open");
  app.classList.toggle("no-side", !side || !recall("side", true));
  syncToggles();
}
/** After someone has picked an item: its details come to the front, unless the item was opened from the chat. */
export function detailsFirst() {
  $("#app").classList.add("side-open");
  if (!$("#talk").contains(document.activeElement)) $("#app").classList.add("side-first");
}
function syncToggles() {
  const app = $("#app"),
    small = matchMedia("(max-width:1240px)").matches;
  document
    .querySelectorAll("[data-side-toggle]")
    .forEach(b =>
      b.setAttribute(
        "aria-pressed",
        String(
          !!app.dataset.side && (small ? app.classList.contains("side-open") : !app.classList.contains("no-side")),
        ),
      ),
    );
}
export function toggleSide() {
  const app = $("#app");
  if (matchMedia("(max-width:1240px)").matches) app.classList.toggle("side-open");
  else if (app.classList.contains("talking") && matchMedia("(max-width:1499px)").matches) {
    app.classList.toggle("side-first");
    app.classList.remove("no-side");
    remember("side", true);
  } else {
    remember("side", app.classList.contains("no-side"));
    app.classList.toggle("no-side");
  }
  syncToggles();
}
export function head(title, note, actions = [], {plain, side, list} = {}) {
  return h(
    "header",
    {class: plain ? "head head-plain" : "head"},
    list &&
      h(
        "button",
        {
          type: "button",
          class: "icon-btn only-small",
          "aria-label": "Show list",
          onclick: () => $("#app").classList.toggle("list-open"),
        },
        icon("panel-left"),
      ),
    h("h1", {class: "truncate"}, title),
    h("span", {class: "muted small truncate grow"}, note || ""),
    actions,
    side &&
      h(
        "button",
        {
          type: "button",
          class: "icon-btn",
          "data-side-toggle": true,
          "aria-pressed": "false",
          "aria-label": "Details panel",
          onclick: toggleSide,
        },
        icon("panel-right"),
      ),
  );
}
export function panel(title, ...body) {
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow truncate"}, title),
      h("button", {type: "button", class: "icon-btn", "aria-label": "Close panel", onclick: toggleSide}, icon("x")),
    ),
    h("div", {class: "scroll", tabindex: "0", "aria-label": title}, h("div", {class: "side-body"}, body)),
  ];
}
export function tabs(label, items, current, choose) {
  const row = h(
    "div",
    {class: "tabs", role: "tablist", "aria-label": label},
    items.map(([id, text]) =>
      h(
        "button",
        {
          type: "button",
          role: "tab",
          "aria-selected": String(id === current),
          tabindex: id === current ? "0" : "-1",
          onclick: () => choose(id),
        },
        text,
      ),
    ),
  );
  row.addEventListener("keydown", event => {
    const step = {ArrowRight: 1, ArrowLeft: -1}[event.key],
      all = [...row.children];
    if (!step) return;
    const next = all[(all.indexOf(document.activeElement) + step + all.length) % all.length];
    next.click();
    requestAnimationFrame(() => document.querySelector('[role="tab"][aria-selected="true"]')?.focus());
  });
  return row;
}
export function scroll(label, ...body) {
  return h("div", {class: "scroll", tabindex: "0", role: "region", "aria-label": label}, body);
}
export function failed(error, retry) {
  return empty("This could not be loaded", error.message, button("Try again", retry));
}
/** The modules of this copy, and their files. Nothing of a module is loaded before someone opens it. */
let modules = [];
const loaded = {};
export function setModules(list) {
  modules = list;
}
export const moduleTabs = place =>
  modules.filter(
    m =>
      m.tab?.place === place &&
      (!m.switch || on(m.switch)) &&
      (!m.tab.permission || may(m.tab.permission)) &&
      (!m.tab.server || home === "the server"),
  );
export const hasModule = id => modules.some(m => m.id === id);
/** The tabs of a page, with those of modules after the tab that they name. */
export function withModules(place, list) {
  const all = [...list];
  for (const {id, tab} of moduleTabs(place)) {
    const before = tab.after.split(",").find(name => all.some(x => x[0] === name)),
      at = all.findIndex(x => x[0] === before);
    all.splice(at < 0 ? all.length : at + 1, 0, [id, tab.label]);
  }
  return all;
}
/** What modules add to a place of the core: "release" for each release in the list, "connection" for the page of a connection. */
/** A way to the conversation about an item, where Astra Talk is on. */
export const talkAbout = (kind, id) =>
  talking && hasModule("talk")
    ? h("a", {class: "btn", href: `#talk/about/${kind}/${id}`}, icon("message-square", true), "Talk about it")
    : null;
let talking = false;
export function setTalking(on) {
  talking = on;
}
export const moduleParts = place =>
  Promise.all(modules.filter(m => m[place]).map(m => loadModule(m.id, {script: m[place]})));
export function loadModule(id, {script, style}) {
  const styled = () =>
    new Promise(done =>
      document.head.append(
        h("link", {rel: "stylesheet", href: `/modules/${id}/${style}`, onload: done, onerror: done}),
      ),
    );
  return (loaded[id + script] ||= (style ? styled() : Promise.resolve())
    .then(() => import(`/modules/${id}/${script}`))
    .catch(error => {
      delete loaded[id + script];
      throw error;
    }));
}
