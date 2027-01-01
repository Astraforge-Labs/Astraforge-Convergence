// SPDX-License-Identifier: AGPL-3.0-only
// Dashboards. One chart for each measure, always with its definition and a table.
import {
  button,
  chosenTeam,
  confirmDialog,
  del,
  dialog,
  empty,
  field,
  get,
  h,
  head,
  iconButton,
  input,
  layout,
  may,
  on,
  post,
  put,
  recall,
  remember,
  scroll,
  select,
  table,
  toast,
} from "/js/ui.js";
import {amount, chart, chartTable} from "/js/chart.js";

async function compare(measure, query) {
  const {rows, hidden} = await get("/measures/split?" + new URLSearchParams({...query, measure: measure.id})),
    top = Math.max(1, ...rows.map(r => r.value || 0));
  dialog(
    `${measure.name} by team`,
    h(
      "div",
      {class: "dialog-scroll", tabindex: "0"},
      rows.length
        ? table(
            ["Team", measure.name],
            rows.map(r =>
              h(
                "tr",
                {},
                h("td", {}, r.team),
                h(
                  "td",
                  {},
                  h(
                    "span",
                    {class: "team-bar"},
                    h("span", {class: "team-fill", "aria-hidden": "true", vars: {"--part": (r.value || 0) / top}}),
                    h("span", {class: "num"}, amount(measure, r.value)),
                  ),
                ),
              ),
            ),
          )
        : h("p", {}, "No team to show."),
      hidden
        ? h("p", {class: "muted small"}, `${hidden} ${hidden === 1 ? "team is" : "teams are"} too small to be shown.`)
        : null,
    ),
    {wide: true},
  );
}
function card(measure, found, query, teams) {
  const box = h("div", {}),
    draw = asTable => {
      box.replaceChildren(
        asTable
          ? h(
              "div",
              {class: "chart-table", tabindex: "0", role: "region", "aria-label": `Values of ${measure.name}`},
              chartTable(measure, found.points),
            )
          : chart(measure, found.points),
      );
    };
  let asTable = false;
  draw(false);
  const change = h(
    "button",
    {
      type: "button",
      class: "link-btn",
      "aria-pressed": "false",
      onclick: () => {
        asTable = !asTable;
        change.setAttribute("aria-pressed", String(asTable));
        draw(asTable);
      },
    },
    "Table",
  );
  return h(
    "section",
    {class: "measure", "aria-label": measure.name},
    h(
      "header",
      {},
      h("h2", {}, measure.name),
      h(
        "p",
        {class: "measure-total"},
        amount(measure, found.total),
        measure.kind === "stock" ? h("span", {class: "muted small"}, "at the end") : null,
      ),
    ),
    box,
    h(
      "footer",
      {},
      change,
      teams > 1 ? button("Compare teams", () => compare(measure, query), {class: "link-btn"}) : null,
      h("details", {}, h("summary", {}, "What this counts"), h("p", {class: "muted small"}, measure.definition)),
    ),
  );
}
function editor(info, board, again) {
  const name = input({value: board?.name || "", maxlength: 80}),
    chosen = board?.items || [],
    boxes = info.measures.map(m => [m, h("input", {type: "checkbox", checked: chosen.includes(m.id)})]);
  const share = select(
    [["", "Only me"], ...info.teams.map(t => [t.id, t.name]), ...(may("app.manage") ? [["*", "Everyone"]] : [])],
    board?.team || "",
  );
  dialog(
    board ? "Change dashboard" : "New dashboard",
    [
      field("Name", name),
      h(
        "fieldset",
        {class: "check-list"},
        h("legend", {}, "Measures"),
        boxes.map(([m, b]) => h("label", {class: "check-row"}, b, h("span", {}, m.name))),
      ),
      field("Who sees this dashboard", share, "Others see their own numbers in it, never yours."),
    ],
    {
      wide: true,
      submit: async () => {
        const data = {
            name: name.value,
            items: boxes.filter(([, b]) => b.checked).map(([m]) => m.id),
            share: share.value,
          },
          id = (await (board ? put("/dashboards/" + board.id, data) : post("/dashboards", data))).id;
        await again(id);
      },
    },
  );
}
const day = back => new Date(Date.now() - back * 864e5).toISOString().slice(0, 10);
/** A week, a month or a quarter in a few lines. */
async function summary(days) {
  const s = await get("/summary?days=" + days),
    pick = select(
      [
        ["7", "Seven days"],
        ["30", "30 days"],
        ["90", "90 days"],
      ],
      String(days),
      {
        "aria-label": "Period",
        onchange: e => {
          remember("summary", e.target.value);
          summary(e.target.value).catch(x => toast(x.message));
        },
      },
    );
  layout({
    main: [
      head(
        "Summary",
        `${s.since} to ${s.until}`,
        [
          button("All reports", () => {
            location.hash = "reports";
          }),
        ],
        {plain: true},
      ),
      h("div", {class: "toolbar"}, pick),
      scroll(
        "Summary",
        h(
          "div",
          {class: "page-narrow stack"},
          s.lines.length
            ? h(
                "ul",
                {class: "summary"},
                s.lines.map(x =>
                  h(
                    "li",
                    {},
                    h("strong", {}, x.text),
                    h("span", {class: x.good === null ? "small muted" : x.good ? "small good" : "small bad"}, x.note),
                  ),
                ),
              )
            : empty(
                "Nothing was counted yet",
                "Numbers appear here an hour after the first tickets, scans or releases.",
              ),
          s.hidden
            ? h(
                "p",
                {class: "note"},
                `${s.hidden} ${s.hidden === 1 ? "team has" : "teams have"} fewer than ${s.small} members and ${s.hidden === 1 ? "is" : "are"} not in these numbers.`,
              )
            : null,
          s.waits.length
            ? h(
                "section",
                {},
                h("h2", {}, "Needs a decision from you"),
                h(
                  "ul",
                  {},
                  s.waits.map(w => h("li", {}, h("a", {href: "#" + (w.to || "home")}, `${w.title} (${w.count})`))),
                ),
              )
            : h("p", {class: "muted"}, "Nothing needs a decision from you."),
        ),
      ),
    ],
  });
}
export async function open(which) {
  if (which === "summary") return summary(recall("summary", "7"));
  if (!on("dashboards"))
    return layout({
      main: [
        head("Reports", ""),
        scroll(
          "Reports",
          empty(
            "Reports are not turned on yet",
            "An administrator can turn them on for your team in Settings, Updates.",
          ),
        ),
      ],
    });
  const info = await get("/measures"),
    boards = [...info.views, ...info.dashboards],
    kept = recall("report", {}),
    board = boards.find(b => b.id === (which || recall("dashboard", ""))) || boards[0];
  const scopes = [
    ["all", info.teams.length === 1 ? info.teams[0].name : "All my teams"],
    ...info.divisions.map(d => ["division:" + d.id, "Division " + d.name]),
    ...(info.teams.length > 1 ? info.teams.map(t => ["team:" + t.id, "Team " + t.name]) : []),
    ...info.projects.map(p => ["project:" + p.id, "Project " + p.name]),
  ];
  const wanted = kept.scope || (chosenTeam() ? "team:" + chosenTeam() : "all"),
    scope = scopes.some(x => x[0] === wanted) ? wanted : "all",
    back = kept.back || "90",
    by = kept.by || "week";
  const query = {scope, since: day(+back - 1), until: day(0), by},
    again = async (id = board.id) => {
      remember("dashboard", id);
      if (location.hash.slice(1) !== "reports") location.hash = "reports";
      else await open();
    };
  const keep = change => {
    remember("report", {...kept, ...change});
    open(board.id).catch(e => toast(e.message));
  };
  const found = await get("/measures/read?" + new URLSearchParams({...query, measures: board.items.join(",")})),
    teams =
      scope === "all"
        ? info.teams.length
        : scope.startsWith("division:")
          ? info.teams.filter(t => t.division === scope.slice(9)).length
          : 1;
  const pick = select(
      boards.map(b => [b.id, b.name]),
      board.id,
      {"aria-label": "Dashboard", onchange: () => again(pick.value).catch(e => toast(e.message))},
    ),
    left = board.items.length - found.series.length - found.refused.length;
  const filters = [
    select(scopes, scope, {"aria-label": "Show numbers for", onchange: e => keep({scope: e.target.value})}),
    select(
      [
        ["30", "30 days"],
        ["90", "90 days"],
        ["180", "Half a year"],
        ["365", "One year"],
      ],
      back,
      {"aria-label": "Period", onchange: e => keep({back: e.target.value})},
    ),
    select(
      [
        ["day", "By day"],
        ["week", "By week"],
        ["month", "By month"],
      ],
      by,
      {"aria-label": "Step", onchange: e => keep({by: e.target.value})},
    ),
  ];
  layout({
    main: [
      head(
        "Reports",
        "",
        [
          button("Summary", () => {
            location.hash = "reports/summary";
          }),
          button("New dashboard", () => editor(info, null, again), {symbol: "plus"}),
        ],
        {plain: true},
      ),
      h(
        "div",
        {class: "toolbar report-bar"},
        pick,
        filters,
        h("span", {class: "grow"}),
        board.own
          ? [
              iconButton("pencil", "Change this dashboard", () => editor(info, board, again)),
              iconButton("trash-2", "Remove this dashboard", () =>
                confirmDialog(
                  "Remove this dashboard?",
                  "The numbers stay. Only this choice of measures is removed.",
                  "Remove",
                  async () => {
                    await del("/dashboards/" + board.id);
                    await again("");
                  },
                ),
              ),
            ]
          : null,
      ),
      scroll(
        board.name,
        found.hidden
          ? h(
              "p",
              {class: "note pad-note"},
              `${found.hidden} ${found.hidden === 1 ? "team has" : "teams have"} fewer than ${info.small} members and ${found.hidden === 1 ? "is" : "are"} not in these numbers.`,
            )
          : null,
        found.refused.length
          ? h(
              "p",
              {class: "note pad-note"},
              `${found.refused.length} ${found.refused.length === 1 ? "measure needs a right" : "measures need a right"} that you do not have here.`,
            )
          : null,
        left
          ? h(
              "p",
              {class: "note pad-note"},
              `${left} ${left === 1 ? "measure exists" : "measures exist"} only for teams, not for one project.`,
            )
          : null,
        found.series.length
          ? h(
              "div",
              {class: "measures"},
              found.series.map(f =>
                card(
                  info.measures.find(m => m.id === f.measure),
                  f,
                  query,
                  teams,
                ),
              ),
            )
          : empty("Nothing to show", "Choose a team instead of a project."),
        h("p", {class: "muted small pad"}, "Counted once an hour. There are no numbers about single people."),
      ),
    ],
  });
}
