// SPDX-License-Identifier: AGPL-3.0-only
import {
  askedList,
  area,
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  facts,
  field,
  get,
  h,
  head,
  icon,
  input,
  layout,
  link,
  may,
  panel,
  post,
  put,
  scroll,
  select,
  setSide,
  table,
  tabs,
  when,
} from "./ui.js";

const TABS = [
  ["all", "All"],
  ["open", "Needs attention"],
];
export const SENSITIVITY = [
  ["unknown", "Not set"],
  ["public", "Public"],
  ["internal", "Internal"],
  ["confidential", "Confidential"],
  ["restricted", "Restricted"],
];
const STAGE = [
    ["", "Not set"],
    ["experimental", "Experimental"],
    ["production", "Production"],
    ["deprecated", "Deprecated"],
  ],
  IMPORTANCE = ["", "Low", "Normal", "High", "Critical"];
const word = (list, id) => list.find(x => x[0] === id)?.[1] || id;
let tab = "all",
  data = {applications: [], without_application: []},
  current = null;

const missing = a =>
  [
    !a.owner && "No owner",
    !a.repositories.length && "No repository",
    !a.reviewers.length && "No reviewers",
    a.sensitivity === "unknown" && "Data sensitivity not set",
  ].filter(Boolean);
function edit(existing, start = {}) {
  const v = {
    name: "",
    description: "",
    owner: "",
    importance: 2,
    sensitivity: "unknown",
    stage: "",
    environments: [],
    reviewers: [],
    repositories: [],
    links: [],
    ...existing,
    ...start,
  };
  const f = {
    name: input({value: v.name, maxlength: 120}),
    owner: input({value: v.owner, maxlength: 120}),
    description: area({value: v.description, rows: 3}),
    importance: select(
      [1, 2, 3, 4].map(n => [String(n), IMPORTANCE[n]]),
      String(v.importance),
    ),
    sensitivity: select(SENSITIVITY, v.sensitivity),
    stage: select(STAGE, v.stage),
    repositories: area({value: v.repositories.join("\n"), rows: 3, placeholder: "owner/name"}),
    reviewers: input({value: v.reviewers.join(", ")}),
    environments: input({value: v.environments.join(", "), placeholder: "Test, Production"}),
    links: area({value: v.links.map(k => `${k.title} ${k.url}`).join("\n"), rows: 2, placeholder: "Runbook https://…"}),
  };
  dialog(
    existing ? "Edit application" : "Add application",
    [
      field("Name", f.name),
      field("Owner", f.owner, "The person or group that answers for it."),
      field("Description", f.description),
      h(
        "div",
        {class: "form-row"},
        field("Importance", f.importance),
        field("Data sensitivity", f.sensitivity),
        field("Stage", f.stage),
      ),
      field("Repositories", f.repositories, "One on each line."),
      field("Reviewers", f.reviewers, "Who should look at changes. Separate names with commas."),
      field("Environments", f.environments),
      field("Links", f.links, "One on each line: a title, then the address."),
    ],
    {
      wide: true,
      label: existing ? "Save changes" : "Add application",
      submit: async () => {
        const body = Object.fromEntries(Object.entries(f).map(([k, box]) => [k, box.value]));
        body.links = f.links.value
          .split("\n")
          .map(l => l.trim())
          .filter(Boolean)
          .map(l => {
            const at = l.search(/https?:\/\//);
            return at < 0 ? {title: l, url: ""} : {title: l.slice(0, at).trim(), url: l.slice(at)};
          });
        const made = existing ? await put("/applications/" + existing.id, body) : await post("/applications", body);
        await load(made.id);
      },
    },
  );
}
function importFile() {
  const file = h("input", {type: "file", class: "input", accept: ".yaml,.yml"});
  dialog(
    "Import from Backstage",
    [
      h(
        "p",
        {class: "muted"},
        "Choose a catalog-info.yaml. Applications with the same name are updated. What the file does not say stays as it is.",
      ),
      field("File", file),
    ],
    {
      label: "Import",
      submit: async () => {
        if (!file.files[0]) throw new Error("Choose a file.");
        const r = await post("/applications/import", {text: await file.files[0].text()});
        await load();
        dialog("Import finished", [
          h("p", {}, `${r.added} added, ${r.updated} updated.`),
          r.skipped.length
            ? [
                h("p", {}, "These entries are not applications and were left out:"),
                h(
                  "ul",
                  {},
                  r.skipped.map(s => h("li", {}, s)),
                ),
              ]
            : null,
        ]);
      },
    },
  );
}
function sidePanel() {
  const a = current,
    list = (title, items) => (items.length ? h("div", {class: "side-list"}, h("h3", {}, title), items) : null);
  return panel(
    "Application",
    h("strong", {}, a.name),
    a.description && h("p", {}, a.description),
    missing(a).length
      ? h("p", {class: "note note-warning"}, icon("info", true), h("span", {}, missing(a).join(". ") + "."))
      : null,
    facts([
      ["Owner", a.owner || "None"],
      ["Reviewers", a.reviewers.join(", ") || "None"],
      ["Importance", IMPORTANCE[a.importance]],
      ["Data sensitivity", word(SENSITIVITY, a.sensitivity)],
      ["Stage", word(STAGE, a.stage)],
      ["Environments", a.environments.join(", ") || "None"],
    ]),
    list(
      "Repositories",
      a.repositories.map(r => h("div", {class: "mono small"}, r)),
    ),
    list(
      "Links",
      a.links.map(k => h("div", {}, link(k.url, k.title))),
    ),
    list(
      "Projects",
      a.projects.map(p => h("a", {href: "#orchestrator/" + p.id}, p.name)),
    ),
    list(
      "Pull requests",
      a.pulls.map(p => h("div", {}, link(p.url, `#${p.number} ${p.title}`))),
    ),
    list(
      "Scans",
      a.scans
        .slice(0, 5)
        .map(s =>
          h(
            "div",
            {class: "small"},
            `${s.repo} ${s.branch}, ${s.findings} ${s.findings === 1 ? "finding" : "findings"}, ${when(s.created)}`,
          ),
        ),
    ),
    may("application.manage")
      ? h(
          "div",
          {class: "btn-row"},
          button("Edit", () => edit(a), {symbol: "pencil"}),
          button(
            "Remove",
            () =>
              confirmDialog(
                "Remove this application?",
                `${a.name} leaves the catalogue. Its scans, projects and pull requests stay.`,
                "Remove",
                async () => {
                  await del("/applications/" + a.id);
                  await load();
                },
              ),
            {kind: "danger"},
          ),
        )
      : null,
  );
}
function allView() {
  const kept = askedList("applications", data.applications, {
    words: a => `${a.name} ${a.owner} ${a.repositories.join(" ")}`,
  });
  const row = a =>
    h(
      "tr",
      {"aria-selected": a.id === current?.id ? "true" : null},
      h("td", {}, h("button", {type: "button", class: "link truncate", onclick: () => pick(a.id)}, a.name)),
      h("td", {}, a.owner || h("span", {class: "tag tag-warning"}, "No owner")),
      h("td", {}, IMPORTANCE[a.importance]),
      h("td", {}, word(SENSITIVITY, a.sensitivity)),
      h("td", {class: "muted"}, a.repositories.length === 1 ? a.repositories[0] : a.repositories.length || "None"),
    );
  return h(
    "div",
    {class: "view"},
    kept.bar,
    h("div", {class: "toolbar"}, kept.tools),
    scroll(
      "Applications",
      data.applications.length
        ? kept.table(["Name", "Owner", "Importance", "Data sensitivity", "Repositories"], shown => shown.map(row))
        : empty(
            "Know what you run",
            "List each application with its owner and repositories. Scans, projects and pull requests then lead to the right people.",
            may("application.manage") && button("Add application", () => edit(), {kind: "primary"}),
            may("application.manage") && button("Import from Backstage", importFile),
          ),
    ),
  );
}
function openView() {
  const bad = data.applications.filter(a => missing(a).length),
    loose = data.without_application;
  if (!bad.length && !loose.length)
    return scroll(
      "Needs attention",
      empty(
        "Nothing is missing",
        "Every application has an owner, reviewers and a repository, and every scanned repository belongs to an application.",
      ),
    );
  return scroll(
    "Needs attention",
    h(
      "div",
      {class: "stack"},
      bad.length
        ? table(
            ["Application", "What is missing"],
            bad.map(a =>
              h(
                "tr",
                {},
                h("td", {}, h("button", {type: "button", class: "link truncate", onclick: () => pick(a.id)}, a.name)),
                h("td", {}, missing(a).join(", ")),
              ),
            ),
          )
        : null,
      loose.length
        ? table(
            ["Repository without an application", "Last scan", "Action"],
            loose.map(r =>
              h(
                "tr",
                {},
                h("td", {class: "mono"}, r.repo),
                h("td", {class: "muted"}, when(r.scanned)),
                h(
                  "td",
                  {},
                  may("application.manage") &&
                    button("Add application", () =>
                      edit(null, {name: r.repo.split("/").at(-1), repositories: [r.repo]}),
                    ),
                ),
              ),
            ),
          )
        : null,
    ),
  );
}
async function pick(id) {
  current = await get("/applications/" + id);
  render();
  setSide(sidePanel(), true);
}
function render() {
  const count = data.applications.filter(a => missing(a).length).length + data.without_application.length,
    names = [TABS[0], ["open", count ? `Needs attention (${count})` : "Needs attention"]];
  layout({
    side: current && sidePanel(),
    main: [
      head(
        "Applications",
        "",
        may("application.manage")
          ? [
              button("Import", importFile, {symbol: "upload"}),
              button("Add application", () => edit(), {kind: "primary", symbol: "plus"}),
            ]
          : [],
        {plain: true, side: !!current},
      ),
      tabs("Applications", names, tab, id => {
        location.hash = "applications/" + id;
      }),
      tab === "all" ? allView() : openView(),
    ],
  });
}
async function load(id) {
  data = await get("/applications");
  const wanted = id || (data.applications.some(a => a.id === current?.id) ? current.id : null);
  current = wanted ? await get("/applications/" + wanted) : null;
  render();
}
export async function open(view, id) {
  tab = TABS.some(t => t[0] === view) ? view : "all";
  await load(id);
}
