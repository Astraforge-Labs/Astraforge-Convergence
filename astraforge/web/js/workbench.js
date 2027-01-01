// SPDX-License-Identifier: AGPL-3.0-only
import {diffView} from "./agree.js";
import {
  $,
  approve,
  area,
  button,
  confirmDialog,
  dialog,
  empty,
  facts,
  failed,
  field,
  get,
  h,
  head,
  icon,
  iconButton,
  input,
  layout,
  link,
  may,
  panel,
  place,
  post,
  recall,
  scroll,
  section,
  select,
  toast,
} from "./ui.js";
import {branchSelect, choose, chosen, ready, repoForm, where} from "./repo.js";

let tree = null,
  tabs = [],
  file = null,
  mode = "edit",
  checks = null,
  folders = new Set(),
  title = "",
  target = "";
const key = () => `${chosen.connection}|${chosen.repo}|${chosen.branch}`;

export function connectFirst(text) {
  return layout({
    main: [
      head("Connect GitHub", ""),
      scroll(
        "Connect GitHub",
        empty(
          "Connect GitHub first",
          text,
          may("connection.manage") &&
            button(
              "Add a connection",
              () => {
                location.hash = "connections/github";
              },
              {kind: "primary"},
            ),
        ),
      ),
    ],
  });
}
function treeView(search) {
  const q = search.toLowerCase(),
    drafts = new Map(tree.drafts.map(d => [d.path, d])),
    all = [...new Set([...tree.files.map(f => f.path), ...tree.drafts.filter(d => d.is_new).map(d => d.path)])].sort();
  const item = (path, depth, name) =>
    h(
      "button",
      {
        type: "button",
        class: "item",
        vars: {"padding-left": 8 + depth * 14 + "px"},
        "aria-current": path === file?.path ? "true" : null,
        title: path,
        onclick: () => openFile(path),
      },
      icon("file-code", true),
      h("span", {class: "truncate grow"}, name),
      drafts.has(path) ? h("span", {class: "tag", title: "Edited"}, "Edited") : null,
    );
  if (q)
    return all
      .filter(p => p.toLowerCase().includes(q))
      .slice(0, 200)
      .map(p => item(p, 0, p));
  const out = [],
    seen = new Set();
  for (const path of all) {
    const parts = path.split("/");
    let hidden = false;
    for (let d = 1; d < parts.length; d++) {
      const folder = parts.slice(0, d).join("/"),
        isOpen = folders.has(folder);
      if (!hidden && !seen.has(folder)) {
        seen.add(folder);
        out.push(
          h(
            "button",
            {
              type: "button",
              class: "item",
              vars: {"padding-left": 8 + (d - 1) * 14 + "px"},
              "aria-expanded": String(isOpen),
              onclick: () => {
                isOpen ? folders.delete(folder) : folders.add(folder);
                drawTree();
              },
            },
            icon(isOpen ? "folder-open" : "folder", true),
            h("span", {class: "truncate"}, parts[d - 1]),
          ),
        );
      }
      if (!isOpen) hidden = true;
    }
    if (!hidden) out.push(item(path, parts.length - 1, parts.at(-1)));
  }
  return out.slice(0, 3000);
}
function drawTree() {
  $("#tree")?.replaceChildren(...treeView($("#treeFilter").value));
}
async function listView() {
  const form = await repoForm(() => {
    tree = file = checks = null;
    tabs = [];
    open();
  });
  const search = input({id: "treeFilter", placeholder: "Find a file", "aria-label": "Find a file", oninput: drawTree});
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow"}, section("workbench")),
      tree && may("code.edit") && iconButton("plus", "New file", newFile),
    ),
    form,
    tree && h("div", {class: "list-filter"}, h("span", {class: "input-icon"}, icon("search", true), search)),
    h("div", {class: "scroll"}, h("div", {class: "group", id: "tree"}, tree ? treeView("") : null)),
  ];
}
function newFile() {
  const path = input({placeholder: "src/example.py"});
  dialog("New file", field("Path", path), {
    label: "Create",
    submit: async () => {
      const p = path.value.trim();
      if (tree.files.some(f => f.path === p)) throw new Error("That file already exists.");
      await openFile(p, true);
    },
  });
}
async function openFile(path, strict) {
  try {
    await keep();
    file = await post("/code/open", {...where(), path});
    if (!tabs.includes(path)) tabs.push(path);
    mode = "edit";
    path
      .split("/")
      .slice(0, -1)
      .forEach((_, i, a) => folders.add(a.slice(0, i + 1).join("/")));
    await draw();
  } catch (error) {
    if (strict) throw error;
    toast(error.message);
  }
}
async function keep() {
  if (!file || !file.dirty) return;
  await post("/code/save", {
    ...where(),
    path: file.path,
    content: file.content,
    original: file.original,
    commit: file.commit,
  });
  file.dirty = false;
  tree.drafts = await post("/code/tree", where())
    .then(t => t.drafts)
    .catch(() => tree.drafts);
}
function editor() {
  const lines = h("div", {class: "editor-lines", "aria-hidden": "true"}),
    box = h("textarea", {
      class: "editor",
      id: "code",
      spellcheck: "false",
      autocapitalize: "off",
      wrap: "off",
      readonly: !may("code.edit"),
      "aria-label": (may("code.edit") ? "Editing " : "Reading ") + file.path,
      value: file.content,
    });
  const number = () => {
    lines.textContent = Array.from({length: box.value.split("\n").length}, (_, i) => i + 1).join("\n");
    lines.scrollTop = box.scrollTop;
  };
  box.addEventListener("scroll", () => {
    lines.scrollTop = box.scrollTop;
  });
  box.addEventListener("input", () => {
    file.content = box.value;
    file.dirty = true;
    number();
    $("#saveState").textContent = "Not saved";
  });
  box.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      save();
    }
    if (event.key === "Tab" && !event.shiftKey && !event.ctrlKey && box.dataset.tabs !== "off") {
      event.preventDefault();
      document.execCommand("insertText", false, "    ");
    }
    box.dataset.tabs = event.key === "Escape" ? "off" : event.key === "Tab" ? box.dataset.tabs || "" : ""; // Escape, then Tab, leaves the editor
  });
  number();
  return h("div", {class: "editor-wrap"}, lines, box);
}
async function save() {
  await keep();
  $("#saveState").textContent = `Saved on ${place()}`;
  drawTree();
}
async function reviewView() {
  await keep();
  const changes = await post("/code/review", where());
  return h(
    "div",
    {class: "scroll code-pane", tabindex: "0", role: "region", "aria-label": "Your changes"},
    changes.length
      ? changes.map(c =>
          h(
            "section",
            {},
            h(
              "div",
              {class: "diff-title"},
              icon("file-code", true),
              h("span", {class: "mono grow"}, c.path),
              c.new ? h("span", {class: "tag"}, "New file") : null,
              iconButton("trash-2", "Discard changes to " + c.path, () =>
                confirmDialog(
                  "Discard these changes?",
                  `Your edits to ${c.path} will be lost.`,
                  "Discard",
                  async () => {
                    await post("/code/discard", {...where(), path: c.path});
                    tabs = tabs.filter(t => t !== c.path);
                    if (file?.path === c.path) file = null;
                    await open();
                    mode = "review";
                    await draw();
                  },
                ),
              ),
            ),
            diffView(c.lines),
          ),
        )
      : empty("No changes yet", "Edit a file and your changes will show here."),
  );
}
function sidePanel() {
  const request = area({rows: 5, placeholder: "For example: validate the email address before saving"}),
    name = input({
      value: title,
      maxlength: 200,
      oninput: e => {
        title = e.target.value;
      },
    }),
    chooser = select([["", "Add a model first"]], "");
  const leaving = h("p", {class: "note small"});
  const notice = models => {
    const m = models.find(x => x.id === chooser.value);
    leaving.replaceChildren(
      icon("info", true),
      h(
        "span",
        {},
        !m
          ? "Add a model first."
          : m.local
            ? `The open file goes to ${m.name}, which runs on ${place()}.`
            : `The open file leaves AstraForge and goes to ${new URL(m.base_url).hostname}. ${m.name} may see data up to: ${m.max_sensitivity}.`,
      ),
    );
  };
  get("/models").then(models => {
    chooser.addEventListener("change", () => notice(models));
    setTimeout(() => notice(models));
    if (models.length)
      chooser.replaceChildren(
        ...models.map(m => h("option", {value: m.id, selected: m.id === recall("model")}, m.name)),
      );
  });
  const changed = tree.drafts.length;
  return panel(
    "Change this code",
    file &&
      h(
        "div",
        {class: "stack stack-tight"},
        field("Ask for a change", request),
        field("Model", chooser),
        leaving,
        may("code.edit") &&
          button(
            "Propose change",
            async () => {
              const r = await post("/code/propose", {
                  ...where(),
                  model: chooser.value,
                  path: file.path,
                  content: file.content,
                  request: request.value,
                }),
                before = file;
              dialog(
                "Proposed change to " + file.path,
                h("div", {class: "dialog-scroll", tabindex: "0"}, diffView(r.lines)),
                {
                  label: "Use this change",
                  wide: true,
                  submit: async () => {
                    if (file !== before) throw new Error("You opened another file. Ask again from the right file.");
                    file.content = r.content;
                    file.dirty = true;
                    await keep();
                    mode = "edit";
                    await draw();
                    toast("Change added to your draft. Review it before publishing.");
                  },
                },
              );
            },
            {busy: "Asking the model"},
          ),
      ),
    h(
      "div",
      {class: "stack stack-tight"},
      field("Pull request title", name),
      may("code.publish") &&
        button("Create draft pull request", publish, {kind: "primary", symbol: "git-pull-request"}),
      h(
        "p",
        {class: "muted small"},
        `${changed} changed ${changed === 1 ? "file" : "files"}. Publishing adds a new branch and a draft. Nothing is merged.`,
      ),
    ),
    may("work.edit") &&
      button("Link branch to a task", async () =>
        (await import("./orchestrator.js")).linkTask(
          "branch",
          chosen.branch,
          `https://github.com/${chosen.repo}/tree/${chosen.branch}`,
        ),
      ),
  );
}
async function publish() {
  await keep();
  const ticket = await post("/code/publish", {...where(), title});
  const changes = await post("/code/review", where());
  approve(
    ticket,
    [
      facts([
        ["Repository", chosen.repo],
        ["New branch", h("span", {class: "mono"}, ticket.branch)],
        ["Into", ticket.base],
        ["Title", ticket.title],
      ]),
      ticket.application
        ? h(
            "p",
            {class: "small"},
            `${ticket.application.name}: owner ${ticket.application.owner || "not set"}, reviewers ${ticket.application.reviewers.join(", ") || "not set"}`,
          )
        : null,
      ticket.workflows.length
        ? h(
            "p",
            {class: "note note-warning"},
            icon("info", true),
            h(
              "span",
              {},
              "This changes automation that can run with access to your repository: " + ticket.workflows.join(", "),
            ),
          )
        : null,
      h(
        "div",
        {class: "dialog-scroll", tabindex: "0"},
        changes.map(c =>
          h("section", {}, h("div", {class: "diff-title"}, h("span", {class: "mono"}, c.path)), diffView(c.lines)),
        ),
      ),
    ],
    "Create draft pull request",
    async () => {
      title = "";
      tabs = [];
      file = null;
      tree = null;
      await open();
    },
  );
}
const RESULT = {
  success: ["check", "pass", "Passed"],
  failure: ["x", "fail", "Failed"],
  neutral: ["info", "", "Neutral"],
  skipped: ["info", "", "Skipped"],
  cancelled: ["x", "fail", "Cancelled"],
  timed_out: ["x", "fail", "Timed out"],
  action_required: ["info", "fail", "Needs action"],
};
function dock() {
  const body = h("div", {class: "scroll", tabindex: "0", role: "region", "aria-label": "Check results"});
  const load = async () => {
    checks = null;
    body.replaceChildren(h("p", {class: "dock-row muted"}, "Loading"));
    try {
      checks = await post("/code/checks", where());
    } catch (error) {
      body.replaceChildren(h("p", {class: "dock-row"}, error.message));
      return;
    }
    show();
  };
  const show = () =>
    body.replaceChildren(
      ...(checks.length
        ? checks.map(c => {
            const [symbol, tone, word] = RESULT[c.result] || ["clock", "", "Running"];
            return h(
              "div",
              {class: "dock-row"},
              h("span", {class: `${tone} row`}, icon(symbol, true), word),
              link(c.url, c.name),
              h("span", {class: "muted truncate"}, c.detail),
            );
          })
        : [
            h(
              "p",
              {class: "dock-row muted"},
              `No tests have run for the latest commit on this branch. Add a pipeline in ${section("deploy")}.`,
            ),
          ]),
    );
  checks ? show() : load();
  return h(
    "section",
    {class: "dock", "aria-label": "Tests"},
    h(
      "div",
      {class: "dock-tabs"},
      h("strong", {}, "Tests and checks"),
      h("span", {class: "muted small grow truncate"}, "Results from GitHub for " + chosen.branch),
      iconButton("refresh-cw", "Refresh results", load),
    ),
    body,
  );
}
async function draw() {
  const id = (target = key()),
    branch = await branchSelect(async value => {
      await keep();
      choose({branch: value});
      tree = file = checks = null;
      tabs = [];
      open();
    });
  const body =
    mode === "review"
      ? await reviewView()
      : file
        ? editor()
        : scroll("Files", empty("Open a file", "Choose a file on the left to start editing."));
  const list = await listView();
  if (id !== target || !location.hash.startsWith("#workbench")) return;
  layout({
    list,
    side: sidePanel(),
    main: [
      h(
        "header",
        {class: "head"},
        h(
          "button",
          {
            type: "button",
            class: "icon-btn only-small",
            "aria-label": "Show files",
            onclick: () => $("#app").classList.toggle("list-open"),
          },
          icon("panel-left"),
        ),
        h("h1", {class: "sr-only"}, section("workbench")),
        h("label", {class: "branch"}, icon("git-branch", true), branch.node),
        h("span", {class: "grow"}),
        h(
          "a",
          {
            class: "btn",
            href: `https://vscode.dev/github/${chosen.repo}/tree/${chosen.branch}`,
            target: "_blank",
            rel: "noopener noreferrer",
          },
          icon("external-link", true),
          "Open in VS Code",
        ),
        head("", "", [], {side: true}).lastChild,
      ),
      h(
        "div",
        {class: "file-bar"},
        h(
          "div",
          {class: "file-tabs"},
          tabs.map(p =>
            h(
              "button",
              {
                type: "button",
                title: p,
                "aria-current": p === file?.path && mode === "edit" ? "true" : null,
                onclick: () => openFile(p),
              },
              p.split("/").at(-1),
            ),
          ),
        ),
        h("span", {class: "grow"}),
        h("span", {class: "muted small", id: "saveState"}, file?.draft ? `Saved on ${place()}` : ""),
        h(
          "div",
          {class: "segment", role: "group", "aria-label": "View"},
          h(
            "button",
            {
              type: "button",
              "aria-pressed": String(mode === "edit"),
              onclick: async () => {
                mode = "edit";
                if (file) await openFile(file.path);
                else await draw();
              },
            },
            "Edit",
          ),
          h(
            "button",
            {
              type: "button",
              "aria-pressed": String(mode === "review"),
              onclick: async () => {
                mode = "review";
                await draw();
              },
            },
            `Review (${tree.drafts.length})`,
          ),
        ),
      ),
      tree.incomplete
        ? h("p", {class: "note note-warning"}, "This repository is very large, so some files are not listed.")
        : null,
      body,
      dock(),
    ],
  });
}
export async function open() {
  const form = await repoForm(() => open());
  if (!form)
    return connectFirst(
      `${section("workbench")} opens your repositories, edits files and creates draft pull requests.`,
    );
  if (!ready())
    return layout({
      list: [h("div", {class: "head"}, h("h2", {}, section("workbench"))), form],
      main: [
        head(section("workbench"), "", [], {list: true}),
        scroll("Workbench", empty("Choose a repository", "Type or pick a repository on the left.")),
      ],
    });
  try {
    if (!tree || tree.key !== key()) tree = {...(await post("/code/tree", where())), key: key()};
    await draw();
  } catch (error) {
    layout({
      list: [h("div", {class: "head"}, h("h2", {}, section("workbench"))), form],
      main: [
        head(section("workbench"), "", [], {list: true}),
        scroll(
          "Workbench",
          failed(error, () => open()),
        ),
      ],
    });
  }
}
export function reset() {
  tree = null;
}
export async function openAt(path) {
  file = null;
  location.hash = "workbench";
  await new Promise(r => setTimeout(r, 50));
  await open();
  await openFile(path);
}
addEventListener("beforeunload", event => {
  if (file?.dirty) event.preventDefault();
});
