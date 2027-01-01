// SPDX-License-Identifier: AGPL-3.0-only
import {
  $,
  area,
  asked,
  bin,
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  field,
  get,
  h,
  head,
  filterBar,
  icon,
  iconButton,
  input,
  keepAsked,
  layout,
  level,
  link,
  loadModule,
  may,
  moduleTabs,
  panel,
  path,
  post,
  PRIORITY,
  put,
  recall,
  remember,
  say,
  scroll,
  section,
  select,
  setSide,
  tabs,
  toast,
  withModules,
} from "./ui.js";
import {secretLink} from "./teams.js";
import {canClose, closedDialog, guestDialog, lock} from "./closed.js";
import {enableDrag} from "./drag.js";
import {markdown} from "./markdown.js";
import {planPage} from "./plan.js";
import {testsPage} from "./tests.js";
import {ticketPage, workLines} from "./ticket.js";

const TABS = [
  ["plan", "Plan"],
  ["board", "Board"],
  ["tests", "Tests"],
  ["assistant", "Assistant"],
];
const shownTabs = () => withModules("orchestrator", TABS);
let projects = [],
  project = null,
  tab = "board",
  selected = null,
  people = [],
  ticketView = null,
  otherView = null,
  filter = "",
  replies = {};

const boards = {}; // the filter of each board, for the way back from a ticket
const go = (id, view = tab) => {
  location.hash = `orchestrator/${id}/${view}${view === "board" ? boards[id] || "" : ""}`;
};
const initials = name =>
  name
    .split(/\s+/)
    .map(w => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
const isLate = t => t.due && t.stage < 3 && t.due < new Date().toLocaleDateString("en-CA");

function listView() {
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow"}, section("orchestrator")),
      may("work.manage") && iconButton("plus", "New project", () => editProject()),
    ),
    h(
      "div",
      {class: "scroll"},
      h(
        "section",
        {class: "group"},
        h("h3", {}, "Projects"),
        projects.map(p =>
          h(
            "button",
            {
              type: "button",
              class: "item",
              "aria-current": p.id === project?.id ? "true" : null,
              onclick: () => go(p.id),
            },
            h("span", {class: "truncate grow"}, p.name),
            h("span", {class: "num muted"}, p.open),
          ),
        ),
        projects.length ? null : h("p", {class: "muted small"}, "No projects yet."),
      ),
    ),
  ];
}
async function editProject(existing) {
  const apps = may("application.read") ? (await get("/applications")).applications : [];
  const f = {
    name: input({value: existing?.name || "", maxlength: 80}),
    code: input({value: existing?.code || "", maxlength: 10, placeholder: "PAY"}),
    application: select([["", "None"], ...apps.map(a => [a.id, a.name])], existing?.application_id || ""),
  };
  const shares = select(
    [
      ["nothing", "Nothing about the ticket"],
      ["state", "Only how far it is"],
      ["title", "Its title, date and how far it is"],
    ],
    existing?.shares || "nothing",
  );
  const box = dialog(
    existing ? "Project details" : "New project",
    [
      h(
        "div",
        {class: "form-row"},
        field("Name", f.name),
        field("Short name", f.code, "Stands in ticket numbers, such as PAY-12."),
      ),
      apps.length ? field("Application", f.application) : null,
      existing ? field("When another team waits for a ticket here, it sees", shares) : null,
      existing &&
        canClose() &&
        button(
          "Who can see it",
          () => {
            box.close();
            closedDialog("project", existing.id, reload);
          },
          {symbol: existing.closed ? "lock" : "users"},
        ),
      existing &&
        canClose() &&
        may("team.manage") &&
        button(
          "Guests",
          () => {
            box.close();
            guestDialog(existing, secretLink);
          },
          {symbol: "user-plus"},
        ),
      existing &&
        button(
          "Team channel",
          () => {
            box.close();
            teamChannel(existing);
          },
          {symbol: "bell"},
        ),
      existing &&
        (may("work.remove") || !existing.tasks.length) &&
        button(
          "Delete project",
          () => {
            box.close();
            confirmDialog(
              "Delete this project?",
              `This deletes ${existing.name} with ${existing.tasks.length} ${existing.tasks.length === 1 ? "ticket" : "tickets"} and ${existing.sprints.length} ${existing.sprints.length === 1 ? "sprint" : "sprints"}, with all comments and files. Nobody can bring it back.`,
              "Delete project",
              async () => {
                await del("/projects/" + existing.id);
                remember("project", null);
                location.hash = "orchestrator";
                await open();
              },
            );
          },
          {kind: "danger"},
        ),
    ],
    {
      label: existing ? "Save changes" : "Create project",
      submit: async () => {
        const data = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value]));
        if (existing) {
          await put("/projects/" + existing.id, data);
          if (shares.value !== existing.shares) await put(`/projects/${existing.id}/shares`, {shares: shares.value});
          await reload();
        } else {
          const made = await post("/projects", data);
          go(made.id, "board");
        }
      },
    },
  );
}
async function teamChannel(p) {
  const now = (await get(`/projects/${p.id}/channel`)).channel,
    kind = select(
      [
        ["", "None"],
        ["slack", "Slack"],
        ["teams", "Microsoft Teams"],
      ],
      now?.kind || "",
    ),
    url = input({type: "url", placeholder: now ? "Leave empty to keep the address" : "https://", autocomplete: "off"}),
    titles = h("input", {type: "checkbox", checked: !!now?.titles});
  const events = [
    ["added", "New tickets"],
    ["moved", "Moved tickets"],
  ].map(([id, text]) => [
    id,
    h("input", {type: "checkbox", checked: now ? now.events.includes(id) : id === "moved"}),
    text,
  ]);
  dialog(
    "Team channel",
    [
      h(
        "p",
        {class: "muted small"},
        "Create an incoming webhook in the channel and paste its address. It is stored encrypted.",
      ),
      field("Service", kind),
      field("Webhook address", url),
      h(
        "div",
        {class: "ticks"},
        events.map(([, box, text]) => h("label", {class: "tick"}, box, text)),
      ),
      h(
        "label",
        {class: "check-row"},
        titles,
        h(
          "span",
          {},
          "Show titles. Without this, a message has only the number and a link, because a channel can hold people who may not see this project.",
        ),
      ),
    ],
    {
      submit: async () => {
        await put(`/projects/${p.id}/channel`, {
          kind: kind.value,
          url: url.value,
          titles: titles.checked,
          events: events.filter(e => e[1].checked).map(e => e[0]),
        });
        toast("Team channel saved");
      },
    },
  );
}
async function reload() {
  if (ticketView) return open(project.id, "ticket", selected.id);
  projects = await get("/projects");
  project = await get("/projects/" + project.id);
  selected = project.tasks.find(t => t.id === selected?.id) || null;
  render();
}

const TYPE = {epic: "Epic", feature: "Feature", story: "Story", task: "Task", bug: "Bug", finding: "Finding"},
  LEVEL = {epic: 0, feature: 1, story: 2, task: 3, bug: 3, finding: 3};
const keyOf = t => `${project.code}-${t.number}`; // the number that people write, such as PAY-12
const own = (t, f) => {
  const v = t.fields?.[f.id];
  return v === undefined ? "" : f.kind === "checkbox" ? (v ? "Yes" : "No") : String(v);
};
function card(task) {
  const show = new Set(project.design.card),
    parent = show.has("parent") && project.tasks.find(t => t.id === task.parent_id),
    extra = project.design.fields.filter(f => show.has(f.id) && own(task, f));
  return h(
    "button",
    {
      type: "button",
      class: "task",
      "data-id": task.id,
      "aria-current": task.id === selected?.id ? "true" : null,
      "aria-describedby": "dragHelp",
      onclick: () => pick(task),
    },
    parent ? h("span", {class: "task-parent truncate"}, parent.title) : null,
    h("span", {class: "task-title"}, lock(task.closed), task.title),
    extra.map(f => h("span", {class: "task-extra truncate"}, `${f.name}: ${own(task, f)}`)),
    h(
      "footer",
      {},
      h(
        "span",
        {class: "level-label"},
        show.has("priority")
          ? [level(task.priority), h("span", {class: "sr-only"}, PRIORITY[task.priority] + " priority")]
          : null,
        show.has("type") && project.design.types.length > 1
          ? h("span", {class: "task-type", "data-type": task.type}, TYPE[task.type])
          : null,
        h("span", {class: "task-key"}, keyOf(task)),
        show.has("points") && task.points ? h("span", {}, `${task.points} ${task.points === 1 ? "pt" : "pts"}`) : null,
        show.has("links") && task.links.length ? icon("git-branch", true) : null,
        task.blocked && task.stage < 3 ? h("span", {class: "late"}, "Waiting") : null,
        show.has("due") && isLate(task) ? h("span", {class: "late"}, "Late") : null,
      ),
      !show.has("owner")
        ? null
        : task.owner
          ? h(
              "span",
              {class: "initials", title: task.owner},
              h("span", {"aria-hidden": "true"}, initials(task.owner)),
              h("span", {class: "sr-only"}, task.owner),
            )
          : h("span", {}, "Unassigned"),
    ),
  );
}
function pick(task) {
  selected = task;
  document
    .querySelectorAll(".task")
    .forEach(c =>
      c.dataset.id === task.id ? c.setAttribute("aria-current", "true") : c.removeAttribute("aria-current"),
    );
  setSide(taskPanel(), true);
}
const LANES = [
  ["", "No swimlanes"],
  ["owner", "By owner"],
  ["priority", "By priority"],
  ["type", "By type"],
  ["parent", "By parent"],
];
let lanes = "",
  kinds = "",
  sprintOnly = false,
  late = false,
  owner = "",
  by = "";
const running = () => project.sprints.find(s => s.state === "active");
function matches(t) {
  const q = filter.toLowerCase();
  return (
    (!late || isLate(t)) &&
    (!owner || (t.owner || "").toLowerCase().includes(owner.toLowerCase())) &&
    (!kinds || t.type === kinds) &&
    (!sprintOnly || t.sprint_id === running()?.id) &&
    (t.title + t.owner + keyOf(t) + project.design.fields.map(f => own(t, f)).join(" ")).toLowerCase().includes(q)
  );
}
function group(t) {
  if (lanes === "owner") return t.owner || "Unassigned";
  if (lanes === "priority") return PRIORITY[t.priority];
  if (lanes === "type") return TYPE[t.type];
  const parent = project.tasks.find(p => p.id === t.parent_id);
  return parent ? parent.title : "No parent";
}
const STEP = 100; // cards of one column at once, so that a board with thousands of tickets stays quick
function cards(all, from = 0) {
  const rest = all.length - from - STEP,
    more =
      rest > 0 &&
      h(
        "button",
        {
          type: "button",
          class: "lane-add lane-more",
          "data-next": all[from + STEP].id,
          onclick: () => more.replaceWith(...cards(all, from + STEP)),
        },
        `Show ${Math.min(rest, STEP)} more of ${rest}`,
      );
  return [...all.slice(from, from + STEP).map(card), ...(more ? [more] : [])];
}
function boardView() {
  const {states, types} = project.design,
    bar = h("div"),
    search = input({placeholder: "Filter tasks", "aria-label": "Filter tasks", value: filter}),
    board = h("div", {class: "board", id: "board", vars: {"--columns": states.length}});
  const lane = (state, tasks, all, row, first) => {
    const count = all.filter(t => t.state === state.id).length,
      mine = tasks.filter(t => t.state === state.id).sort((a, b) => a.position - b.position);
    return h(
      "section",
      {
        class: "lane" + (state.limit && count >= state.limit ? " full" : ""),
        "data-state": state.id,
        "data-row": row,
        "aria-label": state.name + (row ? ", " + row : ""),
      },
      first
        ? h(
            "header",
            {},
            h("span", {class: "truncate"}, state.name),
            h(
              "span",
              {class: "num", title: state.limit ? `Limit ${state.limit}` : ""},
              state.limit ? `${count} of ${state.limit}` : mine.length,
            ),
          )
        : null,
      h("div", {class: "lane-cards"}, cards(mine)),
      first &&
        may("work.edit") &&
        h(
          "button",
          {type: "button", class: "lane-add", onclick: () => addTask(state.id)},
          icon("plus", true),
          "Add task",
        ),
    );
  };
  const again = () => redraw();
  const fill = () => {
    filter = search.value;
    const shown = project.tasks.filter(matches),
      any = filter || kinds || sprintOnly || late || owner;
    if (path() === `orchestrator/${project.id}/board`) {
      keepAsked({text: filter, type: kinds, lanes, running_sprint: sprintOnly, late, owner, by: any ? by : ""});
      boards[project.id] = location.hash.includes("?") ? "?" + location.hash.split("?")[1] : "";
    }
    const line = filterBar(
      [
        late && "late",
        owner && "owner " + owner,
        kinds && TYPE[kinds].toLowerCase(),
        sprintOnly && "in " + (running()?.name || "the running sprint"),
        filter && `with “${filter}”`,
      ],
      `${shown.length} of ${project.tasks.length} tickets`,
      () => {
        filter = kinds = owner = by = "";
        sprintOnly = late = false;
        again();
      },
    );
    bar.replaceChildren(...(line ? [line] : []));
    if (!lanes) return board.replaceChildren(...states.map(s => lane(s, shown, project.tasks, "", true)));
    const names = [...new Set(shown.map(group))].sort((a, b) =>
      lanes === "priority" ? PRIORITY.indexOf(b) - PRIORITY.indexOf(a) : a.localeCompare(b),
    );
    board.replaceChildren(
      ...states.map(s =>
        h(
          "div",
          {class: "lane-head"},
          h("span", {class: "truncate"}, s.name),
          h(
            "span",
            {class: "num"},
            s.limit
              ? `${project.tasks.filter(t => t.state === s.id).length} of ${s.limit}`
              : shown.filter(t => t.state === s.id).length,
          ),
        ),
      ),
      ...names.flatMap(n => {
        const mine = shown.filter(t => group(t) === n);
        return [
          h("h2", {class: "swim"}, n, h("span", {class: "num muted"}, mine.length)),
          ...states.map(s => lane(s, mine, project.tasks, n, false)),
        ];
      }),
    );
  };
  search.addEventListener("input", fill);
  fill();
  if (may("work.edit")) enableDrag(board, move);
  const saved = h(
    "select",
    {
      class: "pick",
      "aria-label": "Saved view",
      onchange: async event => {
        const v = project.views.find(x => x.id === event.target.value);
        if (event.target.value === "save") {
          event.target.value = "";
          return saveView();
        }
        if (event.target.value === "remove") {
          event.target.value = "";
          return removeViews();
        }
        ({filter = "", lanes = "", kinds = ""} = v?.settings || {});
        [late, owner, sprintOnly] = [false, "", false];
        again();
      },
    },
    h("option", {value: ""}, "Views"),
    project.views.map(v => h("option", {value: v.id}, v.name + (v.own ? "" : " (team)"))),
    h("option", {value: "save"}, "Save this view"),
    project.views.length ? h("option", {value: "remove"}, "Remove a view") : null,
  );
  return h(
    "div",
    {class: "view"},
    bar,
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: "input-icon"}, icon("search", true), search),
      select(LANES, lanes, {
        class: "pick",
        "aria-label": "Swimlanes",
        onchange: e => {
          lanes = e.target.value;
          again();
        },
      }),
      types.length > 1
        ? select([["", "All types"], ...types.map(t => [t, TYPE[t]])], kinds, {
            class: "pick",
            "aria-label": "Type",
            onchange: e => {
              kinds = e.target.value;
              again();
            },
          })
        : null,
      running()
        ? select(
            [
              ["", "All tickets"],
              ["1", running().name],
            ],
            sprintOnly ? "1" : "",
            {
              class: "pick",
              "aria-label": "Sprint",
              onchange: e => {
                sprintOnly = !!e.target.value;
                again();
              },
            },
          )
        : null,
      saved,
      h("span", {class: "grow"}),
      may("work.manage") &&
        iconButton("settings", "Board design", async () => (await import("./design.js")).designBoard(project, reload)),
      may("work.edit") && button("Import", importTasks, {symbol: "plug"}),
      may("work.edit") && button("Add task", () => addTask(states[0].id), {kind: "primary", symbol: "plus"}),
    ),
    h("p", {class: "sr-only", id: "dragHelp"}, "Hold Ctrl and press an arrow key to move this card."),
    scroll("Board", board),
  );
}
function saveView() {
  const name = input({maxlength: 60}),
    shared = h("input", {type: "checkbox"});
  dialog(
    "Save this view",
    [
      field("Name", name),
      may("work.manage") ? h("label", {class: "check-row"}, shared, h("span", {}, "Show it to the whole team")) : null,
    ],
    {
      submit: async () => {
        await post(`/projects/${project.id}/views`, {
          name: name.value,
          shared: shared.checked,
          settings: {filter, lanes, kinds},
        });
        await reload();
      },
    },
  );
}
function removeViews() {
  dialog(
    "Remove a view",
    project.views
      .filter(v => v.own || may("work.manage"))
      .map(v =>
        h(
          "div",
          {class: "row-line"},
          h("span", {class: "grow"}, v.name),
          button("Remove", async () => {
            await del("/views/" + v.id);
            document.querySelector("dialog[open]")?.close();
            await reload();
          }),
        ),
      ),
  );
}
async function move(id, state, before, keyboard) {
  const task = project.tasks.find(t => t.id === id),
    old = {state: task.state, stage: task.stage, position: task.position},
    target = project.design.states.find(s => s.id === state);
  if (before === id) return;
  // Show the move at once, then save it. Put the card back if saving fails.
  const others = project.tasks.filter(t => t.state === state && t.id !== id).sort((a, b) => a.position - b.position);
  const at = before ? others.findIndex(t => t.id === before) : others.length,
    low = others[at - 1]?.position ?? 0,
    high = others[at]?.position ?? low + 2048;
  Object.assign(task, {state, stage: target.category, position: (low + high) / 2});
  redraw(keyboard && id);
  try {
    Object.assign(task, await post(`/tasks/${id}/move`, {state, before}));
    say(`${task.title} moved to ${target.name}, position ${at + 1} of ${others.length + 1}`);
    if (selected?.id === id) setSide(taskPanel());
  } catch (error) {
    Object.assign(task, old);
    redraw();
    toast(`The card was not moved. ${error.message}`);
  }
}
function redraw(focus) {
  const scroller = $("#board").parentElement,
    place = [scroller.scrollLeft, scroller.scrollTop];
  $("#board").closest(".view").replaceWith(boardView());
  $("#board").parentElement.scrollTo(...place);
  if (focus) document.querySelector(`.task[data-id="${focus}"]`)?.focus();
}
function taskFields(task = {}) {
  const {types, fields} = project.design,
    kindList = [...new Set([...types, ...(task.id ? [task.type] : [])])],
    kind = select(
      kindList.map(t => [t, TYPE[t]]),
      task.type || (types.includes("task") ? "task" : types.at(-1)),
    ),
    parent = select([], "");
  const parents = () => {
    const now = parent.value || task.parent_id || "";
    parent.replaceChildren(
      h("option", {value: ""}, "None"),
      ...project.tasks
        .filter(t => LEVEL[t.type] < LEVEL[kind.value] && t.id !== task.id)
        .map(t => h("option", {value: t.id, selected: t.id === now}, `${keyOf(t)} ${t.title}`.slice(0, 80))),
    );
    parent.closest("label")?.toggleAttribute("hidden", parent.options.length < 2);
  };
  kind.addEventListener("change", parents);
  const extra = fields.map(x => {
    const v = task.fields?.[x.id];
    return [
      x,
      x.kind === "choice"
        ? select([["", "Not set"], ...x.choices.map(c => [c, c])], v ?? "")
        : x.kind === "checkbox"
          ? h("input", {type: "checkbox", checked: v === true})
          : input({
              type: {number: "number", date: "date"}[x.kind] || "text",
              step: "any",
              value: v ?? "",
              maxlength: 2000,
            }),
    ];
  });
  const top = kindList.length > 1 ? h("div", {class: "form-row"}, field("Type", kind), field("Parent", parent)) : null;
  parents();
  const f = {
    title: area({rows: 2, value: task.title || "", maxlength: 240}),
    description: area({rows: 5, value: task.description || ""}),
    owner: input({value: task.owner || "", placeholder: "Unassigned", list: "owners"}),
    priority: select(PRIORITY.map((p, i) => [i, p]).slice(1), task.priority || 2),
    points: input({type: "number", min: 0, value: task.points || ""}),
    due: input({type: "date", value: task.due || ""}),
  };
  const owners = h(
    "datalist",
    {id: "owners"},
    [...new Set([...people.map(p => p.name), ...project.tasks.map(t => t.owner).filter(Boolean)])].map(o =>
      h("option", {value: o}),
    ),
  );
  return [
    f,
    [
      field("Title", f.title),
      top,
      field("Description", f.description),
      h("div", {class: "form-row"}, field("Owner", f.owner), field("Due", f.due)),
      h("div", {class: "form-row"}, field("Priority", f.priority), field("Points", f.points)),
      extra.map(([x, box]) =>
        x.kind === "checkbox" ? h("label", {class: "check-row"}, box, h("span", {}, x.name)) : field(x.name, box),
      ),
      owners,
    ],
    () => ({
      title: f.title.value,
      description: f.description.value,
      owner: f.owner.value,
      due: f.due.value,
      priority: f.priority.value,
      points: f.points.value,
      type: kind.value,
      parent_id: parent.value || null,
      fields: Object.fromEntries(extra.map(([x, box]) => [x.id, x.kind === "checkbox" ? box.checked : box.value])),
    }),
  ];
}
function addTask(state, seed) {
  const [, body, read] = taskFields(seed),
    only = canClose() ? h("input", {type: "checkbox"}) : null;
  dialog(
    "Add task",
    [
      body,
      only
        ? h("label", {class: "check-row"}, only, h("span", {}, "Confidential. Only I see it, until I add people"))
        : null,
    ],
    {
      label: "Add task",
      submit: async () => {
        await post(`/projects/${project.id}/tasks`, {...read(), state, confidential: !!only?.checked});
        await reload();
      },
    },
  );
}
function taskPanel(whole) {
  const task = selected,
    [, body, read] = taskFields(task),
    status = select(
      project.design.states.map(x => [x.id, x.name]),
      task.state,
    ),
    error = h("p", {class: "error-text", role: "alert"});
  const saveBtn = h("button", {class: "btn btn-primary"}, "Save changes");
  const form = h(
    "form",
    {
      class: "side-form stack",
      onsubmit: async event => {
        event.preventDefault();
        error.textContent = "";
        saveBtn.disabled = true;
        try {
          await put("/tasks/" + task.id, {...read(), version: task.version});
          if (status.value !== task.state) await post(`/tasks/${task.id}/move`, {state: status.value, before: null});
          await reload();
          toast("Task saved");
        } catch (failure) {
          error.textContent = failure.message;
          saveBtn.disabled = false;
        }
      },
    },
    field("Status", status),
    body,
    error,
    may("work.edit") && saveBtn,
  );
  if (whole)
    return h(
      "div",
      {class: "stack"},
      form,
      may("work.delete") &&
        button("Delete task", () => bin("/tasks/" + task.id, toBoard(project.id)), {kind: "danger", symbol: "trash-2"}),
    );
  const below = project.tasks.filter(t => t.parent_id === task.id);
  return panel(
    `${TYPE[task.type]} ${keyOf(task)}`,
    h(
      "a",
      {class: "btn", href: `#orchestrator/${project.id}/ticket/${task.id}`},
      icon("message-square", true),
      "Comments, files and history",
    ),
    form,
    below.length
      ? h(
          "div",
          {class: "side-list"},
          h("h3", {}, `${below.filter(t => t.stage === 3).length} of ${below.length} items below are done`),
          below.map(t =>
            h("button", {type: "button", class: "link truncate", onclick: () => pick(t)}, `${keyOf(t)} ${t.title}`),
          ),
        )
      : null,
    task.source_url || task.links.length
      ? h(
          "div",
          {class: "stack stack-tight"},
          h("h3", {}, "Linked work"),
          task.source_url ? link(task.source_url, "Open the original item") : null,
          workLines(task.links),
        )
      : null,
    may("work.delete") &&
      button(
        "Delete task",
        () =>
          bin("/tasks/" + task.id, async () => {
            selected = null;
            await reload();
          }),
        {kind: "danger", symbol: "trash-2"},
      ),
  );
}
/** After a ticket has gone or come back: to the board, or the board once more. */
const toBoard = id => async () => {
  selected = null;
  const to = `#orchestrator/${id}/board`;
  if (location.hash === to) document.dispatchEvent(new Event("work"));
  else location.hash = to;
};
const planView = () => planPage(project, people, {card, add: () => addTask(project.design.states[0].id), reload});
function assistantView() {
  const log = h("div", {class: "thread"}),
    box = h("textarea", {rows: 2, placeholder: "Ask about this project", "aria-label": "Ask about this project"});
  const past = (replies[project.id] ||= []);
  const model = recall("model");
  const intro = h(
    "div",
    {},
    empty(
      "Ask about this project",
      "The assistant reads this board only. It can suggest tasks, and you decide what to add.",
    ),
  );
  const show = () => {
    intro.hidden = past.length > 0;
    log.replaceChildren(
      ...past.flatMap(entry => [
        h("div", {class: "msg-user"}, entry.question),
        h(
          "article",
          {class: "msg-ai"},
          entry.text === null
            ? h("p", {class: "thinking"}, "Reading the board")
            : [
                h("div", {class: "prose"}, markdown(entry.text)),
                entry.tasks.map(t =>
                  h(
                    "div",
                    {class: "suggestion"},
                    h("div", {class: "grow"}, h("strong", {}, t.title), h("p", {class: "muted small"}, t.description)),
                    may("work.edit") &&
                      button("Review and add", () => addTask(project.design.states[0].id, t), {symbol: "plus"}),
                  ),
                ),
              ],
        ),
      ]),
    );
  };
  const sendBtn = h("button", {class: "send", "aria-label": "Send"}, icon("arrow-up"));
  const ask = async question => {
    if (!question.trim() || sendBtn.disabled) return;
    const entry = {question, text: null, tasks: []};
    past.push(entry);
    show();
    sendBtn.disabled = true;
    try {
      Object.assign(entry, await post(`/projects/${project.id}/assist`, {question, model: chooser.value}));
      box.value = "";
      say("Answer ready");
    } catch (error) {
      past.pop();
      toast(error.message);
    }
    sendBtn.disabled = false;
    show();
  };
  const chooser = select([["", "Add a model first"]], "", {class: "pick", "aria-label": "Model"});
  get("/models").then(models => {
    if (models.length)
      chooser.replaceChildren(...models.map(m => h("option", {value: m.id, selected: m.id === model}, m.name)));
  });
  show();
  const quick = ["Plan the sprint", "Draft a stand-up", "What could block us?"].map(q =>
    h("button", {type: "button", class: "pick", onclick: () => ask(q)}, q),
  );
  box.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      ask(box.value);
    }
  });
  return h(
    "div",
    {class: "view"},
    h("div", {class: "scroll", tabindex: "0", role: "region", "aria-label": "Answers"}, intro, log),
    h(
      "div",
      {class: "composer-wrap"},
      h(
        "form",
        {
          class: "composer",
          onsubmit: event => {
            event.preventDefault();
            ask(box.value);
          },
        },
        box,
        h(
          "div",
          {class: "composer-tools"},
          h("div", {class: "quick"}, quick),
          h("span", {class: "grow"}),
          chooser,
          sendBtn,
        ),
      ),
      h("div", {class: "composer-foot"}, h("span", {}, "Answers are kept until you close this tab.")),
    ),
  );
}
async function importTasks() {
  const {pickData} = await import("./connections.js");
  pickData(
    "Import tasks",
    "Import selected",
    async rows => {
      const r = await post(`/projects/${project.id}/import`, {items: rows});
      toast(`${r.added} added${r.skipped ? `, ${r.skipped} already on the board` : ""}`);
      await reload();
    },
    true,
  );
}
function render() {
  if (!project)
    return layout({
      list: listView(),
      main: [
        head(section("orchestrator"), "", [], {list: true}),
        scroll(
          "Projects",
          empty(
            "Plan your work in one place",
            "Create a project to get a sprint plan, a board and an assistant that reads it.",
            may("work.manage") && button("Create a project", () => editProject(), {kind: "primary"}),
          ),
        ),
      ],
    });
  if (ticketView)
    return layout({
      list: listView(),
      main: [
        head(project.name, project.sprint, [button("Back to the board", () => go(project.id, "board"))], {
          plain: true,
          list: true,
        }),
        scroll("Ticket", ticketView),
      ],
    });
  const views = {plan: planView, tests: () => otherView, board: boardView, assistant: assistantView};
  layout({
    list: listView(),
    side: selected && ["plan", "board"].includes(tab) ? taskPanel() : null,
    main: [
      head(
        project.name,
        project.sprint,
        [may("work.manage") && iconButton("pencil", "Project details", () => editProject(project))],
        {plain: true, list: true, side: !!selected && ["plan", "board"].includes(tab)},
      ),
      tabs(section("orchestrator"), shownTabs(), tab, id => go(project.id, id)),
      (views[tab] || (() => otherView))(),
    ],
  });
}
export async function open(id, view, ticket) {
  projects = await get("/projects");
  const wanted = projects.find(p => p.id === id) || projects.find(p => p.id === recall("project")) || projects[0];
  tab = shownTabs().some(t => t[0] === view) ? view : shownTabs().some(t => t[0] === tab) ? tab : "board";
  if (project?.id !== wanted?.id) {
    selected = null;
    filter = lanes = kinds = "";
  }
  project = wanted ? await get("/projects/" + wanted.id) : null;
  if (project && tab === "board" && view !== "ticket") {
    const q = Object.fromEntries(asked());
    [filter, kinds, lanes, sprintOnly, late, owner, by] = [
      q.text || "",
      Object.hasOwn(TYPE, q.type || "") ? q.type : "",
      LANES.some(l => l[0] === q.lanes) ? q.lanes || "" : "",
      !!q.running_sprint && !!running(),
      !!q.late,
      q.owner || "",
      q.by || "",
    ];
  }
  if (project) {
    remember("project", project.id);
    selected = project.tasks.find(t => t.id === selected?.id) || null;
  }
  people = project ? await get(`/projects/${project.id}/people`) : [];
  ticketView = null;
  const extra = project && moduleTabs("orchestrator").find(m => m.id === tab);
  if (extra)
    otherView = await (
      await loadModule(extra.id, extra.tab)
    ).tab({
      project,
      people,
      types: TYPE,
      openTask: id => {
        location.hash = `orchestrator/${project.id}/ticket/${id}`;
      },
      again: () => open(project.id, extra.id),
    });
  if (project && tab === "tests")
    otherView = await testsPage(
      project,
      TYPE,
      view === "tests" ? ticket : null,
      id => {
        location.hash = `orchestrator/${project.id}/ticket/${id}`;
      },
      () => open(project.id, "tests"),
    );
  if (project && view === "ticket") {
    if (project.id !== id) return go(project.id, "board");
    selected = project.tasks.find(t => t.id === ticket) || null;
    if (!selected) {
      toast("That task no longer exists.");
      return go(project.id, "board");
    }
    ticketView = await ticketPage(ticket, taskPanel(true), TYPE, other => {
      location.hash = `orchestrator/${project.id}/ticket/${other}`;
    });
  }
  render();
}
/** Lets other sections attach a result to a task. */
export async function linkTask(kind, label, target) {
  const all = (await Promise.all((await get("/projects")).map(p => get("/projects/" + p.id)))).flatMap(p =>
    p.tasks.filter(t => t.stage < 3).map(t => [t.id, `${p.name}: ${p.code}-${t.number} ${t.title}`.slice(0, 110)]),
  );
  if (!all.length)
    return dialog(
      "Link to a task",
      h("p", {}, `There are no open tasks. Create one in ${section("orchestrator")} first.`),
    );
  const chosen = select(all, all[0][0]);
  dialog("Link to a task", field("Task", chosen), {
    label: "Link",
    submit: async () => {
      await post(`/tasks/${chosen.value}/links`, {kind, label, target});
      toast("Linked");
    },
  });
}
export async function taskFromFinding(title, description) {
  const list = await get("/projects");
  if (!list.length) return dialog("Add to board", h("p", {}, `Create a project in ${section("orchestrator")} first.`));
  const to = select(
      list.map(p => [p.id, p.name]),
      recall("project") || list[0].id,
    ),
    name = area({rows: 2, value: title}),
    text = area({value: description});
  dialog("Add to board", [field("Project", to), field("Title", name), field("Description", text)], {
    label: "Add task",
    submit: async () => {
      await post(`/projects/${to.value}/tasks`, {title: name.value, description: text.value, priority: 3, stage: 0});
      toast("Added to the backlog");
    },
  });
}
