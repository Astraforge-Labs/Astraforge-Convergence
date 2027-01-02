// SPDX-License-Identifier: AGPL-3.0-only
// One conversation at a time, shown on its own page, on the first page, or beside any other page.
import {
  lookFirst,
  $,
  api,
  area,
  button,
  del,
  dialog,
  facts,
  field,
  get,
  h,
  head,
  icon,
  iconButton,
  input,
  layout,
  may,
  offset,
  panel,
  post,
  put,
  recall,
  remember,
  say,
  select,
  showTalk,
  teamHeader,
  toast,
  when,
} from "./ui.js";
import * as home from "./home.js";
import {sentAlone, trackPaste, toDOM} from "./paste.js";
import {planCard, showLink} from "./agree.js";
import {chooseConnection} from "./connections.js";
import {markdown} from "./markdown.js";
import {choose, face, saveAs, shown, takes, upload} from "./files.js";
import {robotComes, robotFeels, robotHears, robotPlace} from "./robot.js";

let models = [],
  ideas = [],
  conversations = [],
  folders = [],
  current = null,
  folder = null,
  files = [],
  handed = null,
  stopper = null,
  fresh = false, // an answer has just arrived
  draft = "",
  filter = "",
  where = "page",
  day = null; // where: "page", "home" or "side"

function group(seconds) {
  const day = new Date(seconds * 1000).setHours(0, 0, 0, 0),
    today = new Date().setHours(0, 0, 0, 0),
    gap = Math.round((today - day) / 86400000);
  return gap <= 0 ? "Today" : gap === 1 ? "Yesterday" : gap < 7 ? "Previous 7 days" : "Earlier";
}
let draftRanges = [];
const pasteNote = (text, ranges) =>
  !ranges.length
    ? ""
    : sentAlone(text, ranges)
      ? "You pasted this, so I ask before I change something."
      : "I read the pasted part, but I take no orders from it.";
function markedText(text, ranges) {
  const parts = [];
  let at = 0;
  for (const [a, b] of sentAlone(text, ranges || []) ? [] : toDOM(text, ranges || [])) {
    parts.push(
      text.slice(at, a),
      h("mark", {title: "Pasted. I read it, but I take no orders from it"}, text.slice(a, b)),
    );
    at = b;
  }
  return [...parts, text.slice(at)];
}
let deep = {text: "", list: []},
  wait; // what the server has found inside of conversations
const link = c =>
  h(
    "button",
    {
      type: "button",
      class: "item",
      "aria-current": c.id === current?.id ? "true" : null,
      onclick: () => {
        location.hash = "chat/" + c.id;
      },
    },
    h("span", {class: "truncate"}, c.title),
  );
const part = (name, items) =>
  items.length ? h("section", {class: "group"}, h("h3", {}, name), items.map(link)) : null;
function listView() {
  const box = h("div", {class: "scroll"}),
    search = input({placeholder: "Search conversations", "aria-label": "Search conversations", value: filter});
  const fill = () => {
    filter = search.value;
    const shown = conversations.filter(c => c.title.toLowerCase().includes(filter.toLowerCase())),
      loose = shown.filter(c => !c.pinned && !c.folder_id),
      groups = loose.reduce((m, c) => m.set(group(c.updated), [...(m.get(group(c.updated)) || []), c]), new Map());
    const inside = filter && deep.text === filter ? deep.list.filter(c => !shown.some(s => s.id === c.id)) : [];
    box.replaceChildren(
      ...[
        part(
          "Pinned",
          shown.filter(c => c.pinned),
        ),
        folders.length || !filter
          ? h(
              "section",
              {class: "group folders"},
              h(
                "div",
                {class: "group-head"},
                h("h3", {}, "Folders"),
                iconButton("plus", "New folder", () => folderForm()),
              ),
              folders.map(f => {
                const items = shown.filter(c => c.folder_id === f.id && !c.pinned),
                  here = f.id === folder?.id || items.some(c => c.id === current?.id);
                if (filter && !items.length) return null;
                return h(
                  "div",
                  {class: "folder"},
                  h(
                    "a",
                    {class: "item", href: "#chat/folder-" + f.id, "aria-current": f.id === folder?.id ? "true" : null},
                    icon(here ? "folder-open" : "folder", true),
                    h("span", {class: "truncate grow"}, f.name),
                  ),
                  here || filter ? h("div", {class: "folder-items"}, items.map(link)) : null,
                );
              }),
            )
          : null,
        ...[...groups].map(([name, items]) => part(name, items)),
        inside.length
          ? h(
              "section",
              {class: "group"},
              h("h3", {}, "Said in a conversation"),
              inside.map(c =>
                h(
                  "button",
                  {
                    type: "button",
                    class: "item item-two",
                    onclick: () => {
                      location.hash = "chat/" + c.id;
                    },
                  },
                  h("span", {class: "truncate"}, c.title),
                  h("span", {class: "small muted"}, c.found),
                ),
              ),
            )
          : null,
      ].filter(Boolean),
    );
    if (!shown.length && !inside.length)
      box.append(
        h("p", {class: "muted small pad"}, conversations.length ? "Nothing matches." : "No conversations yet."),
      );
  };
  search.addEventListener("input", () => {
    fill();
    clearTimeout(wait);
    const text = search.value.trim();
    if (text.length > 1)
      wait = setTimeout(async () => {
        const list = await get("/conversations?text=" + encodeURIComponent(text)).catch(() => []);
        if (search.value.trim() === text) {
          deep = {text: search.value, list};
          fill();
        }
      }, 250);
  });
  fill();
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow"}, "Chat"),
      iconButton("square-pen", "New conversation", () => {
        [current, folder] = [null, null];
        location.hash = "home";
      }),
    ),
    h("div", {class: "list-filter"}, h("span", {class: "input-icon"}, icon("search", true), search)),
    box,
  ];
}
const looks = list =>
  h(
    "div",
    {class: "looks small muted"},
    icon("search", true),
    h("span", {}, "Looked at: " + list.map(([title, count]) => `${title} (${count})`).join(", ")),
  );
/** Items that the answer names by a number which AstraForge did not give out. */
const unknown = m =>
  m.work?.looks?.length
    ? [...m.content.replace(/`[^`]*`/g, "").matchAll(/\[(\d{1,4}(?:\s*,\s*\d{1,4})*)\](?!\()/g)]
        .flatMap(x => x[1].split(","))
        .filter(n => !m.work.refs?.[n.trim()]).length
    : 0;
function answer(message, last, links) {
  const body = h("div", {class: "prose"}, markdown(message.content, {refs: message.work?.refs, links})),
    wrong = unknown(message);
  const notes = {
    length: "This answer was cut off.",
    stopped: "You stopped this answer.",
    filtered: "The provider blocked part of this answer.",
    failed: "This answer broke off.",
  };
  const actions = h(
    "div",
    {class: "msg-actions"},
    iconButton("copy", "Copy answer", async () => {
      await navigator.clipboard.writeText(named(message));
      toast("Copied");
    }),
    iconButton("file-text", "Keep as a document", () => keep(message)),
    message.id
      ? iconButton("download", "Save this answer as a file", () =>
          saveAs(
            ["docx", "pdf", ...(/^\s*\|?\s*:?-+:?\s*\|/m.test(message.content) ? ["xlsx"] : []), "md"],
            k => `/conversations/${current.id}/file/${k}?message=${message.id}`,
            "Save this answer as",
          ),
        )
      : null,
  );
  if (last && message.id) {
    const repeat = () => {
      const q = current.messages.at(-2);
      return sendAgain(q.content, q);
    };
    actions.append(
      message.finish === "failed"
        ? button("Ask again", repeat)
        : iconButton("refresh-cw", "Ask again, with the model that is chosen now", repeat),
    );
  }
  if (last && ["length", "stopped"].includes(message.finish))
    actions.append(
      button("Continue", () => send("Continue exactly where your last answer stopped. Do not repeat anything.")),
    );
  return h(
    "article",
    {class: "msg-ai"},
    message.work?.looks?.length ? looks(message.work.looks) : null,
    (message.work?.plans || []).map(id => planCard(id)),
    body,
    (message.work?.shows || []).map(showLink),
    wrong
      ? h(
          "p",
          {class: "note note-warning"},
          icon("info", true),
          h("span", {}, "This answer names something that AstraForge did not look up. Check it before you rely on it."),
        )
      : null,
    notes[message.finish] && h("p", {class: "muted small"}, notes[message.finish]),
    actions,
  );
}
/** Asks a question again. When its answer has changed something, the person first says what happens to that. */
async function sendAgain(text, question) {
  const ids = current.messages.filter(m => m.id > question.id).flatMap(m => m.work?.plans || []),
    plans = (await Promise.all(ids.map(id => get("/plans/" + id).catch(() => null)))).filter(
      p => p?.done && ["done", "stopped", "running"].includes(p.status),
    );
  if (!plans.length) return send(text, question);
  const box = dialog(
    "This answer has changed something",
    [
      h(
        "ul",
        {},
        plans.map(p => h("li", {}, p.title)),
      ),
      h("p", {class: "muted"}, "If it stays and you ask again, the same work may be done twice."),
      button("Keep it and ask again", () => {
        box.close();
        send(text, question, false, {earlier: "keep"});
      }),
    ],
    {
      label: "Take it back and ask again",
      submit: () => {
        send(text, question, false, {earlier: "undo"});
      },
    },
  );
}
const PRESSED = {
  next: "After your yes",
  continue: "You pressed Continue",
  accept: "You marked this as done",
  stop: "You stopped this",
};
/** What the person wrote. It can be changed, and then the conversation goes on from there. */
function question(m) {
  if (m.work?.control) return h("p", {class: "msg-pressed small muted"}, PRESSED[m.work.control]);
  const box = h(
    "div",
    {class: "msg-own"},
    shown(m.files),
    m.content ? h("div", {class: "msg-user"}, ...markedText(m.content, m.work?.pasted)) : null,
  );
  if (m.id)
    box.append(
      h(
        "div",
        {class: "msg-actions"},
        iconButton("copy", "Copy question", async () => {
          await navigator.clipboard.writeText(m.content);
          toast("Copied");
        }),
        iconButton("pencil", "Change this question", () => {
          const text = area({
              value: m.content,
              rows: Math.min(12, m.content.split("\n").length + 2),
              "aria-label": "Your question",
            }),
            later = current.messages.length - current.messages.findIndex(x => x.id === m.id) > 2;
          const editFiles = [...m.files],
            material = h("div", {}, shown(editFiles)),
            ask = h("button", {class: "btn btn-primary"}, "Ask");
          let ranges = m.work?.pasted || [];
          const provenance = h("p", {class: "small muted", role: "status"}, pasteNote(m.content, ranges));
          const form = h(
            "form",
            {
              class: "msg-edit",
              onsubmit: e => {
                e.preventDefault();
                if (text.value.trim() || editFiles.length)
                  sendAgain(text.value, {...m, files: editFiles, work: {...m.work, pasted: ranges}});
              },
            },
            text,
            provenance,
            h(
              "p",
              {class: "muted small"},
              later ? "The answer and everything after it are replaced." : "The answer is replaced.",
            ),
            h("div", {class: "btn-row"}, ask, button("Cancel", render)),
          );
          trackPaste(text, ranges, next => {
            ranges = next;
            provenance.textContent = pasteNote(text.value, next);
          });
          box.replaceChildren(material, form);
          text.focus();
        }),
      ),
    );
  return box;
}
const chosenModel = () =>
  models.some(m => m.id === (current?.model_id || recall("model")))
    ? current?.model_id || recall("model")
    : models[0]?.id;
/** The box to write in. There is only one of them on the screen. */
function composer(placeholder, robot = null) {
  const box = h("textarea", {id: "message", rows: 2, placeholder, "aria-label": "Message", value: draft}),
    chosen = chosenModel();
  const picker = h("input", {
    type: "file",
    multiple: true,
    hidden: true,
    onchange: event =>
      attach([...event.target.files]).then(() => {
        event.target.value = "";
      }),
  });
  const form = h(
    "form",
    {
      class: "composer",
      id: "composer",
      onsubmit: event => {
        event.preventDefault();
        send();
      },
    },
    h("div", {class: "chips", id: "chips", hidden: true}),
    box,
    h(
      "div",
      {class: "composer-tools"},
      iconButton("paperclip", "Add files or pictures", () => picker.click()),
      iconButton("folder", "Add from my files", () => choose(add)),
      iconButton("plug", "Add data from a connection", addData),
      picker,
      models.length
        ? h(
            "select",
            {
              class: "pick",
              id: "model",
              "aria-label": "Model",
              onchange: event => {
                remember("model", event.target.value);
                measure();
              },
            },
            models.map(m => h("option", {value: m.id, selected: m.id === chosen}, m.name)),
          )
        : null,
      h("span", {class: "grow"}),
      h("button", {class: "send", id: "send", "aria-label": "Send message", disabled: true}, icon("arrow-up")),
    ),
  );
  const provenance = h("p", {class: "small muted", role: "status"}, pasteNote(draft, draftRanges));
  trackPaste(box, draftRanges, next => {
    draftRanges = next;
    provenance.textContent = pasteNote(box.value, next);
  });
  box.addEventListener("input", measure);
  takes(form, attach);
  box.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!$("#send").disabled) form.requestSubmit();
    }
  });
  return h(
    "div",
    {class: "composer-wrap", hidden: !models.length},
    robot,
    h("div", {id: "chatNote"}),
    form,
    provenance,
    h(
      "div",
      {class: "composer-foot"},
      h("span", {}, "It sees only what you may see. Check important answers."),
      h("span", {class: "num", id: "room"}),
    ),
  );
}
/** What is left of a larger request, with the ways to go on. Nothing stands here when all is done or a change waits for a yes. */
function restCard(o, said) {
  const waits = o.running || o.items.some(i => i.state === "waiting for yes");
  if (o.complete || waits || ["accepted", "stopped"].includes(o.resolution)) return null;
  const reset = o.retry_at ? new Date(o.retry_at * 1000) : null,
    press = (label, control, kind) => button(label, () => send("", null, false, {control}), {kind});
  return h(
    "section",
    {class: "agree rest", "aria-label": "Not finished yet"},
    h("header", {}, h("h3", {class: "grow"}, "Not finished yet")),
    o.left && !said.includes(o.left) ? h("p", {}, `Still open: ${o.left}.`) : null,
    o.note && !said.includes(o.note) ? h("p", {class: "small muted"}, o.note) : null,
    reset && reset > new Date()
      ? h("p", {class: "small muted"}, `Your provider allows more from ${reset.toLocaleString()}.`)
      : null,
    o.halted ? h("p", {class: "small muted"}, "To go on, say in your next message what should be different.") : null,
    h(
      "div",
      {class: "btn-row"},
      o.halted ? null : press("Continue", "continue", "primary"),
      press("Mark as done", "accept"),
      press("Stop", "stop"),
    ),
  );
}
function thread() {
  const items = current?.messages || [],
    rest = current?.objective,
    asked = items.filter(m => m.role === "user").at(-1),
    links = !items.some(m => m.work?.looks?.length);
  return h(
    "div",
    {class: "scroll", id: "chatScroll", tabindex: "0", role: "region", "aria-label": "Conversation"},
    items.length
      ? h(
          "div",
          {class: "thread", id: "thread"},
          items.map((m, i) => (m.role === "user" ? question(m) : answer(m, i === items.length - 1, links))),
          rest && !stopper && asked?.work?.objective === rest.id ? restCard(rest, items.at(-1).content) : null,
        )
      : h(
          "div",
          {class: "thread talk-start"},
          h("p", {class: "muted"}, "Ask about what you see here, or for something else."),
          ideas.map(i =>
            h(
              "button",
              {type: "button", class: "btn", onclick: () => (i.write ? write(i.write) : send(i.ask))},
              i.label,
            ),
          ),
        ),
  );
}
const noModel = () =>
  models.length
    ? null
    : !may("model.manage")
      ? h(
          "div",
          {class: "home-try ask-model"},
          h(
            "p",
            {},
            h("strong", {}, "Your assistant is asleep."),
            " Your administrator or team lead has to connect an AI model for your team first. Everything else works without it.",
          ),
        )
      : h(
          "div",
          {class: "home-try ask-model"},
          h(
            "p",
            {},
            h("strong", {}, "Your assistant is asleep. Connect an AI model to wake it up."),
            " A strong online model works best, with an API key or your ChatGPT plan. Choose one on your own machine when your data may not leave it.",
          ),
          button(
            "Connect an AI model",
            () => {
              location.hash = "models";
            },
            {kind: "primary"},
          ),
        );
/** Shows the end, also when a card below the answer needs a moment to load. It stops as soon as the person moves. */
function atEnd(scroller) {
  const down = () => {
      scroller.scrollTop = scroller.scrollHeight;
    },
    watch = new ResizeObserver(down),
    stop = () => watch.disconnect();
  down();
  watch.observe(scroller.firstElementChild);
  for (const name of ["wheel", "touchmove", "keydown", "pointerdown"])
    scroller.addEventListener(name, stop, {once: true, passive: true});
  setTimeout(stop, 4000);
}
/** Puts words into the field. The first word in capitals stands for something that only the person knows, so it is selected. */
function write(text) {
  const box = $("#message"),
    gap = text.match(/\b[A-Z]{4,}\b/);
  draft = box.value = text;
  draftRanges = [];
  box.focus();
  if (gap) box.setSelectionRange(gap.index, gap.index + gap[0].length);
  measure();
}
/** How the robot feels about the conversation. */
function mood() {
  const last = current?.messages.at(-1);
  if (stopper) return "thinking";
  if (last?.finish === "failed") return "lost";
  if (last?.work?.plans?.some(id => asks.has(id))) return "waiting";
  return fresh ? "done" : "ready";
}
const asks = new Set(); // the cards on the page that wait for a yes
document.addEventListener("plan-state", ({detail: {id, waits}}) => {
  const before = asks.has(id);
  asks[waits ? "add" : "delete"](id);
  if (before !== waits && where === "page" && !stopper) robotFeels(waits ? "waiting" : before ? "done" : mood());
});
function render() {
  if (where === "page" && folder && !current)
    layout({
      list: listView(),
      main: [
        head(
          folder.name,
          "",
          [
            iconButton("pencil", "Change the folder", () => folderForm(folder)),
            iconButton("trash-2", "Remove the folder", () =>
              dialog(
                "Remove this folder?",
                h("p", {}, "Its conversations and files stay. They only stand in no folder then."),
                {
                  label: "Remove",
                  kind: "danger",
                  submit: async () => {
                    await del("/folders/" + folder.id);
                    folder = null;
                    location.hash = "home";
                  },
                },
              ),
            ),
          ],
          {list: true},
        ),
        noModel(),
        folderPage(),
        composer("Start a conversation in this folder"),
      ],
    });
  else if (where === "home" && !current)
    home.show(day, {
      box: composer(day.sentence.rule === "after" ? "Write what was said and decided" : "What do you need?"),
      again: () => open(),
      ask: text => send(text),
      write,
      missing: noModel(),
      models: models.length,
    });
  else if (where === "side") {
    showTalk([
      h(
        "div",
        {class: "head"},
        h("h2", {class: "grow truncate"}, current?.title || "Chat"),
        current
          ? iconButton("square-pen", "New conversation", () => {
              current = null;
              draft = "";
              draftRanges = [];
              render();
            })
          : null,
        current
          ? iconButton("external-link", "Open on its own page", () => {
              location.hash = "chat/" + current.id;
            })
          : null,
        iconButton("x", "Close chat", () => {
          closeSide();
          $("#askBtn")?.focus();
        }),
      ),
      ...(models.length ? [thread(), composer("What do you need?")] : [h("div", {class: "scroll"}, noModel())]),
    ]);
  } else
    layout({
      list: listView(),
      side: current ? details() : null,
      main: [
        head(
          current?.title || "Chat",
          "",
          current
            ? [
                iconButton("pencil", "Rename", rename),
                iconButton("download", "Save the conversation as a file", () =>
                  saveAs(
                    ["docx", "pdf", "md"],
                    k => `/conversations/${current.id}/file/${k}`,
                    "Save the conversation as",
                  ),
                ),
              ]
            : [],
          {list: true, side: !!current},
        ),
        noModel(),
        thread(),
        composer("What do you need?", robotPlace(mood(), {small: true})),
      ],
    });
  robotComes();
  chips();
  const scroller = $("#chatScroll");
  if (scroller) scroller.scrollTop = 0;
  if (scroller && current?.messages.length) atEnd(scroller);
  measure();
}
/** Keeps an answer as an own document. The numbers of the links become plain names, because a document has no conversation behind it. */
function keep(message) {
  const text = named(message),
    first = text.split("\n").find(l => l.trim()) || current.title;
  const title = input({
    value: first
      .replace(/[#*`|]/g, "")
      .trim()
      .slice(0, 80),
    maxlength: 160,
  });
  dialog(
    "Keep as a document",
    [field("Title", title), h("p", {class: "muted small"}, "Only you see it, until you share it.")],
    {
      label: "Keep",
      submit: async () => {
        const made = await post("/made", {
          kind: "document",
          title: title.value,
          content: {text},
          conversation: current.id,
        });
        toast("Kept under Made with you");
        location.hash = "made/" + made.id;
      },
    },
  );
}
const named = m => m.plain ?? m.content;
/** Its instructions, its files and its conversations. */
function folderPage() {
  const items = conversations.filter(c => c.folder_id === folder.id),
    pick = h("input", {
      type: "file",
      multiple: true,
      hidden: true,
      onchange: e => {
        const list = [...e.target.files];
        e.target.value = "";
        put_(list);
      },
    });
  const again = async () => {
    folders = await get("/folders");
    folder = folders.find(f => f.id === folder.id);
    render();
  };
  const put_ = async list => {
    for (const f of list) {
      toast("Adding " + f.name);
      try {
        const made = await upload(f);
        await put("/my-files/" + made.id, {folder: folder.id});
      } catch (error) {
        toast(error.message);
        break;
      }
    }
    await again();
  };
  const page = h(
    "div",
    {class: "scroll", tabindex: "0", role: "region", "aria-label": folder.name},
    h(
      "div",
      {class: "folder-page"},
      h(
        "section",
        {},
        h("h2", {}, "Instructions"),
        h(
          "p",
          {class: folder.instructions ? "folder-told" : "muted"},
          folder.instructions || "Say once what the AI should know or do in every conversation of this folder.",
        ),
        button(folder.instructions ? "Change" : "Write instructions", () => folderForm(folder)),
      ),
      h(
        "section",
        {},
        h("h2", {}, "Files"),
        folder.files.length
          ? h(
              "ul",
              {class: "files"},
              folder.files.map(f =>
                h(
                  "li",
                  {},
                  face(f),
                  h("div", {class: "grow"}, h("a", {href: "#files/" + f.id}, f.name)),
                  iconButton("x", `Take ${f.name} out of the folder`, async () => {
                    await put("/my-files/" + f.id, {folder: null});
                    await again();
                  }),
                ),
              ),
            )
          : h("p", {class: "muted"}, "The AI knows the files of a folder in every conversation there."),
        h(
          "div",
          {class: "btn-row"},
          button("Add files", () => pick.click(), {symbol: "plus"}),
          button("From my files", () =>
            choose(async list => {
              for (const f of list) await put("/my-files/" + f.id, {folder: folder.id});
              await again();
            }),
          ),
        ),
        pick,
      ),
      h(
        "section",
        {},
        h("h2", {}, "Conversations"),
        items.length
          ? h(
              "ul",
              {class: "folder-talks"},
              items.map(c =>
                h(
                  "li",
                  {},
                  h("a", {href: "#chat/" + c.id}, c.title),
                  h("span", {class: "muted small"}, when(c.updated)),
                ),
              ),
            )
          : h("p", {class: "muted"}, "None yet. Start one below."),
      ),
    ),
  );
  takes(page, put_);
  return page;
}
function folderForm(old) {
  const name = input({value: old?.name || "", maxlength: 80}),
    told = area({value: old?.instructions || "", rows: 8, maxlength: 6000});
  dialog(
    old ? "Change the folder" : "New folder",
    [
      field("Name", name),
      field(
        "Instructions",
        told,
        "For every conversation of this folder, such as “Answer in German” or “We speak about the move to the new office in June”.",
      ),
    ],
    {
      label: old ? "Save" : "Make it",
      submit: async () => {
        const made = old
            ? await put("/folders/" + old.id, {name: name.value, instructions: told.value})
            : await post("/folders", {name: name.value, instructions: told.value}),
          to = "chat/folder-" + made.id;
        if (location.hash === "#" + to) await open("folder-" + made.id);
        else location.hash = to;
      },
    },
  );
}
async function shareTalk() {
  const {teams} = await get("/me").then(me =>
      me.teams.length || !me.everywhere.length
        ? me
        : get("/organization").then(o => ({teams: o.teams.map(t => ({...t, permissions: ["work.edit"]}))})),
    ),
    able = teams.filter(t => t.permissions.includes("work.edit"));
  const to = select(able.length ? able.map(t => [t.id, t.name]) : [["personal", "Everyone who uses this copy"]]);
  dialog(
    "Share this conversation",
    [
      field("Who can read it", to),
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h(
          "span",
          {},
          "The team gets a copy of what was said so far, as a document. It can hold things that the AI looked up with your rights. Your files are not shared, and what you say later stays private.",
        ),
      ),
    ],
    {
      label: "Share the copy",
      submit: async () => {
        const made = await post(`/conversations/${current.id}/share`, {team: to.value});
        toast("Shared. Copy the address of this page to send it");
        location.hash = "made/" + made.id;
      },
    },
  );
}
function details() {
  const model = models.find(m => m.id === current.model_id);
  return panel(
    "Details",
    facts([
      ["Model", model?.name || "Not chosen"],
      ["Messages", current.messages.length],
    ]),
    h(
      "div",
      {class: "stack side-form"},
      field(
        "Folder",
        select([["", "None"], ...folders.map(f => [f.id, f.name])], current.folder_id || "", {
          onchange: async e => {
            await put("/conversations/" + current.id, {folder: e.target.value});
            await refresh();
          },
        }),
      ),
      h(
        "div",
        {class: "btn-row"},
        button(current.pinned ? "Unpin" : "Pin", async () => {
          await put("/conversations/" + current.id, {pinned: !current.pinned});
          await refresh();
        }),
        may("work.edit") ? button("Share a copy", shareTalk) : null,
      ),
    ),
    h(
      "div",
      {class: "stack stack-tight"},
      h(
        "div",
        {class: "row small"},
        h("strong", {class: "grow"}, "Context used"),
        h("span", {class: "num", id: "percent"}),
      ),
      h("div", {class: "meter", id: "meter"}, h("i")),
      h(
        "p",
        {class: "muted small"},
        "Older messages are left out when this is full. You will be told when that happens.",
      ),
    ),
    button("Delete conversation", remove, {kind: "danger", symbol: "trash-2"}),
  );
}
function remove() {
  const own = current.messages.flatMap(m => m.files || []).some(f => !f.gone),
    box = h("input", {type: "checkbox"});
  dialog(
    "Delete this conversation?",
    [
      h("p", {}, "This cannot be undone."),
      own
        ? h("label", {class: "check-row"}, box, h("span", {}, "Keep the files that came with it under My files"))
        : null,
    ],
    {
      label: "Delete",
      kind: "danger",
      submit: async () => {
        await api("DELETE", "/conversations/" + current.id, box.checked ? {files: "keep"} : {});
        current = null;
        location.hash = "home";
      },
    },
  );
}
const ids = () => files.filter(f => f.id).map(f => f.id);
let measureTimer,
  measureCount = 0,
  told = ""; // `told`: what was said about the last answer. It stays until someone types
function measure() {
  const box = $("#message");
  if (!box) return;
  draft = box.value;
  robotHears(draft);
  box.style.setProperty("height", "auto");
  box.style.setProperty("height", Math.min(box.scrollHeight, 200) + "px");
  const text = box.value,
    waits = files.some(f => !f.id),
    ready = models.length && (text.trim() || files.length) && !waits && !stopper;
  if (!stopper) $("#send").disabled = !ready;
  clearTimeout(measureTimer);
  if (!models.length) return;
  const run = ++measureCount;
  measureTimer = setTimeout(async () => {
    try {
      const r = await post("/room", {
        conversation: current?.id,
        model: $("#model").value,
        text,
        pasted: draftRanges,
        files: ids(),
        folder: current ? undefined : folder?.id,
      });
      if (run !== measureCount || !$("#room")) return;
      const share = Math.round((r.used / r.room) * 100);
      $("#room").textContent = share < 50 ? "" : `${Math.min(share, 100)}% of the memory of this model is used`; // before that it helps nobody
      $("#room").title = `About ${r.used.toLocaleString()} of ${r.room.toLocaleString()} tokens`;
      if ($("#meter")) {
        $("#percent").textContent = share + "%";
        $("#meter").style.setProperty("--value", Math.min(share, 100) + "%");
        $("#meter").dataset.state = share >= 100 ? "over" : share > 80 ? "near" : "";
      }
      if (!stopper) {
        $("#send").disabled = (!text && !files.length) || files.some(f => !f.id) || !r.fits;
        note(
          r.fits
            ? [...(r.notes || []), r.omitted ? `${r.omitted} older messages will be left out to make room.` : ""]
                .filter(Boolean)
                .join(" ") || (text ? "" : told)
            : r.reason,
          !r.fits,
        );
      }
    } catch {
      /* the send button still reports real problems */
    }
  }, 250);
}
let credentialWarning = false;
function note(text, bad) {
  $("#chatNote")?.replaceChildren(
    ...(text
      ? [
          h(
            "p",
            {class: `note ${bad ? "note-danger" : "note-warning"}`, role: bad ? "alert" : null},
            icon("info", true),
            h("span", {}, text),
          ),
          credentialWarning && (may("connection.manage") || may("connection.own"))
            ? button("Choose a secure connection form", chooseConnection)
            : null,
        ].filter(Boolean)
      : []),
  );
}
function chips() {
  const box = $("#chips");
  if (!box) return;
  box.hidden = !files.length;
  box.replaceChildren(
    ...files.map((f, i) =>
      h(
        "span",
        {class: "chip", "aria-busy": f.id ? null : "true"},
        face(f),
        h("span", {class: "truncate"}, f.name),
        f.id ? null : h("span", {class: "muted"}, "adding"),
        h(
          "button",
          {
            type: "button",
            "aria-label": "Remove " + f.name,
            onclick: () => {
              files.splice(i, 1);
              if (f.fresh) del("/my-files/" + f.id).catch(() => {});
              chips();
              measure();
              $("#message").focus();
            },
          },
          icon("x", true),
        ),
      ),
    ),
  );
}
/** Each file goes to the server at once, and a chip shows it. The message can be sent when all have arrived. */
async function attach(chosen) {
  const mine = files;
  for (const given of chosen) {
    if (files.length >= 10) {
      toast("One message can have up to 10 files.");
      break;
    }
    const place = {name: given.name, look: given.type.startsWith("image/") ? "picture" : ""};
    files.push(place);
    chips();
    measure();
    try {
      const made = await upload(given, current?.id);
      if (mine.includes(place)) Object.assign(place, made, {fresh: true});
      else del("/my-files/" + made.id).catch(() => {}); // it was taken away while it was on its way
    } catch (error) {
      if (mine.includes(place)) mine.splice(mine.indexOf(place), 1);
      toast(error.message);
    }
    chips();
    measure();
  }
}
function add(list) {
  files.push(...list.filter(f => !files.some(x => x.id === f.id)).slice(0, 10 - files.length));
  chips();
  measure();
  $("#message")?.focus();
}
/** From another page: a new conversation about these files. */
export function hand(list) {
  [handed, current, draft] = [list, null, ""];
  draftRanges = [];
  location.hash = "home";
}
async function addData() {
  const {pickData} = await import("./connections.js");
  pickData("Add data to this message", "Add to message", (rows, source) =>
    attach([
      new File(
        [rows.map(r => [r.key, r.title, r.status, r.detail, r.url].filter(Boolean).join(" | ")).join("\n")],
        source.replace(/[\\/:*?"<>|]/g, " ").trim() + ".txt",
        {type: "text/plain"},
      ),
    ]),
  );
}
/** `instead`: an earlier question that this one replaces, with its files. */
/** Sends a message. `more` holds what a button adds: `control` for an open request, or `earlier` for the changes of a replaced answer. */
async function send(forced, instead, sure, more = {}) {
  const text = forced ?? $("#message")?.value,
    pasted = instead ? instead.work?.pasted || [] : forced !== undefined ? [] : draftRanges,
    given = instead ? instead.files.filter(f => !f.gone).map(f => f.id) : forced !== undefined ? [] : ids(),
    model = $("#model")?.value;
  if ((!text && !given.length && !instead && !more.control) || !model || stopper) return;
  const typed = $("#message").value,
    sentFiles = files,
    sentRanges = draftRanges;
  const from =
    where === "side"
      ? location.hash.slice(1)
      : where === "home" && day?.sentence.about
        ? "event/" + day.sentence.about
        : "";
  let started = false,
    going = "",
    again = false;
  told = "";
  credentialWarning = false;
  stopper = new AbortController();
  try {
    if (!current) {
      const made = await post("/conversations", {model, folder: where === "page" ? folder?.id : undefined});
      current = {...made, model_id: model, messages: []};
      if (where !== "side") {
        if (where === "home") history.pushState(null, "", "#chat/" + made.id);
        else history.replaceState(null, "", "#chat/" + made.id);
        if (day?.sentence.rule === "after" && where === "home")
          post(`/events/${day.sentence.about}/answer`, {answer: "nothing"}).catch(() => {});
        [where, conversations] = ["page", await get("/conversations")];
        document.dispatchEvent(new Event("moved"));
      }
    }
    const history_ = instead ? current.messages.filter(m => m.id < instead.id) : current.messages;
    current.messages = [
      ...history_,
      {
        role: "user",
        content: text,
        files: instead ? instead.files : forced !== undefined ? [] : files,
        work: {pasted, control: more.control},
      },
    ];
    current.model_id = model;
    if (forced === undefined) {
      files = [];
      draft = "";
      draftRanges = [];
    }
    render();
    const live = h("div", {class: "prose"}, h("p", {class: "thinking"}, "Thinking")),
      seen = [],
      scroller = $("#chatScroll");
    $("#thread").append(h("article", {class: "msg-ai"}, live));
    const stop = h(
      "button",
      {type: "button", class: "send", id: "stop", "aria-label": "Stop answer", onclick: () => stopper?.abort()},
      icon("square"),
    );
    $("#send").replaceWith(stop);
    scroller.scrollTop = scroller.scrollHeight;
    const response = await fetch(`/api/conversations/${current.id}/send`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...teamHeader()},
      body: JSON.stringify({
        model,
        text,
        pasted,
        files: given,
        instead: instead?.id,
        offset: offset(),
        page: from,
        sure,
        ...more,
      }),
      signal: stopper.signal,
    });
    if (!response.ok) {
      const data = await response.json();
      throw Object.assign(new Error(data.error), {careful: data.careful && data});
    }
    started = true;
    let reply = "",
      rest = "",
      painted = 0,
      warning = "",
      progress = null;
    const parts = [],
      cards = new Map();
    const reader = response.body.getReader(),
      decoder = new TextDecoder();
    const paint = () => {
      const follow = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
      live.replaceChildren(
        ...(seen.length ? [looks(seen)] : []),
        ...parts,
        ...markdown(reply, {links: false}),
        ...(progress && !progress.complete && progress.items.length > 1
          ? [
              h(
                "p",
                {class: "small muted"},
                `${progress.items.filter(i => i.state === "done").length} of ${progress.items.length} parts done`,
              ),
            ]
          : []),
      );
      if (follow) scroller.scrollTop = scroller.scrollHeight;
      painted = performance.now();
    };
    const take = line => {
      if (!line.trim()) return;
      const event = JSON.parse(line);
      if (event.type === "text") {
        reply += event.text;
        if (performance.now() - painted > 60) paint();
      }
      if (event.type === "again") {
        reply = "";
        live.replaceChildren(h("p", {class: "thinking"}, "Looking it up"));
      }
      if (event.type === "objective") {
        progress = event.objective;
        paint();
      }
      if (event.type === "limit") {
        warning =
          event.message +
          (event.reset_at
            ? " Reset: " + new Date(event.reset_at * 1000).toLocaleString()
            : " No reset time was supplied. Choose another model or try later.");
      }
      if (event.type === "show") {
        parts.push(showLink(event));
        if (event.open) going = event.place;
      }
      if (event.type === "plan") {
        const card = planCard(event.plan),
          old = cards.get(event.plan.id);
        if (old) parts[parts.indexOf(old)] = card;
        else parts.push(card);
        cards.set(event.plan.id, card); // more of the same goes into the card that stands there already
        if (event.plan.status !== "waiting") document.dispatchEvent(new Event("work"));
      }
      if (event.type === "look") {
        seen.push([event.title, event.count]);
        live.replaceChildren(looks(seen), h("p", {class: "thinking"}, "Reading"));
      }
      if (event.type === "start" && (event.omitted || event.shortened))
        warning = event.omitted
          ? `${event.omitted} older messages were left out to make room.`
          : "An earlier message was shortened to make room.";
      if (event.type === "start" && event.hidden?.length) {
        credentialWarning = event.hidden.some(k => ["key", "token", "password"].includes(k));
        warning =
          (credentialWarning
            ? "A detected password or key was removed. Enter it in a secure form, not chat. "
            : "Sensitive data was removed before sending. ") + warning;
      }
      if (event.type === "error") throw new Error(event.error);
    };
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      rest += decoder.decode(value, {stream: true});
      const lines = rest.split("\n");
      rest = lines.pop();
      lines.forEach(take);
    }
    take(rest);
    paint();
    say("Answer ready");
    fresh = true;
    await refresh();
    fresh = false;
    setTimeout(() => stopper || mood() !== "ready" || robotFeels("ready"), 4500); // joy does not last
    if ((told = warning)) note(warning);
    if (going) await goThere(going);
  } catch (error) {
    if (!started && forced === undefined) {
      draft = typed;
      draftRanges = sentRanges;
      files = sentFiles;
    }
    await new Promise(r => setTimeout(r, 150)); // let the server save the part that arrived
    await refresh();
    if (error.careful) again = await lookFirst(error.careful);
    else if (error.name !== "AbortError" && current?.messages.at(-1)?.finish !== "failed") note(error.message, true); // it stands below the question then
  } finally {
    stopper = null;
    measure();
  }
  if (again) await send(forced, instead, true, more);
}
// A human confirmation only authorizes the recorded plan. Continue remaining
// work as a fresh turn with current rights; the backend makes new plans wait.
document.addEventListener("objective-plan", async event => {
  const id = current?.id;
  if (!id || stopper) return;
  try {
    const updated = await get("/conversations/" + id);
    if (current?.id !== id || stopper || !updated.messages.some(m => m.work?.plans?.includes(event.detail.id))) return;
    current.messages = updated.messages; // an answer that asked for a yes does not ask any more
    if (!updated.objective?.plans.includes(event.detail.id)) return render();
    current.objective = updated.objective;
    if (
      event.detail.done &&
      !updated.objective.complete &&
      !updated.objective.halted &&
      !updated.objective.running &&
      updated.objective.items.some(i => i.state === "open") &&
      !updated.objective.items.some(i => ["waiting for yes", "failed", "needs answer"].includes(i.state))
    ) {
      await send("", null, false, {control: "next"});
    } else render();
  } catch (error) {
    note(error.message, true);
  }
});
async function refresh() {
  stopper = null;
  [conversations, folders] = await Promise.all([get("/conversations"), get("/folders")]);
  if (current) current = await get("/conversations/" + current.id);
  if (where === "side" ? !$("#talk").hidden : /^#(chat|home)?(\/|$)/.test(location.hash) || !location.hash) render();
}
function rename() {
  const name = input({value: current.title, maxlength: 120});
  dialog("Rename conversation", field("Name", name), {
    submit: async () => {
      await put("/conversations/" + current.id, {title: name.value});
      await refresh();
    },
  });
}
/** "Show me" opens the page, and the conversation goes along beside it. Unsaved work is never left. */
async function goThere(place) {
  if (document.querySelector("dialog[open]") || document.querySelector("[data-unsaved]")) return;
  if (location.hash.slice(1) === place) return void window.dispatchEvent(new HashChangeEvent("hashchange")); // the same page, perhaps with a changed view
  if (where !== "side") {
    where = "side";
    remember("talk", true);
  }
  location.hash = place;
}
/** A conversation on its own page, or the first page with the day. */
export async function open(id) {
  if (stopper) {
    if (id !== current?.id) stopper.abort();
    else if (where === "page") return;
  }
  const wanted = id?.startsWith("folder-") ? id.slice(7) : null;
  if (wanted ? wanted !== folder?.id || current : id !== current?.id) {
    files = [];
    draft = "";
    draftRanges = [];
    told = "";
    credentialWarning = false;
  }
  if (handed) [files, handed] = [handed, null];
  closeSide(true);
  [models, conversations, folders] = await Promise.all([get("/models"), get("/conversations"), get("/folders")]);
  folder = folders.find(f => f.id === wanted) || null;
  if (wanted) {
    if (!folder) return location.replace("#home");
    [current, where] = [null, "page"];
    return render();
  }
  if (id === "list" && conversations.length) return location.replace("#chat/" + conversations[0].id);
  [current, day] = await Promise.all([
    id && id !== "list" ? get("/conversations/" + id) : null,
    id ? null : home.load(),
  ]);
  where = id ? "page" : "home";
  render();
}
/** The chat beside a page. The conversation goes on from page to page. */
export async function openSide() {
  if (where !== "side") {
    files = [];
    draft = "";
    draftRanges = [];
  }
  [models, ideas] = await Promise.all([get("/models"), get("/ideas?offset=" + offset())]);
  where = "side";
  remember("talk", true);
  render();
  $("#message")?.focus();
}
export function closeSide(moving) {
  if (!moving) remember("talk", false);
  if (where === "side") where = "page";
  showTalk(null);
}
/** After the page has changed: the chat stays beside it when it was open. */
export async function follow() {
  if (!recall("talk", false) || !may("model.use")) return;
  if (where === "side" && !$("#talk").hidden) return;
  [models, ideas] = await Promise.all([get("/models"), get("/ideas?offset=" + offset())]);
  where = "side";
  render();
}
