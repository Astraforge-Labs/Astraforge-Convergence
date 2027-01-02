// SPDX-License-Identifier: AGPL-3.0-only
// Change reviews and releases.
import {
  approve,
  area,
  askedList,
  askedMyself,
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  facts,
  field,
  get,
  h,
  icon,
  iconButton,
  input,
  may,
  moduleParts,
  panel,
  post,
  put,
  scroll,
  select,
  SEVERITY,
  talkAbout,
  toast,
  when,
} from "./ui.js";
import {chosen} from "./repo.js";

const KIND = {infrastructure: "Infrastructure", pipeline: "Pipeline", access: "Access"},
  STATE = {
    asked: ["Waiting", "tag-warning"],
    approved: ["Approved", "tag-success"],
    refused: ["Refused", "tag-danger"],
    replaced: ["Replaced by a newer commit", ""],
    running: ["Running", "tag-warning"],
    done: ["Released", "tag-success"],
    failed: ["Failed", "tag-danger"],
    stopped: ["Stopped", ""],
  };
const tag = s => h("span", {class: "tag " + STATE[s][1]}, STATE[s][0]),
  short = c => h("span", {class: "mono"}, c.slice(0, 7));
const warnings = list =>
  list.length
    ? h(
        "ul",
        {class: "files"},
        list.map(f =>
          h(
            "li",
            {},
            h(
              "span",
              {class: f.level === "stop" ? "tag tag-danger" : "tag tag-warning"},
              f.level === "stop" ? "Warning" : "Check",
            ),
            h("div", {class: "grow small"}, f.item ? h("strong", {class: "mono"}, f.item) : null, h("div", {}, f.text)),
          ),
        ),
      )
    : h("p", {class: "note note-success"}, icon("circle-check", true), h("span", {}, "No policy warns about this."));

function askChange(again) {
  const f = {
      kind: select(Object.entries(KIND), "infrastructure"),
      title: input({maxlength: 200, placeholder: "PAY-12 Open the new network"}),
      repo: input({value: chosen.repo || "", placeholder: "owner/repository"}),
      branch: input({value: chosen.branch || "main"}),
      commit: input({placeholder: "Full commit, 40 characters", maxlength: 64}),
      note: area({rows: 3}),
    },
    file = h("input", {type: "file", class: "input"}),
    plan = field("Plan", file);
  const help = () => {
    plan.hidden = f.kind.value === "access";
    plan.lastChild.textContent =
      f.kind.value === "pipeline"
        ? "The workflow file."
        : "terraform show -json plan.out, or az deployment group what-if --no-pretty-print";
  };
  plan.append(h("small", {}, ""));
  f.kind.addEventListener("change", help);
  help();
  dialog(
    "Ask for a review",
    [
      field("Kind", f.kind),
      field("Title", f.title, "Put the ticket number in the title to link it."),
      h("div", {class: "form-row"}, field("Repository", f.repo), field("Branch", f.branch)),
      field("Commit", f.commit, "The decision counts only for this commit."),
      plan,
      field("Why", f.note),
    ],
    {
      label: "Ask for a review",
      submit: async () => {
        const made = await post("/changes", {
          ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])),
          text: file.files[0] && f.kind.value !== "access" ? await file.files[0].text() : "",
        });
        toast(made.findings.length ? `Sent. ${made.findings.length} warnings to look at` : "Sent for a review");
        await again();
      },
    },
  );
}
export async function changesView(id, pick, again) {
  const list = await get("/changes"),
    names = Object.fromEntries(["asked", "approved", "refused", "replaced"].map(s => [s, STATE[s][0]])),
    kept = askedList("deploy/changes", list, {
      words: c => `${c.title} ${c.repo} ${c.asked_name}`,
      states: names,
      state: c => c.state,
    });
  return h(
    "div",
    {class: "view"},
    kept.bar,
    h(
      "div",
      {class: "toolbar"},
      list.length
        ? kept.tools
        : h("span", {class: "muted small"}, "Infrastructure, pipeline and access changes wait here for someone else."),
      h("span", {class: "grow"}),
      may("work.edit") && button("Ask for a review", () => askChange(again), {kind: "primary", symbol: "plus"}),
    ),
    scroll(
      "Changes",
      list.length
        ? kept.table(["Change", "Kind", "Repository", "Commit", "Warnings", "Asked by", "State"], shown =>
            shown.map(c =>
              h(
                "tr",
                {"aria-selected": c.id === id ? "true" : null},
                h("td", {}, h("button", {type: "button", class: "link truncate", onclick: () => pick(c.id)}, c.title)),
                h("td", {}, KIND[c.kind]),
                h("td", {class: "truncate"}, c.repo),
                h("td", {}, short(c.commit)),
                h("td", {class: "num"}, c.findings.length || ""),
                h("td", {}, c.asked_name),
                h(
                  "td",
                  {},
                  tag(c.state),
                  c.old && c.state === "asked" ? h("span", {class: "tag tag-danger"}, "Old plan") : null,
                ),
              ),
            ),
          )
        : empty(
            "No changes yet",
            "Send a Terraform plan, a Bicep what-if result, a pipeline file or an access request. Someone else approves exactly that commit.",
          ),
    ),
  );
}
export async function changePanel(id, again) {
  const c = await get("/changes/" + id),
    count = {},
    ACTION = {create: "add", delete: "delete", update: "change", unknown: "unknown"};
  for (const i of c.items) {
    const a = i.actions.length > 1 ? "replace" : ACTION[i.actions[0]];
    count[a] = (count[a] || 0) + 1;
  }
  const decide = yes => {
    const note = area({rows: 3}),
      hard = c.findings.some(f => f.level === "stop");
    dialog(
      yes ? "Approve this commit?" : "Refuse this change?",
      [
        h("p", {}, c.title),
        h("p", {class: "mono small"}, c.commit),
        field(yes && hard ? "Why is this fine although a policy warns?" : "Note", note),
      ],
      {
        label: yes ? "Approve" : "Refuse",
        kind: yes ? "primary" : "danger",
        submit: async () => {
          await post(`/changes/${id}/decide`, {yes, note: note.value});
          await again();
        },
      },
    );
  };
  return panel(
    "Change",
    h("strong", {}, c.title),
    c.old
      ? h(
          "p",
          {class: "note note-danger"},
          icon("info", true),
          h("span", {}, "This plan is more than a day old. The world may have changed, so it cannot be approved."),
        )
      : null,
    facts([
      ["State", tag(c.state)],
      ["Kind", KIND[c.kind]],
      ["Repository", c.repo],
      ["Branch", c.branch],
      ["Commit", h("span", {class: "mono small wrap"}, c.commit)],
      ["Asked by", c.asked_name],
      ["Asked", when(c.created)],
      ["Reviewers", c.reviewers.join(", ") || "Anyone who may review"],
      ...(c.decided_name
        ? [
            ["Decided by", c.decided_name],
            ["Note", c.decision || "None"],
          ]
        : []),
    ]),
    c.note ? h("p", {class: "wrap"}, c.note) : null,
    c.kind !== "access" ? [h("h3", {}, "Policies"), warnings(c.findings)] : null,
    c.items.length
      ? h(
          "details",
          {},
          h(
            "summary",
            {},
            icon("chevron-right", true),
            Object.entries(count)
              .map(([k, n]) => `${n} to ${k}`)
              .join(", "),
          ),
          h(
            "ul",
            {class: "small"},
            c.items
              .slice(0, 300)
              .map(i => h("li", {}, `${i.actions.join(" and ")}: `, h("span", {class: "mono"}, i.item))),
          ),
        )
      : null,
    c.state === "asked" && askedMyself(c) && may("change.review")
      ? h("p", {class: "muted small"}, "You asked for this, so someone else decides.")
      : null,
    c.state === "asked" && !askedMyself(c) && may("change.review")
      ? h(
          "div",
          {class: "btn-row"},
          button("Approve", () => decide(true), {kind: "primary", disabled: c.old}),
          button("Refuse", () => decide(false)),
        )
      : null,
  );
}
/** One box for each check of a module. One that the environment requires but that is not here stays visible, because it stops every release. */
function checkBoxes(checks, wanted) {
  const all = [
    ...checks,
    ...wanted
      .filter(id => !checks.some(c => c.id === id))
      .map(id => ({id, title: `Needs the check ${id}. That part is not here, so nothing can be released`})),
  ].map(c => [c, h("input", {type: "checkbox", checked: wanted.includes(c.id)})]);
  return [
    all.map(([c, box]) => h("label", {class: "check-row"}, box, h("span", {}, c.title))),
    () => all.filter(([, box]) => box.checked).map(([c]) => c.id),
  ];
}
function editPlace(again, checks, p) {
  const f = {
      name: input({value: p?.name || "", maxlength: 60, placeholder: "Production"}),
      repo: input({value: p?.repo || chosen.repo || "", placeholder: "owner/repository"}),
      position: input({type: "number", min: 0, max: 50, value: p?.position ?? 0}),
      approvals: input({type: "number", min: 0, max: 5, value: p?.approvals ?? 1}),
      branch: input({value: p?.branch || "main"}),
      workflow: input({type: "number", min: 1, value: p?.workflow || ""}),
      days: input({type: "number", min: 1, max: 90, value: p?.days ?? 7}),
    },
    alone = h("input", {type: "checkbox", checked: !!p?.alone}),
    tests = h("input", {type: "checkbox", checked: p ? !!p.needs_tests : true}),
    strict = h("input", {type: "checkbox", checked: p ? !!p.strict : true}),
    [boxes, chosenChecks] = checkBoxes(checks, p?.checks || []),
    connection = select([["", "None. A script reports the result"]], "");
  if (may("connection.read"))
    get("/connections").then(all =>
      connection.append(
        ...all
          .filter(c => ["github", "gitlab", "azure-devops"].includes(c.connector))
          .map(c => h("option", {value: c.id, selected: c.id === p?.connection_id}, c.name)),
      ),
    );
  const box = dialog(
    p ? "Change environment" : "New environment",
    [
      h("div", {class: "form-row"}, field("Name", f.name), field("Repository", f.repo)),
      h(
        "div",
        {class: "form-row"},
        field("Order", f.position, "A commit goes through the lower numbers first."),
        field("Approvals needed", f.approvals),
        field("An approval lasts, in days", f.days),
      ),
      h(
        "label",
        {class: "check-row"},
        alone,
        h("span", {}, "In an emergency, people with the right for it may release alone"),
      ),
      h("label", {class: "check-row"}, tests, h("span", {}, "Needs passing tests for the same commit")),
      h(
        "label",
        {class: "check-row"},
        strict,
        h(
          "span",
          {},
          "No release while a critical security issue is open. Without this, one stops a release only after its deadline",
        ),
      ),
      boxes,
      h("h3", {}, "Pipeline"),
      field("Connection", connection),
      h("div", {class: "form-row"}, field("Workflow number", f.workflow), field("Branch", f.branch)),
      h(
        "p",
        {class: "muted small"},
        "This pipeline can be started only through a release. Let it ask AstraForge before it deploys, so that this is also true for a start in the other tool. The guide shows how.",
      ),
      p &&
        button(
          "Remove environment",
          () => {
            box.close();
            confirmDialog(
              "Remove this environment?",
              `${p.name}. Its past releases stay in the list.`,
              "Remove environment",
              async () => {
                await del("/environments/" + p.id);
                await again();
              },
            );
          },
          {kind: "danger"},
        ),
    ],
    {
      label: p ? "Save environment" : "Add environment",
      submit: async () => {
        const data = {
          ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])),
          needs_tests: tests.checked,
          strict: strict.checked,
          alone: alone.checked,
          checks: chosenChecks(),
          connection: connection.value,
        };
        p ? await put("/environments/" + p.id, data) : await post("/environments", data);
        await again();
      },
    },
  );
}
/** Security issues of the repository that are open now. Confidential ones are only counted. */
function risks(r, full) {
  const found = r.risks;
  if (!found)
    return full
      ? h(
          "p",
          {class: "note note-success"},
          icon("circle-check", true),
          h("span", {}, "No critical or high security issue is open in this repository."),
        )
      : null;
  const words =
    [found.critical && `${found.critical} critical`, found.high && `${found.high} high`].filter(Boolean).join(" and ") +
    ` security ${found.critical + found.high === 1 ? "issue is" : "issues are"} open`;
  if (!full) return h("div", {}, h("span", {class: found.critical ? "tag tag-danger" : "tag tag-warning"}, words));
  return h(
    "div",
    {class: "note " + (found.critical ? "note-danger" : "note-warning")},
    icon("info", true),
    h(
      "div",
      {class: "grow"},
      h("strong", {}, words + "."),
      h(
        "ul",
        {class: "small"},
        found.issues.map(i =>
          h(
            "li",
            {},
            h("a", {href: "#cops/issues/" + i.id}, i.title),
            `, ${SEVERITY[i.severity].toLowerCase()}, due ${i.due}`,
          ),
        ),
      ),
      found.issues.length < Math.min(10, found.critical + found.high)
        ? h("p", {class: "small"}, "Some are not open to you.")
        : null,
    ),
  );
}
function askRelease(places, again) {
  const where = select(
      places.map(p => [p.id, `${p.name}, ${p.repo}`]),
      places[0].id,
    ),
    version = input({maxlength: 80, placeholder: "1.4.0 or PAY-12"}),
    commit = input({maxlength: 64, placeholder: "Full commit, 40 characters"}),
    urgent = h("input", {type: "checkbox"}),
    reason = area({rows: 3}),
    why = field(
      "What is the emergency?",
      reason,
      "It goes past freezes and open problems. One other person still has to approve it, unless the environment lets you release alone. Someone else reviews it afterwards.",
    );
  why.hidden = true;
  urgent.addEventListener("change", () => {
    why.hidden = !urgent.checked;
  });
  dialog(
    "Ask for a release",
    [
      field("Environment", where),
      field("Version", version),
      field("Commit", commit),
      h("label", {class: "check-row"}, urgent, h("span", {}, "This is an emergency")),
      why,
    ],
    {
      label: "Ask for a release",
      submit: async () => {
        const r = await post("/releases", {
          environment: where.value,
          version: version.value,
          commit: commit.value,
          emergency: urgent.checked,
          reason: reason.value,
        });
        toast(r.problems.length ? `Sent. ${r.problems.length} things still stand in the way` : "Sent");
        await again();
      },
    },
  );
}
function editFreeze(places, again) {
  const name = input({maxlength: 100, placeholder: "Year end"}),
    where = select([["", "Every environment"], ...places.map(p => [p.id, `${p.name}, ${p.repo}`])], ""),
    starts = input({type: "datetime-local"}),
    ends = input({type: "datetime-local"}),
    iso = v => (v ? new Date(v).toISOString() : "");
  dialog(
    "New freeze",
    [
      field("Name", name),
      field("Environment", where),
      h("div", {class: "form-row"}, field("Starts", starts), field("Ends", ends)),
    ],
    {
      label: "Add freeze",
      submit: async () => {
        await post("/freezes", {
          name: name.value,
          environment: where.value,
          starts: iso(starts.value),
          ends: iso(ends.value),
        });
        await again();
      },
    },
  );
}
export async function releasesView(again, chosen) {
  const [{environments: places, freezes, releases, checks}, parts] = await Promise.all([
      get("/releases"),
      moduleParts("release"),
    ]),
    manage = may("release.manage");
  await Promise.all(parts.map(m => m.before?.()));
  const kept = askedList("deploy/releases", releases, {
    words: r => `${r.version} ${r.repo} ${r.place} ${r.asked_name} ${r.commit}`,
    states: Object.fromEntries(
      ["asked", "approved", "running", "done", "failed", "refused", "stopped"].map(s => [s, STATE[s][0]]),
    ),
    state: r => r.state,
  });
  const lock = p => {
    if (p.locked) return post(`/environments/${p.id}/lock`, {}).then(again);
    const reason = input({maxlength: 300});
    dialog(`Lock ${p.name}`, field("Reason", reason), {
      label: "Lock",
      submit: async () => {
        if (!reason.value.trim()) throw new Error("Say why it is locked.");
        await post(`/environments/${p.id}/lock`, {reason: reason.value});
        await again();
      },
    });
  };
  const start = async r => {
    const t = await post(`/releases/${r.id}/start`);
    if (!t.id) {
      toast("Started. Report the result when it is done.");
      return again();
    }
    approve(
      t,
      [
        facts(t.details.map(d => [d.label, d.value])),
        h("p", {class: "note note-warning"}, icon("info", true), h("span", {}, "This starts the pipeline.")),
      ],
      "Release",
      again,
    );
  };
  const finish = r => {
    const result = select(
      [
        ["done", "Released"],
        ["failed", "Failed"],
        ["stopped", "Stopped"],
      ],
      r.state === "running" ? "done" : "stopped",
    );
    dialog("How did it end?", field("Result", result), {
      submit: async () => {
        await post(`/releases/${r.id}/finish`, {result: result.value});
        await again();
      },
    });
  };
  const review = r => {
    const text = area({rows: 5});
    dialog(`Review ${r.version}`, [h("p", {}, r.reason), field("What happened, and what will change?", text)], {
      label: "Save review",
      submit: async () => {
        await post(`/releases/${r.id}/review`, {text: text.value});
        await again();
      },
    });
  };
  const decide = (r, yes) =>
    dialog(
      yes ? "Approve this release?" : "Refuse this release?",
      [h("p", {}, `${r.version} to ${r.place}, commit ${r.commit}`), yes ? risks(r, true) : null],
      {
        label: yes ? "Approve" : "Refuse",
        kind: yes ? "primary" : "danger",
        submit: async () => {
          await post(`/releases/${r.id}/decide`, {yes});
          await again();
        },
      },
    );
  const actions = r =>
    [
      r.state === "asked" && may("release.approve") && askedMyself(r)
        ? h("span", {class: "muted small"}, "Someone else decides")
        : null,
      r.state === "asked" && may("release.approve") && !r.mine && !askedMyself(r)
        ? [button("Approve", () => decide(r, true), {kind: "primary"}), button("Refuse", () => decide(r, false))]
        : null,
      r.state === "approved" && may("pipeline.run")
        ? button("Start", () => start(r), {kind: "primary", symbol: "play"})
        : null,
      r.state === "running" && may("pipeline.run") ? button("Finish", () => finish(r)) : null,
      ["asked", "approved"].includes(r.state) && may("pipeline.run") ? button("Stop", () => finish(r)) : null,
      ...parts.map(m => m.release(r, again)),
      talkAbout("release", r.id),
      r.needs_review && may("release.approve") && !askedMyself(r)
        ? button("Review", () => review(r), {kind: "primary"})
        : null,
    ].flat();
  return h(
    "div",
    {class: "view"},
    kept.bar,
    h(
      "div",
      {class: "toolbar"},
      releases.length ? kept.tools : h("span", {class: "muted small"}, "Only an approved commit can be released."),
      h("span", {class: "grow"}),
      manage && places.length ? button("Add freeze", () => editFreeze(places, again), {symbol: "clock"}) : null,
      manage && button("Add environment", () => editPlace(again, checks)),
      places.length && may("release.ask")
        ? button("Ask for a release", () => askRelease(places, again), {kind: "primary", symbol: "rocket"})
        : null,
    ),
    scroll(
      "Releases",
      freezes.map(f =>
        h(
          "div",
          {class: "pad"},
          h(
            "div",
            {class: "note note-warning"},
            icon("clock", true),
            h(
              "span",
              {class: "grow"},
              `${f.name}: no releases${f.environment ? " to " + (places.find(p => p.id === f.environment)?.name || "") : ""} from ${when(f.starts)} to ${when(f.ends)}.`,
            ),
            manage &&
              button("End freeze", async () => {
                await del("/freezes/" + f.id);
                await again();
              }),
          ),
        ),
      ),
      places.length
        ? h(
            "div",
            {class: "places"},
            places.map(p =>
              h(
                "section",
                {class: "place" + (p.locked ? " locked" : ""), "aria-label": p.name},
                h(
                  "header",
                  {},
                  h("h2", {class: "grow truncate"}, p.name),
                  manage && iconButton("pencil", `Change ${p.name}`, () => editPlace(again, checks, p)),
                ),
                h("div", {class: "muted small truncate"}, p.repo),
                p.current
                  ? h(
                      "div",
                      {},
                      h("strong", {}, p.current.version),
                      " ",
                      short(p.current.commit),
                      h("div", {class: "muted small"}, when(p.current.finished)),
                    )
                  : h("div", {class: "muted"}, "Nothing released yet"),
                p.locked ? h("p", {class: "small error-text"}, `Locked by ${p.locked_by}: ${p.locked}`) : null,
                manage && button(p.locked ? "Unlock" : "Lock", () => lock(p)),
              ),
            ),
          )
        : empty(
            "No environments yet",
            "Add the places where your software runs, in the order in which a release goes through them.",
            manage && button("Add environment", () => editPlace(again, checks), {kind: "primary"}),
          ),
      releases.length
        ? kept.table(["Release", "To", "Commit", "Asked by", "State", "In the way", "Action"], shown =>
            shown.map(r =>
              h(
                "tr",
                {class: r.emergency ? "emergency" : "", "aria-selected": r.id === chosen ? "true" : null},
                h(
                  "td",
                  {class: "wrap words"},
                  h("strong", {}, r.version),
                  r.links.map(l =>
                    h(
                      "div",
                      {class: "small"},
                      h("a", {href: l.url, target: "_blank", rel: "noopener noreferrer"}, l.label),
                      " ",
                      l.note,
                    ),
                  ),
                  r.emergency
                    ? h(
                        "div",
                        {},
                        h("span", {class: "tag tag-danger"}, "Emergency"),
                        h("div", {class: "small wrap"}, r.reason),
                        r.review
                          ? h("div", {class: "small muted wrap"}, `${r.reviewed_name}: ${r.review}`)
                          : r.needs_review
                            ? h("div", {class: "small"}, "Needs a review")
                            : null,
                      )
                    : null,
                ),
                h("td", {}, r.place || "Removed"),
                h("td", {}, short(r.commit)),
                h(
                  "td",
                  {},
                  r.asked_name,
                  r.approved.length ? h("div", {class: "muted small"}, `Approved by ${r.approved.join(", ")}`) : null,
                  r.valid_until ? h("div", {class: "muted small"}, `Valid until ${when(r.valid_until)}`) : null,
                ),
                h("td", {}, tag(r.state), h("div", {class: "muted small"}, when(r.finished || r.created))),
                h(
                  "td",
                  {class: "wrap words small"},
                  r.problems.map(p => h("div", {}, p)),
                  risks(r),
                ),
                h("td", {}, h("div", {class: "btn-row"}, actions(r))),
              ),
            ),
          )
        : null,
    ),
  );
}
