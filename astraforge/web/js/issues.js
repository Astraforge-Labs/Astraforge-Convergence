// SPDX-License-Identifier: AGPL-3.0-only
// Issues with deadlines, and exceptions.
import {
  area,
  asked,
  askedList,
  askedMyself,
  button,
  dialog,
  empty,
  facts,
  field,
  filterBar,
  get,
  h,
  icon,
  input,
  keepAsked,
  levelLabel,
  may,
  panel,
  post,
  put,
  recall,
  scroll,
  section,
  select,
  SEVERITY,
  table,
  talkAbout,
  toast,
  when,
} from "./ui.js";
import {closedButton, lock} from "./closed.js";

const STATE = {open: "Open", accepted: "Accepted for now", fixed: "Fixed", wrong: "Not a problem"},
  ASKED = {
    asked: ["Waiting", "tag-warning"],
    approved: ["Approved", "tag-success"],
    refused: ["Refused", ""],
    ended: ["Ended", ""],
  };
const place = i => `${i.path}${i.line ? ":" + i.line : ""}`;
let list = [],
  total = 0,
  levelCount = {};
const PAGE = 1000; // so many at once. The rest comes with a button, and a filter then asks the server

export async function issuesView(pick, chosen) {
  let all = 0,
    {
      state = "open",
      severity = 0,
      level = 0,
      late = "",
      text: words = "",
      owner = "",
      repository = "",
    } = Object.fromEntries(asked());
  const by = asked().get("by");
  if (!Object.hasOwn(STATE, state)) state = "open";
  [severity, level] = [severity, level].map(n => ([1, 2, 3, 4].includes(Number(n)) ? Number(n) : 0));
  const read = async start => {
    const found = await get(
      "/issues?" +
        new URLSearchParams({
          state,
          limit: PAGE,
          start,
          ...(all > PAGE ? {text: words, owner, repository, late, severity: severity || "", level: level || ""} : {}),
        }),
    );
    list = start ? [...list, ...found.issues] : found.issues;
    total = found.total;
    all = Math.max(all, total);
    levelCount = found.levels;
  };
  await read(0);
  if (all > PAGE && (words || owner || repository || late || severity || level)) await read(0);
  const keep = () =>
      keepAsked(
        {
          state: state === "open" ? "" : state,
          severity,
          level,
          late,
          text: words,
          owner,
          repository,
          by: severity || level || late || words || owner || repository || state !== "open" ? by : "",
        },
        "cops/issues",
      ),
    bar = h("div");
  const search = input({placeholder: "Filter issues", "aria-label": "Filter issues", value: words}),
    rows = h("tbody"),
    count = h("span", {class: "muted small"}),
    levels = h("div", {class: "levels", role: "group", "aria-label": "Filter by severity"});
  const fill = () => {
    const has = (text, want) =>
        want
          .toLowerCase()
          .split(/\s+/)
          .every(w => (text || "").toLowerCase().includes(w)),
      shown = list.filter(
        i =>
          (!level || i.severity === level) &&
          i.severity >= severity &&
          (!late || i.late) &&
          has(i.owner, owner) &&
          has(i.repo, repository) &&
          has(`${i.title} ${i.repo} ${i.path} ${i.owner || ""} ${i.tool}`, words),
      ),
      over = shown.filter(i => i.late).length;
    keep();
    count.textContent = `${shown.length}${list.length < total ? ` of ${total.toLocaleString()}` : ""} ${shown.length === 1 ? "issue" : "issues"}${over ? `, ${over} past the deadline` : ""}`;
    const line = filterBar(
      [
        severity ? SEVERITY[severity].toLowerCase() + (severity < 4 ? " and higher" : "") : "",
        level ? SEVERITY[level].toLowerCase() : "",
        late ? "past the deadline" : "",
        owner && "owner " + owner,
        repository,
        words && `with “${words}”`,
        state !== "open" ? STATE[state].toLowerCase() : "",
      ],
      `${shown.length} of ${total} issues`,
      () => {
        [severity, level, late, owner, repository, words, search.value] = [0, 0, "", "", "", "", ""];
        if (state !== "open") {
          state = "open";
          keep();
          return pick(null);
        }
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
            "aria-pressed": String(level === n),
            onclick: async () => {
              level = level === n ? 0 : n;
              if (all > PAGE) await read(0);
              fill();
            },
          },
          h("strong", {}, levelCount[n] || 0),
          levelLabel(n),
        ),
      ),
    );
    more.hidden = list.length >= total;
    rows.replaceChildren(
      ...shown.map(i =>
        h(
          "tr",
          {"aria-selected": i.id === chosen ? "true" : null},
          h("td", {}, levelLabel(i.severity)),
          h(
            "td",
            {},
            h("button", {type: "button", class: "link truncate", onclick: () => pick(i.id)}, lock(i.closed), i.title),
            i.also.length ? h("span", {class: "muted small"}, ` and ${i.also.length} joined`) : null,
          ),
          h("td", {class: "truncate"}, i.repo),
          h("td", {}, i.owner || h("span", {class: "muted"}, "No owner")),
          h("td", {}, state === "fixed" ? when(i.fixed_at) : h("span", {class: i.late ? "tag tag-danger" : ""}, i.due)),
        ),
      ),
    );
  };
  const more = h(
    "div",
    {class: "pad", hidden: true},
    button("Load more", async () => {
      await read(list.length);
      fill();
    }),
  );
  let later;
  search.addEventListener("input", () => {
    words = search.value;
    fill();
    if (all > PAGE) {
      clearTimeout(later);
      later = setTimeout(async () => {
        await read(0);
        fill();
      }, 300);
    }
  });
  fill();
  return h(
    "div",
    {class: "view"},
    bar,
    levels,
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: "input-icon"}, icon("search", true), search),
      select(Object.entries(STATE), state, {
        class: "pick",
        "aria-label": "State",
        onchange: e => {
          state = e.target.value;
          keep();
          pick(null);
        },
      }),
      h("span", {class: "grow"}),
      count,
      button("Main branches", branches, {symbol: "git-branch"}),
      may("application.manage") && button("Deadlines", deadlines, {symbol: "clock"}),
    ),
    scroll(
      "Issues",
      list.length || words
        ? h(
            "div",
            {},
            h(
              "table",
              {class: "grid-table"},
              h(
                "thead",
                {},
                h(
                  "tr",
                  {},
                  ["Severity", "Issue", "Repository", "Owner", state === "fixed" ? "Fixed" : "Deadline"].map(t =>
                    h("th", {scope: "col"}, t),
                  ),
                ),
              ),
              rows,
            ),
            more,
          )
        : empty(
            state === "open" ? "No open issues" : "Nothing here",
            "Issues come from scans of the main branch of each repository. The same problem stays one issue, however often it is found.",
          ),
    ),
  );
}
async function branches() {
  const all = (await get("/issue-branches")).filter(r => r.branches.length > 1 || r.chosen),
    several = new Set(all.map(r => r.team)).size > 1;
  const choose = r =>
    select(
      [...new Set([r.branch, ...r.branches])].map(b => [b, b]),
      r.branch,
      {
        "aria-label": "Main branch of " + r.repo,
        onchange: async e => {
          try {
            await put("/issue-branch", {repo: r.repo, branch: e.target.value, team: r.team});
            r.branch = e.target.value;
            toast("Issues follow this branch from its next scan on");
          } catch (error) {
            e.target.value = r.branch;
            toast(error.message);
          }
        },
      },
    );
  dialog(
    "Main branches",
    [
      h(
        "p",
        {class: "muted small"},
        "Issues follow one branch of each repository. Without a choice it is main or master, or else the branch that was scanned first.",
      ),
      all.length
        ? table(
            ["Repository", "Issues follow"],
            all.map(r =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {class: "wrap"},
                  r.repo,
                  several && r.team_name ? h("div", {class: "muted small"}, r.team_name) : null,
                ),
                h("td", {}, may("scan.run") ? choose(r) : r.branch),
              ),
            ),
          )
        : h("p", {}, "Scan a second branch of a repository, and you can choose here."),
    ],
    {wide: true},
  );
}
export async function deadlines() {
  const {days} = await get("/issue-deadlines"),
    f = Object.fromEntries([4, 3, 2, 1].map(n => [n, input({type: "number", min: 1, max: 3650, value: days[n]})]));
  dialog(
    "Deadlines",
    [
      h(
        "p",
        {class: "muted small"},
        "Days to fix an issue in an application of normal importance. A critical application gets half the time, one of low importance half as much again.",
      ),
      h("div", {class: "form-row"}, field("Critical", f[4]), field("High", f[3])),
      h("div", {class: "form-row"}, field("Medium", f[2]), field("Low", f[1])),
    ],
    {
      submit: async () => {
        await put("/issue-deadlines", Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])));
        toast("Deadlines saved");
        dispatchEvent(new HashChangeEvent("hashchange"));
      },
    },
  );
}
function markIssue(i, again) {
  if (i.state !== "open") return post(`/issues/${i.id}/mark`, {wrong: false}).then(again);
  const note = area({rows: 3});
  dialog(
    "Not a problem?",
    [
      h("p", {}, i.title),
      i.severity >= 3
        ? h(
            "p",
            {class: "muted small"},
            "This is a serious finding. When someone else in your team may decide about risks, they have to agree.",
          )
        : null,
      field("Why?", note),
    ],
    {
      label: "Not a problem",
      submit: async () => {
        await post(`/issues/${i.id}/mark`, {wrong: true, note: note.value});
        await again();
      },
    },
  );
}
export async function issuePanel(id, again) {
  const i = await get("/issues/" + id);
  const toTask = async () => {
    const projects = (await get("/projects")).filter(p => p.team === i.team);
    if (!projects.length)
      return dialog("Add to board", h("p", {}, `Create a project for this team in ${section("orchestrator")} first.`));
    const to = select(
      projects.map(p => [p.id, p.name]),
      recall("project") || projects[0].id,
    );
    dialog("Add to board", field("Project", to), {
      label: "Add task",
      submit: async () => {
        await post(`/issues/${id}/task`, {project: to.value});
        toast("Added to the backlog");
        await again();
      },
    });
  };
  const ask = () => {
    const reason = area({rows: 4, placeholder: "Why can this wait, and what protects you until then?"}),
      until = input({type: "date"});
    dialog(
      "Ask for an exception",
      [field("Reason", reason), field("Ends on", until, "At most one year. The issue opens again on that day.")],
      {
        label: "Ask",
        submit: async () => {
          await post(`/issues/${id}/exceptions`, {reason: reason.value, until: until.value});
          toast("Sent for a decision");
          await again();
        },
      },
    );
  };
  return panel(
    "Issue",
    h("strong", {}, i.title, lock(i.closed)),
    i.note ? h("p", {class: "note note-warning"}, icon("info", true), h("span", {}, i.note)) : null,
    facts([
      ["Severity", levelLabel(i.severity)],
      ["State", STATE[i.state]],
      ["Deadline", h("span", {class: i.late ? "tag tag-danger" : ""}, i.due)],
      ["Location", h("span", {class: "mono"}, place(i))],
      ["Repository", i.repo],
      ["Application", i.application || "Not in the catalogue"],
      ["Owner", i.owner || "No owner"],
      ["Found by", `${i.tool}, ${i.rule}`],
      ["First seen", when(i.first_seen)],
      ["Last seen", when(i.last_seen)],
    ]),
    h("p", {class: "note"}, icon("info", true), h("span", {}, i.advice)),
    i.also.length
      ? h(
          "div",
          {class: "stack stack-tight"},
          h("h3", {}, "Joined with this issue"),
          i.also.map(a =>
            h(
              "div",
              {class: "row-line"},
              h("div", {class: "grow small"}, `${a.tool}: ${a.title}`, h("div", {class: "muted"}, a.why)),
              may("scan.run")
                ? button("Split", async () => {
                    await post(`/issues/${a.id}/split`);
                    await again();
                  })
                : null,
            ),
          ),
        )
      : null,
    i.exceptions.length
      ? h(
          "div",
          {class: "stack stack-tight"},
          h("h3", {}, "Exceptions"),
          i.exceptions.map(e =>
            h(
              "div",
              {class: "small"},
              h("span", {class: "tag " + ASKED[e.state][1]}, ASKED[e.state][0]),
              ` ${e.asked_name}, until ${e.until}`,
              h("div", {class: "muted"}, e.reason),
            ),
          ),
        )
      : null,
    h(
      "div",
      {class: "stack stack-tight"},
      i.task
        ? h(
            "a",
            {class: "btn", href: `#orchestrator/${i.task.project_id}/ticket/${i.task.id}`},
            `Open ticket ${i.task.code}-${i.task.number}`,
          )
        : i.state === "open" && may("work.edit")
          ? button("Add to board", toTask, {kind: "primary", symbol: "plus"})
          : null,
      i.state === "open" && may("work.edit") && !i.exceptions.some(e => e.state === "asked")
        ? button("Ask for an exception", ask, {symbol: "clock"})
        : null,
      talkAbout("issue", i.id),
      may("risk.approve") && ["open", "wrong"].includes(i.state)
        ? button(i.state === "open" ? "Not a problem" : "Open it again", () => markIssue(i, again))
        : null,
      may("risk.approve") || i.closed ? closedButton("issue", id, i.closed, again) : null,
    ),
  );
}
export async function exceptionsView(again) {
  const all = await get("/exceptions"),
    names = Object.fromEntries(Object.entries(ASKED).map(([k, v]) => [k, v[0]])),
    kept = askedList("cops/exceptions", all, {
      words: e => `${e.title} ${e.reason} ${e.asked_name}`,
      states: names,
      state: e => e.state,
    });
  const decide = (e, yes) => {
    const note = area({rows: 3});
    dialog(
      yes ? "Approve this exception?" : "Refuse this exception?",
      [
        h("strong", {}, e.title),
        h("p", {}, e.reason),
        h("p", {class: "muted"}, `Until ${e.until}. Asked by ${e.asked_name}.`),
        field("Note", note),
      ],
      {
        label: yes ? "Approve" : "Refuse",
        kind: yes ? "primary" : "danger",
        submit: async () => {
          await post(`/exceptions/${e.id}/decide`, {yes, note: note.value});
          await again();
        },
      },
    );
  };
  return h(
    "div",
    {class: "view"},
    kept.bar,
    all.length ? h("div", {class: "toolbar"}, kept.tools) : null,
    scroll(
      "Exceptions",
      all.length
        ? kept.table(["Issue", "Reason", "Until", "Asked by", "State", "Action"], shown =>
            shown.map(e =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {},
                  h("a", {href: `#cops/issues/${e.issue_id}`}, e.title),
                  h("div", {class: "muted small"}, levelLabel(e.severity)),
                ),
                h(
                  "td",
                  {class: "wrap"},
                  e.reason,
                  e.note ? h("div", {class: "muted small"}, `${e.decided_name}: ${e.note}`) : null,
                ),
                h("td", {}, e.until),
                h("td", {}, e.asked_name),
                h("td", {}, h("span", {class: "tag " + ASKED[e.state][1]}, ASKED[e.state][0])),
                h(
                  "td",
                  {},
                  e.state === "asked" && may("risk.approve") && !askedMyself(e)
                    ? h(
                        "div",
                        {class: "btn-row"},
                        button("Approve", () => decide(e, true), {kind: "primary"}),
                        button("Refuse", () => decide(e, false)),
                      )
                    : ["asked", "approved"].includes(e.state) && (e.own || may("risk.approve"))
                      ? button("End now", async () => {
                          await post(`/exceptions/${e.id}/end`);
                          await again();
                        })
                      : null,
                ),
              ),
            ),
          )
        : empty(
            "No exceptions",
            "When an issue cannot be fixed in time, someone can ask to accept it until a date. Someone else decides.",
          ),
    ),
  );
}
