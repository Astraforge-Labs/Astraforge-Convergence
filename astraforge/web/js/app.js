// SPDX-License-Identifier: AGPL-3.0-only
import {
  $,
  allow,
  button,
  chooseTeam,
  chosenTeam,
  dialog,
  empty,
  failed,
  get,
  h,
  hasModule,
  head,
  icon,
  layout,
  loadModule,
  may,
  on,
  path,
  post,
  quietly,
  recall,
  remember,
  scroll,
  SECTION,
  section,
  select,
  setModules,
  setPlace,
  setTalking,
  shortSection,
  toast,
  turnOn,
  when,
} from "./ui.js";
import * as home from "./home.js";
import * as chat from "./chat.js";
import * as files from "./files.js";
import * as made from "./made.js";
import * as orchestrator from "./orchestrator.js";
import * as workbench from "./workbench.js";
import * as cops from "./cops.js";
import * as deploy from "./deploy.js";
import * as applications from "./applications.js";
import * as connections from "./connections.js";
import * as models from "./models.js";
import * as teams from "./teams.js";
import * as settings from "./settings.js";
import * as waiting from "./waiting.js";

const SECTIONS = [
  ["home", "Home", "house", {open: id => (may("model.use") ? chat.open(id) : home.open())}, "app.use"],
  ["files", "My files", "folder", files, "app.use"],
  ["made", "Documents", "file-text", made, "app.use"],
  ["orchestrator", "Orchestrator", "kanban", orchestrator, "work.read"],
  ["workbench", "Workbench", "code-xml", workbench, "code.read"],
  ["cops", "Cops", "shield-check", cops, "scan.read"],
  ["deploy", "Deploy", "rocket", deploy, "pipeline.read"],
  ["applications", "Applications", "layers", applications, "application.read"],
  ["connections", "Connections", "plug", connections, "connection.read"],
  ["models", "Models", "box", models, "model.read"],
  ["teams", "Teams", "users", teams, "team.read"],
  [
    "waiting",
    "Second person",
    "users",
    waiting,
    [
      "team.manage",
      "org.manage",
      "org.roles",
      "org.signin",
      "risk.approve",
      "release.manage",
      "release.approve",
      "case.manage",
      "app.ai",
      "app.system",
    ], // who may agree to something, and who asks for it
  ],
  ["admin", "Administration", "shield-check", settings.administration, [...settings.ORGANIZATION, "history.read"]],
  ["settings", "Settings", "settings", settings, "app.use"],
];
const PLACES = [
  ["Home", "Go to", "home", "house"],
  ["Feedback", "Settings", "settings/feedback", "message-square"],
  ["Issues", "cops", "cops/issues", "shield-alert"],
  ["Exceptions", "cops", "cops/exceptions", "clock"],
  ["Changes to review", "deploy", "deploy/changes", "git-compare"],
  ["Releases", "deploy", "deploy/releases", "rocket"],
  ["Tests", "orchestrator", "orchestrator//tests", "list-checks"],
  ["New conversation", "Home", "home", "square-pen"],
  ["Plan", "orchestrator", "orchestrator//plan", "list-checks"],
  ["Board", "orchestrator", "orchestrator//board", "kanban"],
  ["Files", "workbench", "workbench", "code-xml"],
  ["Findings", "cops", "cops/findings", "shield-alert"],
  ["Compare branches", "cops", "cops/compare", "git-compare"],
  ["Pipelines", "deploy", "deploy/pipelines", "workflow"],
  ["Infrastructure", "deploy", "deploy/infrastructure", "cloud-cog"],
  ["Policies", "deploy", "deploy/policies", "scroll-text"],
  ["Runs", "deploy", "deploy/runs", "rocket"],
  ["My files", "Go to", "files", "folder"],
  ["Applications", "Go to", "applications", "layers"],
  ["Connections", "Go to", "connections", "plug"],
  ["Models", "Go to", "models", "box"],
  ["Teams", "Go to", "teams", "users"],
  ["Second person", "Go to", "waiting", "users"],
  ["Settings", "Go to", "settings", "settings"],
  ["Administration", "Go to", "admin", "shield-check"],
  ["History", "Go to", "settings/history", "history"],
];

/** Pages of modules. Their script and style are loaded when someone opens them. */
function addPages(modules) {
  for (const {id, page, switch: feature} of modules.filter(m => m.page)) {
    const at = SECTIONS.findIndex(s => s[0] === page.after);
    SECTIONS.splice(at < 0 ? SECTIONS.length - 1 : at + 1, 0, [
      id,
      page.label,
      page.icon,
      {open: async (...parts) => (await loadModule(id, page)).open(...parts)},
      page.permission.split(" "),
      feature,
      page.server,
    ]);
    PLACES.push([page.label, "Go to", id, page.icon]);
    (GROUPS.find(g => g[0] === page.group) || GROUPS[4])[3].push([id, page.label, id]);
  }
}
/** The groups of the wide menu: what people do, and the places for it. A page of a module stands in the group that it names, or in the last one. */
const GROUPS = [
  [
    "orchestrator",
    "orchestrator",
    "kanban",
    [
      ["orchestrator", "Board", "orchestrator//board"],
      ["orchestrator", "Sprints", "orchestrator//plan"],
      ["orchestrator", "Tests", "orchestrator//tests"],
    ],
  ],
  [
    "workbench",
    "workbench",
    "code-xml",
    [
      ["workbench", "Code", "workbench"],
      ["applications", "Applications", "applications"],
    ],
  ],
  [
    "cops",
    "cops",
    "shield-check",
    [
      ["cops", "Issues", "cops/issues"],
      ["cops", "Findings", "cops/findings"],
      ["cops", "Compare branches", "cops/compare"],
      ["cops", "Exceptions", "cops/exceptions"],
    ],
  ],
  [
    "deploy",
    "deploy",
    "rocket",
    [
      ["deploy", "Releases", "deploy/releases"],
      ["deploy", "Changes", "deploy/changes"],
      ["deploy", "Pipelines", "deploy/pipelines"],
      ["deploy", "Infrastructure", "deploy/infrastructure"],
      ["deploy", "Runs", "deploy/runs"],
    ],
  ],
  ["insights", "Insights", "chart", [["made", "Documents and views", "made"]]],
  [
    "setup",
    "Set up",
    "plug",
    [
      ["connections", "Connections", "connections"],
      ["models", "AI models", "models"],
      ["teams", "Teams and people", "teams"],
      ["waiting", "Second person", "waiting"],
    ],
  ],
];
let talks = false;
const LESS = new Set([
  "mailbox",
  "models",
  "orchestrator//plan",
  "orchestrator//tests",
  "cops/findings",
  "cops/compare",
  "deploy/pipelines",
  "deploy/infrastructure",
  "deploy/runs",
  "calendar",
  "patching",
  "goals",
]);
let open = [],
  shared = false,
  pinned = [],
  bell;
const FIRST = ["home", "orchestrator", "calendar", "files", "talk"]; // what people open most, where only one row has room
const roomy = matchMedia("(min-width:1241px)");
/** The menu: groups that open and close, or only the icons. On a smaller window always one row of places. */
function rail() {
  open = SECTIONS.filter(
    s =>
      [s[4]].flat().some(may) &&
      (shared || (!["teams", "waiting", "admin"].includes(s[0]) && !s[6])) &&
      (!s[5] || on(s[5])),
  );
  const wide = roomy.matches && recall("menu", "wide") !== "icons",
    kept = new Set(recall("menuOpen", [])),
    here = id => open.some(s => s[0] === id);
  $("#app").classList.toggle("menu-wide", wide);
  $("#app").classList.toggle("menu-icons", roomy.matches && !wide);
  const one = ([id, label, symbol]) =>
    h(
      "button",
      {
        type: "button",
        class: id === "admin" || (id === "settings" && !open.some(s => s[0] === "admin")) ? "end" : "",
        "data-id": id,
        title: roomy.matches && !wide ? section(SECTION[id] ? id : label) : null,
        onclick: () => {
          location.hash = id;
        },
      },
      icon(symbol),
      h("span", {}, SECTION[id] ? shortSection(id) : label),
    );
  const size = roomy.matches
    ? h(
        "button",
        {
          type: "button",
          class: "rail-size",
          "aria-expanded": String(wide),
          "aria-label": wide ? "Show only icons" : "Show the whole menu",
          title: wide ? "Show only icons" : "Show the whole menu",
          onclick: () => {
            remember("menu", wide ? "icons" : "wide");
            last = "";
            rail();
            mark();
            $(".rail-size").focus();
          },
        },
        icon("panel-left"),
      )
    : null;
  if (!wide) {
    const order = s => (FIRST.includes(s[0]) ? FIRST.indexOf(s[0]) : FIRST.length);
    const shown = roomy.matches ? open : [...open].sort((a, b) => order(a) - order(b));
    return $("#rail").replaceChildren(...shown.map(one), ...(size ? [size] : []));
  }
  const link = ([, label, to]) => h("a", {href: "#" + to, "data-to": to, hidden: to === "talk" && !talks}, label); // Astra Talk is there for whoever uses it
  const watches = shared && may("evidence.export") && !may("work.edit") && !may("code.read"); // an auditor needs what was decided, not the tools. The pages stay open to them
  const group = ([id, label, symbol, places]) => {
    const shown = [...places, ...(id === "insights" ? pinned : [])].filter(
      p => here(p[0]) && !(watches && LESS.has(p[2])),
    );
    if (!shown.length) return null;
    const list = h("div", {class: "rail-list", id: "menu-" + id, hidden: !kept.has(id)}, shown.map(link));
    const top = h(
      "button",
      {
        type: "button",
        class: "rail-top",
        "aria-expanded": String(kept.has(id)),
        "aria-controls": "menu-" + id,
        onclick: () => {
          unfold(top, list.hidden);
          remember("menuOpen", [...recall("menuOpen", []).filter(x => x !== id), ...(list.hidden ? [] : [id])]);
        },
      },
      icon(symbol),
      h("span", {class: "grow"}, section(label)),
      icon("chevron-right", true),
    );
    return h("div", {class: "rail-group"}, top, list);
  };
  const foot = open.filter(s => ["admin", "settings"].includes(s[0]));
  $("#rail").replaceChildren(
    ...[
      h(
        "div",
        {class: "rail-items"},
        [one(open[0]), ...open.filter(s => s[0] === "files").map(one), ...GROUPS.map(group)].filter(Boolean),
      ),
      h(
        "div",
        {class: "end rail-foot"},
        foot.map(s => one(s.slice(0, 3))),
        size,
      ),
    ].filter(Boolean),
  );
}
/** Documents and views that this person has pinned stand in the menu. */
async function pins() {
  pinned = (await get("/made")).own
    .filter(m => m.pinned)
    .slice(0, 12)
    .map(m => ["made", m.title, "made/" + m.id]);
  last = "";
  rail();
  mark();
  await talk();
}
document.addEventListener("pins", () => pins().catch(() => {}));
function unfold(top, open) {
  top.setAttribute("aria-expanded", String(open));
  document.getElementById(top.getAttribute("aria-controls")).hidden = !open;
}
let last = "";
/** Marks where the person is: the exact place when the address names it, and its group in any case. */
function mark() {
  const parts = path().split("/"),
    at = parts[0] === "chat" || !open.some(s => s[0] === parts[0]) ? "home" : parts[0],
    tab = parts[at === "orchestrator" ? 2 : 1];
  const links = [...document.querySelectorAll("#rail a")],
    same = links.filter(a => a.dataset.to.split("/")[0] === at),
    exact =
      same.find(a => a.dataset.to.split("/")[at === "orchestrator" ? 2 : 1] === (tab === "ticket" ? "board" : tab)) ||
      (same.length === 1 ? same[0] : null);
  document
    .querySelectorAll("#rail [data-id]")
    .forEach(b => (b.dataset.id === at ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  links.forEach(a => (a === exact ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  document.querySelectorAll(".rail-group").forEach(g => {
    const inside = same.some(a => g.contains(a));
    g.classList.toggle("here", inside);
    const top = g.querySelector(".rail-top");
    if (last !== at) unfold(top, inside || recall("menuOpen", []).includes(top.getAttribute("aria-controls").slice(5)));
  }); // the group in use opens by itself, and closes again unless someone opened it
  if (links.length) last = at;
}
roomy.addEventListener("change", () => {
  last = "";
  rail();
  mark();
});
/** For a link to a page that this person may not open, or that this edition does not have. */
function noEntry([id, label]) {
  const name = SECTION[id] ? section(id) : label;
  return layout({
    main: [
      head(name, ""),
      scroll(
        name,
        shared
          ? empty(
              "You have no access to this page",
              "Your role does not include it. If you need it for your work, ask an administrator for a role that does.",
            )
          : empty("This page is not here", "It belongs to the server edition, or it is turned off."),
      ),
    ],
  });
}
let turn = 0;
async function route() {
  let parts;
  try {
    parts = path().split("/").map(decodeURIComponent);
  } catch {
    parts = [];
  }
  const mine = ++turn;
  if (parts[0] === "open") return follow(parts[1], parts[2], mine);
  const [name, ...rest] = parts,
    id = name === "chat" ? "home" : name,
    closed = !open.some(s => s[0] === id) && SECTIONS.find(s => s[0] === id),
    section = open.find(s => s[0] === id) || open[0];
  if (!section)
    return layout({
      main: [
        head("No access yet", ""),
        scroll("No access yet", empty("You have no role yet", "Ask an administrator to give you a role in your team.")),
      ],
    });
  mark();
  fresh.hidden = true;
  $("#app").classList.remove("side-first");
  $("#askBtn").hidden = !may("model.use") || section[0] === "home";
  if (section[0] === "home") chat.closeSide(true);
  document.querySelectorAll("dialog:not(.palette)").forEach(d => d.close());
  if (closed) return noEntry(closed);
  const known = section[0] === id; // an address that leads nowhere opens the first page, without the rest of the address
  if (section[0] === "home" && known && rest[0]) remember("conversation", rest[0]);
  try {
    await section[3].open(...(known ? rest : []));
    if (mine === turn && section[0] !== "home") chat.follow().catch(() => {});
    await status();
  } catch (error) {
    if (mine === turn) layout({main: [head(section[1], ""), scroll(section[1], failed(error, route))]});
  }
}
/** Opens a link to one item. The server says where it is, and only to someone who may see it now. */
async function follow(kind, id, mine) {
  try {
    const found = await get(`/open/${encodeURIComponent(kind || "-")}/${encodeURIComponent(id || "-")}`);
    if (mine !== turn) return;
    if (chosenTeam() && chosenTeam() !== found.team) chooseTeam("");
    location.replace("#" + found.place);
  } catch (error) {
    if (mine === turn)
      layout({
        main: [
          head("Not found", "", [], {plain: true}),
          scroll(
            "Not found",
            empty(
              "This cannot be opened",
              error.message,
              button("Go back", () => history.back()),
            ),
          ),
        ],
      });
  }
}
async function status() {
  const [info, list, linked] = await Promise.all([
    get("/status"),
    may("model.read") ? get("/models") : [],
    may("connection.read") ? get("/connections") : [],
  ]);
  $("#statusModel").textContent = list.length
    ? `${list.length} ${list.length === 1 ? "model" : "models"}`
    : "No AI model yet";
  $("#statusData").textContent = `${linked.length} ${linked.length === 1 ? "connection" : "connections"}`;
  $("#statusVersion").textContent = `Version ${info.version}`;
  await notices().catch(() => {});
  return info;
}
/** What is new for this person. */
async function notices() {
  const {unread} = await get("/notifications");
  bell.classList.toggle("has-new", unread > 0);
  bell.setAttribute("aria-label", unread ? `Notifications, ${unread} new` : "Notifications");
  bell.querySelector(".count")?.remove();
  if (unread) bell.append(h("span", {class: "count", "aria-hidden": "true"}, unread > 99 ? "99+" : unread));
}
async function openNotices() {
  const {items} = await get("/notifications");
  const box = dialog(
    "Notifications",
    items.length
      ? [
          h(
            "ul",
            {class: "files notices"},
            items.map(n =>
              h(
                "li",
                {class: n.seen ? "" : "new"},
                h(
                  "button",
                  {
                    type: "button",
                    class: "grow notice",
                    onclick: async () => {
                      box.close();
                      await post("/notifications/seen", {id: n.id});
                      if (chosenTeam() && chosenTeam() !== n.team) chooseTeam("");
                      location.hash = n.place;
                      notices();
                    },
                  },
                  h(
                    "span",
                    {},
                    n.seen ? null : h("span", {class: "sr-only"}, "New: "),
                    n.kind === "due"
                      ? n.text
                      : n.kind === "waiting"
                        ? "Waits for your decision"
                        : `${n.by_person} ${n.text}`,
                  ),
                  h("strong", {}, n.title),
                  n.note ? h("span", {class: "muted small"}, n.note) : null,
                  h("span", {class: "muted small"}, when(n.created)),
                ),
              ),
            ),
          ),
          h(
            "div",
            {class: "btn-row"},
            button("Mark all as read", async () => {
              await post("/notifications/seen");
              box.close();
              await notices();
            }),
            button("Settings", () => {
              box.close();
              location.hash = "settings/notifications";
            }),
          ),
        ]
      : h("p", {class: "muted"}, "Nothing new. You will hear about tickets that you own, watch or are mentioned in."),
  );
}
async function jump() {
  if (document.querySelector("dialog[open]")) return;
  const [talks, projects] = await Promise.all([
    may("model.use") ? get("/conversations") : [],
    may("work.read") ? get("/projects") : [],
  ]).catch(() => [[], []]);
  const all = [
    ...PLACES.filter(p => open.some(s => s[0] === p[2].split("/")[0])).map(p => [p[0], section(p[1]), ...p.slice(2)]),
    ...projects.map(p => [p.name, "Project", "orchestrator/" + p.id, "kanban"]),
    ...talks.map(c => [c.title, "Conversation", "chat/" + c.id, "message-square"]),
  ];
  let at = 0,
    shown = [],
    deep = [];
  const box = h("input", {
      placeholder: "Search tickets, chats, files, findings and screens",
      role: "combobox",
      "aria-expanded": "true",
      "aria-controls": "jumpList",
      "aria-label": "Search",
      autocomplete: "off",
    }),
    list = h("div", {role: "listbox", id: "jumpList", "aria-label": "Results"}),
    dialog = h("dialog", {class: "palette", "aria-label": "Search or jump to"}, box, list);
  const pick = i => {
    if (!shown[i]) return;
    dialog.close();
    const next = shown[i][2];
    if (location.hash.slice(1) === next) route();
    else location.hash = next;
  };
  const fill = () => {
    const q = box.value.toLowerCase();
    const here = all.filter(a => (a[0] + " " + a[1]).toLowerCase().includes(q)).slice(0, deep.length ? 6 : 14);
    shown = [...here, ...deep.filter(d => !here.some(a => a[2] === d[2] && a[0] === d[0]))];
    at = Math.min(at, Math.max(0, shown.length - 1));
    list.replaceChildren(
      ...(shown.length
        ? shown.map((a, i) =>
            h(
              "div",
              {role: "option", id: "jump" + i, "aria-selected": String(i === at), onclick: () => pick(i)},
              icon(a[3]),
              h("span", {class: "truncate"}, a[0]),
              h("small", {}, a[1]),
            ),
          )
        : [
            h(
              "div",
              {role: "option", "aria-disabled": "true", "aria-selected": "false"},
              "Nothing matches yet. Try another word.",
            ),
          ]),
    );
    box.setAttribute("aria-activedescendant", shown.length ? "jump" + at : "");
    $("#jump" + at)?.scrollIntoView({block: "nearest"});
  };
  let wait;
  box.addEventListener("input", () => {
    at = 0;
    deep = [];
    fill();
    clearTimeout(wait);
    const q = box.value.trim();
    if (q.length > 1)
      wait = setTimeout(async () => {
        const found = await get("/search?q=" + encodeURIComponent(q)).catch(() => []);
        if (box.value.trim() !== q) return;
        deep = found.map(f => [f.title, f.kind, f.place, f.icon, f.team]);
        fill();
      }, 180);
  });
  box.addEventListener("keydown", event => {
    const step = {ArrowDown: 1, ArrowUp: -1}[event.key];
    if (step && shown.length) {
      event.preventDefault();
      at = (at + step + shown.length) % shown.length;
      fill();
    }
    if (event.key === "Enter") {
      event.preventDefault();
      pick(at);
    }
  });
  dialog.addEventListener("click", event => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  fill();
  dialog.showModal();
}
bell = h(
  "button",
  {
    type: "button",
    class: "icon-btn bell",
    id: "bell",
    "aria-label": "Notifications",
    onclick: () => openNotices().catch(e => toast(e.message)),
  },
  icon("bell"),
);
$("#themeBtn").before(bell);
bell.before(
  h(
    "button",
    {
      type: "button",
      class: "ask-btn",
      id: "askBtn",
      hidden: true,
      "aria-pressed": "false",
      onclick: () => {
        if ($("#app").classList.contains("side-first") && !$("#talk").hidden)
          return $("#app").classList.remove("side-first");
        if ($("#talk").hidden) chat.openSide().catch(e => toast(e.message));
        else chat.closeSide();
      },
    },
    icon("message-square", true),
    h("span", {}, "Ask"),
  ),
);
document.addEventListener("moved", () => mark());
document.addEventListener("work", () => {
  if (!document.querySelector("dialog[open]") && path().split("/")[0] !== "chat" && !/^(home)?$/.test(path())) route();
}); // something was changed by a plan, so the page beside the chat is read again
/** How many conversations hold something new, beside the place in the menu. */
async function talk() {
  if (!shared || !hasModule("talk")) return;
  const got = await get("/talk/unread"),
    place = document.querySelector('#rail [data-to="talk"]');
  setTalking(got.on);
  talks = got.on;
  if (!place) return;
  place.hidden = !got.on; // whoever does not use it, sees no page for it
  place.querySelector(".count-dot")?.remove();
  if (got.fresh)
    place.append(
      h("span", {class: "count-dot"}, got.fresh, h("span", {class: "sr-only"}, " conversations with something new")),
    );
}
document.addEventListener("talked", () => talk().catch(() => {}));
/** What each page shows, in the words of live.py. */
const SHOWS = {
  orchestrator: ["work"],
  cops: ["issues"],
  deploy: ["releases", "changes"],
  connections: ["connections"],
  models: ["models"],
  applications: ["applications"],
  goals: ["goals"],
  shelves: ["files"],
  requests: ["requests", "work"],
  evidence: ["releases"],
};
const fresh = h(
  "button",
  {type: "button", class: "btn fresh", id: "freshBtn", hidden: true, onclick: () => again(true)},
  icon("refresh-cw", true),
  "Show what is new",
);
bell.before(fresh);
/** Nobody loses what they are writing or choosing. Then a button says that there is something new. */
const occupied = () => {
  const at = document.activeElement;
  return (
    document.querySelector("dialog[open]") ||
    document.querySelector(".dragging") ||
    at?.matches?.("select") ||
    [
      ...document.querySelectorAll(
        "#main textarea, #main input:not([type=checkbox]):not([type=file]), #side textarea, #side input:not([type=checkbox])",
      ),
    ].some(x => x === at || (x.value !== x.defaultValue && x.type !== "date")) ||
    String(getSelection() || "").length > 0
  );
};
async function again(asked) {
  if (!asked && occupied()) {
    fresh.hidden = false;
    return;
  }
  fresh.hidden = true;
  const boxes = () => [
      ...document.querySelectorAll("#list .scroll, #main .scroll, #side .scroll, #main .board, #main .column"),
    ],
    at = boxes().map(b => [b.scrollTop, b.scrollLeft]),
    all = () => [...document.querySelectorAll("#list a, #list button, #main a, #main button, #side a, #side button")],
    held = all().indexOf(document.activeElement);
  await quietly(route);
  boxes().forEach((b, i) => {
    if (at[i]) [b.scrollTop, b.scrollLeft] = at[i];
  });
  if (held >= 0) all()[held]?.focus({preventScroll: true});
}
let since = 0,
  misses = 0,
  rights,
  ticking;
/** Somebody has given this person a role, or has taken one away. The menu follows at once, without a new sign-in. */
async function accessChanged() {
  const info = await get("/status");
  allow(info.can);
  turnOn(info.features);
  rail();
  mark();
  await teamSwitch();
  toast("Your access has changed");
  await again();
}
/** Asks for news every three seconds, and less often when nobody looks or the server is away. */
async function news() {
  clearTimeout(ticking);
  let on = true;
  try {
    const got = await quietly(() => get("/live?since=" + since));
    [on, since, misses] = [got.on, got.at, 0];
    if (rights && got.rights && rights !== got.rights) await quietly(accessChanged);
    rights = got.rights;
    const has = kind => got.changed?.includes(kind) || got.changed?.includes("all");
    if (has("notices")) quietly(notices).catch(() => {});
    if (has("talk")) quietly(talk).catch(() => {});
    if (got.changed?.length) {
      const name = path().split("/")[0];
      document.dispatchEvent(new CustomEvent("live", {detail: has})); // a module may do something of its own with it
      if (SHOWS[name]?.some(has)) await again();
    }
  } catch {
    misses++;
  }
  if (on)
    ticking = setTimeout(
      news,
      Math.max(document.hidden ? 30000 : 3000, Math.min(60000, 3000 * 2 ** misses * (misses ? 1 : 0))),
    );
  else
    setInterval(() => {
      if (!document.hidden) quietly(notices).catch(() => {});
    }, 60000); // as before, for the personal edition or when it is off
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && since) news();
});
$("#jump").addEventListener("click", jump);
document.addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    jump();
  }
});
document.addEventListener("sections", () => {
  rail();
  mark();
});
document.addEventListener("look", () => {
  const isDark = document.documentElement.dataset.theme === "dark";
  $("#themeBtn").replaceChildren(icon(isDark ? "sun" : "moon"));
  $("#themeBtn").setAttribute("aria-label", `Switch to ${isDark ? "light" : "dark"} theme`);
});
$("#themeBtn").addEventListener("click", () =>
  settings
    .change({mode: document.documentElement.dataset.theme === "dark" ? "light" : "dark"})
    .catch(error => toast(error.message)),
);
/** An unexpected error is counted by its type and place. Its text stays here. */
function count(error) {
  if (!(error instanceof Error) || error.name === "AbortError") return;
  const place = (error.stack || "").match(/\/([\w-]+\.js)(?:\?[^:]*)?:(\d+)/);
  post("/errors", {type: error.name, place: place ? `${place[1]}:${place[2]}` : ""}).catch(() => {});
}
addEventListener("error", event => count(event.error));
addEventListener("unhandledrejection", event => count(event.reason));
addEventListener("hashchange", route);
document.addEventListener("changed", () => status().catch(() => {}));
addEventListener("resize", () => {
  if (innerWidth > 1240) $("#app").classList.remove("side-open");
});
settings.applyLook();
/** Lets someone with several teams look at one of them. New work goes to the chosen team. */
async function teamSwitch() {
  if (!may("team.read")) return;
  const everywhere = (await get("/me")).everywhere.includes("team.read"),
    list = (await get("/organization")).teams;
  if (chosenTeam() && !list.some(t => t.id === chosenTeam())) chooseTeam("");
  if (list.length < 2 && !(everywhere && list.length)) return;
  const pick = select([["", everywhere ? "All teams" : "My teams"], ...list.map(t => [t.id, t.name])], chosenTeam(), {
    class: "team-pick",
    "aria-label": "Team",
    onchange: () => {
      chooseTeam(pick.value);
      location.hash = location.hash.slice(1).split("/")[0];
      location.reload();
    },
  });
  document.querySelector(".team-pick")?.remove();
  $(".bar-end").prepend(pick);
}
document.addEventListener("teams", () => teamSwitch().catch(() => {}));
get("/status")
  .then(async info => {
    shared = info.edition === "server";
    settings.setEdition(info.edition, info.guest);
    setPlace(info.edition);
    allow(info.can);
    turnOn(info.features);
    setModules(info.modules);
    addPages(info.modules);
    Object.assign(settings.look, info.settings);
    settings.ownLook();
    settings.applyLook();
    rail();
    pins().catch(() => {});
    news();
    talk().catch(() => {});
    if (shared) {
      $("#themeBtn").after(
        h(
          "button",
          {
            type: "button",
            class: "icon-btn",
            id: "outBtn",
            "aria-label": "Sign out",
            title: "Sign out",
            onclick: () => settings.signOut().catch(error => toast(error.message)),
          },
          icon("log-out"),
        ),
      );
      await teamSwitch();
    }
    const after = sessionStorage.getItem("after"); // where somebody was before they went to their company's sign-in page
    sessionStorage.removeItem("after");
    if (after && !location.hash) history.replaceState(null, "", "#" + after);
  })
  .catch(() => {})
  .then(route);
