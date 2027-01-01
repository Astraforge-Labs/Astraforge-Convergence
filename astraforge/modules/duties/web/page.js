// SPDX-License-Identifier: AGPL-3.0-only
// Duties that come back, steps for joiners and leavers, and audits.
import {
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
  may,
  post,
  put,
  scroll,
  select,
  table,
  tabs,
  teamHeader,
  toast,
  when,
} from "/js/ui.js";

const today = () => new Date().toLocaleDateString("sv"),
  KIND = {joiner: "Joiner", leaver: "Leaver"};
const RHYTHM = [
  ["0", "Once"],
  ["30", "Every month"],
  ["90", "Every quarter"],
  ["180", "Every half year"],
  ["365", "Every year"],
];
const due = (d, late) =>
  h("span", {class: late ? "tag tag-danger" : "muted"}, late ? `Late since ${d}` : d || "No date");
let tab = "mine";

/** The places where this person may do something, as choices. */
async function places(right, everywhere) {
  const me = await get("/me");
  return [
    ...(me.everywhere.includes(right) ? [["*", everywhere]] : []),
    ...(me.everywhere.includes(right)
      ? (await get("/organization")).teams
      : me.teams.filter(t => t.permissions.includes(right))
    ).map(t => [t.id, t.name]),
  ];
}
const people = async team =>
  team && team !== "*"
    ? [...new Map((await get(`/teams/${team}/members`)).filter(p => p.status === "active").map(p => [p.id, p.name]))]
    : [];

// -- mine ----------------------------------------------------------------------------------
function done(d, again) {
  const note = area({rows: 4, maxlength: 2000});
  dialog(
    d.title,
    [
      d.note ? h("p", {class: "muted"}, d.note) : null,
      field("What did you do, and what came out?", note, "This is the proof. An auditor reads it."),
    ],
    {
      label: "Done",
      submit: async () => {
        const r = await post(`/duties/${d.id}/done`, {note: note.value});
        toast(r.next ? `Done. Next time on ${r.next}` : "Done");
        await again();
      },
    },
  );
}
function answer(q, again) {
  const text = area({rows: 6, maxlength: 10000});
  dialog(
    "Answer the auditor",
    [
      h("p", {class: "wrap"}, q.title),
      h("p", {class: "small muted"}, `${q.audit}, asked by ${q.asked_by}`),
      field("Your answer", text, "It becomes part of the record of the audit."),
    ],
    {
      label: "Send the answer",
      submit: async () => {
        await post(`/audit-items/${q.id}/answer`, {text: text.value});
        toast("Sent");
        await again();
      },
    },
  );
}
function mine(p, again) {
  const own = p.duties.filter(d => d.own && d.next);
  if (!own.length && !p.steps.length && !p.questions.length)
    return empty(
      "Nothing waits for you",
      "Duties, steps for new colleagues and questions of an audit stand here when they are yours.",
    );
  const row = (title, about, day, late, action) =>
    h(
      "li",
      {},
      h("div", {class: "grow"}, h("strong", {}, title), about ? h("div", {class: "small muted wrap"}, about) : null),
      day === null ? null : due(day, late),
      action,
    );
  return h(
    "div",
    {class: "page-narrow stack"},
    p.questions.length
      ? h(
          "section",
          {},
          h("h2", {}, "Questions of an audit"),
          h(
            "ul",
            {class: "duty-list"},
            p.questions.map(q =>
              row(
                q.title,
                `${q.audit}, asked by ${q.asked_by}`,
                null,
                false,
                button("Answer", () => answer(q, again), {kind: "primary"}),
              ),
            ),
          ),
        )
      : null,
    p.steps.length
      ? h(
          "section",
          {},
          h("h2", {}, "Steps for people who join or leave"),
          h(
            "ul",
            {class: "duty-list"},
            p.steps.map(s =>
              row(
                s.title,
                s.about,
                s.due,
                s.late,
                button("Done", async () => {
                  await post(`/steps/${s.id}/done`, {});
                  await again();
                }),
              ),
            ),
          ),
        )
      : null,
    own.length
      ? h(
          "section",
          {},
          h("h2", {}, "Duties"),
          h(
            "ul",
            {class: "duty-list"},
            own.map(d =>
              row(
                d.title,
                `${d.place}${d.last ? ". Last done " + d.last : ""}`,
                d.next,
                d.late,
                button("Done", () => done(d, again)),
              ),
            ),
          ),
        )
      : null,
  );
}
// -- duties --------------------------------------------------------------------------------------
async function edit(d, again) {
  const where = d ? [] : await places("access.review", "The whole company"),
    place = select(where, where[0]?.[0]),
    title = input({maxlength: 160, value: d?.title || "", placeholder: "Try a restore of the backup"}),
    note = area({rows: 3, value: d?.note || "", maxlength: 1000}),
    every = select(
      RHYTHM.some(r => r[0] === String(d?.every ?? 90))
        ? RHYTHM
        : [...RHYTHM, [String(d.every), `Every ${d.every} days`]],
      String(d?.every ?? 90),
    ),
    next = input({type: "date", value: d?.next || today()}),
    owner = select([["", "Me"]], "");
  const load = async () => {
    const all = await people(d ? d.team : place.value);
    owner.replaceChildren(...[["", d ? d.owner : "Me"], ...all].map(([id, name]) => h("option", {value: id}, name)));
  };
  place.addEventListener("change", () => load().catch(() => {}));
  await load().catch(() => {});
  dialog(
    d ? "Change the duty" : "New duty",
    [
      d ? null : field("For", place),
      field("What", title),
      field("How", note),
      h("div", {class: "form-row"}, field("How often", every), field("Next time", next)),
      field("Who", owner),
    ],
    {
      submit: async () => {
        const data = {title: title.value, note: note.value, every: every.value, next: next.value, owner: owner.value};
        d ? await put("/duties/" + d.id, data) : await post("/duties", {...data, team: place.value});
        await again();
      },
    },
  );
}
async function usual(again) {
  const where = await places("access.review", "The whole company"),
    place = select(where, where[0]?.[0]);
  dialog(
    "Add the usual duties",
    [
      h(
        "p",
        {},
        "For the company: try a restore, replace the master key, look at service accounts, try the way back in, and look at the rules. For a team: review who has access. They get your name first, and you can change that.",
      ),
      field("For", place),
    ],
    {
      label: "Add them",
      submit: async () => {
        await post("/duty-start", {team: place.value});
        toast("The usual duties are there");
        await again();
      },
    },
  );
}
const duties = (p, again) =>
  h(
    "div",
    {},
    may("access.review")
      ? h(
          "div",
          {class: "toolbar"},
          h("span", {class: "muted small"}, "What has to be done again and again, and the proof that it was."),
          h("span", {class: "grow"}),
          button("Add the usual duties", () => usual(again)),
          button("New duty", () => edit(null, again), {kind: "primary", symbol: "plus"}),
        )
      : null,
    p.duties.length
      ? table(
          ["Duty", "For", "Who", "Next time", "Last time", "Action"],
          p.duties.map(d =>
            h(
              "tr",
              {},
              h(
                "td",
                {class: "wrap"},
                h("strong", {}, d.title),
                d.proof ? h("div", {class: "small muted"}, d.proof) : null,
              ),
              h("td", {}, d.place),
              h("td", {}, d.owner),
              h("td", {}, due(d.next, d.late)),
              h("td", {class: "muted"}, d.last || "Never"),
              h(
                "td",
                {},
                h(
                  "div",
                  {class: "btn-row"},
                  d.own || d.may ? button("Done", () => done(d, again)) : null,
                  d.may ? button("Change", () => edit(d, again)) : null,
                  d.may
                    ? button("Remove", () =>
                        confirmDialog("Remove this duty?", `${d.title}. Its proofs go too.`, "Remove", async () => {
                          await del("/duties/" + d.id);
                          await again();
                        }),
                      )
                    : null,
                ),
              ),
            ),
          ),
        )
      : empty(
          "No duties yet",
          "Access reviews, restore tests and new keys are forgotten when nobody owns them. Give each one a person and a rhythm.",
        ),
  );
// -- joiners and leavers ---------------------------------------------------------------------------
async function plan(p, l, again) {
  const where = p ? [] : await places("team.manage", ""),
    place = select(
      where.filter(w => w[0] !== "*"),
      where.find(w => w[0] !== "*")?.[0],
    ),
    kind = select(Object.entries(KIND), p?.kind || "joiner"),
    name = input({maxlength: 80, value: p?.name || "", placeholder: "New developer"}),
    auto = h("input", {type: "checkbox", checked: !!p?.auto}),
    rows = h("div", {class: "stack stack-tight"});
  let who = [];
  const add = s => {
    const row = {
      title: input({maxlength: 160, value: s?.title || "", "aria-label": "Step"}),
      days: input({type: "number", min: -90, max: 90, value: s?.days ?? 0, "aria-label": "Days after the first day"}),
      who: select(who, s?.who || who[0]?.[0], {"aria-label": "Who"}),
    };
    const line = h(
      "div",
      {class: "step-row"},
      row.title,
      row.days,
      row.who,
      button("Remove", () => line.remove()),
    );
    line.row = row;
    rows.append(line);
  };
  const load = async () => {
    who = [
      ["person:", "Me"],
      ...(await people(p ? p.team : place.value)).map(([id, n]) => ["person:" + id, n]),
      ...l.desks.map(d => ["desk:" + d.id, d.name + ", as a request"]),
    ];
  };
  await load().catch(() => {});
  place.addEventListener("change", async () => {
    await load().catch(() => {});
    rows.replaceChildren();
    add();
  });
  (
    p?.steps || [
      {title: "Laptop and screen", days: -5},
      {title: "Account in the directory", days: -2},
      {title: "First day: show the team and the tools", days: 0},
      {title: "Talk after the first month", days: 30},
    ]
  ).forEach(add);
  dialog(
    p ? "Change the steps" : "New list of steps",
    [
      h("div", {class: "form-row"}, p ? null : field("Team", place), field("For a", kind), field("Name", name)),
      h(
        "p",
        {class: "small muted"},
        "Step, days before (-) or after the first or last day, and who does it. A step for another team goes there as a request.",
      ),
      rows,
      h(
        "div",
        {class: "btn-row"},
        button("Add a step", () => add(), {symbol: "plus"}),
      ),
      h(
        "label",
        {class: "check-row"},
        auto,
        h("span", {}, "Start by itself when the company directory adds or ends someone"),
      ),
    ],
    {
      wide: true,
      submit: async () => {
        const data = {
          kind: kind.value,
          name: name.value,
          auto: auto.checked,
          steps: [...rows.children].map(x => ({
            title: x.row.title.value,
            days: x.row.days.value,
            who: x.row.who.value,
          })),
        };
        p ? await put("/step-plans/" + p.id, data) : await post("/step-plans", {...data, team: place.value});
        await again();
      },
    },
  );
}
function begin(l, again) {
  const which = select(
      l.plans.map(p => [p.id, `${p.name} (${KIND[p.kind].toLowerCase()})`]),
      l.plans[0].id,
    ),
    name = input({maxlength: 80}),
    first = input({type: "date", value: today()});
  dialog(
    "Start the steps for someone",
    [
      field("Steps", which),
      field("Name of the person", name),
      field("First or last day", first),
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h("span", {}, "Everyone who has a step hears of it. No step gives a right by itself."),
      ),
    ],
    {
      label: "Start",
      submit: async () => {
        await post("/step-lists", {plan: which.value, name: name.value, day: first.value});
        await again();
      },
    },
  );
}
const lists = (l, again) =>
  h(
    "div",
    {},
    h(
      "div",
      {class: "toolbar"},
      h(
        "span",
        {class: "muted small"},
        "Laptop, accounts, first day, last day: who does what for someone who joins or leaves.",
      ),
      h("span", {class: "grow"}),
      button("New list of steps", () => plan(null, l, again)),
      l.plans.length ? button("Start for someone", () => begin(l, again), {kind: "primary"}) : null,
    ),
    l.plans.length
      ? h(
          "div",
          {class: "pad"},
          h("h2", {}, "Lists"),
          h(
            "ul",
            {class: "duty-list"},
            l.plans.map(p =>
              h(
                "li",
                {},
                h(
                  "div",
                  {class: "grow"},
                  h("strong", {}, p.name),
                  h(
                    "div",
                    {class: "small muted"},
                    `${KIND[p.kind]}, ${p.steps.length} steps${p.auto ? ", starts by itself" : ""}`,
                  ),
                ),
                button("Change", () => plan(p, l, again)),
                button("Remove", () =>
                  confirmDialog("Remove this list?", p.name, "Remove", async () => {
                    await del("/step-plans/" + p.id);
                    await again();
                  }),
                ),
              ),
            ),
          ),
        )
      : null,
    l.lists.length
      ? h(
          "div",
          {class: "pad stack"},
          l.lists.map(x => {
            const open = x.steps.filter(s => !s.done).length;
            return h(
              "details",
              {class: "step-person", open: open > 0},
              h(
                "summary",
                {},
                icon("chevron-right", true),
                h("strong", {}, x.name),
                ` ${KIND[x.kind].toLowerCase()}, ${x.day}`,
                h(
                  "span",
                  {class: open ? "tag tag-warning" : "tag tag-success"},
                  open ? `${open} of ${x.steps.length} open` : "All done",
                ),
              ),
              h(
                "ul",
                {class: "duty-list"},
                x.steps.map(s =>
                  h(
                    "li",
                    {},
                    h(
                      "div",
                      {class: "grow"},
                      s.title,
                      h("div", {class: "small muted"}, s.owner + (s.request ? ", as a request" : "")),
                    ),
                    s.done
                      ? h("span", {class: "tag tag-success"}, s.done_by ? `Done by ${s.done_by}` : "Done")
                      : [
                          due(s.due, s.late),
                          button("Done", async () => {
                            await post(`/steps/${s.id}/done`, {});
                            await again();
                          }),
                        ],
                  ),
                ),
              ),
              button("Remove", () =>
                confirmDialog(
                  "Remove these steps?",
                  `${x.name}. Requests that were sent stay with the other teams.`,
                  "Remove",
                  async () => {
                    await del("/step-lists/" + x.id);
                    await again();
                  },
                ),
              ),
            );
          }),
        )
      : l.plans.length
        ? null
        : empty(
            "No steps yet",
            "Write down once what a new colleague needs, and who does it. Then start it for each person with one press.",
          ),
  );
// -- audits --------------------------------------------------------------------------------------------
async function newAudit() {
  const where = await places("evidence.export", "The whole company"),
    place = select(where, where[0]?.[0]),
    title = input({maxlength: 160, placeholder: "Access and changes, first half of the year"}),
    year = new Date().getFullYear(),
    starts = input({type: "date", value: `${year}-01-01`}),
    ends = input({type: "date", value: today()}),
    scope = area({rows: 4, maxlength: 3000});
  dialog(
    "New audit",
    [
      field("Title", title),
      field("For", place),
      h("div", {class: "form-row"}, field("Time from", starts), field("until", ends)),
      field("What is looked at", scope),
    ],
    {
      label: "Start the audit",
      submit: async () => {
        const a = await post("/audits", {
          title: title.value,
          team: place.value,
          starts: starts.value,
          ends: ends.value,
          scope: scope.value,
        });
        location.hash = "duties/audit/" + a.id;
      },
    },
  );
}
const RESULT = {"": ["Open", ""], fine: ["Fine", "tag-success"], finding: ["Finding", "tag-danger"]};
async function save(id) {
  const reply = await fetch(`/api/audits/${id}/export`, {
    method: "POST",
    headers: {"Content-Type": "application/json", ...teamHeader()},
    body: "{}",
  });
  if (!reply.ok) throw new Error((await reply.json()).error);
  const a = h("a", {href: URL.createObjectURL(await reply.blob()), download: "audit.zip"});
  a.click();
  URL.revokeObjectURL(a.href);
  toast("Audit saved");
}
async function audit(id) {
  const a = await get("/audits/" + id),
    again = () => audit(id),
    questions = a.items.filter(i => i.kind === "question"),
    sample = a.items.filter(i => i.kind === "sample");
  const decide = i => {
    const result = select(
        Object.entries(RESULT).map(([k, v]) => [k, v[0]]),
        i.result,
      ),
      note = area({rows: 3, value: i.note, maxlength: 3000});
    dialog("Write the result", [h("p", {class: "wrap"}, i.title), field("Result", result), field("Note", note)], {
      submit: async () => {
        await put("/audit-items/" + i.id, {result: result.value, note: note.value});
        await again();
      },
    });
  };
  const ask = async () => {
    const teams = a.team === "*" ? (await get("/organization")).teams.map(t => [t.id, t.name]) : [],
      team = select(teams, teams[0]?.[0]),
      who = select([], ""),
      text = area({rows: 4, maxlength: 2000});
    const load = async () =>
      who.replaceChildren(
        ...(await people(a.team === "*" ? team.value : a.team)).map(([pid, name]) => h("option", {value: pid}, name)),
      );
    team.addEventListener("change", load);
    await load();
    dialog(
      "Ask someone",
      [
        teams.length ? field("Team", team) : null,
        field("Who", who),
        field("Question", text, "The person sees only this question, not the audit."),
      ],
      {
        label: "Ask",
        submit: async () => {
          await post(`/audits/${id}/questions`, {person: who.value, text: text.value});
          await again();
        },
      },
    );
  };
  const take = () => {
    const from = select(a.samples, a.samples[0][0]),
      most = input({type: "number", min: 1, max: 60, value: 5});
    dialog(
      "Take a sample",
      [
        h("p", {class: "muted"}, "The server chooses by chance, so nobody picks the good ones."),
        field("From", from),
        field("How many", most),
      ],
      {
        label: "Take them",
        submit: async () => {
          const r = await post(`/audits/${id}/sample`, {from: from.value, most: most.value});
          toast(`${r.taken} of ${r.of}`);
          await again();
        },
      },
    );
  };
  const tag = i => h("span", {class: "tag " + RESULT[i.result][1]}, RESULT[i.result][0]),
    act = i => (a.may ? button("Result", () => decide(i)) : null);
  layout({
    main: [
      head(
        a.title,
        `${a.starts} to ${a.ends}, by ${a.person}`,
        [
          button("All audits", () => {
            location.hash = "duties/audits";
          }),
          a.may
            ? button("Finish", () =>
                confirmDialog(
                  "Finish this audit?",
                  "Nothing in it can be changed after that. You can still save it.",
                  "Finish",
                  async () => {
                    await post(`/audits/${id}/finish`);
                    await again();
                  },
                ),
              )
            : null,
          may("evidence.export")
            ? button("Save the package", () => save(id), {kind: "primary", symbol: "download"})
            : null,
        ],
        {plain: true},
      ),
      scroll(
        a.title,
        h(
          "div",
          {class: "pad stack"},
          a.finished
            ? h(
                "p",
                {class: "note note-success"},
                icon("circle-check", true),
                h("span", {}, `Finished on ${when(a.finished)}`),
              )
            : null,
          a.scope ? h("p", {class: "wrap"}, a.scope) : null,
          facts([
            ["Questions", `${questions.filter(q => q.answered).length} of ${questions.length} answered`],
            ["Sample", `${sample.filter(s => s.result).length} of ${sample.length} looked at`],
            ["Findings", a.items.filter(i => i.result === "finding").length],
          ]),
          h(
            "section",
            {class: "stack stack-tight"},
            h(
              "div",
              {class: "toolbar plain"},
              h("h2", {class: "grow"}, "Questions"),
              a.may ? button("Ask someone", ask, {symbol: "plus"}) : null,
            ),
            questions.length
              ? h(
                  "ul",
                  {class: "duty-list"},
                  questions.map(q =>
                    h(
                      "li",
                      {},
                      h(
                        "div",
                        {class: "grow"},
                        h("strong", {class: "wrap"}, q.title),
                        q.answered ? h("p", {class: "wrap answer"}, q.answer) : null,
                        h(
                          "div",
                          {class: "small muted"},
                          q.answered ? `${q.answered_by}, ${when(q.answered)}` : `Waits for ${q.owner}`,
                        ),
                        q.note ? h("div", {class: "small wrap"}, "Note: " + q.note) : null,
                      ),
                      tag(q),
                      act(q),
                    ),
                  ),
                )
              : h("p", {class: "muted"}, "No question yet."),
          ),
          h(
            "section",
            {class: "stack stack-tight"},
            h(
              "div",
              {class: "toolbar plain"},
              h("h2", {class: "grow"}, "Sample"),
              a.may ? button("Take a sample", take, {symbol: "plus"}) : null,
            ),
            sample.length
              ? h(
                  "ul",
                  {class: "duty-list"},
                  sample.map(s =>
                    h(
                      "li",
                      {},
                      h(
                        "div",
                        {class: "grow"},
                        h("a", {href: "#" + s.place}, s.title),
                        s.note ? h("div", {class: "small wrap"}, "Note: " + s.note) : null,
                      ),
                      tag(s),
                      act(s),
                    ),
                  ),
                )
              : h("p", {class: "muted"}, "Nothing chosen yet."),
          ),
          h(
            "section",
            {class: "stack stack-tight"},
            h("h2", {}, "Duties in this time"),
            a.duties.length
              ? table(
                  ["Duty", "Who", "Done in this time", "Now"],
                  a.duties.map(d =>
                    h(
                      "tr",
                      {},
                      h("td", {class: "wrap"}, d.duty),
                      h("td", {}, d.owner),
                      h(
                        "td",
                        {class: "wrap"},
                        d.done.length
                          ? d.done.map(x => h("div", {}, `${x.day} by ${x.by}: ${x.note}`))
                          : h("span", {class: "tag tag-warning"}, "Not once"),
                      ),
                      h("td", {}, due(d.next, d.late_today)),
                    ),
                  ),
                )
              : h("p", {class: "muted"}, "Nobody has written down duties here."),
          ),
        ),
      ),
    ],
  });
}
const audits = p =>
  h(
    "div",
    {},
    may("evidence.export")
      ? h(
          "div",
          {class: "toolbar"},
          h("span", {class: "muted small"}, "Time, sample, questions and answers in one place."),
          h("span", {class: "grow"}),
          button("New audit", newAudit, {kind: "primary", symbol: "plus"}),
        )
      : null,
    p.audits.length
      ? table(
          ["Audit", "Time", "Auditor", "Questions", "Findings", "State"],
          p.audits.map(a =>
            h(
              "tr",
              {},
              h("td", {}, h("a", {href: "#duties/audit/" + a.id}, a.title)),
              h("td", {class: "muted"}, `${a.starts} to ${a.ends}`),
              h("td", {}, a.person),
              h("td", {}, a.questions ? `${a.questions - a.open} of ${a.questions} answered` : "None"),
              h("td", {class: "num"}, a.findings),
              h("td", {}, a.finished ? "Finished" : "Running"),
            ),
          ),
        )
      : empty("No audits yet", "Take a sample by chance, ask people, and save everything as one signed package."),
  );

export async function open(view, id) {
  if (view === "audit" && id) return audit(id);
  const p = await get("/duties"),
    again = () => open(tab),
    wait = p.duties.filter(d => d.own && d.late).length + p.steps.length + p.questions.length;
  const TABS = [
    ["mine", wait ? `Yours (${wait})` : "Yours"],
    ...(may("access.review") || may("history.read") ? [["duties", "Duties"]] : []),
    ...(may("team.manage") ? [["lists", "Joiners and leavers"]] : []),
    ...(may("evidence.read") ? [["audits", "Audits"]] : []),
  ];
  tab = TABS.some(t => t[0] === view)
    ? view
    : TABS.length > 1 && !wait && !p.duties.some(d => d.own) && !view
      ? TABS[1][0]
      : "mine";
  const body =
    tab === "mine"
      ? mine(p, again)
      : tab === "duties"
        ? duties(p, again)
        : tab === "lists"
          ? lists(await get("/step-lists"), again)
          : audits(await get("/audits"));
  layout({
    main: [
      head("Duties and audits", "", [], {plain: true}),
      TABS.length > 1
        ? tabs("Duties", TABS, tab, t => {
            location.hash = "duties/" + t;
          })
        : null,
      scroll("Duties", body),
    ],
  });
}
