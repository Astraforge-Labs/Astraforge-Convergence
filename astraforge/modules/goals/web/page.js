// SPDX-License-Identifier: AGPL-3.0-only
// Goals: what is done, what is next, and what waits for whom.
import {
  button,
  confirmDialog,
  dialog,
  empty,
  field,
  get,
  h,
  head,
  icon,
  input,
  layout,
  may,
  post,
  put,
  scroll,
  select,
  toast,
  when,
} from "/js/ui.js";
import {planCard} from "/js/agree.js";

const STATE = {
  running: ["Goes on by itself", ""],
  waiting: ["Waits for you", "tag-warning"],
  paused: ["Paused", ""],
  done: ["Reached", "tag-success"],
  stopped: ["Stopped", ""],
};
const RESULT = {
  fixed: ["Proven", "tag-success"],
  silenced: ["Only silenced", "tag-warning"],
  open: ["Still there", "tag-danger"],
  decided: ["Decided", ""],
};
const tag = (map, id) => h("span", {class: "tag " + map[id][1]}, map[id][0]);

function start() {
  const f = {
    title: input({maxlength: 160, placeholder: "Ready for the release"}),
    severity: select(
      [
        ["critical", "Critical"],
        ["high", "High and critical"],
        ["medium", "Medium and higher"],
        ["low", "All"],
      ],
      "critical",
    ),
    repository: input({placeholder: "All repositories"}),
    due: input({type: "date"}),
    environment: input({placeholder: "Live"}),
    version: input({maxlength: 80, placeholder: "2.4"}),
  };
  dialog(
    "Fix issues, up to the release",
    [
      h(
        "p",
        {class: "muted"},
        "Finds the open security issues, gives them to their owners, waits for the fixes, proves them with a new scan, and tells you when you can release. It asks you before each change.",
      ),
      field("Name", f.title),
      h("div", {class: "form-row"}, field("Issues", f.severity), field("Repository", f.repository)),
      field("Owners have time until", f.due),
      h(
        "div",
        {class: "form-row"},
        field("Release to", f.environment, "Leave it empty to stop after the proof."),
        field("Version", f.version),
      ),
    ],
    {
      label: "Start",
      submit: async () => {
        const made = await post("/goals", Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])));
        location.hash = "goals/" + made.id;
      },
    },
  );
}
async function trackProject() {
  const projects = await get("/projects");
  if (!projects.length) return dialog("Track a project", h("p", {}, "Create a project with tickets first."));
  const project = select(projects.map(p => [p.id, p.name])),
    title = input({maxlength: 160, placeholder: "Deliver this project"}),
    ends = input({type: "date"});
  dialog(
    "Track a project",
    [
      field("Project", project),
      field("Goal name", title),
      field("Target date", ends),
      h(
        "p",
        {class: "muted small"},
        "Tracks completion of the project's actual tickets. Deleted or inaccessible work does not count as completed.",
      ),
    ],
    {
      label: "Start",
      submit: async () => {
        const made = await post("/goals", {
          title: title.value || "Deliver " + project.selectedOptions[0].textContent,
          ends: ends.value,
          steps: [{kind: "project_done", project_id: project.value}],
        });
        location.hash = "goals/" + made.id;
      },
    },
  );
}
const step = (s, n) =>
  h(
    "li",
    {class: "goal-step", "data-state": s.state},
    h(
      "span",
      {class: "goal-mark"},
      s.state === "done" ? icon("check", true) : s.state === "now" ? icon("clock", true) : null,
      h("span", {class: "sr-only"}, s.state === "done" ? "Done: " : s.state === "now" ? "Now: " : "Later: "),
    ),
    h(
      "div",
      {class: "grow"},
      h("h3", {}, s.title),
      s.note ? h("p", {class: "muted small"}, s.note) : null,
      s.results.length
        ? h(
            "ul",
            {class: "goal-results"},
            s.results.map(r =>
              h(
                "li",
                {},
                tag(RESULT, r.result),
                h("a", {href: "#open/issue/" + r.id}, r.title),
                h("span", {class: "small muted"}, r.why),
              ),
            ),
          )
        : null,
      s.proofs.length
        ? h(
            "p",
            {class: "small"},
            icon("shield-check", true),
            ` The comparison is signed and kept${s.proofs.length > 1 ? `, ${s.proofs.length} repositories` : ""}.`,
          )
        : null,
      s.plan ? planCard(s.plan) : null,
    ),
  );

async function one(id) {
  const g = await get("/goals/" + id),
    again = () => open(id),
    state = to => async () => {
      await post(`/goals/${id}/state`, {state: to});
      await again();
    };
  const change = () => {
    const title = input({value: g.title, maxlength: 160}),
      ends = input({type: "date", value: g.ends || ""});
    dialog("Change the goal", [field("Name", title), field("Reach it until", ends)], {
      submit: async () => {
        await put("/goals/" + id, {title: title.value, ends: ends.value});
        await again();
      },
    });
  };
  const share = async () => {
    const {teams} = await get("/me"),
      able = teams.filter(t => t.permissions.includes("work.edit")),
      to = select(
        [
          ["", "Only me"],
          ...(able.length ? able.map(t => [t.id, t.name]) : [["personal", "Everyone who uses this copy"]]),
        ],
        g.shared ? g.team : "",
      );
    dialog(
      "Share",
      [
        field("Who can follow it", to),
        h("p", {class: "muted small"}, "They see the steps and what happened. Only you can say yes, pause or stop it."),
      ],
      {
        submit: async () => {
          await post(`/goals/${id}/share`, {team: to.value});
          toast("Saved");
          await again();
        },
      },
    );
  };
  const live = ["running", "waiting", "paused"].includes(g.state);
  layout({
    main: [
      head(
        g.title,
        g.own ? "" : `By ${g.author}`,
        g.own
          ? [
              live &&
                (g.state === "paused"
                  ? button("Go on", state("running"), {kind: "primary"})
                  : button("Pause", state("paused"))),
              button("Change", change),
              button("Share", share),
              live &&
                button(
                  "Stop",
                  () =>
                    confirmDialog(
                      "Stop this goal?",
                      "What was done stays. The goal cannot go on afterwards.",
                      "Stop",
                      async () => {
                        await post(`/goals/${id}/state`, {state: "stopped"});
                        await again();
                      },
                    ),
                  {kind: "danger"},
                ),
            ]
          : [],
        {plain: true},
      ),
      scroll(
        g.title,
        h(
          "div",
          {class: "goal"},
          h(
            "div",
            {class: "goal-now", role: "status"},
            tag(STATE, g.state),
            h("span", {}, g.needs || (g.ends ? `Until ${g.ends}` : "")),
          ),
          h(
            "div",
            {class: "goal-grid"},
            h("ol", {class: "goal-steps"}, g.steps.map(step)),
            h(
              "section",
              {class: "goal-events", "aria-label": "What happened"},
              h("h2", {}, "What happened"),
              h(
                "ul",
                {},
                g.events.map(e => h("li", {}, h("span", {class: "small muted"}, when(e.time)), h("div", {}, e.text))),
              ),
            ),
          ),
        ),
      ),
    ],
  });
}
export async function open(id) {
  if (id) return one(id);
  const {goals} = await get("/goals"),
    add = may("goal.run") ? button("Security goal", start, {symbol: "plus"}) : null,
    track =
      may("goal.run") && may("work.read")
        ? button("Track project", trackProject, {kind: "primary", symbol: "plus"})
        : null;
  layout({
    main: [
      head("Goals", "Work that goes on for days, step by step", [add, track], {plain: true}),
      scroll(
        "Goals",
        goals.length
          ? h(
              "table",
              {class: "grid-table"},
              h(
                "thead",
                {},
                h(
                  "tr",
                  {},
                  ["Goal", "State", "Step", "Until", "Last look"].map(t => h("th", {scope: "col"}, t)),
                ),
              ),
              h(
                "tbody",
                {},
                goals.map(g =>
                  h(
                    "tr",
                    {},
                    h(
                      "td",
                      {},
                      h("a", {href: "#goals/" + g.id}, g.title),
                      g.own ? null : h("div", {class: "small muted"}, "By " + g.author),
                    ),
                    h(
                      "td",
                      {},
                      tag(STATE, g.state),
                      g.needs ? h("div", {class: "small muted truncate"}, g.needs) : null,
                    ),
                    h("td", {class: "num"}, `${Math.min(g.place + 1, g.steps)} of ${g.steps}`),
                    h("td", {}, g.ends || ""),
                    h("td", {class: "muted"}, when(g.updated)),
                  ),
                ),
              ),
            )
          : empty(
              "No goals yet",
              "Say in the chat what you want to reach, for example: find our critical issues, give them to the owners, prove the fixes, and tell me when we can release.",
              add,
            ),
      ),
    ],
  });
}
document.addEventListener("work", () => {
  const id = location.hash.match(/^#goals\/([0-9a-f]{32})$/)?.[1];
  if (id && !document.querySelector("dialog[open]"))
    setTimeout(() => {
      if (location.hash === "#goals/" + id) one(id).catch(() => {});
    }, 5200);
}); // the goal goes on after a yes
