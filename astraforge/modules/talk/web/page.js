// SPDX-License-Identifier: AGPL-3.0-only
// Messages between people. Everything that someone wrote is shown as text, never as HTML.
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
  iconButton,
  input,
  layout,
  link,
  may,
  post,
  put,
  quietly,
  recall,
  remember,
  say,
  scroll,
  select,
  toast,
  when,
} from "/js/ui.js";
import {size, takes} from "/js/files.js";

const SYMBOL = {direct: "user", group: "users", item: "link"};
let list = [],
  current = null,
  files = [],
  drafts = {},
  listens = false;
const read = file =>
  new Promise((done, failed) => {
    const r = new FileReader();
    r.onload = () => done(String(r.result).split(",")[1] || "");
    r.onerror = () => failed(new Error(`${file.name} could not be read.`));
    r.readAsDataURL(file);
  });

/** Text with its web addresses as links and names after an @ in bold. */
function words(text, names) {
  const out = [],
    people = names.map(n => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).sort((a, b) => b.length - a.length),
    find = new RegExp(
      `(https?://[^\\s<>"]+[^\\s<>".,;:!?)])${people.length ? `|(@(?:${people.join("|")}))(?![\\w])` : ""}`,
      "gi",
    );
  let at = 0;
  for (const m of text.matchAll(find)) {
    out.push(text.slice(at, m.index), m[1] ? link(m[1], m[1]) : h("strong", {}, m[2]));
    at = m.index + m[0].length;
  }
  return [...out, text.slice(at)];
}
function listing() {
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow"}, "Astra Talk"),
      iconButton("square-pen", "New conversation", begin),
    ),
    h(
      "div",
      {class: "scroll"},
      h(
        "div",
        {class: "group"},
        list.length
          ? list.map(t =>
              h(
                "a",
                {class: "item", href: "#talk/" + t.id, "aria-current": t.id === current?.id ? "true" : null},
                icon(SYMBOL[t.kind], true),
                h("span", {class: "truncate grow"}, t.title),
                t.fresh && t.id !== current?.id
                  ? h("span", {class: "count-dot"}, t.fresh, h("span", {class: "sr-only"}, " new"))
                  : null,
              ),
            )
          : h("p", {class: "muted small"}, "No conversation yet"),
      ),
    ),
  ];
}
/** People with a box to look for them. */
function picker(people, without = []) {
  const look = input({placeholder: "Search people", "aria-label": "Search people"}),
    all = people
      .filter(p => !without.includes(p.id))
      .map(p => {
        const box = h("input", {type: "checkbox", value: p.id});
        return [p.name.toLowerCase(), box, h("label", {class: "check-row"}, box, h("span", {}, p.name))];
      });
  look.addEventListener("input", () =>
    all.forEach(([name, box, row]) => {
      row.hidden = !box.checked && !name.includes(look.value.trim().toLowerCase());
    }),
  );
  return [
    h(
      "div",
      {class: "stack"},
      look,
      h(
        "div",
        {class: "talk-pick"},
        all.length ? all.map(a => a[2]) : h("p", {class: "muted small"}, "Nobody you work with uses Astra Talk yet."),
      ),
    ),
    () => all.filter(a => a[1].checked).map(a => a[1].value),
  ];
}
async function begin() {
  const [box, chosen] = picker(await get("/talk/people")),
    name = input({maxlength: 80, placeholder: "Only for a group"});
  dialog(
    "New conversation",
    [
      box,
      field("Name", name),
      h("p", {class: "muted small"}, "Choose one person to write to them alone, or several for a group."),
    ],
    {
      label: "Start",
      submit: async () => {
        const made = await post("/talk", {people: chosen(), name: name.value});
        if (location.hash === "#talk/" + made.id) await open(made.id);
        else location.hash = "talk/" + made.id;
      },
    },
  );
}
function bubble(m) {
  const names = current.members.map(p => p.name),
    own = m.person_id === current.me && !m.ai;
  if (m.ai === "note") return h("div", {class: "talk-message note"}, icon("sparkles", true), " ", m.text);
  const edit = () => {
    const text = area({rows: 5, value: m.text, maxlength: 8000});
    dialog("Change the message", field("Text", text), {
      submit: async () => {
        await put("/talk-messages/" + m.id, {text: text.value});
        await refresh();
      },
    });
  };
  return h(
    "article",
    {class: `talk-message${own ? " own" : ""}`},
    h(
      "header",
      {},
      own ? null : h("strong", {}, m.ai ? `${m.ai}, asked by ${m.author}` : m.author),
      h("span", {class: "muted"}, when(m.created), m.edited ? ", changed" : ""),
      own && !m.removed
        ? [
            iconButton("pencil", "Change this message", edit),
            iconButton("trash-2", "Take this message back", () =>
              confirmDialog(
                "Take this message back?",
                "Its text and files go for everyone. That there was a message stays.",
                "Take it back",
                async () => {
                  await del("/talk-messages/" + m.id);
                  await refresh();
                },
              ),
            ),
          ]
        : null,
    ),
    h(
      "div",
      {class: "talk-body"},
      m.removed ? h("em", {class: "muted"}, "Taken back") : words(m.text, names),
      m.files.length
        ? h(
            "div",
            {class: "talk-files"},
            m.files.map(f =>
              h(
                "a",
                {
                  class: "chip",
                  href: "/api/talk-files/" + f.id,
                  download: f.look === "picture" ? null : f.name,
                  target: f.look === "picture" ? "_blank" : null,
                  rel: "noopener",
                },
                icon("paperclip", true),
                h("span", {class: "truncate"}, f.name),
                h("span", {class: "muted"}, size(f.size)),
              ),
            ),
          )
        : null,
    ),
  );
}
const atEnd = box => box.scrollHeight - box.scrollTop - box.clientHeight < 60;
/** Reads what is new. What someone types stays, and the place where they read as well. */
async function refresh(ids = current?.id) {
  if (!ids) return;
  const [now, all] = await Promise.all([get("/talks/" + ids), get("/talk")]);
  if (ids !== current?.id) return;
  const box = document.querySelector("#talkMessages"),
    last = current.messages.at(-1)?.id,
    older = current.messages.filter(
      m => now.more && !now.messages.some(x => x.id === m.id) && m.created < now.messages[0]?.created,
    );
  current = {...now, messages: [...older, ...now.messages], more: older.length ? current.more : now.more};
  list = all.talks;
  if (!box) return;
  const follow = atEnd(box);
  box.replaceChildren(...thread());
  if (follow) box.scrollTop = box.scrollHeight;
  document.querySelector("#list").replaceChildren(...listing());
  const fresh = now.messages.at(-1);
  if (fresh && fresh.id !== last && fresh.person_id !== now.me) say(`${fresh.author} wrote`);
}
const thread = () =>
  [
    current.more
      ? h(
          "div",
          {class: "btn-row"},
          button("Show older messages", async () => {
            const old = await get(`/talks/${current.id}?before=${current.messages[0].created}`);
            const box = document.querySelector("#talkMessages"),
              high = box.scrollHeight;
            current.messages = [...old.messages, ...current.messages];
            current.more = old.more;
            box.replaceChildren(...thread());
            box.scrollTop = box.scrollHeight - high;
          }),
        )
      : null,
    ...current.messages.map(bubble),
    current.messages.length ? null : h("p", {class: "muted"}, "Nobody has written yet."),
  ].filter(Boolean);
function people(again) {
  const t = current,
    name = input({value: t.name, maxlength: 80}),
    group = t.kind === "group";
  dialog(
    group ? "The group" : "Who is in it",
    [
      group ? field("Name", name) : null,
      h(
        "ul",
        {class: "plain-list stack"},
        t.members.map(m =>
          h(
            "li",
            {class: "row"},
            h("span", {class: "grow"}, m.name, m.id === t.me ? " (you)" : ""),
            group && t.mine && m.id !== t.me
              ? button("Take out", async event => {
                  await put("/talks/" + t.id, {remove: m.id});
                  event.target.closest("li").remove();
                })
              : null,
          ),
        ),
      ),
      t.about
        ? h(
            "p",
            {class: "muted small"},
            "Everyone who may see this item can read here. When it becomes confidential, only the people on its list can.",
          )
        : group
          ? h("p", {class: "muted small"}, "Someone who comes later sees only what is written from then on.")
          : null,
    ],
    group
      ? {
          submit: async () => {
            await put("/talks/" + t.id, {name: name.value});
            await again();
          },
        }
      : {},
  );
}
async function add(again) {
  const [box, chosen] = picker(
    await get("/talk/people"),
    current.members.map(m => m.id),
  );
  dialog("Add people", [box, h("p", {class: "muted small"}, "They see only what is written from now on.")], {
    label: "Add",
    submit: async () => {
      await put("/talks/" + current.id, {add: chosen()});
      await again();
    },
  });
}
async function ask() {
  const models = await get("/models");
  if (!models.length) return toast("Add an AI model first.");
  const model = select(models.map(m => [m.id, m.name])),
    what = select(
      [
        ["sum", "Sum it up for everyone here"],
        ["work", "Find work, and show it to me"],
      ],
      "sum",
    ),
    id = current.id;
  dialog(
    "Ask the AI about this conversation",
    [
      field("What", what),
      field("Model", model),
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h("span", {}, "Everyone in this conversation sees that the model reads it."),
      ),
    ],
    {
      label: "Ask",
      busy: "Reading",
      submit: async () => {
        const got = await post(`/talks/${id}/ask`, {what: what.value, model: model.value});
        await refresh(id);
        if (got.work) setTimeout(() => work(got.work), 50);
      },
    },
  );
}
/** What the model found. Nothing is made before the person says so. */
async function work(found) {
  if (!found.length) return toast("The model found no work in it.");
  const projects = await get("/projects"),
    project = select(projects.map(p => [p.id, p.name])),
    boxes = found.map(() => h("input", {type: "checkbox", checked: true})),
    titles = found.map(f => input({value: f.title, maxlength: 200, "aria-label": "Title"}));
  if (!projects.length) return toast("You see no project where a ticket could go.");
  dialog(
    "Make tickets from it",
    [
      field("Project", project),
      h(
        "ul",
        {class: "plain-list stack"},
        found.map((f, i) =>
          h(
            "li",
            {class: "row"},
            boxes[i],
            h(
              "div",
              {class: "grow"},
              titles[i],
              f.description ? h("div", {class: "small muted"}, f.description) : null,
            ),
          ),
        ),
      ),
    ],
    {
      label: "Make the chosen tickets",
      wide: true,
      submit: async () => {
        let n = 0;
        for (const [i, f] of found.entries())
          if (boxes[i].checked) {
            await post(`/projects/${project.value}/tasks`, {title: titles[i].value, description: f.description});
            n++;
          }
        toast(`${n} ${n === 1 ? "ticket" : "tickets"} made`);
      },
    },
  );
}
function composer() {
  const id = current.id,
    box = area({
      rows: 1,
      id: "talkText",
      placeholder: `Write to ${current.kind === "direct" ? current.title : "everyone here"}`,
      "aria-label": "Message",
      maxlength: 8000,
      value: drafts[id] || "",
    }),
    chips = h("div", {class: "talk-files"}),
    pick = h("input", {type: "file", multiple: true, hidden: true, onchange: () => put_([...pick.files])});
  const grow = () => {
    box.style.setProperty("height", "auto");
    box.style.setProperty("height", Math.min(box.scrollHeight, 180) + "px");
    drafts[id] = box.value;
  };
  const show = () =>
    chips.replaceChildren(
      ...files.map((f, i) =>
        h(
          "span",
          {class: "chip"},
          h("span", {class: "truncate"}, f.name),
          h(
            "button",
            {
              type: "button",
              "aria-label": "Remove " + f.name,
              onclick: () => {
                files.splice(i, 1);
                show();
              },
            },
            icon("x", true),
          ),
        ),
      ),
    );
  const put_ = given => {
    for (const f of given)
      if (f.size > 20971520) toast(`${f.name} is larger than 20 MB.`);
      else if (files.length < 5) files.push(f);
      else toast("One message can have up to 5 files.");
    show();
  };
  const send = iconButton(
    "arrow-up",
    "Send",
    async () => {
      if (!box.value.trim() && !files.length) return;
      const given = [];
      for (const f of files) given.push({name: f.name, data: await read(f)});
      await post(`/talks/${id}/messages`, {text: box.value, files: given});
      box.value = "";
      files = [];
      grow();
      show();
      await refresh(id);
      const messages = document.querySelector("#talkMessages");
      if (messages) messages.scrollTop = messages.scrollHeight;
      box.focus();
    },
    {class: "icon-btn btn-primary"},
  );
  box.addEventListener("input", grow);
  box.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send.click();
    }
  });
  const bar = h(
    "div",
    {class: "talk-send"},
    h("div", {}, box, chips),
    iconButton("paperclip", "Add files", () => pick.click()),
    send,
    pick,
  );
  takes(bar, put_);
  setTimeout(grow);
  return bar;
}
function off(on, out) {
  return layout({
    main: [
      head("Astra Talk", "", [], {plain: true}),
      scroll(
        "Astra Talk",
        empty(
          on ? "You do not use Astra Talk" : "Astra Talk is off",
          out
            ? "You have chosen to stay out. Turn it on again in Settings, Astra Talk."
            : on
              ? "Your team does not use it."
              : may("app.manage")
                ? "You can turn it on for everyone in Settings, Astra Talk."
                : "Your administrator can turn it on.",
          h("a", {class: "btn", href: "#settings/talk"}, "Open the settings"),
        ),
      ),
    ],
  });
}
export async function open(id, kind, item) {
  if (!listens) {
    listens = true;
    document.addEventListener("live", event => {
      if (event.detail("talk") && location.hash.startsWith("#talk"))
        quietly(() => (current ? refresh() : open())).catch(() => {});
    });
  }
  const now = await get("/talk-settings");
  if (!now.able) return off(now.on, now.out);
  ({talks: list} = await get("/talk"));
  if (id === "about") {
    const made = await post(`/talk/about/${kind}/${item}`);
    history.replaceState(null, "", "#talk/" + made.id);
    return open(made.id);
  }
  files = [];
  if (!id) {
    current = null;
    const last = recall("talk", "");
    if (last && list.some(t => t.id === last) && innerWidth > 900) {
      location.replace("#talk/" + last);
      return;
    }
    return layout({
      list: listing(),
      main: [
        head("Astra Talk", "", [button("New conversation", begin, {kind: "primary", symbol: "plus"})], {list: true}),
        scroll(
          "Astra Talk",
          empty(
            list.length ? "Choose a conversation" : "Write to someone",
            "Only the people in a conversation can read it, and no administrator can open one. It is not end-to-end encrypted: in an investigation, two people with a special right can read messages.",
            button("New conversation", begin, {kind: "primary"}),
          ),
        ),
      ],
    });
  }
  current = await get("/talks/" + id);
  remember("talk", id);
  const again = () => open(id),
    t = current,
    quiet = iconButton(
      t.muted ? "bell-off" : "bell",
      t.muted ? "Tell me about new messages" : "Be quiet about this conversation",
      async () => {
        await put("/talks/" + id, {muted: !t.muted});
        await again();
      },
    );
  const messages = h(
    "div",
    {class: "talk-messages", id: "talkMessages", role: "log", tabindex: 0, "aria-label": "Messages"},
    thread(),
  );
  layout({
    list: listing(),
    main: [
      head(
        t.title,
        t.kind === "direct" ? "" : `${t.members.length} ${t.members.length === 1 ? "person" : "people"}`,
        [
          t.about ? h("a", {class: "btn", href: "#" + t.about.place}, "Open the item") : null,
          may("model.use") ? iconButton("sparkles", "Ask the AI about this conversation", ask) : null,
          t.kind === "group" ? iconButton("user-plus", "Add people", () => add(again)) : null,
          iconButton("users", "Who is in it", () => people(again)),
          quiet,
          iconButton("log-out", t.kind === "direct" ? "Put it away" : "Leave", () =>
            confirmDialog(
              t.kind === "direct" ? "Put this conversation away?" : "Leave this conversation?",
              t.kind === "direct"
                ? "It comes back when you write to this person again."
                : "You hear nothing of it any more, and cannot read it.",
              t.kind === "direct" ? "Put it away" : "Leave",
              async () => {
                await del("/talks/" + id);
                remember("talk", "");
                location.hash = "talk";
              },
            ),
          ),
        ],
        {list: true},
      ),
      h("div", {class: "talk-main"}, messages, composer()),
    ],
  });
  messages.scrollTop = messages.scrollHeight;
  document.dispatchEvent(new Event("talked"));
}
