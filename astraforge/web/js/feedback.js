// SPDX-License-Identifier: AGPL-3.0-only
// Two tabs of the settings: feedback for everyone, and updates for administrators.
import {
  area,
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  field,
  get,
  h,
  icon,
  input,
  may,
  post,
  put,
  select,
  table,
  toast,
  when,
} from "./ui.js";

const KIND = {idea: "Idea", problem: "Problem", praise: "Praise"},
  STATE = {new: "New", planned: "Planned", working: "In progress", done: "Done", declined: "Declined"};
function add(again) {
  const kind = select(Object.entries(KIND), "idea"),
    title = input({maxlength: 200}),
    text = area({rows: 5, maxlength: 5000});
  dialog(
    "Send feedback",
    [
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h(
          "span",
          {},
          "Everyone who uses this AstraForge can read it. Leave out keys and personal data. Nothing is sent to the makers of AstraForge.",
        ),
      ),
      field("Kind", kind),
      field("Title", title),
      field("Details", text),
    ],
    {
      label: "Send",
      submit: async () => {
        await post("/feedback", {kind: kind.value, title: title.value, text: text.value});
        await again();
      },
    },
  );
}
function review(f, again) {
  const state = select(Object.entries(STATE), f.state),
    answer = area({rows: 3, value: f.answer, maxlength: 2000}),
    hidden = h("input", {type: "checkbox", checked: f.hidden});
  dialog(
    f.title,
    [
      field("State", state),
      field("Answer", answer),
      h("label", {class: "check-row"}, hidden, h("span", {}, "Hide it from others")),
    ],
    {
      submit: async () => {
        await put("/feedback/" + f.id, {state: state.value, answer: answer.value, hidden: hidden.checked});
        await again();
      },
    },
  );
}
async function work(f, again) {
  const ways = await get(`/feedback/${f.id}/ways`);
  if (!ways.length)
    return dialog(
      "Make it work",
      h(
        "p",
        {},
        "There is no place for it yet. A team can take requests under Requests, or give you a role in a project.",
      ),
    );
  const to = h(
    "select",
    {class: "select"},
    ways.map(w =>
      h(
        "optgroup",
        {label: w.title},
        w.places.map(([id, name]) => h("option", {value: w.id + "/" + id}, name)),
      ),
    ),
  );
  dialog(
    "Make it work",
    [
      h("p", {}, f.title),
      field(
        "Where to",
        to,
        "It becomes a ticket there. When the ticket moves, the state here follows, and everyone who voted hears of it.",
      ),
    ],
    {
      label: "Make a ticket",
      submit: async () => {
        const [way, id] = to.value.split("/");
        await post(`/feedback/${f.id}/work`, {way, to: id});
        toast("It is a ticket now");
        await again();
      },
    },
  );
}
async function forward(f) {
  const draft = await get(`/feedback/${f.id}/prepare`),
    title = input({value: draft.title, maxlength: 200}),
    body = area({rows: 8, value: draft.body, maxlength: 5000});
  dialog(
    "Tell the AstraForge project",
    [
      h(
        "p",
        {class: "note note-warning"},
        icon("info", true),
        h(
          "span",
          {},
          "The project's issues are public. Remove names, addresses and anything about your company. The next step only opens GitHub with this text. You send it there yourself.",
        ),
      ),
      field("Title", title),
      field("Text", body),
    ],
    {
      wide: true,
      label: "Open GitHub",
      submit: async () => {
        const {url} = await post("/feedback/link", {title: title.value, body: body.value});
        window.open(url, "_blank", "noopener");
      },
    },
  );
}
export async function feedback(again) {
  const list = await get("/feedback"),
    admin = may("app.manage");
  return h(
    "div",
    {class: "page-narrow stack"},
    h(
      "div",
      {class: "filter-bar"},
      h("p", {class: "muted grow"}, "Ideas and problems from everyone who uses this AstraForge."),
      button("Send feedback", () => add(again), {kind: "primary", symbol: "plus"}),
    ),
    list.length
      ? h(
          "ul",
          {class: "feedback"},
          list.map(f =>
            h(
              "li",
              {},
              h(
                "button",
                {
                  type: "button",
                  class: "vote",
                  "aria-pressed": String(f.voted),
                  "aria-label": `Vote for ${f.title}, ${f.votes} votes`,
                  onclick: async () => {
                    try {
                      await post(`/feedback/${f.id}/vote`, {on: !f.voted});
                      await again();
                    } catch (e) {
                      toast(e.message);
                    }
                  },
                },
                icon("arrow-up", true),
                h("span", {class: "num"}, f.votes),
              ),
              h(
                "div",
                {class: "grow stack-tight"},
                h("h2", {}, f.title),
                f.text ? h("p", {class: "feedback-text"}, f.text) : null,
                f.answer ? h("p", {class: "feedback-answer"}, h("strong", {}, "Answer: "), f.answer) : null,
                h(
                  "p",
                  {class: "muted small"},
                  h("span", {class: "tag"}, KIND[f.kind]),
                  " ",
                  h("span", {class: f.state === "done" ? "tag tag-success" : "tag"}, STATE[f.state]),
                  f.hidden ? [" ", h("span", {class: "tag tag-warning"}, "Hidden")] : null,
                  ` ${when(f.created)}${f.author ? `, ${f.author}` : ""}`,
                ),
                admin || f.own
                  ? h(
                      "div",
                      {class: "btn-row"},
                      admin && button("Answer", () => review(f, again)),
                      admin &&
                        (f.place
                          ? h("a", {class: "btn", href: "#" + f.place}, "Open the work")
                          : f.state !== "declined" && button("Make it work", () => work(f, again))),
                      admin && button("Tell the project", () => forward(f)),
                      button("Remove", () =>
                        confirmDialog(
                          "Remove this feedback?",
                          "Its votes and its answer are removed too.",
                          "Remove",
                          async () => {
                            await del("/feedback/" + f.id);
                            await again();
                          },
                        ),
                      ),
                    )
                  : null,
              ),
            ),
          ),
        )
      : empty("No feedback yet", "Write what would help you, or what does not work."),
  );
}
const STAGE = [
    ["off", "Nobody"],
    ["early", "Early teams"],
    ["standard", "Early and standard teams"],
    ["stable", "Everyone"],
  ],
  GROUP = [
    ["early", "Early"],
    ["standard", "Standard"],
    ["stable", "Stable"],
  ];
function check(again) {
  const manifest = h("input", {type: "file", class: "input", accept: ".json"}),
    signature = h("input", {type: "file", class: "input", accept: ".sig"});
  dialog(
    "Read a signed release list",
    [
      h(
        "p",
        {class: "muted small"},
        "This tells AstraForge about a new version and its deadline. It installs nothing.",
      ),
      field("release.json", manifest),
      field("release.json.sig", signature),
    ],
    {
      label: "Check and read",
      submit: async () => {
        if (!manifest.files[0] || !signature.files[0]) throw new Error("Choose both files.");
        await post("/updates/release", {
          manifest: await manifest.files[0].text(),
          signature: await signature.files[0].text(),
        });
        await again();
      },
    },
  );
}
export async function updates(again, server) {
  const u = await get("/updates"),
    change = async work => {
      try {
        await work();
      } catch (e) {
        toast(e.message);
      }
      await again();
    };
  return h(
    "div",
    {class: "stack"},
    h(
      "section",
      {class: "pad"},
      h("h2", {}, "Version"),
      h(
        "p",
        {class: u.update?.late ? "note note-warning" : "note"},
        icon("info", true),
        h(
          "span",
          {},
          u.update?.newer
            ? `Version ${u.update.version} is out. You have ${u.version}.${u.update.security ? ` It fixes a security problem. Install it before ${u.update.deadline}.` : ""}`
            : `You have version ${u.version}. AstraForge does not look for updates by itself.`,
        ),
      ),
      h(
        "div",
        {class: "btn-row"},
        button("Read a signed release list", () => check(again)),
      ),
    ),
    h(
      "section",
      {},
      h("h2", {class: "pad"}, "Features"),
      h(
        "p",
        {class: "pad muted small"},
        "Give a feature to a few teams first. When unexpected errors rise within a day, AstraForge goes one step back by itself.",
      ),
      table(
        ["Feature", "On for", "Since"],
        u.features.map(f =>
          h(
            "tr",
            {},
            h(
              "td",
              {class: "wrap"},
              f.name,
              h("div", {class: "muted small"}, f.about),
              f.stopped ? h("span", {class: "tag tag-danger"}, "Stopped: " + f.stopped) : null,
            ),
            h(
              "td",
              {},
              select(STAGE, f.stage, {
                "aria-label": f.name + " is on for",
                onchange: e => change(() => put("/updates/features/" + f.id, {stage: e.target.value})),
              }),
            ),
            h("td", {class: "muted"}, f.since ? when(f.since) : ""),
          ),
        ),
      ),
    ),
    server
      ? h(
          "section",
          {},
          h("h2", {class: "pad"}, "Teams"),
          u.teams.length
            ? table(
                ["Team", "Group"],
                u.teams.map(t =>
                  h(
                    "tr",
                    {},
                    h("td", {}, t.name),
                    h(
                      "td",
                      {},
                      select(GROUP, t.group, {
                        "aria-label": "Group of " + t.name,
                        onchange: e => change(() => put("/updates/teams/" + t.id, {group: e.target.value})),
                      }),
                    ),
                  ),
                ),
              )
            : h("p", {class: "pad muted"}, "No teams yet."),
        )
      : null,
    h(
      "section",
      {},
      h("h2", {class: "pad"}, "Unexpected errors"),
      h(
        "p",
        {class: "pad muted small"},
        "Only the kind, the place in the code and how often. No text, no names. Removed after 30 days.",
      ),
      u.errors.length
        ? table(
            ["Kind", "Place", "Where", "Version", "Count", "Last"],
            u.errors.map(e =>
              h(
                "tr",
                {},
                h("td", {}, e.type),
                h("td", {class: "mono"}, e.place),
                h("td", {}, {server: "Server", browser: "Browser", job: "Job"}[e.side]),
                h("td", {}, e.version),
                h("td", {class: "num"}, e.count),
                h("td", {class: "muted"}, when(e.last)),
              ),
            ),
          )
        : h("p", {class: "pad"}, h("span", {class: "tag tag-success"}, icon("check", true), "None")),
    ),
  );
}
