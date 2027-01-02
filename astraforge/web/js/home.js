// SPDX-License-Identifier: AGPL-3.0-only
// The first page: the day of one person. The AI stands in the middle, what was made on the left, the own list on the right.
import {
  $,
  area,
  bin,
  button,
  dialog,
  field,
  get,
  h,
  icon,
  iconButton,
  input,
  layout,
  level,
  offset,
  post,
  put,
  quietly,
  recall,
  remember,
  say,
  scroll,
  SEVERITY,
  toast,
  together,
} from "./ui.js";
import {planCard} from "./agree.js";
import {homeMood, robotPlace} from "./robot.js";

const SYMBOL = {
  second: "users",
  exceptions: "shield-alert",
  changes: "git-compare",
  releases: "rocket",
  mine: "list-checks",
  failing: "circle-alert",
  sprints: "kanban",
  unowned: "clock",
  issues: "shield-alert",
  ready: "rocket",
  totals: "users",
  system: "settings",
  mailbox: "inbox",
};
const line = i =>
  h(
    "li",
    {},
    h(
      "a",
      {href: "#" + i.to, class: "home-line"},
      i.severity
        ? h("span", {class: "level-label"}, level(i.severity), h("span", {class: "sr-only"}, SEVERITY[i.severity]))
        : null,
      h(
        "span",
        {class: "grow"},
        h("span", {class: "home-text"}, i.text),
        i.note ? h("span", {class: "muted small"}, i.note) : null,
      ),
      i.due
        ? h("span", {class: i.late ? "tag tag-danger" : "tag"}, i.late ? `Late, ${i.due}` : i.due)
        : i.late
          ? h("span", {class: "tag tag-danger"}, "Urgent")
          : null,
    ),
  );
/** The first steps with one's own work, until they are done or someone hides them. */
function start(steps, again) {
  if (steps.every(x => x.done) || recall("steps", false)) return null;
  return h(
    "section",
    {class: "home-card home-start", "aria-label": "First steps"},
    h(
      "header",
      {},
      icon("list-checks", true),
      h("h2", {class: "grow"}, "First steps"),
      button("Hide", () => {
        remember("steps", true);
        return again();
      }),
    ),
    h(
      "ul",
      {},
      steps.map(x =>
        h(
          "li",
          {},
          h(
            "a",
            {href: "#" + x.to, class: "home-line"},
            icon(x.done ? "circle-check" : "square", true),
            h(
              "span",
              {class: "grow"},
              h("span", {class: "home-text"}, x.title, h("span", {class: "sr-only"}, x.done ? ", done" : ", not done")),
              h("span", {class: "muted small"}, x.text),
            ),
          ),
        ),
      ),
    ),
  );
}
/** Everything that waits, by what this person may do. */
function waits({cards, steps}, again) {
  const full = cards.filter(c => c.count),
    rest = cards.filter(c => !c.count && !c.later && c.empty);
  const slow = c => {
    const spot = h("div", {hidden: true});
    quietly(() => get(c.later))
      .then(got => {
        if (got.count) {
          spot.hidden = false;
          spot.replaceChildren(card({...c, ...got}));
        }
      })
      .catch(() => {});
    return spot;
  }; // it asks another service, so the page does not wait for it
  const card = c =>
    h(
      "section",
      {class: "home-card", "aria-label": c.title},
      h(
        "header",
        {},
        icon(SYMBOL[c.id] || "file-text", true),
        h("h3", {class: "grow"}, c.title),
        h("span", {class: "num"}, c.count),
      ),
      h("ul", {}, c.items.map(line)),
      c.count > c.items.length
        ? c.to
          ? h("a", {class: "home-more", href: "#" + c.to}, `Show all ${c.count}`)
          : h("p", {class: "muted small home-more"}, `${c.count - c.items.length} more`)
        : null,
    );
  return h(
    "section",
    {class: "home", "aria-label": "What waits for you"},
    h("h2", {class: "home-hello"}, full.length ? "What waits for you" : "Nothing waits for you right now"),
    start(steps, again),
    full.map(card),
    cards.filter(c => c.later).map(slow),
    rest.length
      ? h(
          "section",
          {class: "home-quiet"},
          h("h3", {}, "All clear"),
          h(
            "ul",
            {},
            rest.map(c => h("li", {}, icon("check", true), c.empty)),
          ),
        )
      : null,
  );
}

// -- the line of the day ---------------------------------------------------------------
const star = () => {
  const ns = "http://www.w3.org/2000/svg",
    svg = document.createElementNS(ns, "svg"),
    path = document.createElementNS(ns, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", "M12 1.5 14.2 9.8 22.5 12 14.2 14.2 12 22.5 9.8 14.2 1.5 12 9.8 9.8z");
  svg.append(path);
  return svg;
};
/** The day is an arc from morning to evening. How far a time lies below its highest point, in pixels. */
const RISE = 84,
  drop = x => RISE * ((x - 50) / 50) ** 2;
function arc(...parts) {
  const ns = "http://www.w3.org/2000/svg",
    svg = document.createElementNS(ns, "svg");
  for (const [name, value] of [
    ["viewBox", `0 0 100 ${RISE}`],
    ["preserveAspectRatio", "none"],
    ["aria-hidden", "true"],
    ["class", "day-arc"],
  ])
    svg.setAttribute(name, value);
  for (const [name, a, b] of parts) {
    if (b <= a) continue;
    const path = document.createElementNS(ns, "path"),
      points = Array.from({length: 41}, (_, i) => a + ((b - a) * i) / 40);
    path.setAttribute("class", name);
    path.setAttribute("d", "M" + points.map(x => `${x.toFixed(2)} ${drop(x).toFixed(2)}`).join("L"));
    svg.append(path);
  }
  return svg;
}
const clock = hour =>
    `${String(Math.floor(hour)).padStart(2, "0")}:${String(Math.round((hour % 1) * 60) % 60).padStart(2, "0")}`,
  long = hours =>
    [
      Math.floor(hours) ? `${Math.floor(hours)} h` : "",
      Math.round((hours % 1) * 60) ? `${Math.round((hours % 1) * 60)} min` : "",
    ]
      .filter(Boolean)
      .join(" ");
/** The longest time without a meeting that is still ahead, when it is long enough to work in. */
function quiet(timed, now, end) {
  let from = Math.ceil(now * 12) / 12,
    best = null;
  for (const e of [...timed].sort((a, b) => a.from - b.from).concat({from: end, until: end})) {
    const to = Math.min(e.from, end);
    if (to - from > (best ? best[1] - best[0] : 0.74)) best = [from, to];
    from = Math.max(from, e.until);
  }
  return best;
}
function dayLine({events, settings}, again) {
  const timed = events.filter(e => !e.all_day),
    whole = events.filter(e => e.all_day),
    now = settings.now;
  const from = Math.max(0, Math.floor(Math.min(settings.from, now, ...timed.map(e => Math.max(0, e.from))))),
    until = Math.min(24, Math.ceil(Math.max(settings.to, now + 0.5, ...timed.map(e => Math.min(24, e.from + 1)))));
  const at = x => Math.max(0, Math.min(100, ((x - from) / (until - from)) * 100)),
    here = at(now),
    near = (a, b) => Math.abs(a - b) <= 13.5, // two labels would touch
    ends = [-99, -99, -99];
  const all = [...timed.map(e => ({x: at(e.from), e})), {x: at(now)}].sort((a, b) => a.x - b.x || (a.e ? 1 : -1));
  for (const m of all) {
    m.row = m.e ? ends.findIndex((x, row) => !near(m.x, x) && !(row === 0 && near(m.x, here))) : 0; // the first row is for now
    if (m.row >= 0) ends[m.row] = m.x;
  }
  const marks = all.filter(m => m.row >= 0); // three rows hold what fits, and the rest stands below with its time
  whole.push(...all.filter(m => m.row < 0).map(m => ({...m.e, label: `${m.e.at} ${m.e.title}`})));
  const tight = m => marks.some(o => o !== m && o.row > m.row && near(o.x, m.x));
  const item = ({x, e, row}, i) =>
    e
      ? h(
          "li",
          {
            class: `day-mark${e.ended || e.from <= now ? " past" : ""}`,
            "data-row": row,
            "data-tight": tight(marks[i]) ? "" : null, // something stands right below
            title: e.title,
            "data-edge": x > 86 ? "end" : null,
            vars: {"--at": x.toFixed(2) + "%", "--drop": drop(x).toFixed(0) + "px"},
          },
          e.own
            ? h(
                "button",
                {type: "button", onclick: () => eventDialog(e, again)},
                h("span", {class: "muted"}, e.at),
                h("strong", {}, e.title),
              )
            : h("a", {href: "#" + e.to}, h("span", {class: "muted"}, e.at), h("strong", {}, e.title)),
        )
      : h(
          "li",
          {
            class: "day-now",
            "data-row": row,
            "aria-current": "time",
            "data-edge": x > 94 ? "end" : null,
            vars: {"--at": x.toFixed(2) + "%", "--drop": drop(x).toFixed(0) + "px"},
          },
          star(),
          h("strong", {}, settings.clock),
          h("span", {class: "muted"}, "Now"),
        );
  const free = quiet(timed, now, settings.to),
    high = Math.max(RISE + 24, ...marks.map(m => drop(m.x) + m.row * 40 + 80));
  return h(
    "section",
    {class: "day", "aria-label": "Your day"},
    h(
      "div",
      {class: "day-sky", vars: {"--high": high.toFixed(0) + "px"}},
      arc(["way", 0, 100], ["gone", 0, at(now)], ...(free ? [["quiet", at(free[0]), at(free[1])]] : [])),
      h("ol", {class: "day-line"}, marks.map(item)),
    ),
    h(
      "div",
      {class: "day-whole"},
      free
        ? h(
            "p",
            {class: "day-quiet"},
            h("strong", {}, long(free[1] - free[0])),
            ` without a meeting, from ${clock(free[0])} to ${clock(free[1])}`,
          )
        : null,
      whole.map(e =>
        e.own
          ? h("button", {type: "button", class: "chip", onclick: () => eventDialog(e, again)}, e.label || e.title)
          : h("a", {class: "chip", href: "#" + e.to}, e.label || e.title),
      ),
      button("Add to your day", () => addEvent(settings.date, again), {symbol: "plus", kind: "quiet"}),
    ),
  );
}
const two = n => String(n).padStart(2, "0"),
  dayOf = d => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
/** Adds an event, or changes the one that is given as `old`. */
export function addEvent(day, again, old) {
  const from = old && new Date(old.starts * 1000),
    to = old && new Date(old.ends * 1000),
    hour = d => `${two(d.getHours())}:${two(d.getMinutes())}`;
  const title = input({maxlength: 200, value: old?.title || ""}),
    date = input({type: "date", value: old ? dayOf(from) : day}),
    starts = input({type: "time", value: old ? hour(from) : "10:00"}),
    ends = input({type: "time", value: old ? hour(to) : "10:30"}),
    people = input({placeholder: "Names of people", value: old?.people.join(", ") || ""}),
    place = input({maxlength: 300, value: old?.place || ""});
  together(starts, ends);
  dialog(
    old ? "Change the event" : "Add to your day",
    [
      field("Title", title),
      h(
        "div",
        {class: "form-row"},
        field("Date", date),
        h("div", {class: "form-row"}, field("From", starts), field("To", ends)),
      ),
      field("With", people, "Names, with commas between them. Nobody gets an invitation from here."),
      field("Place or link", place),
    ],
    {
      label: old ? "Save" : "Add",
      submit: async () => {
        const time = (box, days = 0) => {
          const at = new Date(`${date.value}T${box.value || "00:00"}`);
          at.setDate(at.getDate() + days);
          return at.getTime() / 1000;
        };
        const over = old ? Math.round((new Date(dayOf(to)) - new Date(dayOf(from))) / 86400000) : 0; // one that goes over midnight stays as long
        const data = {
          title: title.value,
          starts: time(starts),
          ends: time(ends, over),
          people: people.value
            .split(",")
            .map(p => p.trim())
            .filter(Boolean),
          place: place.value,
        };
        const {invited} = await (old ? put("/events/" + old.id, data) : post("/events", data));
        await again();
        if (invited)
          dialog("Tell the people who were invited?", h("p", {}, "They get a message with the new details."), {
            label: "Send it",
            submit: () => tell(old.id, "changed"),
          });
      },
    },
  );
}
/** People who got an invitation from here hear about a change only when the person wants that. */
const tell = async (id, what) => {
  const {sent} = await post(`/calendar/events/${id}/tell`, {what});
  toast(`Sent to ${sent} ${sent === 1 ? "person" : "people"}`);
};
/** Opens an event of the own calendar for a change. */
export async function changeEvent(id, again) {
  addEvent("", again, await get("/events/" + id));
}
/** Takes an event out of the calendar. It goes to the bin. */
export async function removeEvent(id, again) {
  const e = await get("/events/" + id),
    gone = () => bin("/events/" + id, again);
  if (!e.invited) return gone();
  const box = dialog(
    "Remove this meeting?",
    [
      h(
        "p",
        {},
        `${e.people.length} ${e.people.length === 1 ? "person was" : "people were"} invited. They can get a message that it does not take place.`,
      ),
      button("Remove it without telling them", async () => {
        box.close();
        await gone();
      }),
    ],
    {
      label: "Tell them and remove it",
      kind: "danger",
      submit: async () => {
        await tell(id, "cancelled");
        await gone();
      },
    },
  );
}
function eventDialog(e, again) {
  const box = dialog(e.title, [
    h(
      "p",
      {class: "muted"},
      [e.at, e.place, e.people.length ? "With " + e.people.join(", ") : ""].filter(Boolean).join(". "),
    ),
    h(
      "div",
      {class: "btn-row"},
      button("Write notes", () => {
        box.close();
        notes(e.id, e.title, again);
      }),
      e.outside
        ? null
        : button(
            "Change",
            async () => {
              box.close();
              await changeEvent(e.id, again);
            },
            {symbol: "pencil"},
          ),
      e.outside
        ? null
        : button(
            "Remove",
            async () => {
              box.close();
              await removeEvent(e.id, again);
            },
            {kind: "danger"},
          ),
    ),
    e.outside ? h("p", {class: "muted small"}, "From your connected calendar.") : null,
  ]);
}
function notes(id, title, again) {
  const text = area({rows: 10, maxlength: 100000, placeholder: "What was said and decided"});
  dialog(
    `Notes: ${title}`,
    [field("Notes", text), h("p", {class: "muted small"}, "Only you see them, until you share them.")],
    {
      label: "Keep",
      wide: true,
      submit: async () => {
        await post(`/events/${id}/answer`, {answer: "notes", text: text.value});
        toast("Kept under Made with you");
        await again();
      },
    },
  );
}

// -- the own list -----------------------------------------------------------------------
function todoLine(t, again) {
  const box = h("input", {type: "checkbox", checked: t.done, id: "todo-" + t.id});
  box.addEventListener("change", async () => {
    try {
      const {ticket} = await put("/todos/" + t.id, {done: box.checked});
      if (ticket)
        dialog("Is the ticket done too?", h("p", {}, `${t.link.label} ${t.link.title}`), {
          label: "Move it to done",
          submit: async () => {
            await post(`/tasks/${ticket}/move`, {stage: 3});
            toast("The ticket is done");
          },
        }).addEventListener("close", again);
      else await again();
    } catch (error) {
      box.checked = !box.checked;
      toast(error.message);
    }
  });
  const edit = () => {
    const text = input({value: t.text, maxlength: 500}),
      due = input({type: "date", value: t.due || ""});
    dialog("Change", [field("What", text), field("Until", due)], {
      submit: async () => {
        await put("/todos/" + t.id, {text: text.value, due: due.value});
        await again();
      },
    });
  };
  return h(
    "li",
    {class: t.done ? "done" : ""},
    box,
    h(
      "div",
      {class: "grow"},
      h("label", {for: box.id}, t.text),
      t.due || t.note || t.link
        ? h(
            "div",
            {class: "small muted"},
            t.due
              ? h("span", {class: t.late ? "late" : ""}, t.late ? `Late since ${t.due}. ` : `Until ${t.due}. `)
              : null,
            t.link ? h("a", {href: `#open/${t.link.kind}/${t.link.id}`}, t.link.label) : null,
            t.link && t.note ? " " : null,
            t.note,
          )
        : null,
    ),
    h(
      "div",
      {class: "todo-tools"},
      iconButton("pencil", "Change " + t.text, edit),
      iconButton("x", "Remove " + t.text, () => bin("/todos/" + t.id, again)),
    ),
  );
}
function list({todos, suggestions}, again) {
  const text = input({placeholder: "Add something", "aria-label": "Add to your list", maxlength: 500});
  const form = h(
    "form",
    {
      class: "todo-add",
      onsubmit: async event => {
        event.preventDefault();
        if (!text.value.trim()) return;
        try {
          await post("/todos", {text: text.value});
          await again();
          $(".todo-add input")?.focus();
        } catch (error) {
          toast(error.message);
        }
      },
    },
    text,
    h("button", {class: "icon-btn", "aria-label": "Add"}, icon("plus")),
  );
  const answer = (s, yes) => async () => {
    await post("/suggestions", {mark: s.mark, yes, offset: offset()});
    say(yes ? "Added to your list" : "Removed");
    await again();
  };
  return h(
    "section",
    {class: "day-list", "aria-label": "To do"},
    h("h2", {}, "To do"),
    todos.length
      ? h(
          "ul",
          {class: "todos"},
          todos.map(t => todoLine(t, again)),
        )
      : null,
    form,
    suggestions.length
      ? [
          h("h2", {}, "Suggested for you"),
          h(
            "ul",
            {class: "suggests"},
            suggestions.map(s =>
              h(
                "li",
                {},
                h(
                  "div",
                  {class: "grow"},
                  s.kind ? h("a", {href: `#open/${s.kind}/${s.record}`}, s.text) : s.text,
                  h("div", {class: "small muted"}, s.why),
                ),
                iconButton("plus", "Add to your list: " + s.text, answer(s, true)),
                iconButton("x", "Do not suggest again: " + s.text, answer(s, false)),
              ),
            ),
          ),
        ]
      : null,
    h("p", {class: "small muted"}, "Only you see this list."),
  );
}

// -- what was done and made here ----------------------------------------------------------
const MADE = {document: "file-text", view: "chart"},
  ago = seconds => new Date(seconds * 1000).toLocaleString([], {weekday: "short", hour: "2-digit", minute: "2-digit"});
const pin = (symbol, title, note, to) =>
  h(
    "li",
    {},
    h(
      "a",
      {href: "#" + to, class: "made"},
      h("span", {class: "made-icon"}, icon(symbol)),
      h("span", {class: "grow"}, h("strong", {}, title), h("span", {class: "small muted"}, note)),
    ),
  );
function left({talks, made, running}) {
  return h(
    "div",
    {class: "day-left"},
    talks.length
      ? h(
          "section",
          {},
          h("h2", {}, "Go on where you stopped"),
          h(
            "ul",
            {},
            talks
              .slice(0, 3)
              .map(t =>
                h(
                  "li",
                  {},
                  h(
                    "a",
                    {href: "#chat/" + t.id, class: "talk-line"},
                    h("span", {}, t.title),
                    h("span", {class: "small muted"}, `Chat, ${ago(t.updated)}`),
                  ),
                ),
              ),
          ),
          h("a", {class: "small", href: "#chat/list"}, "All chats"),
        )
      : h(
          "section",
          {},
          h("h2", {}, "Go on where you stopped"),
          h("p", {class: "small muted"}, "Your chats will stand here."),
        ),
    h(
      "section",
      {},
      h("h2", {}, "Made with you"),
      made.length
        ? h(
            "ul",
            {},
            made.map(m =>
              pin(
                MADE[m.kind],
                m.title,
                `${m.kind === "view" ? "View" : "Document"}${m.pinned ? ", pinned" : ""}${m.shared ? ", shared" : ""}`,
                "made/" + m.id,
              ),
            ),
          )
        : h("p", {class: "small muted"}, "Documents and views that you make here will stand here."),
      h("a", {class: "small", href: "#made"}, made.length ? "Everything you made" : "Write a document"),
    ),
    running.length
      ? h(
          "section",
          {},
          h("h2", {}, "Running for you"),
          h(
            "ul",
            {},
            running.map(r => pin(r.symbol || "workflow", r.text, r.note, r.to)),
          ),
        )
      : null,
  );
}

function centre(day, {box, again, ask, write, missing, models}) {
  const s = day.sentence,
    id = s.about;
  const run = a =>
    a.write
      ? () => write(a.write)
      : a.ask
        ? () => ask(a.ask)
        : a.to
          ? () => {
              location.hash = a.to;
            }
          : {
              notes: () => (models ? write("") || $("#message").focus() : notes(id, s.title, again)),
              nothing: async () => {
                await post(`/events/${id}/answer`, {answer: "nothing"});
                await again();
              },
              later: async () => {
                await post(`/events/${id}/answer`, {answer: "later"});
                await again();
              },
              tomorrow: async () => {
                const {moved} = await post("/todos/tomorrow", {offset: offset()});
                toast(`${moved} moved to tomorrow`);
                await again();
              },
            }[a.do];
  return h(
    "div",
    {class: "day-centre"},
    box ? robotPlace(homeMood(!!models, !!day.plans?.length)) : null,
    h("div", {}, h("h1", {class: "day-title"}, s.title), s.text ? h("p", {class: "day-text"}, s.text) : null),
    day.plans?.length
      ? h(
          "div",
          {},
          day.plans.map(p => planCard(p)),
        )
      : null,
    missing,
    box,
    s.actions.length
      ? h(
          "div",
          {class: "btn-row"},
          s.actions.map(a => button(a.label, run(a))),
        )
      : null,
  );
}

export const load = () => get("/day?offset=" + offset());
export function show(day, parts) {
  layout({
    main: scroll(
      "Home",
      dayLine(day, parts.again),
      h("div", {class: "day-grid"}, left(day), centre(day, parts), list(day, parts.again)),
      waits(day, parts.again),
    ),
  });
}
/** For someone who may not use a model. */
export async function open() {
  show(await load(), {again: open});
}
