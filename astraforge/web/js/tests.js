// SPDX-License-Identifier: AGPL-3.0-only
// Test results and the items they cover.
import {
  button,
  dialog,
  empty,
  field,
  get,
  h,
  icon,
  input,
  may,
  post,
  scroll,
  select,
  table,
  toast,
  when,
} from "./ui.js";

const STATE = {
  failed: ["Failed", "tag-danger", "x"],
  untested: ["No test", "tag-warning", "info"],
  passed: ["Passed", "tag-success", "check"],
};
function add(again) {
  const f = {
      repo: input({placeholder: "owner/repository"}),
      branch: input({value: "main"}),
      commit: input({maxlength: 64, placeholder: "Full commit, 40 characters"}),
      name: input({value: "Tests", maxlength: 80}),
    },
    file = h("input", {type: "file", class: "input", accept: ".xml"});
  dialog(
    "Add test results",
    [
      h(
        "p",
        {class: "muted small"},
        "Use a JUnit XML file. A test covers a ticket when its name holds the number, such as PAY-12 or PAY_12.",
      ),
      h("div", {class: "form-row"}, field("Repository", f.repo), field("Branch", f.branch)),
      field("Commit", f.commit, "A release needs results for exactly its commit."),
      field("Name", f.name),
      field("File", file),
    ],
    {
      label: "Add results",
      submit: async () => {
        if (!file.files[0]) throw new Error("Choose a file.");
        const r = await post("/tests", {
          ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])),
          text: await file.files[0].text(),
        });
        toast(`${r.passed} passed, ${r.failed} failed, ${r.tickets} tickets covered`);
        await again();
      },
    },
  );
}
async function fromService(again) {
  const all = !may("connection.read")
    ? []
    : (await get("/connections")).filter(c => ["testrail", "azure-devops"].includes(c.connector));
  if (!all.length)
    return dialog("Read from a test service", h("p", {}, "Add TestRail or Azure DevOps in Connections first."));
  const c = select(
      all.map(x => [x.id, x.name]),
      all[0].id,
    ),
    project = input({}),
    run = input({inputmode: "numeric"}),
    repo = input({placeholder: "owner/repository"}),
    commit = input({maxlength: 64});
  dialog(
    "Read from a test service",
    [
      field("Connection", c),
      field("Project", project, "Only for Azure DevOps."),
      field("Run number", run, "The first 200 tests of the run are read. Nothing is changed there."),
      h("div", {class: "form-row"}, field("Repository", repo), field("Commit", commit)),
    ],
    {
      label: "Read results",
      submit: async () => {
        await post("/tests/from-service", {
          connection: c.value,
          project: project.value,
          run: run.value,
          repo: repo.value,
          commit: commit.value,
        });
        await again();
      },
    },
  );
}
async function show(id) {
  const r = await get("/tests/" + id);
  dialog(
    `${r.name}, ${r.repo}`,
    h(
      "div",
      {class: "dialog-scroll", tabindex: "0"},
      table(
        ["Test", "Result", "Message"],
        r.cases.map(c =>
          h(
            "tr",
            {},
            h("td", {class: "wrap"}, c.name, h("div", {class: "muted small"}, c.suite)),
            h("td", {}, c.result),
            h("td", {class: "wrap small"}, c.message),
          ),
        ),
      ),
    ),
    {wide: true},
  );
}
export async function testsPage(project, types, run, openTask, again) {
  const {items, runs} = await get(`/projects/${project.id}/tests`),
    missing = items.filter(t => t.state === "untested").length;
  if (run) show(run).catch(e => toast(e.message));
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h(
        "span",
        {class: "muted small"},
        items.length ? `${items.length - missing} of ${items.length} items have a test.` : "No items yet.",
      ),
      h("span", {class: "grow"}),
      may("work.edit") &&
        may("connection.use") &&
        button("Read from a service", () => fromService(again), {symbol: "plug"}),
      may("work.edit") && button("Add results", () => add(again), {kind: "primary", symbol: "upload"}),
    ),
    scroll(
      "Tests",
      items.length
        ? table(
            ["Item", "Type", "Tests", "Result"],
            items
              .sort(
                (a, b) =>
                  Object.keys(STATE).indexOf(a.state) - Object.keys(STATE).indexOf(b.state) || a.number - b.number,
              )
              .map(t => {
                const [word, tone, symbol] = STATE[t.state];
                return h(
                  "tr",
                  {},
                  h(
                    "td",
                    {},
                    h(
                      "button",
                      {type: "button", class: "link truncate", onclick: () => openTask(t.id)},
                      `${project.code}-${t.number} ${t.title}`,
                    ),
                  ),
                  h("td", {class: "muted"}, types[t.type]),
                  h("td", {class: "num"}, t.tests.passed + t.tests.failed + t.tests.skipped || ""),
                  h("td", {}, h("span", {class: "tag " + tone}, icon(symbol, true), word)),
                );
              }),
          )
        : empty("No items yet", "Add tasks to the board first."),
      runs.length
        ? h(
            "section",
            {},
            h("h2", {class: "pad"}, "Results of this team"),
            table(
              ["Run", "Repository", "Commit", "Passed", "Failed", "Skipped", "When"],
              runs.map(r =>
                h(
                  "tr",
                  {},
                  h("td", {}, h("button", {type: "button", class: "link-btn", onclick: () => show(r.id)}, r.name)),
                  h("td", {}, r.repo),
                  h("td", {class: "mono"}, r.commit.slice(0, 7)),
                  h("td", {class: "num"}, r.passed),
                  h("td", {class: "num"}, r.failed ? h("span", {class: "tag tag-danger"}, r.failed) : 0),
                  h("td", {class: "num"}, r.skipped),
                  h("td", {class: "muted"}, when(r.created)),
                ),
              ),
            ),
          )
        : null,
    ),
  );
}
