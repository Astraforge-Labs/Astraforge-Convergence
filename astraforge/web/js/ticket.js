// SPDX-License-Identifier: AGPL-3.0-only
// The page of one ticket: comments, files, linked work and history.
import {
  area,
  button,
  confirmDialog,
  del,
  dialog,
  get,
  h,
  hasModule,
  icon,
  iconButton,
  input,
  link,
  may,
  post,
  put,
  say,
  tabs,
  talkAbout,
  toast,
  when,
} from "./ui.js";
import {closedButton, lock} from "./closed.js";
import {size} from "./files.js";
import {markdown} from "./markdown.js";

export const WORK = {
  branch: ["git-branch", "Branch"],
  commit: ["git-commit-horizontal", "Commit"],
  comparison: ["git-compare", "Comparison"],
  pull: ["git-pull-request", "Pull request"],
  run: ["workflow", "Pipeline"],
  test: ["list-checks", "Tests"],
  scan: ["shield-check", "Scan"],
  report: ["file-text", "Report"],
  deployment: ["rocket", "Release"],
  review: ["git-compare", "Change review"],
};
const GOOD = /^(success|passed|done|complete|merged|0 findings)/i,
  BAD = /^(fail|error|cancel|rejected|[1-9]\d* findings)/i;
export const tone = status => (GOOD.test(status) ? "tag tag-success" : BAD.test(status) ? "tag tag-danger" : "tag");
const words = value =>
  value === null || value === undefined || value === ""
    ? "empty"
    : Array.isArray(value)
      ? value.join(", ")
      : String(value);
let part = "comments";

/** Offers names after an @. */
function mentions(box, people) {
  const list = h("div", {class: "mentions", role: "listbox", id: "mentions", "aria-label": "People", hidden: true});
  let at = 0,
    found = [];
  const typed = () => box.value.slice(0, box.selectionStart).match(/(?:^|\s)@([^@\n]{0,40})$/);
  const pick = person => {
    const start = box.selectionStart - typed()[1].length;
    box.setRangeText(person.name + " ", start, box.selectionStart, "end");
    show();
    box.focus();
  };
  const show = () => {
    const now = typed();
    found = now
      ? people
          .filter(
            p =>
              p.name.toLowerCase().includes(now[1].toLowerCase()) &&
              p.name.toLowerCase() !== now[1].trim().toLowerCase(),
          )
          .slice(0, 6)
      : [];
    at = Math.min(at, Math.max(0, found.length - 1));
    list.hidden = !found.length;
    list.replaceChildren(
      ...found.map((p, i) =>
        h(
          "div",
          {
            role: "option",
            id: "mention" + i,
            "aria-selected": String(i === at),
            onmousedown: event => {
              event.preventDefault();
              pick(p);
            },
          },
          p.name,
        ),
      ),
    );
    found.length
      ? box.setAttribute("aria-activedescendant", "mention" + at)
      : box.removeAttribute("aria-activedescendant");
  };
  box.addEventListener("input", () => {
    at = 0;
    show();
  });
  box.addEventListener("blur", () => {
    list.hidden = true;
  });
  box.addEventListener("keydown", event => {
    if (list.hidden) return;
    const step = {ArrowDown: 1, ArrowUp: -1}[event.key];
    if (step) {
      event.preventDefault();
      at = (at + step + found.length) % found.length;
      show();
    }
    if (event.key === "Enter" || event.key === "Tab") {
      event.preventDefault();
      event.stopImmediatePropagation();
      pick(found[at]);
    }
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      list.hidden = true;
    }
  });
  return h("div", {class: "mention-box"}, box, list);
}
function commentsPart(t, people, again) {
  const box = area({rows: 3, placeholder: "Write a comment. Type @ to call someone.", "aria-label": "Comment"});
  const change = (c, body) => {
    const edit = area({rows: 3, value: c.text, "aria-label": "Change the comment"});
    body.replaceChildren(
      mentions(edit, people),
      h(
        "div",
        {class: "btn-row"},
        button(
          "Save",
          async () => {
            await put("/comments/" + c.id, {text: edit.value});
            await again();
          },
          {kind: "primary"},
        ),
        button("Cancel", again),
      ),
    );
    edit.focus();
  };
  return h(
    "div",
    {class: "stack"},
    t.comments.map(c => {
      const body = h("div", {class: "prose"}, markdown(c.text));
      return h(
        "article",
        {class: "comment"},
        h(
          "header",
          {},
          h("strong", {}, c.author),
          h("span", {class: "muted small"}, when(c.created) + (c.edited ? ", changed" : "")),
          h("span", {class: "grow"}),
          c.own && may("work.comment") ? iconButton("pencil", "Change this comment", () => change(c, body)) : null,
          (c.own || may("work.manage")) && may("work.comment")
            ? iconButton("trash-2", "Remove this comment", () =>
                confirmDialog("Remove this comment?", c.text.slice(0, 200), "Remove comment", async () => {
                  await del("/comments/" + c.id);
                  await again();
                }),
              )
            : null,
        ),
        body,
      );
    }),
    t.comments.length || may("work.comment") ? null : h("p", {class: "muted"}, "No comments yet."),
    may("work.comment") &&
      h(
        "form",
        {
          class: "stack stack-tight",
          onsubmit: event => {
            event.preventDefault();
            send.click();
          },
        },
        mentions(box, people),
        h(
          "div",
          {},
          (send = button(
            "Comment",
            async () => {
              await post(`/tasks/${t.id}/comments`, {text: box.value});
              await again();
              say("Comment added");
            },
            {kind: "primary"},
          )),
        ),
      ),
  );
}
let send;
const read = file =>
  new Promise((done, fail) => {
    const r = new FileReader();
    r.onload = () => done(r.result.slice(r.result.indexOf(",") + 1));
    r.onerror = () => fail(new Error("The file could not be read."));
    r.readAsDataURL(file);
  });
function filesPart(t, again) {
  const add = async files => {
    for (const f of files) {
      if (f.size > 10485760) throw new Error(`${f.name} is larger than 10 MB.`);
      await post(`/tasks/${t.id}/files`, {name: f.name, data: await read(f)});
    }
    await again();
    toast(files.length === 1 ? "File added" : "Files added");
  };
  const pick = h("input", {
    type: "file",
    multiple: true,
    "aria-label": "Add files",
    onchange: () => add([...pick.files]).catch(e => toast(e.message)),
  });
  const place = h(
    "div",
    {class: "stack"},
    t.files.length
      ? h(
          "ul",
          {class: "files"},
          t.files.map(f =>
            h(
              "li",
              {},
              f.type.startsWith("image/")
                ? h("img", {src: "/api/files/" + f.id, alt: "", width: 40, height: 40, loading: "lazy"})
                : icon("file-text"),
              h(
                "div",
                {class: "grow"},
                h("a", {href: "/api/files/" + f.id, target: "_blank", rel: "noopener"}, f.name),
                h("div", {class: "muted small"}, `${size(f.size)}, ${f.author}, ${when(f.created)}`),
              ),
              may("work.edit")
                ? iconButton("trash-2", `Remove ${f.name}`, () =>
                    confirmDialog("Remove this file?", f.name, "Remove file", async () => {
                      await del("/files/" + f.id);
                      await again();
                    }),
                  )
                : null,
            ),
          ),
        )
      : h("p", {class: "muted"}, "No files yet."),
    may("work.edit")
      ? h(
          "label",
          {class: "field"},
          "Add files",
          pick,
          h("small", {}, "Pictures, PDF, Office, zip and text files up to 10 MB. You can also drop them here."),
        )
      : null,
  );
  if (may("work.edit")) {
    place.addEventListener("dragover", event => {
      event.preventDefault();
      place.classList.add("drop");
    });
    place.addEventListener("dragleave", () => place.classList.remove("drop"));
    place.addEventListener("drop", event => {
      event.preventDefault();
      place.classList.remove("drop");
      add([...event.dataTransfer.files]).catch(e => toast(e.message));
    });
  }
  return place;
}
export function workLines(links) {
  return h(
    "ul",
    {class: "files"},
    links.map(l =>
      h(
        "li",
        {},
        icon(WORK[l.kind]?.[0] || "link", true),
        h(
          "div",
          {class: "grow"},
          /^https?:/.test(l.target) ? link(l.target, l.label) : h("a", {href: "#" + l.target}, l.label),
          h("div", {class: "muted small"}, (WORK[l.kind]?.[1] || "Link") + (l.time ? ", " + when(l.time) : "")),
        ),
        l.status ? h("span", {class: tone(l.status)}, l.status) : null,
      ),
    ),
  );
}
function workPart(t) {
  return h(
    "div",
    {class: "stack"},
    t.source_url ? link(t.source_url, "Open the original item") : null,
    t.links.length
      ? workLines(t.links)
      : h(
          "p",
          {class: "muted"},
          hasModule("codework")
            ? `Nothing is linked yet. Put ${t.key} in a branch name, a commit message or a pull request, and it appears here once the repository is watched. You turn that on in Connections, at your code host.`
            : "Nothing is linked yet. Work that you start from this ticket appears here.",
        ),
  );
}
function historyPart(t) {
  return h(
    "ol",
    {class: "events"},
    t.history.map(e =>
      h(
        "li",
        {},
        h(
          "div",
          {},
          h("strong", {}, e.person || "AstraForge"),
          " ",
          e.action.toLowerCase(),
          e.result !== "done" ? `: ${e.result}` : "",
        ),
        [...new Set([...Object.keys(e.before), ...Object.keys(e.after)])]
          .filter(k => words(e.before[k]) !== words(e.after[k]))
          .map(k =>
            h(
              "div",
              {class: "muted small"},
              `${k.replaceAll("_", " ")}: ${k in e.before ? words(e.before[k]) + " to " : ""}${words(e.after[k])}`,
            ),
          ),
        h("span", {class: "muted small"}, when(e.time)),
      ),
    ),
  );
}
function waits(t, again) {
  if (!t.needs.length && !t.needed_by.length && !may("work.edit")) return null;
  const line = (n, own) =>
    h(
      "li",
      {},
      h(
        "div",
        {class: "grow"},
        n.id
          ? h("a", {href: `#orchestrator/${n.project_id}/ticket/${n.id}`}, `${n.code}-${n.number} ${n.title}`)
          : n.title,
        h(
          "div",
          {class: "muted small"},
          [n.project_id === t.project_id ? null : n.project, n.due ? `due ${n.due}` : null].filter(Boolean).join(", "),
        ),
      ),
      h("span", {class: n.stage === 3 ? "tag tag-success" : "tag"}, n.progress),
      own && may("work.edit")
        ? iconButton("x", "Stop waiting for this", async () => {
            await del("/needs/" + n.link);
            await again();
          })
        : null,
    );
  const add = async () => {
    const box = input({placeholder: "Number or words", "aria-label": "Find a ticket"}),
      list = h("div", {class: "stack stack-tight"});
    let wait;
    const made = dialog("Wait for another ticket", [
      h("p", {class: "muted small"}, "You can choose tickets that you may see, also from other teams."),
      box,
      list,
    ]);
    box.addEventListener("input", () => {
      clearTimeout(wait);
      wait = setTimeout(async () => {
        const found = (await get("/search?q=" + encodeURIComponent(box.value))).filter(
          f => f.icon === "list-checks" && !f.place.endsWith(t.id),
        );
        list.replaceChildren(
          ...found.map(f =>
            h(
              "button",
              {
                type: "button",
                class: "link truncate",
                onclick: async () => {
                  try {
                    await post(`/tasks/${t.id}/needs`, {other: f.place.split("/").pop()});
                    made.close();
                    await again();
                  } catch (error) {
                    toast(error.message);
                  }
                },
              },
              `${f.title}, ${f.kind}`,
            ),
          ),
        );
      }, 200);
    });
  };
  return h(
    "section",
    {class: "stack stack-tight"},
    t.needs.length
      ? [
          h("h3", {}, "Waits for"),
          h(
            "ul",
            {class: "files"},
            t.needs.map(n => line(n, true)),
          ),
        ]
      : null,
    t.needed_by.length
      ? [
          h("h3", {}, "Needed by"),
          h(
            "ul",
            {class: "files"},
            t.needed_by.map(n => line(n)),
          ),
        ]
      : null,
    may("work.edit") ? h("div", {}, button("Wait for a ticket", add, {symbol: "clock"})) : null,
  );
}
/** `form` is the same form as in the panel beside the board. */
export async function ticketPage(id, form, typeNames, go) {
  const page = h("div", {class: "ticket"});
  let people = [];
  const again = async () => {
    draw(await get("/tasks/" + id));
  };
  const draw = t => {
    const parts = [
      ["comments", `Comments ${t.comments.length || ""}`.trim()],
      ["work", `Linked work ${t.links.length || ""}`.trim()],
      ["files", `Files ${t.files.length || ""}`.trim()],
      ["history", "History"],
    ];
    const views = {
      comments: () => commentsPart(t, people, again),
      work: () => workPart(t),
      files: () => filesPart(t, again),
      history: () => historyPart(t),
    };
    page.replaceChildren(
      h(
        "div",
        {class: "ticket-main"},
        h(
          "div",
          {class: "ticket-title"},
          h(
            "div",
            {class: "muted small"},
            t.parent
              ? [
                  h(
                    "button",
                    {type: "button", class: "link-btn", onclick: () => go(t.parent.id)},
                    `${t.code}-${t.parent.number} ${t.parent.title}`,
                  ),
                  " / ",
                ]
              : null,
            `${typeNames[t.type]} ${t.key}`,
          ),
          h("h2", {}, t.title, lock(t.closed)),
        ),
        t.description ? h("div", {class: "prose"}, markdown(t.description)) : null,
        t.below.length
          ? h(
              "section",
              {class: "stack stack-tight"},
              h("h3", {}, `${t.below.filter(b => b.stage === 3).length} of ${t.below.length} items below are done`),
              t.below.map(b =>
                h(
                  "button",
                  {type: "button", class: "link truncate", onclick: () => go(b.id)},
                  `${t.code}-${b.number} ${b.title}`,
                ),
              ),
            )
          : null,
        waits(t, again),
        tabs("Ticket", parts, part, name => {
          part = name;
          draw(t);
        }),
        views[part](),
      ),
      h(
        "aside",
        {class: "ticket-side", "aria-label": "Details"},
        h(
          "div",
          {class: "row-line wrap-line"},
          button(
            t.watching ? "Stop watching" : "Watch",
            async () => {
              await post(`/tasks/${id}/watch`, {on: !t.watching});
              await again();
            },
            {symbol: "bell"},
          ),
          talkAbout("ticket", id),
          h("span", {class: "muted small"}, t.watchers === 1 ? "1 person watches" : `${t.watchers} people watch`),
        ),
        closedButton("ticket", id, t.closed, again),
        form,
      ),
    );
  };
  const [t, team] = await Promise.all([
    get("/tasks/" + id),
    get("/projects/" + (await get("/tasks/" + id)).project_id + "/people"),
  ]);
  people = team;
  draw(t);
  return page;
}
