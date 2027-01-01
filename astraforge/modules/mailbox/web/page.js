// SPDX-License-Identifier: AGPL-3.0-only
// What in the own mail and chats needs an answer. Nobody else sees it, and AstraForge keeps no mail.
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
  head,
  icon,
  input,
  layout,
  may,
  post,
  scroll,
  select,
  toast,
  when,
} from "/js/ui.js";

const NAME = {outlook: "Outlook", gmail: "Gmail", teams: "Teams", slack: "Slack"};
let data = {};

async function connect(kind) {
  const {url} = await post("/mailbox/connect", {kind});
  location.assign(url);
}
function boxes(again) {
  const free = data.able,
    own = data.links;
  dialog("Your mailboxes and chats", [
    own.length
      ? h(
          "ul",
          {class: "plain-list mail-boxes"},
          own.map(l =>
            h(
              "li",
              {class: "row"},
              h(
                "span",
                {class: "grow"},
                h("strong", {}, NAME[l.kind]),
                ` ${l.name}`,
                l.error
                  ? h("div", {class: "small error-text"}, l.error)
                  : h(
                      "div",
                      {class: "small muted"},
                      l.level === "full" ? "AstraForge may show the text of a mail" : "Only sender, subject and time",
                    ),
              ),
              button("Disconnect", event =>
                confirmDialog(
                  "Disconnect this mailbox?",
                  `${l.name}. What you decided about its mail is forgotten too.`,
                  "Disconnect",
                  async () => {
                    await del("/mailbox/links/" + l.id);
                    event.target.closest("dialog").close();
                    await again();
                  },
                ),
              ),
            ),
          ),
        )
      : null,
    free.length
      ? h(
          "div",
          {class: "btn-row"},
          free.map(a => button(`Connect ${a.name}`, () => connect(a.id))),
        )
      : h("p", {class: "muted"}, "Your administrator has to set this up first, in Administration, Mail and chats."),
    h(
      "p",
      {class: "note"},
      icon("info", true),
      h(
        "span",
        {},
        "AstraForge only reads. It keeps no mail, only what you decided about it. Nobody else sees this list, administrators neither.",
      ),
    ),
  ]);
}
/** A mail becomes work. The dialog is the yes, and everything in it can be changed first. */
async function ticket(m) {
  const projects = await get("/projects"),
    project = select(projects.map(p => [p.id, p.name])),
    title = input({value: m.title.replace(/^((re|fw|fwd|aw|wg):\s*)+/i, ""), maxlength: 200}),
    text = area({rows: 5, value: `From a mail of ${m.from}, ${when(m.time)}.\n`});
  if (!projects.length) return toast("You see no project where a ticket could go.");
  dialog(
    "Make a ticket",
    [
      field("Project", project),
      field("Title", title),
      field("Description", text, "The team reads this. The mail itself is not put in."),
    ],
    {
      label: "Make the ticket",
      submit: async () => {
        const made = await post(`/projects/${project.value}/tasks`, {title: title.value, description: text.value});
        await post(`/mailbox/mails/${m.id}/choose`, {what: "done"});
        toast("The ticket is made");
        location.hash = `orchestrator/${project.value}/ticket/${made.id}`;
      },
    },
  );
}
function todo(m, again) {
  const text = input({value: `Answer ${m.from}: ${m.title}`.slice(0, 200), maxlength: 200}),
    due = input({type: "date"});
  dialog("Put it on your list", [field("What", text), field("Until", due)], {
    label: "Add",
    submit: async () => {
      await post("/todos", {text: text.value, due: due.value || null});
      await post(`/mailbox/mails/${m.id}/choose`, {what: "day"});
      toast("It is on your list");
      await again();
    },
  });
}
function meeting(m) {
  const title = input({value: m.title.replace(/^((re|fw|fwd):\s*)+/i, ""), maxlength: 200}),
    day = input({type: "date", value: new Date(Date.now() + 864e5).toLocaleDateString("sv")}),
    from = input({type: "time", value: "10:00"}),
    to = input({type: "time", value: "10:30"});
  dialog(
    "Put a meeting into your calendar",
    [
      field("Title", title),
      h("div", {class: "form-row"}, field("Day", day), field("From", from), field("Until", to)),
      h("p", {class: "muted small"}, "Only you see it. To invite someone, ask in the chat or use the calendar."),
    ],
    {
      label: "Add",
      submit: async () => {
        const at = t => new Date(`${day.value}T${t}`).getTime() / 1000;
        await post("/events", {title: title.value, starts: at(from.value), ends: at(to.value)});
        toast("It is in your calendar");
      },
    },
  );
}
async function answer(m) {
  const models = await get("/models");
  if (!models.length) return toast("Add an AI model first.");
  const model = select(models.map(x => [x.id, x.name])),
    wish = area({rows: 2, placeholder: "Say yes, and ask for the new date", maxlength: 2000}),
    text = area({rows: 10}),
    out = h(
      "div",
      {class: "stack", hidden: true},
      field("The answer", text, "Read it before you use it. AstraForge does not send it."),
    );
  let made;
  const copy = button("Copy", async () => {
      await navigator.clipboard.writeText(text.value);
      toast("Copied");
    }),
    send = h("a", {class: "btn", target: "_blank", rel: "noopener noreferrer"}, "Open in your mail program");
  out.append(
    h(
      "div",
      {class: "btn-row"},
      copy,
      m.address ? send : null,
      m.url
        ? h(
            "a",
            {class: "btn", href: m.url, target: "_blank", rel: "noopener noreferrer"},
            `Open the mail in ${NAME[m.kind]}`,
          )
        : null,
    ),
  );
  const link = () =>
    send.setAttribute(
      "href",
      `mailto:${encodeURIComponent(m.address)}?subject=${encodeURIComponent(made.subject)}&body=${encodeURIComponent(text.value).slice(0, 1800)}`,
    );
  text.addEventListener("input", link);
  dialog(
    `Answer ${m.from}`,
    [
      field("Model", model, "It reads this mail. The rules for confidential data count."),
      field("What do you want to say?", wish),
      out,
    ],
    {
      label: "Write a draft",
      wide: true,
      busy: "Writing",
      submit: async () => {
        made = await post(`/mailbox/mails/${m.id}/draft`, {model: model.value, wish: wish.value});
        text.value = made.text;
        link();
        out.hidden = false;
        return false;
      },
    },
  );
}
async function show(m) {
  const got = await post(`/mailbox/mails/${m.id}/read`);
  dialog(
    got.title,
    [
      h("p", {class: "small muted"}, `${got.from} ${got.address}, ${when(got.time)}`),
      h("pre", {class: "mail-text", tabindex: 0}, got.text || "Without text"),
    ],
    {wide: true},
  );
}
function line(m, again) {
  const choose = what => async () => {
      await post(`/mailbox/mails/${m.id}/choose`, {what});
      await again();
    },
    later = select(
      [
        ["", "Later"],
        ["hours", "In 3 hours"],
        ["day", "Tomorrow"],
        ["week", "Next week"],
      ],
      "",
      {
        "aria-label": `Show “${m.title}” again later`,
        onchange: () => {
          if (later.value) choose(later.value)().catch(e => toast(e.message));
        },
      },
    );
  const more = select(
    [
      ["", "Make"],
      ["ticket", "A ticket"],
      ["todo", "A to-do"],
      ["meeting", "A meeting"],
    ],
    "",
    {
      "aria-label": `Make something from “${m.title}”`,
      onchange: () => {
        const what = more.value;
        more.value = "";
        ({ticket: () => ticket(m), todo: () => todo(m, again), meeting: () => meeting(m)})
          [what]?.()
          ?.catch?.(e => toast(e.message));
      },
    },
  );
  return h(
    "li",
    {},
    h(
      "div",
      {},
      h("h3", {}, m.url ? h("a", {href: m.url, target: "_blank", rel: "noopener noreferrer"}, m.title) : m.title),
      h("div", {class: "small muted"}, `${m.from}, ${when(m.time)}, ${NAME[m.kind]}`),
      h(
        "div",
        {class: "mail-why"},
        m.why.map(w => h("span", {class: "tag"}, w)),
      ),
    ),
    h(
      "div",
      {class: "btn-row"},
      m.readable ? button("Read", () => show(m)) : null,
      m.readable && may("model.use") ? button("Answer", () => answer(m)) : null,
      may("work.edit") ? more : null,
      later,
      button("Done", choose("done")),
    ),
  );
}
export async function open(where, state, code, refused) {
  if (where === "signed-in") {
    history.replaceState(null, "", "#mailbox");
    try {
      await post("/mailbox/finish", {state, [refused ? "error" : "code"]: code});
      toast("Connected");
    } catch (error) {
      toast(error.message);
    }
  }
  data = await get("/mailbox" + (where === "again" ? "?again=1" : ""));
  if (where === "again") history.replaceState(null, "", "#mailbox");
  const again = () => open(),
    wrong = data.links.filter(l => l.error);
  layout({
    main: [
      head(
        "Mail that needs you",
        data.links.length ? "Only you see this" : "",
        data.links.length
          ? [
              button("Look again", () => open("again"), {symbol: "refresh-cw", busy: "Looking"}),
              button("Your mailboxes", () => boxes(again)),
            ]
          : [],
        {plain: true},
      ),
      scroll(
        "Mail that needs you",
        !data.links.length
          ? empty(
              "See what in your mail needs you",
              data.able.length
                ? "Connect your own mailbox or chats. AstraForge only reads, keeps no mail, and shows the list to nobody else."
                : "Your administrator has to set this up first, in Administration, Mail and chats.",
              ...data.able.map(a => button(`Connect ${a.name}`, () => connect(a.id), {kind: "primary"})),
            )
          : h(
              "div",
              {class: "page-narrow"},
              wrong.map(l =>
                h(
                  "p",
                  {class: "note note-warning"},
                  icon("info", true),
                  h("span", {}, `${NAME[l.kind]} ${l.name}: ${l.error}`),
                ),
              ),
              data.needs.length
                ? h(
                    "ul",
                    {class: "mail-list"},
                    data.needs.map(m => line(m, again)),
                  )
                : empty(
                    "Nothing waits for an answer",
                    "Newsletters, automatic mail and what you answered already do not stand here.",
                  ),
              h(
                "p",
                {class: "muted small"},
                `${data.rest} other mails were left out${data.later ? `, and ${data.later} come back later` : ""}. The order comes from fixed rules, without AI: who wrote it to whom, the subject, and how long it waits.`,
              ),
            ),
      ),
    ],
  });
}
