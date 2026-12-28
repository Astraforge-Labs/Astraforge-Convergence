// SPDX-License-Identifier: AGPL-3.0-only
import {$, area, button, confirmDialog, del, dialog, empty, field, get, h, head, icon, iconButton, input, layout, level, link, may, panel, post, PRIORITY, put, recall, remember, say, scroll, select, setSide, table, tabs, toast} from "./ui.js";
import {enableDrag} from "./drag.js";
import {markdown} from "./markdown.js";

export const STAGES = ["Backlog", "In progress", "Review", "Done"];
const TABS = [["plan", "Plan"], ["board", "Board"], ["assistant", "Assistant"]];
let projects = [], project = null, tab = "board", selected = null, filter = "", replies = {};

const go = (id, view = tab) => { location.hash = `orchestrator/${id}/${view}`; };
const initials = name => name.split(/\s+/).map(w => w[0]).join("").slice(0, 2).toUpperCase();
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const isLate = t => t.due && t.stage < 3 && t.due < new Date().toLocaleDateString("en-CA");

function listView() {
  return [h("div", {class: "head"}, h("h2", {class: "grow"}, "Astra Orchestrator"), may("work.manage") && iconButton("plus", "New project", () => editProject())),
    h("div", {class: "scroll"}, h("section", {class: "group"}, h("h3", {}, "Projects"), projects.map(p =>
      h("button", {type: "button", class: "item", "aria-current": p.id === project?.id ? "true" : null, onclick: () => go(p.id)}, h("span", {class: "truncate grow"}, p.name), h("span", {class: "num muted"}, p.open))),
      projects.length ? null : h("p", {class: "muted small"}, "No projects yet.")))];
}
async function editProject(existing) {
  const apps = may("application.read") ? (await get("/applications")).applications : [];
  const f = {name: input({value: existing?.name || "", maxlength: 80}), sprint: input({value: existing?.sprint || "", placeholder: "Sprint 1", maxlength: 80}), starts: input({type: "date", value: existing?.starts || ""}), ends: input({type: "date", value: existing?.ends || ""}), capacity: input({type: "number", min: 0, value: existing?.capacity || ""}), application: select([["", "None"], ...apps.map(a => [a.id, a.name])], existing?.application_id || "")};
  const box = dialog(existing ? "Project details" : "New project", [field("Name", f.name), field("Sprint", f.sprint), h("div", {class: "form-row"}, field("Starts", f.starts), field("Ends", f.ends)), field("Capacity in points", f.capacity, "How much work fits in this sprint."), apps.length ? field("Application", f.application) : null,
    existing && button("Delete project", () => { box.close(); confirmDialog("Delete this project?", `${existing.name} and its ${existing.tasks.length} tasks will be deleted. This cannot be undone.`, "Delete project", async () => { await del("/projects/" + existing.id); remember("project", null); location.hash = "orchestrator"; await open(); }); }, {kind: "danger"})],
    {label: existing ? "Save changes" : "Create project", submit: async () => {
      const data = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value]));
      if (existing) { await put("/projects/" + existing.id, data); await reload(); } else { const made = await post("/projects", data); go(made.id, "board"); }
    }});
}
async function reload() { projects = await get("/projects"); project = await get("/projects/" + project.id); selected = project.tasks.find(t => t.id === selected?.id) || null; render(); }

function card(task) {
  const done = task.links.length;
  return h("button", {type: "button", class: "task", "data-id": task.id, "aria-current": task.id === selected?.id ? "true" : null, "aria-describedby": "dragHelp", onclick: () => pick(task)},
    h("span", {class: "task-title"}, task.title),
    h("footer", {}, h("span", {class: "level-label"}, level(task.priority), h("span", {class: "sr-only"}, PRIORITY[task.priority] + " priority"), h("span", {class: "task-key"}, `#${task.number}`), task.points ? h("span", {}, `${task.points} ${task.points === 1 ? "pt" : "pts"}`) : null, done ? icon("git-branch", true) : null, isLate(task) ? h("span", {class: "late"}, "Late") : null),
      task.owner ? h("span", {class: "initials", title: task.owner}, h("span", {"aria-hidden": "true"}, initials(task.owner)), h("span", {class: "sr-only"}, task.owner)) : h("span", {}, "Unassigned")));
}
function pick(task) {
  selected = task;
  document.querySelectorAll(".task").forEach(c => c.dataset.id === task.id ? c.setAttribute("aria-current", "true") : c.removeAttribute("aria-current"));
  setSide(taskPanel(), true);
}
function boardView() {
  const search = input({placeholder: "Filter tasks", "aria-label": "Filter tasks", value: filter}), board = h("div", {class: "board", id: "board"});
  const fill = () => {
    filter = search.value;
    const q = filter.toLowerCase(), shown = project.tasks.filter(t => (t.title + t.owner + "#" + t.number).toLowerCase().includes(q));
    board.replaceChildren(...STAGES.map((name, stage) => {
      const mine = shown.filter(t => t.stage === stage).sort((a, b) => a.position - b.position);
      return h("section", {class: "lane", "data-stage": stage, "aria-label": name}, h("header", {}, name, h("span", {class: "num"}, mine.length)), h("div", {class: "lane-cards"}, mine.map(card)),
        may("work.edit") && h("button", {type: "button", class: "lane-add", onclick: () => addTask(stage)}, icon("plus", true), "Add task"));
    }));
  };
  search.addEventListener("input", fill);
  fill();
  if (may("work.edit")) enableDrag(board, move);
  return h("div", {class: "view"}, h("div", {class: "toolbar"}, h("span", {class: "input-icon"}, icon("search", true), search), h("span", {class: "grow"}), may("work.edit") && button("Import", importTasks, {symbol: "plug"}), may("work.edit") && button("Add task", () => addTask(0), {kind: "primary", symbol: "plus"})),
    h("p", {class: "sr-only", id: "dragHelp"}, "Hold Ctrl and press an arrow key to move this card."),
    scroll("Board", board));
}
async function move(id, stage, before, keyboard) {
  const task = project.tasks.find(t => t.id === id), old = {stage: task.stage, position: task.position};
  if (before === id) return;
  // Show the move at once, then save it. Put the card back if saving fails.
  const others = project.tasks.filter(t => t.stage === stage && t.id !== id).sort((a, b) => a.position - b.position);
  const at = before ? others.findIndex(t => t.id === before) : others.length, low = others[at - 1]?.position ?? 0, high = others[at]?.position ?? low + 2048;
  Object.assign(task, {stage, position: (low + high) / 2});
  redraw(keyboard && id);
  try {
    Object.assign(task, await post(`/tasks/${id}/move`, {stage, before}));
    say(`${task.title} moved to ${STAGES[stage]}, position ${at + 1} of ${others.length + 1}`);
    if (selected?.id === id) setSide(taskPanel());
  } catch (error) { Object.assign(task, old); redraw(); toast(`The card was not moved. ${error.message}`); }
}
function redraw(focus) {
  const scroller = $("#board").parentElement, place = [scroller.scrollLeft, scroller.scrollTop];
  $("#board").closest(".view").replaceWith(boardView());
  $("#board").parentElement.scrollTo(...place);
  if (focus) document.querySelector(`.task[data-id="${focus}"]`)?.focus();
}
function taskFields(task = {}) {
  const f = {title: area({rows: 2, value: task.title || "", maxlength: 240}), description: area({rows: 5, value: task.description || ""}), owner: input({value: task.owner || "", placeholder: "Unassigned", list: "owners"}),
    priority: select(PRIORITY.map((p, i) => [i, p]).slice(1), task.priority || 2), points: input({type: "number", min: 0, value: task.points || ""}), due: input({type: "date", value: task.due || ""})};
  const owners = h("datalist", {id: "owners"}, [...new Set(project.tasks.map(t => t.owner).filter(Boolean))].map(o => h("option", {value: o})));
  return [f, [field("Title", f.title), field("Description", f.description), h("div", {class: "form-row"}, field("Owner", f.owner), field("Due", f.due)), h("div", {class: "form-row"}, field("Priority", f.priority), field("Points", f.points)), owners],
    () => ({title: f.title.value, description: f.description.value, owner: f.owner.value, due: f.due.value, priority: f.priority.value, points: f.points.value})];
}
function addTask(stage, seed) {
  const [, body, read] = taskFields(seed);
  dialog("Add task", body, {label: "Add task", submit: async () => { await post(`/projects/${project.id}/tasks`, {...read(), stage}); await reload(); }});
}
function taskPanel() {
  const task = selected, [, body, read] = taskFields(task), status = select(STAGES.map((s, i) => [i, s]), task.stage), error = h("p", {class: "error-text", role: "alert"});
  const saveBtn = h("button", {class: "btn btn-primary"}, "Save changes");
  const form = h("form", {class: "side-form stack", onsubmit: async event => {
    event.preventDefault();
    error.textContent = "";
    saveBtn.disabled = true;
    try {
      await put("/tasks/" + task.id, {...read(), version: task.version});
      if (Number(status.value) !== task.stage) await post(`/tasks/${task.id}/move`, {stage: Number(status.value), before: null});
      await reload();
      toast("Task saved");
    } catch (failure) { error.textContent = failure.message; saveBtn.disabled = false; }
  }}, field("Status", status), body, error, may("work.edit") && saveBtn);
  return panel(`Task #${task.number}`, form,
    task.source_url || task.links.length ? h("div", {class: "stack stack-tight"}, h("h3", {}, "Linked work"), task.source_url ? link(task.source_url, "Open the original item") : null, task.links.map(l => /^https?:/.test(l.target) ? link(l.target, l.label) : h("a", {href: "#" + l.target}, l.label))) : null,
    may("work.edit") && button("Delete task", () => confirmDialog("Delete this task?", task.title, "Delete task", async () => { await del("/tasks/" + task.id); selected = null; await reload(); }), {kind: "danger", symbol: "trash-2"}));
}
function planView() {
  const planned = project.tasks.reduce((sum, t) => sum + t.points, 0), done = project.tasks.filter(t => t.stage === 3).reduce((sum, t) => sum + t.points, 0);
  const dates = project.starts || project.ends ? `${project.starts || "No start"} to ${project.ends || "no end"}. ` : "";
  const summary = `${dates}${planned} ${project.capacity ? `of ${project.capacity} ` : ""}points planned, ${done} done.`;
  return h("div", {class: "view"}, h("div", {class: "toolbar"}, h("span", {class: "muted small"}, summary), project.capacity && planned > project.capacity ? h("span", {class: "tag tag-warning"}, `${plural(planned - project.capacity, "point")} over capacity`) : null, h("span", {class: "grow"}), may("work.edit") && button("Add task", () => addTask(0), {kind: "primary", symbol: "plus"})),
    scroll("Sprint plan", project.tasks.length ? table(["Task", "Status", "Owner", "Priority", "Points", "Due"], project.tasks.map(t => h("tr", {"aria-selected": t.id === selected?.id ? "true" : null},
      h("td", {}, h("button", {type: "button", class: "link truncate", onclick: () => { selected = t; render(); toggleOpen(); }}, `#${t.number} ${t.title}`)), h("td", {}, STAGES[t.stage]), h("td", {}, t.owner || h("span", {class: "muted"}, "Unassigned")),
      h("td", {}, h("span", {class: "level-label"}, level(t.priority), PRIORITY[t.priority])), h("td", {class: "num"}, t.points || ""), h("td", {}, t.due ? h("span", {class: isLate(t) ? "error-text" : ""}, t.due) : "")))) : empty("No tasks yet", "Add the first task, or import work from a connection.", may("work.edit") && button("Add task", () => addTask(0), {kind: "primary"}), may("work.edit") && button("Import", importTasks))));
}
const toggleOpen = () => setSide(taskPanel(), true);
function assistantView() {
  const log = h("div", {class: "thread"}), box = h("textarea", {rows: 2, placeholder: "Ask about this project", "aria-label": "Ask about this project"});
  const past = replies[project.id] ||= [];
  const model = recall("model");
  const intro = h("div", {}, empty("Ask about this project", "The assistant reads this board only. It can suggest tasks, and you decide what to add."));
  const show = () => { intro.hidden = past.length > 0; log.replaceChildren(...past.flatMap(entry => [h("div", {class: "msg-user"}, entry.question), h("article", {class: "msg-ai"}, entry.text === null ? h("p", {class: "thinking"}, "Reading the board") : [h("div", {class: "prose"}, markdown(entry.text)),
    entry.tasks.map(t => h("div", {class: "suggestion"}, h("div", {class: "grow"}, h("strong", {}, t.title), h("p", {class: "muted small"}, t.description)), may("work.edit") && button("Review and add", () => addTask(0, t), {symbol: "plus"})))])])); };
  const sendBtn = h("button", {class: "send", "aria-label": "Send"}, icon("arrow-up"));
  const ask = async question => {
    if (!question.trim() || sendBtn.disabled) return;
    const entry = {question, text: null, tasks: []};
    past.push(entry);
    show();
    sendBtn.disabled = true;
    try { Object.assign(entry, await post(`/projects/${project.id}/assist`, {question, model: chooser.value})); box.value = ""; say("Answer ready"); }
    catch (error) { past.pop(); toast(error.message); }
    sendBtn.disabled = false;
    show();
  };
  const chooser = select([["", "Add a model first"]], "", {class: "pick", "aria-label": "Model"});
  get("/models").then(models => { if (models.length) chooser.replaceChildren(...models.map(m => h("option", {value: m.id, selected: m.id === model}, m.name))); });
  show();
  const quick = ["Plan the sprint", "Draft a stand-up", "What could block us?"].map(q => h("button", {type: "button", class: "pick", onclick: () => ask(q)}, q));
  box.addEventListener("keydown", event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); ask(box.value); } });
  return h("div", {class: "view"}, h("div", {class: "scroll", tabindex: "0", role: "region", "aria-label": "Answers"}, intro, log),
    h("div", {class: "composer-wrap"}, h("form", {class: "composer", onsubmit: event => { event.preventDefault(); ask(box.value); }}, box, h("div", {class: "composer-tools"}, h("div", {class: "quick"}, quick), h("span", {class: "grow"}), chooser, sendBtn)), h("div", {class: "composer-foot"}, h("span", {}, "Answers are kept until you close this tab."))));
}
async function importTasks() {
  const {pickData} = await import("./connections.js");
  pickData("Import tasks", "Import selected", async rows => {
    const r = await post(`/projects/${project.id}/import`, {items: rows});
    toast(`${r.added} added${r.skipped ? `, ${r.skipped} already on the board` : ""}`);
    await reload();
  }, true);
}
function render() {
  if (!project) return layout({list: listView(), main: [head("Astra Orchestrator", "", [], {list: true}), scroll("Projects", empty("Plan your work in one place", "Create a project to get a sprint plan, a board and an assistant that reads it.", may("work.manage") && button("Create a project", () => editProject(), {kind: "primary"})))]});
  const views = {plan: planView, board: boardView, assistant: assistantView};
  layout({list: listView(), side: selected && tab !== "assistant" ? taskPanel() : null, main: [head(project.name, project.sprint, [may("work.manage") && iconButton("pencil", "Project details", () => editProject(project))], {plain: true, list: true, side: !!selected && tab !== "assistant"}), tabs("Astra Orchestrator", TABS, tab, id => go(project.id, id)), views[tab]()]});
}
export async function open(id, view) {
  projects = await get("/projects");
  const wanted = projects.find(p => p.id === id) || projects.find(p => p.id === recall("project")) || projects[0];
  tab = TABS.some(t => t[0] === view) ? view : tab;
  if (project?.id !== wanted?.id) { selected = null; filter = ""; }
  project = wanted ? await get("/projects/" + wanted.id) : null;
  if (project) { remember("project", project.id); selected = project.tasks.find(t => t.id === selected?.id) || null; }
  render();
}
/** Lets other sections attach a result to a task. */
export async function linkTask(kind, label, target) {
  const all = (await Promise.all((await get("/projects")).map(p => get("/projects/" + p.id)))).flatMap(p => p.tasks.filter(t => t.stage < 3).map(t => [t.id, `${p.name}: #${t.number} ${t.title}`.slice(0, 110)]));
  if (!all.length) return dialog("Link to a task", h("p", {}, "There are no open tasks. Create one in Astra Orchestrator first."));
  const chosen = select(all, all[0][0]);
  dialog("Link to a task", field("Task", chosen), {label: "Link", submit: async () => { await post(`/tasks/${chosen.value}/links`, {kind, label, target}); toast("Linked"); }});
}
export async function taskFromFinding(title, description) {
  const list = await get("/projects");
  if (!list.length) return dialog("Add to board", h("p", {}, "Create a project in Astra Orchestrator first."));
  const to = select(list.map(p => [p.id, p.name]), recall("project") || list[0].id), name = area({rows: 2, value: title}), text = area({value: description});
  dialog("Add to board", [field("Project", to), field("Title", name), field("Description", text)], {label: "Add task", submit: async () => { await post(`/projects/${to.value}/tasks`, {title: name.value, description: text.value, priority: 3, stage: 0}); toast("Added to the backlog"); }});
}
