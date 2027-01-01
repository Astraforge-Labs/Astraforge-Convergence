// SPDX-License-Identifier: AGPL-3.0-only
import {
  $,
  alongside,
  approve,
  area,
  button,
  detailsFirst,
  dialog,
  empty,
  facts,
  failed,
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
  recall,
  remember,
  scroll,
  section,
  select,
  table,
  tabs,
  toast,
} from "./ui.js";
import {branchSelect, chosen, ready, repoForm, where} from "./repo.js";
import {download} from "./files.js";

import {changePanel, changesView, releasesView} from "./releases.js";

const TABS = [
  ["releases", "Releases"],
  ["changes", "Changes"],
  ["pipelines", "Pipelines"],
  ["infrastructure", "Infrastructure"],
  ["policies", "Policies"],
  ["runs", "Runs"],
];
const STAGE = {
  build: ["Build", "Package"],
  test: ["Test", "Your tests"],
  scan: ["Scan", "Dependencies"],
  approve: ["Approve", "Before release"],
  deploy: ["Deploy", "Your command"],
};
const HELP = {
  build: "Installs locked dependencies and saves one package.",
  test: "Runs your tests. A failure stops the pipeline.",
  scan: "Stops the pipeline when a dependency has a known serious problem.",
  approve: "Waits for a person. You add the reviewers in GitHub or Azure DevOps.",
  deploy: "Runs your command with the package from the Build stage.",
};
let change = null,
  release = null,
  tab = "releases",
  plan = recall("pipeline", {
    target: "github",
    stack: "python",
    stages: ["build", "test", "scan", "approve", "deploy"],
    branch: "main",
    command: "./deploy.ps1",
  }),
  selected = "build",
  built = null,
  starters = [],
  file = null,
  texts = {};

const code = (lines, isLit = () => false) =>
  h(
    "div",
    {class: "scroll code-pane", tabindex: "0", role: "region", "aria-label": "File"},
    h(
      "div",
      {class: "diff yaml"},
      lines.map((l, i) =>
        h("div", {class: isLit(l) ? "lit" : ""}, h("span", {}, i + 1), h("span"), h("span", {}, l.text)),
      ),
    ),
  );
async function useFile(path, text) {
  const saveCopy = () => download(text, path.split("/").at(-1));
  if (!ready())
    return dialog("Add to a repository", [
      h("p", {}, "Connect GitHub and choose a repository on the left to add this file to a draft pull request."),
      button("Download the file", saveCopy, {symbol: "download"}),
    ]);
  const name = input({value: path}),
    {info} = await branchSelect(() => {}),
    branch = select(info.branches, chosen.branch);
  dialog(
    "Add to " + chosen.repo,
    [
      field("File path", name),
      field("Start from branch", branch),
      h(
        "p",
        {class: "muted small"},
        `This saves a draft in ${section("workbench")}. You review it there before anything is sent.`,
      ),
      button("Download instead", saveCopy, {symbol: "download"}),
    ],
    {
      label: "Add to Workbench",
      submit: async () => {
        const r = await post("/code/add", {...where(), branch: branch.value, path: name.value.trim(), content: text});
        (await import("./repo.js")).choose({branch: branch.value});
        (await import("./workbench.js")).reset();
        toast(
          r.replaces
            ? "Draft saved. It replaces an existing file, so check the review."
            : `Draft saved in ${section("workbench")}`,
        );
        location.hash = "workbench";
      },
    },
  );
}
async function pipelinesView() {
  let error = "";
  try {
    built = await post("/deploy/build", plan);
  } catch (failure) {
    built = null;
    error = failure.message;
  }
  remember("pipeline", plan);
  const set = key => event => {
    plan[key] = event.target.value;
    render();
  };
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      select(
        [
          ["github", "GitHub Actions"],
          ["azure", "Azure Pipelines"],
        ],
        plan.target,
        {class: "select select-auto", "aria-label": "Pipeline type", onchange: set("target")},
      ),
      select(
        [
          ["python", "Python"],
          ["node", "Node.js"],
          ["dotnet", ".NET"],
        ],
        plan.stack,
        {class: "select select-auto", "aria-label": "Project type", onchange: set("stack")},
      ),
      h("span", {class: "mono small grow truncate"}, built?.path || ""),
      built &&
        may("code.edit") &&
        button("Use this file", () => useFile(built.path, built.text), {kind: "primary", symbol: "git-pull-request"}),
    ),
    h(
      "div",
      {class: "flow", role: "group", "aria-label": "Pipeline stages"},
      Object.entries(STAGE).map(([id, [name, note]]) =>
        h(
          "button",
          {
            type: "button",
            class: plan.stages.includes(id) ? "" : "off",
            "aria-pressed": String(id === selected),
            onclick: () => {
              selected = id;
              render(true);
            },
          },
          name,
          h("small", {}, plan.stages.includes(id) ? note : "Off"),
        ),
      ),
    ),
    built
      ? [
          built.notes.map(n =>
            h("div", {class: "pad"}, h("p", {class: "note note-warning"}, icon("info", true), h("span", {}, n))),
          ),
          code(built.lines, l => l.stage === selected),
        ]
      : h(
          "div",
          {class: "pad"},
          h("p", {class: "note note-danger", role: "alert"}, icon("info", true), h("span", {}, error)),
        ),
  );
}
function stagePanel() {
  const on = plan.stages.includes(selected),
    toggle = value => {
      plan.stages = value ? [...new Set([...plan.stages, selected])] : plan.stages.filter(s => s !== selected);
      render(true);
    };
  return panel(
    STAGE[selected][0],
    h("p", {class: "muted small"}, HELP[selected]),
    h(
      "div",
      {class: "row"},
      h("strong", {class: "grow"}, "Use this stage"),
      h(
        "div",
        {class: "segment", role: "group", "aria-label": "Use this stage"},
        h("button", {type: "button", "aria-pressed": String(on), onclick: () => toggle(true)}, "On"),
        h("button", {type: "button", "aria-pressed": String(!on), onclick: () => toggle(false)}, "Off"),
      ),
    ),
    selected === "deploy" && on
      ? field(
          "Deploy command",
          input({
            value: plan.command,
            onchange: e => {
              plan.command = e.target.value;
              render();
            },
          }),
          "A script in your repository. It runs only after the earlier stages pass.",
        )
      : null,
    selected === "build"
      ? field(
          "Starts when this branch changes",
          input({
            value: plan.branch,
            onchange: e => {
              plan.branch = e.target.value.trim();
              render();
            },
          }),
        )
      : null,
    h(
      "p",
      {class: "note"},
      icon("info", true),
      h("span", {}, "Actions are pinned to exact versions, and the default permission is read-only."),
    ),
  );
}
function starterView(group, folder, about) {
  const items = starters.filter(s => s.group === group);
  if (!items.includes(file)) file = items[0];
  const box = h("textarea", {
    class: "editor code-pane",
    spellcheck: "false",
    wrap: "off",
    "aria-label": "Editing " + file.name,
    value: texts[file.id] ?? file.text,
    oninput: e => {
      texts[file.id] = e.target.value;
    },
  });
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      select(
        items.map(s => [s.id, s.name]),
        file.id,
        {
          class: "select select-auto",
          "aria-label": "File",
          onchange: e => {
            file = items.find(s => s.id === e.target.value);
            render();
          },
        },
      ),
      h("span", {class: "muted small grow truncate"}, file.about),
      may("code.edit") && button("Change with AI", () => draft(), {symbol: "sparkles"}),
      may("code.edit") &&
        button("Use this file", () => useFile(`${folder}/${file.name}`, box.value), {
          kind: "primary",
          symbol: "git-pull-request",
        }),
    ),
    h("p", {class: "pad muted small"}, about),
    box,
  );
}
async function draft() {
  const models = await get("/models"),
    request = area({placeholder: "For example: also allow the region Central India only"}),
    model = select(
      models.map(m => [m.id, m.name]),
      recall("model") || models[0]?.id,
    );
  if (!models.length) return dialog("Change with AI", h("p", {}, "Add an AI model in Models first."));
  const {diffView} = await import("./agree.js"),
    target = file,
    content = texts[file.id] ?? file.text;
  dialog("Change " + file.name, [field("What should change?", request), field("Model", model)], {
    label: "Propose change",
    busy: "Asking the model",
    submit: async () => {
      const r = await post("/code/propose", {model: model.value, path: target.name, content, request: request.value});
      setTimeout(() =>
        dialog("Proposed change", h("div", {class: "dialog-scroll", tabindex: "0"}, diffView(r.lines)), {
          label: "Use this change",
          wide: true,
          submit: () => {
            texts[target.id] = r.content;
            render();
          },
        }),
      );
    },
  });
}
const RESULT = {
  success: ["Passed", "success", "check"],
  failure: ["Failed", "danger", "x"],
  cancelled: ["Cancelled", "", "x"],
  skipped: ["Skipped", "", "info"],
  waiting: ["Waiting for approval", "warning", "clock"],
};
async function runsView() {
  if (!ready())
    return scroll(
      "Runs",
      empty("Choose a repository", "Connect GitHub and choose a repository on the left to see its runs."),
    );
  let data;
  try {
    data = await post("/deploy/runs", where());
  } catch (error) {
    return scroll("Runs", failed(error, render));
  }
  const start = async () => {
    if (!data.workflows.length)
      return dialog("Run a pipeline", h("p", {}, "This repository has no active workflows yet."));
    const {info} = await branchSelect(() => {}),
      workflow = select(
        data.workflows.map(w => [w.id, w.name]),
        data.workflows[0].id,
      ),
      branch = select(info.branches, info.default);
    dialog("Run a pipeline", [field("Pipeline", workflow), field("Branch", branch)], {
      label: "Continue",
      submit: async () => {
        const ticket = await post("/deploy/prepare", {
          ...where(),
          workflow: Number(workflow.value),
          branch: branch.value,
        });
        setTimeout(() =>
          approve(
            ticket,
            [
              facts(ticket.details.map(d => [d.label, d.value])),
              h("p", {class: "note note-warning"}, icon("info", true), h("span", {}, "This may release software.")),
            ],
            "Run pipeline",
            () => render(),
          ),
        );
      },
    });
  };
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: "muted small"}, "Latest GitHub Actions runs"),
      h("span", {class: "grow"}),
      button("Refresh", () => render(), {symbol: "refresh-cw"}),
      may("pipeline.run") && button("Run pipeline", start, {symbol: "play"}),
    ),
    scroll(
      "Runs",
      data.runs.length
        ? table(
            ["Pipeline", "Branch", "Result", "Started"],
            data.runs.map(r => {
              const [word, tone, symbol] = RESULT[r.result] || ["Running", "", "clock"];
              return h(
                "tr",
                {},
                h("td", {}, link(r.url, r.name)),
                h("td", {class: "mono"}, r.branch),
                h("td", {}, h("span", {class: tone ? "tag tag-" + tone : "tag"}, icon(symbol, true), word)),
                h(
                  "td",
                  {class: "muted"},
                  new Date(r.time).toLocaleString([], {dateStyle: "medium", timeStyle: "short"}),
                ),
              );
            }),
          )
        : empty("No runs yet", "Create a pipeline to run your tests on every change."),
    ),
  );
}
let turn = 0;
async function render(openPanel) {
  const mine = ++turn,
    form = await repoForm(() => render());
  const again = () => render();
  const body =
    tab === "releases"
      ? await releasesView(again, release)
      : tab === "changes"
        ? await changesView(
            change,
            id => {
              location.hash = alongside("deploy/changes/" + id);
            },
            again,
          )
        : tab === "pipelines"
          ? await pipelinesView()
          : tab === "runs"
            ? await runsView()
            : tab === "infrastructure"
              ? starterView(
                  "infrastructure",
                  "infra",
                  "Starting points with safe defaults. Check them against your own rules. AstraForge never applies infrastructure itself.",
                )
              : starterView(
                  "policies",
                  "policies",
                  "Policies for Open Policy Agent. Each comes with tests. Run them with: opa test policies",
                );
  const side =
    tab === "pipelines" ? stagePanel() : tab === "changes" && change ? await changePanel(change, again) : null;
  if (mine !== turn || !location.hash.startsWith("#deploy")) return;
  const group = (title, id, items) =>
    h(
      "section",
      {class: "group"},
      h("h3", {}, title),
      items.map(s =>
        h(
          "button",
          {
            type: "button",
            class: "item",
            "aria-current": tab === id && file === s ? "true" : null,
            onclick: () => {
              file = s;
              location.hash = "deploy/" + id;
              if (tab === id) render();
            },
          },
          icon(id === "policies" ? "scroll-text" : "cloud-cog", true),
          h("span", {class: "truncate"}, s.name),
        ),
      ),
    );
  layout({
    list: [
      h("div", {class: "head"}, h("h2", {}, section("deploy"))),
      form,
      h(
        "div",
        {class: "scroll"},
        group(
          "Infrastructure",
          "infrastructure",
          starters.filter(s => s.group === "infrastructure"),
        ),
        group(
          "Policies",
          "policies",
          starters.filter(s => s.group === "policies"),
        ),
      ),
    ],
    side,
    main: [
      head(section("deploy"), chosen.repo, [], {plain: true, list: true, side: !!side}),
      tabs(section("deploy"), TABS, tab, id => {
        location.hash = "deploy/" + id;
      }),
      body,
    ],
  });
  document.querySelector(".yaml .lit")?.scrollIntoView({block: "nearest"});
}
export async function open(view, id) {
  if (TABS.some(t => t[0] === view)) tab = view;
  change = view === "changes" ? id || null : null;
  release = view === "releases" ? id || null : null;
  if (!starters.length) starters = await get("/deploy/starters");
  await render();
  if (change) detailsFirst();
  if (release) $('#main tr[aria-selected="true"]')?.scrollIntoView({block: "center"});
}
