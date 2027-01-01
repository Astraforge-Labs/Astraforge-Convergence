// SPDX-License-Identifier: AGPL-3.0-only
// The plan: sprints and the backlog as lists to drag tickets between, and the reports of closed sprints.
import {
  button,
  confirmDialog,
  del,
  dialog,
  field,
  h,
  icon,
  iconButton,
  input,
  area,
  may,
  post,
  put,
  say,
  scroll,
  select,
  table,
  toast,
} from "./ui.js";
import {enableDrag} from "./drag.js";

const sum = list => list.reduce((total, t) => total + t.points, 0),
  pts = n => `${n} ${n === 1 ? "point" : "points"}`;
const capacity = s => Object.values(s.people || {}).reduce((a, b) => a + b, 0);

export function planPage(project, people, {card, add, reload}) {
  const planner = may("work.plan"),
    order = list => list.sort((a, b) => a.rank - b.rank || a.number - b.number),
    list = h("div", {class: "plan", id: "plan"});
  const block = (id, title, tools, tasks, note) =>
    h(
      "section",
      {class: "plan-block", "aria-label": title},
      h("header", {}, h("h2", {}, title), h("span", {class: "muted small"}, note), h("span", {class: "grow"}), tools),
      h(
        "div",
        {class: "lane", "data-state": id, "data-row": "", "aria-label": title},
        h("div", {class: "lane-cards"}, tasks.map(card)),
        tasks.length ? null : h("p", {class: "muted small plan-empty"}, "Drop tickets here."),
      ),
    );
  const open = project.sprints.filter(s => s.state !== "closed"),
    closed = project.sprints.filter(s => s.state === "closed").reverse();
  for (const s of open) {
    const tasks = order(project.tasks.filter(t => t.sprint_id === s.id)),
      room = capacity(s),
      dates = s.starts || s.ends ? `${s.starts || "No start"} to ${s.ends || "no end"}, ` : "";
    list.append(
      block(
        s.id,
        s.name,
        [
          s.state === "active" ? h("span", {class: "tag tag-success"}, "Running") : null,
          room && sum(tasks) > room
            ? h("span", {class: "tag tag-warning"}, `${pts(sum(tasks) - room)} over capacity`)
            : null,
          h("button", {type: "button", class: "btn", onclick: () => capacityDialog(s, tasks)}, "Capacity"),
          planner && s.state === "planned"
            ? button(
                "Start sprint",
                async () => {
                  await post(`/sprints/${s.id}/start`);
                  toast(`${s.name} started`);
                  await reload();
                },
                {kind: "primary"},
              )
            : null,
          planner && s.state === "active" ? button("Close sprint", () => closeSprint(s, tasks, open, reload)) : null,
          planner && iconButton("pencil", `Change ${s.name}`, () => editSprint(project, people, reload, s)),
        ],
        tasks,
        `${dates}${pts(sum(tasks))}${room ? ` of ${room}` : ""}, ${pts(sum(tasks.filter(t => t.stage === 3)))} done`,
      ),
    );
    if (s.goal) list.lastChild.querySelector("header").after(h("p", {class: "muted small plan-goal"}, s.goal));
  }
  const rest = order(project.tasks.filter(t => !open.some(s => s.id === t.sprint_id) && t.stage < 3));
  list.append(
    block("", "Backlog", null, rest, `${rest.length} ${rest.length === 1 ? "ticket" : "tickets"}, ${pts(sum(rest))}`),
  );
  if (may("work.edit"))
    enableDrag(list, async (id, sprint, before, keyboard) => {
      if (before === id) return;
      try {
        await post(`/tasks/${id}/plan`, {sprint: sprint || null, before});
        say(`Moved to ${open.find(s => s.id === sprint)?.name || "the backlog"}`);
      } catch (error) {
        toast(error.message);
      }
      await reload();
      if (keyboard) document.querySelector(`#plan .task[data-id="${id}"]`)?.focus();
    });
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h(
        "p",
        {class: "sr-only", id: "dragHelp"},
        "Hold Ctrl and press up or down to change the order, left or right to change the sprint.",
      ),
      h("span", {class: "muted small"}, "Most important first. Drag a ticket to plan it."),
      h("span", {class: "grow"}),
      planner && button("Add sprint", () => editSprint(project, people, reload)),
      may("work.edit") && button("Add task", add, {kind: "primary", symbol: "plus"}),
    ),
    scroll(
      "Plan",
      list,
      closed.length
        ? h(
            "section",
            {class: "plan-block"},
            h("h2", {}, "Closed sprints"),
            closed.map(s => report(s, project.code)),
          )
        : null,
    ),
  );
}
function capacityDialog(s, tasks) {
  const names = [...new Set([...Object.keys(s.people || {}), ...tasks.map(t => t.owner || "Unassigned")])].sort();
  dialog(
    `Capacity in ${s.name}`,
    names.length
      ? table(
          ["Person", "Planned", "Capacity", "Free"],
          names.map(n => {
            const has = sum(tasks.filter(t => (t.owner || "Unassigned") === n)),
              room = s.people?.[n];
            return h(
              "tr",
              {},
              h("td", {}, n),
              h("td", {class: "num"}, has),
              h("td", {class: "num"}, room ?? "Not set"),
              h(
                "td",
                {class: "num"},
                room === undefined
                  ? ""
                  : has > room
                    ? h("span", {class: "tag tag-danger"}, `${has - room} too many`)
                    : room - has,
              ),
            );
          }),
        )
      : h("p", {}, "Nothing is planned yet."),
  );
}
function editSprint(project, people, reload, s) {
  const f = {
    name: input({value: s?.name || `Sprint ${project.sprints.length + 1}`, maxlength: 80}),
    goal: area({rows: 2, value: s?.goal || ""}),
    starts: input({type: "date", value: s?.starts || ""}),
    ends: input({type: "date", value: s?.ends || ""}),
  };
  const rows = h("div", {class: "stack stack-tight"}),
    add = (name = "", points = "") =>
      rows.append(
        h(
          "div",
          {class: "state-row"},
          input({value: name, list: "sprintPeople", placeholder: "Person or team", "aria-label": "Person or team"}),
          input({type: "number", min: 0, value: points, placeholder: "Points", "aria-label": "Points"}),
          iconButton("x", "Remove", event => event.target.closest(".state-row").remove()),
        ),
      );
  Object.entries(s?.people || {}).forEach(([n, p]) => add(n, p));
  const box = dialog(
    s ? "Change sprint" : "New sprint",
    [
      field("Name", f.name),
      field("Goal", f.goal),
      h("div", {class: "form-row"}, field("Starts", f.starts), field("Ends", f.ends)),
      h("h3", {}, "Capacity in points"),
      rows,
      h(
        "datalist",
        {id: "sprintPeople"},
        people.map(p => h("option", {value: p.name})),
      ),
      h(
        "div",
        {},
        button("Add person", () => add(), {symbol: "plus"}),
      ),
      s?.state === "planned"
        ? button(
            "Remove sprint",
            () => {
              box.close();
              confirmDialog("Remove this sprint?", "Its tickets go back to the backlog.", "Remove sprint", async () => {
                await del("/sprints/" + s.id);
                await reload();
              });
            },
            {kind: "danger"},
          )
        : null,
    ],
    {
      label: s ? "Save sprint" : "Add sprint",
      submit: async () => {
        const data = {
          ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])),
          people: Object.fromEntries([...rows.children].map(r => [...r.querySelectorAll("input")].map(i => i.value))),
        };
        s ? await put("/sprints/" + s.id, data) : await post(`/projects/${project.id}/sprints`, data);
        await reload();
      },
    },
  );
}
function closeSprint(s, tasks, open, reload) {
  const left = tasks.filter(t => t.stage < 3),
    to = select(
      [["", "Backlog"], ...open.filter(o => o.state === "planned").map(o => [o.id, o.name])],
      open.find(o => o.state === "planned")?.id || "",
    );
  dialog(
    `Close ${s.name}?`,
    [
      h("p", {}, `${tasks.length - left.length} of ${tasks.length} tickets are done. The report is kept as it is now.`),
      left.length ? field(`Move ${left.length} unfinished ${left.length === 1 ? "ticket" : "tickets"} to`, to) : null,
    ],
    {
      label: "Close sprint",
      submit: async () => {
        await post(`/sprints/${s.id}/close`, {to: to.value || null});
        await reload();
        toast(`${s.name} closed`);
      },
    },
  );
}
function report(s, code) {
  const r = s.end_report,
    group = (title, list) =>
      list.length
        ? h(
            "div",
            {},
            h("h3", {}, `${title} (${list.length})`),
            h(
              "ul",
              {},
              list.map(t => h("li", {}, `${code}-${t.number} ${t.title}, ${pts(t.points)}`)),
            ),
          )
        : null;
  return h(
    "details",
    {class: "sprint-report"},
    h(
      "summary",
      {},
      icon("chevron-right", true),
      h("strong", {}, s.name),
      h(
        "span",
        {class: "muted small"},
        `${r.done} of ${pts(r.planned)} done, closed ${new Date(r.time * 1000).toLocaleDateString()}`,
      ),
    ),
    h(
      "div",
      {class: "report-body"},
      Object.keys(r.people).length
        ? h(
            "p",
            {},
            Object.entries(r.people)
              .map(([n, p]) => `${n}: ${pts(p)}`)
              .join(", "),
          )
        : null,
      group("Done", r.finished),
      group("Not done", r.unfinished),
      group("Added after the start", r.added),
      group("Taken out", r.taken_out),
    ),
  );
}
