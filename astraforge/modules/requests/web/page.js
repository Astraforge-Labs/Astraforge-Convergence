// SPDX-License-Identifier: AGPL-3.0-only
// Requests to other teams: the own ones, those that wait for this team, and which team takes some.
import {
  area,
  button,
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
  table,
  tabs,
  toast,
  when,
} from "/js/ui.js";

const TAG = {open: "tag-warning", working: "", done: "tag-success", withdrawn: "", closed: ""};
const tag = r => h("span", {class: "tag " + TAG[r.state]}, r.says);
let tab = "own";

function ask(desks, first) {
  const to = select(
      desks.map(d => [d.id, d.name]),
      first || desks[0].id,
    ),
    about = h("p", {class: "muted small"}),
    kind = select([], ""),
    more = h("div", {class: "stack stack-tight"}),
    title = input({maxlength: 200, placeholder: "My laptop does not start"}),
    text = area({rows: 4, maxlength: 5000});
  let answers = [];
  const questions = () => {
    const form = desks.find(d => d.id === to.value).forms.find(f => f.name === kind.value);
    answers = form.asks.map(a => [a, input({maxlength: 1000})]);
    more.replaceChildren(...answers.map(([a, box]) => field(a, box)));
  };
  const desk = () => {
    const d = desks.find(x => x.id === to.value);
    about.textContent = d.about;
    about.hidden = !d.about;
    kind.replaceChildren(...d.forms.map(f => h("option", {value: f.name}, f.name)));
    questions();
  };
  to.addEventListener("change", desk);
  kind.addEventListener("change", questions);
  desk();
  dialog(
    "Ask a team",
    [
      field("Team", to),
      about,
      field("Kind", kind),
      field("What do you need?", title),
      more,
      field("Details", text),
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h(
          "span",
          {},
          "The team reads this. Leave out passwords. You see your request and their answers, and nothing else of their work.",
        ),
      ),
    ],
    {
      label: "Send",
      submit: async () => {
        const made = await post("/requests/" + to.value, {
          kind: kind.value,
          title: title.value,
          text: text.value,
          answers: Object.fromEntries(answers.map(([a, box]) => [a, box.value])),
        });
        toast("Sent");
        location.hash = "requests/" + made.id;
      },
    },
  );
}
async function desk(again, d) {
  const projects = d ? [] : (await get("/projects")).map(p => [p.id, p.name]);
  if (!d && !projects.length)
    return dialog("Take requests", h("p", {}, "Make a project for them first. Requests become tickets there."));
  const project = select(projects, projects[0]?.[0]),
    name = input({maxlength: 80, value: d?.name || "", placeholder: "IT support"}),
    about = input({
      maxlength: 500,
      value: d?.about || "",
      placeholder: "Laptops, accounts and printers. We answer within a day",
    }),
    open = h("input", {type: "checkbox", checked: d ? d.open : true});
  const forms = area({
    rows: 6,
    value: (
      d?.forms || [
        {name: "Something is broken", asks: ["Which device or program?", "Since when?"]},
        {name: "Something else", asks: []},
      ]
    )
      .map(f => [f.name, ...f.asks.map(a => "- " + a)].join("\n"))
      .join("\n"),
  });
  const read = () => {
    const found = [];
    for (const line of forms.value
      .split("\n")
      .map(l => l.trim())
      .filter(Boolean)) {
      if (line.startsWith("-")) {
        if (!found.length) throw new Error("Start with the name of a kind, then its questions with a dash.");
        found[found.length - 1].asks.push(line.slice(1).trim());
      } else found.push({name: line, asks: []});
    }
    return found;
  };
  dialog(
    d ? "Change who takes requests" : "Take requests",
    [
      d ? null : field("Project", project, "Each request becomes a ticket there."),
      field("Name", name, "What people look for, such as IT support."),
      field("What for", about),
      field("Kinds and questions", forms, "One kind on each line. Its questions stand below it, each with a dash."),
      d ? h("label", {class: "check-row"}, open, h("span", {}, "People can send requests")) : null,
    ],
    {
      submit: async () => {
        const data = {name: name.value, about: about.value, forms: read(), open: open.checked};
        d ? await put("/request-desks/" + d.id, data) : await post("/request-desks", {...data, project: project.value});
        await again();
      },
    },
  );
}
async function one(id) {
  const r = await get("/requests/" + id),
    again = () => open(id),
    text = area({rows: 3, maxlength: 5000});
  const send = async () => {
    if (!text.value.trim()) return text.focus();
    await post(`/requests/${id}/words`, {text: text.value});
    await again();
  };
  const live = ["open", "working"].includes(r.state);
  layout({
    main: [
      head(
        r.title,
        `${r.kind}, to ${r.desk}`,
        [
          button("All requests", () => {
            location.hash = "requests";
          }),
          r.ticket ? h("a", {class: "btn", href: "#" + r.ticket}, "Open the ticket") : null,
          r.own && live
            ? button("Take it back", async () => {
                await post(`/requests/${id}/withdraw`);
                await again();
              })
            : null,
        ],
        {plain: true},
      ),
      scroll(
        r.title,
        h(
          "div",
          {class: "page-narrow stack"},
          h(
            "p",
            {},
            tag(r),
            " ",
            h("span", {class: "muted small"}, `${r.own ? "You" : r.author} asked on ${when(r.created)}`),
          ),
          h(
            "ol",
            {class: "request-words"},
            r.words.map(w =>
              h(
                "li",
                {class: w.ours ? "ours" : ""},
                h("p", {class: "small muted"}, `${w.author}${w.ours ? ", " + r.desk : ""}, ${when(w.created)}`),
                h("p", {class: "wrap pre"}, w.text),
              ),
            ),
          ),
          r.may && r.state !== "withdrawn"
            ? h(
                "div",
                {class: "stack stack-tight"},
                field(
                  r.own ? "Write to the team" : `Answer ${r.author}`,
                  text,
                  r.own ? null : "Only this answer goes to the person. Comments in the ticket stay in your team.",
                ),
                h("div", {class: "btn-row"}, button("Send", send, {kind: "primary", symbol: "arrow-up"})),
              )
            : null,
        ),
      ),
    ],
  });
}
export async function open(id) {
  if (/^[0-9a-f]{32}$/.test(id || "")) return one(id);
  const p = await get("/requests"),
    again = () => open(id),
    team = may("work.edit") || may("work.manage"),
    waiting = p.asked.filter(r => r.waits).length;
  const TABS = [
    ["own", "Yours"],
    ...(team
      ? [
          ["team", waiting ? `To your team (${waiting})` : "To your team"],
          ["who", "Who takes requests"],
        ]
      : []),
  ];
  tab = TABS.some(t => t[0] === id) ? id : "own";
  const add = p.desks.length ? button("Ask a team", () => ask(p.desks), {kind: "primary", symbol: "plus"}) : null,
    link = r => h("a", {href: "#requests/" + r.id}, r.title);
  const views = {
    own: () =>
      h(
        "div",
        {},
        p.desks.length
          ? h(
              "div",
              {class: "desks"},
              p.desks.map(d =>
                h(
                  "button",
                  {type: "button", class: "desk", onclick: () => ask(p.desks, d.id)},
                  h("strong", {}, d.name),
                  h("span", {class: "small muted"}, d.about || d.forms.map(f => f.name).join(", ")),
                ),
              ),
            )
          : null,
        p.own.length
          ? table(
              ["Request", "To", "State", "Last change"],
              p.own.map(r =>
                h(
                  "tr",
                  {},
                  h("td", {class: "wrap"}, link(r)),
                  h("td", {}, r.desk),
                  h("td", {}, tag(r)),
                  h("td", {class: "muted"}, when(r.updated)),
                ),
              ),
            )
          : empty(
              "No requests yet",
              p.desks.length
                ? "Choose a team above and say what you need. You can also ask the AI to send it."
                : "No team takes requests yet.",
            ),
      ),
    team: () =>
      p.asked.length
        ? table(
            ["Request", "From", "Kind", "State", "Asked"],
            p.asked.map(r =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {class: "wrap"},
                  link(r),
                  r.waits ? h("span", {class: "tag tag-warning"}, "Waits for an answer") : null,
                ),
                h("td", {}, r.author),
                h("td", {}, r.kind),
                h("td", {}, tag(r)),
                h("td", {class: "muted"}, when(r.created)),
              ),
            ),
          )
        : empty("Nobody has asked yet", "Requests to your team stand here, the oldest first."),
    who: () =>
      h(
        "div",
        {},
        may("work.manage")
          ? h(
              "div",
              {class: "toolbar"},
              h("span", {class: "grow"}),
              button("Take requests", () => desk(again), {kind: "primary"}),
            )
          : null,
        p.ours.length
          ? table(
              ["Name", "What for", "Kinds", "Open", "Action"],
              p.ours.map(d =>
                h(
                  "tr",
                  {},
                  h("td", {}, d.name),
                  h("td", {class: "wrap"}, d.about),
                  h("td", {class: "wrap"}, d.forms.map(f => f.name).join(", ")),
                  h("td", {}, d.open ? "Yes" : "No"),
                  h(
                    "td",
                    {},
                    button("Change", () => desk(again, d)),
                  ),
                ),
              ),
            )
          : empty(
              "Your team takes no requests",
              "Let everyone ask your team for something. Each request becomes a ticket in a project of yours, and people see only their own.",
            ),
      ),
  };
  layout({
    main: [
      head("Requests", "Ask another team for something", [add], {plain: true}),
      TABS.length > 1
        ? tabs("Requests", TABS, tab, t => {
            location.hash = "requests/" + t;
          })
        : null,
      scroll("Requests", views[tab]()),
    ],
  });
}
