// SPDX-License-Identifier: AGPL-3.0-only
import {
  alongside,
  asked,
  button,
  detailsFirst,
  dialog,
  empty,
  facts,
  field,
  filterBar,
  get,
  h,
  head,
  icon,
  input,
  keepAsked,
  layout,
  levelLabel,
  may,
  panel,
  place,
  post,
  scroll,
  section,
  select,
  setSide,
  SEVERITY,
  settle,
  tabs,
  when,
} from "./ui.js";
import {chosen, ready, repoForm, where, branchSelect, choose} from "./repo.js";
import {linkTask, taskFromFinding} from "./orchestrator.js";

import {exceptionsView, issuePanel, issuesView} from "./issues.js";

const TABS = [
  ["issues", "Issues"],
  ["findings", "Findings"],
  ["compare", "Compare branches"],
  ["exceptions", "Exceptions"],
];
let issue = null,
  tab = "issues",
  scans = [],
  scan = null,
  finding = null,
  only = 0,
  filter = "",
  result = null,
  picks = {before: "", after: ""},
  repo = "";

const label = s => `${s.branch}${s.commit_id ? " at " + s.commit_id.slice(0, 7) : ""}, ${when(s.created)}`;
async function listView() {
  const names = [...new Set(scans.map(s => s.repo))],
    form = await repoForm(() => {
      repo = chosen.repo;
      load();
    });
  return [
    h("div", {class: "head"}, h("h2", {}, section("cops"))),
    form,
    h(
      "div",
      {class: "scroll"},
      h(
        "section",
        {class: "group"},
        h("h3", {}, "Scanned"),
        names.length
          ? names.map(n =>
              h(
                "button",
                {
                  type: "button",
                  class: "item",
                  "aria-current": n === repo ? "true" : null,
                  onclick: () => {
                    repo = n;
                    scan = result = null;
                    load();
                  },
                },
                h("span", {class: "truncate grow"}, n),
                h("span", {class: "num muted"}, scans.find(s => s.repo === n).findings),
              ),
            )
          : h("p", {class: "muted small"}, "Nothing scanned yet."),
      ),
    ),
  ];
}
async function newScan() {
  if (!ready())
    return dialog(
      "Scan a repository",
      h(
        "p",
        {},
        "Connect GitHub and choose a repository on the left first. You can also import SARIF results from another scanner.",
      ),
    );
  const {info} = await branchSelect(() => {}),
    branch = select(info.branches, chosen.branch);
  dialog(
    "Scan " + chosen.repo,
    [
      field("Branch", branch),
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h(
          "span",
          {},
          `The code is read on ${place()} and never run. Package names and versions are sent to osv.dev to find known problems.`,
        ),
      ),
    ],
    {
      label: "Scan",
      busy: "Scanning",
      submit: async () => {
        const r = await settle(await post("/scans", {...where(), branch: branch.value}));
        repo = chosen.repo;
        scans = await get("/scans");
        scan = await get("/scans/" + r.id);
        finding = null;
        tab = "findings";
        await render();
      },
    },
  );
}
function importScan() {
  const name = input({value: repo || chosen.repo, placeholder: "owner/repository"}),
    branch = input({value: chosen.branch || "main"}),
    commit = input({maxlength: 64}),
    file = h("input", {type: "file", class: "input", accept: ".sarif,.json"});
  dialog(
    "Import scan results",
    [
      h(
        "p",
        {class: "muted"},
        "Use SARIF (Snyk, CodeQL, Semgrep, Veracode, SonarQube and many others), CycloneDX, Trivy, Checkov, Gitleaks or DefectDojo. The format is recognised.",
      ),
      field("Repository", name),
      field("Branch", branch),
      field("Commit", commit, "Needed if the scan should count for a release."),
      field("File", file),
    ],
    {
      label: "Import",
      submit: async () => {
        if (!file.files[0]) throw new Error("Choose a file.");
        const r = await post("/scans/import", {
          repo: name.value,
          branch: branch.value,
          commit: commit.value,
          text: await file.files[0].text(),
        });
        repo = name.value.trim();
        scans = await get("/scans");
        scan = await get("/scans/" + r.id);
        finding = null;
        tab = "findings";
        await render();
      },
    },
  );
}
function findingsView() {
  const q0 = Object.fromEntries(asked());
  if ("text" in q0 || "severity" in q0) {
    filter = q0.text || "";
    only = 0;
  }
  let least = [1, 2, 3, 4].includes(Number(q0.severity)) ? Number(q0.severity) : 0;
  const mine = scans.filter(s => s.repo === repo);
  if (!scan)
    return scroll(
      "Findings",
      empty(
        "Find problems before they ship",
        "Scan a branch for risky code, stored secrets, open infrastructure, pipeline mistakes and vulnerable packages.",
        may("scan.run") && button("Scan a repository", newScan, {kind: "primary"}),
        may("scan.run") && button("Import results", importScan),
      ),
    );
  const visible = scan.findings.filter(f => !f.suppressed),
    search = input({placeholder: "Filter findings", "aria-label": "Filter findings", value: filter}),
    rows = h("tbody"),
    count = h("span", {class: "muted small"});
  const levels = h("div", {class: "levels", role: "group", "aria-label": "Filter by severity"}),
    bar = h("div");
  const fill = () => {
    filter = search.value;
    const q = filter.toLowerCase(),
      shown = visible.filter(
        f =>
          (!only || f.severity === only) &&
          f.severity >= least &&
          (f.title + f.type + f.path + f.rule).toLowerCase().includes(q),
      );
    count.textContent = `${shown.length} of ${visible.length} findings`;
    keepAsked({text: filter, severity: least, by: least || filter ? q0.by : ""}, "cops/findings");
    const line = filterBar(
      [
        least ? SEVERITY[least].toLowerCase() + (least < 4 ? " and higher" : "") : "",
        only ? SEVERITY[only].toLowerCase() : "",
        filter && `with “${filter}”`,
      ],
      `${shown.length} of ${visible.length} findings`,
      () => {
        least = only = 0;
        search.value = "";
        fill();
      },
    );
    bar.replaceChildren(...(line ? [line] : []));
    levels.replaceChildren(
      ...[4, 3, 2, 1].map(n =>
        h(
          "button",
          {
            type: "button",
            "aria-pressed": String(only === n),
            onclick: () => {
              only = only === n ? 0 : n;
              fill();
            },
          },
          h("strong", {}, visible.filter(f => f.severity === n).length),
          levelLabel(n),
        ),
      ),
    );
    rows.replaceChildren(
      ...shown.slice(0, 1000).map(f =>
        h(
          "tr",
          {"aria-selected": f === finding ? "true" : null},
          h("td", {}, levelLabel(f.severity)),
          h(
            "td",
            {},
            h(
              "button",
              {
                type: "button",
                class: "link truncate",
                onclick: () => {
                  finding = f;
                  fill();
                  setSide(findingPanel(), true);
                },
              },
              f.title,
            ),
          ),
          h("td", {}, f.type),
          h("td", {class: "muted mono"}, `${f.path}${f.line ? ":" + f.line : ""}`),
        ),
      ),
    );
  };
  search.addEventListener("input", fill);
  fill();
  const hidden = scan.findings.length - visible.length,
    picker = select(
      mine.map(s => [s.id, label(s)]),
      scan.id,
      {
        class: "pick",
        "aria-label": "Scan",
        onchange: async e => {
          scan = await get("/scans/" + e.target.value);
          finding = null;
          render();
        },
      },
    );
  return h(
    "div",
    {class: "view"},
    scan.problems.length
      ? h(
          "div",
          {class: "pad"},
          h(
            "p",
            {class: "note note-warning"},
            icon("info", true),
            h("span", {}, h("strong", {}, "This scan is not complete. "), scan.problems.slice(0, 5).join(" ")),
          ),
        )
      : null,
    bar,
    levels,
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: "input-icon"}, icon("search", true), search),
      picker,
      h("span", {class: "grow"}),
      hidden ? h("span", {class: "muted small"}, `${hidden} ignored in code`) : null,
      count,
    ),
    scroll(
      "Findings",
      visible.length
        ? h(
            "table",
            {class: "grid-table"},
            h(
              "thead",
              {},
              h(
                "tr",
                {},
                ["Severity", "Finding", "Type", "Location"].map(t => h("th", {scope: "col"}, t)),
              ),
            ),
            rows,
          )
        : empty(
            `No findings in ${scan.paths.toLocaleString()} files checked`,
            "These checks find common mistakes. They do not prove that the code is safe.",
          ),
    ),
  );
}
function findingPanel() {
  const f = finding,
    place = `${f.path}${f.line ? ":" + f.line : ""}`;
  return panel(
    "Finding",
    h("strong", {}, f.title),
    facts([
      ["Severity", levelLabel(f.severity)],
      ["Type", f.type],
      ["Location", h("span", {class: "mono"}, place)],
      ["Rule", h("span", {class: "mono"}, f.rule)],
      ["Branch", scan.branch],
    ]),
    f.context && h("pre", {class: "small mono dialog-scroll pad", tabindex: "0"}, f.context),
    h("p", {class: "note"}, icon("info", true), h("span", {}, f.advice)),
    h(
      "div",
      {class: "stack stack-tight"},
      scan.commit_id && chosen.repo === scan.repo
        ? button(
            "Fix in Workbench",
            async () => {
              choose({branch: scan.branch});
              (await import("./workbench.js")).openAt(f.path);
            },
            {kind: "primary", symbol: "code-xml"},
          )
        : null,
      may("work.edit") &&
        button("Add to board", () => taskFromFinding(`Fix: ${f.title}`, `${place}\n${f.advice}\nRule: ${f.rule}`), {
          symbol: "plus",
        }),
    ),
  );
}
const RESULTS = {
  fixed: ["Fixed", "success", "check"],
  removed: ["Code removed", "", "info"],
  suppressed: ["Ignored, not fixed", "warning", "info"],
  unknown: ["Not certain", "warning", "info"],
  open: ["Still open", "", "clock"],
  new: ["New", "danger", "plus"],
};
const cell = (f, missing) =>
  f
    ? [
        levelLabel(f.severity),
        h("strong", {}, f.title),
        h("span", {class: "muted mono"}, `${f.path}${f.line ? ":" + f.line : ""}`),
      ]
    : h("span", {class: "muted"}, missing);
async function compareView() {
  const mine = scans.filter(s => s.repo === repo);
  if (!mine.length)
    return scroll(
      "Compare",
      empty(
        "Check whether a fix worked",
        "Scan the main branch and the fix branch, then compare them side by side.",
        may("scan.run") && button("Scan a repository", newScan, {kind: "primary"}),
      ),
    );
  if (!mine.some(s => s.id === picks.after)) picks.after = mine[0].id;
  if (!mine.some(s => s.id === picks.before))
    picks.before = (mine.find(s => s.branch !== mine[0].branch) || mine.at(-1)).id;
  const set = side => event => {
      picks[side] = event.target.value;
      result = null;
      render();
    },
    options = mine.map(s => [s.id, label(s)]);
  const top = h(
    "div",
    {class: "versus"},
    h("label", {class: "field"}, "Before", select(options, picks.before, {onchange: set("before")})),
    h("span", {class: "versus-mid", "aria-hidden": "true"}, icon("arrow-right")),
    h("label", {class: "field"}, "After", select(options, picks.after, {onchange: set("after")})),
  );
  const note =
    mine.length < 2
      ? h("p", {class: "note"}, icon("info", true), h("span", {}, "Scan a second branch to compare."))
      : null;
  if (!result && picks.before !== picks.after) result = await post("/scans/compare", picks);
  if (!result)
    return h(
      "div",
      {class: "view"},
      top,
      h("div", {class: "pad"}, note || h("p", {class: "muted"}, "Choose two different scans.")),
    );
  const words = {
    fixed: "fixed",
    removed: "code removed",
    suppressed: "ignored",
    unknown: "not certain",
    open: "still open",
    new: "new",
  };
  return h(
    "div",
    {class: "view"},
    top,
    h(
      "div",
      {class: "tally"},
      Object.entries(result.totals)
        .filter(([k, n]) => n || ["fixed", "open", "new"].includes(k))
        .map(([k, n]) => h("span", {}, h("strong", {class: "num"}, n), words[k])),
    ),
    scroll(
      "Findings on both branches",
      result.items.length
        ? h(
            "table",
            {class: "compare"},
            h(
              "thead",
              {},
              h(
                "tr",
                {},
                h("th", {scope: "col"}, result.before.branch),
                h("th", {scope: "col"}, "Result"),
                h("th", {scope: "col"}, result.after.branch),
              ),
            ),
            h(
              "tbody",
              {},
              result.items.map(i => {
                const [word, tone, symbol] = RESULTS[i.result];
                return h(
                  "tr",
                  {},
                  h("td", {}, cell(i.before, "Not found")),
                  h("td", {}, h("span", {class: tone ? "tag tag-" + tone : "tag"}, icon(symbol, true), word)),
                  h(
                    "td",
                    {},
                    cell(
                      i.after,
                      i.result === "unknown"
                        ? "Not checked fully"
                        : i.result === "removed"
                          ? "File no longer exists"
                          : "Not found",
                    ),
                  ),
                );
              }),
            ),
          )
        : empty(
            result.complete ? "No findings on either branch" : "These scans cannot be compared",
            result.reasons.join(" ") || "Nothing to compare.",
          ),
    ),
  );
}
function resultPanel() {
  const t = result.totals,
    good = result.complete && t.fixed && !t.new && !t.suppressed;
  return panel(
    "Result",
    !result.complete
      ? h(
          "p",
          {class: "note note-danger"},
          icon("info", true),
          h(
            "span",
            {},
            h("strong", {}, "Comparison incomplete. "),
            "Nothing is marked as fixed. ",
            result.reasons.slice(0, 4).join(" "),
          ),
        )
      : h(
          "p",
          {class: `note ${good ? "note-success" : t.new || t.suppressed ? "note-warning" : ""}`},
          icon(good ? "circle-check" : "info", true),
          h(
            "span",
            {},
            [
              t.fixed ? `${t.fixed} no longer found after the change.` : "No finding was fixed.",
              t.new ? ` ${t.new} new.` : "",
              t.suppressed ? ` ${t.suppressed} hidden by an ignore comment, which is not a fix.` : "",
            ].join(""),
          ),
        ),
    facts([
      ["Checks used", h("span", {class: "small"}, result.checks)],
      ["Files before", result.before.files],
      ["Files after", result.after.files],
      ["Commit before", h("span", {class: "mono"}, result.before.commit?.slice(0, 7))],
      ["Commit after", h("span", {class: "mono"}, result.after.commit?.slice(0, 7))],
    ]),
    h(
      "p",
      {class: "muted small"},
      "Fixed means the same checks no longer find the problem. Run your tests before you rely on it. A removed secret still exists in Git history, so replace it.",
    ),
    result.complete
      ? [
          button(
            "Keep a signed result",
            async () => {
              const p = await post("/proofs", picks);
              const kept = await get("/proofs/" + p.id);
              dialog("Signed result", [
                facts([
                  ["Kept by", kept.by],
                  ["Time", kept.time],
                  ["Signature", kept.valid ? "Valid" : "Not valid"],
                ]),
                h("p", {class: "mono small wrap"}, kept.signature),
              ]);
            },
            {symbol: "shield-check"},
          ),
          may("work.edit") &&
            button(
              "Link result to a task",
              () => linkTask("comparison", `${t.fixed} fixed, ${t.open} still open, ${t.new} new`, "cops/compare"),
              {kind: "primary"},
            ),
        ]
      : null,
  );
}
async function render() {
  const again = () => render();
  const views = {
    issues: () =>
      issuesView(id => {
        issue = id;
        const next = alongside(id ? "cops/issues/" + id : "cops/issues");
        if (location.hash === "#" + next) render();
        else location.hash = next;
      }, issue),
    findings: findingsView,
    compare: compareView,
    exceptions: () => exceptionsView(again),
  };
  const body = await views[tab](),
    list = await listView(),
    side =
      tab === "issues"
        ? issue && (await issuePanel(issue, again))
        : tab === "findings"
          ? finding && findingPanel()
          : tab === "compare"
            ? result?.checks && resultPanel()
            : null;
  layout({
    list,
    side,
    main: [
      head(
        ["issues", "exceptions"].includes(tab) ? section("cops") : repo || section("cops"),
        scan && tab === "findings" ? `Scanned ${when(scan.created)}` : "",
        [
          may("scan.run") && button("Import results", importScan, {symbol: "upload"}),
          may("scan.run") && button("Scan", newScan, {symbol: "scan-search", kind: "primary"}),
        ],
        {plain: true, list: true, side: !!side},
      ),
      tabs(section("cops"), TABS, tab, id => {
        location.hash = "cops/" + id;
      }),
      body,
    ],
  });
}
async function load() {
  scans = await get("/scans");
  repo ||= chosen.repo || scans[0]?.repo || "";
  const latest = scans.find(s => s.repo === repo);
  if (scan?.repo !== repo) {
    scan = latest ? await get("/scans/" + latest.id) : null;
    finding = null;
    result = null;
  }
  await render();
}
export async function open(view, first, second) {
  if (TABS.some(t => t[0] === view)) tab = view;
  issue = view === "issues" ? first || null : null;
  if (view === "findings" && second) {
    scans = await get("/scans");
    const wanted = scans.find(s => s.repo === first && s.branch === second);
    if (wanted) {
      repo = first;
      scan = await get("/scans/" + wanted.id);
      finding = null;
    }
  }
  await load();
  if (issue) detailsFirst();
}
