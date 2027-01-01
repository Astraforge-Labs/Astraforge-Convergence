// SPDX-License-Identifier: AGPL-3.0-only
// One calendar for the work. A month on a wide window, and a list of days on a phone or when someone prefers it.
import {
  button,
  chosenTeam,
  confirmDialog,
  del,
  dialog,
  field,
  get,
  h,
  head,
  iconButton,
  input,
  layout,
  may,
  offset,
  post,
  put,
  recall,
  remember,
  scroll,
  select,
  toast,
  together,
  when,
} from "/js/ui.js";
import {changeEvent, removeEvent} from "/js/home.js";

const DAY = 864e5,
  iso = d => d.toISOString().slice(0, 10),
  utc = text => new Date(text + "T00:00:00Z"),
  add = (d, n) => new Date(d.getTime() + n * DAY),
  narrow = matchMedia("(max-width:760px)");
const NAME = {
  event: "Your events",
  sprint: "Sprints",
  deadline: "Deadlines",
  freeze: "Freezes",
  release: "Releases",
  away: "Away",
};
const named = (d, how) => d.toLocaleDateString([], {timeZone: "UTC", ...how});
const local = (day, time) => {
  const [y, m, d] = day.split("-"),
    [hh, mm] = time.split(":");
  return new Date(+y, m - 1, +d, +hh, +mm).getTime() / 1000;
};
let shown = null;

/** A deadline is red only when it has passed. */
const late = x => {
  const now = new Date(),
    today = iso(new Date(now.getTime() - now.getTimezoneOffset() * 6e4));
  return x.kind === "deadline" && x.to < today ? "true" : null;
};
function entry(x, again) {
  const text = [x.at ? h("span", {class: "cal-at"}, x.at) : null, h("span", {class: "truncate"}, x.title)],
    label = `${x.at} ${x.title}${x.note ? ", " + x.note : ""}`.trim();
  if (x.place)
    return h(
      "a",
      {class: "cal-item", "data-kind": x.kind, "data-late": late(x), href: "#" + x.place, title: label},
      text,
    );
  return x.id
    ? h(
        "button",
        {
          type: "button",
          class: "cal-item",
          "data-kind": x.kind,
          "data-late": late(x),
          title: label,
          onclick: () => detail(x, again),
        },
        text,
      )
    : h("span", {class: "cal-item", "data-kind": x.kind, "data-late": late(x), title: label}, text);
}
const save = (name, text) => {
  const url = URL.createObjectURL(new Blob([text], {type: "text/calendar"})),
    a = h("a", {href: url, download: name});
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
function detail(x, again) {
  const away = x.kind === "away",
    mine = x.own || may("work.manage");
  const box = dialog(
    x.title,
    [
      h(
        "p",
        {},
        x.from === x.to
          ? named(utc(x.from), {dateStyle: "full"})
          : `${named(utc(x.from), {dateStyle: "medium"})} to ${named(utc(x.to), {dateStyle: "medium"})}`,
        x.at ? `, ${x.at}` : "",
      ),
      x.note ? h("p", {class: "muted"}, x.note) : null,
      away
        ? null
        : button(
            "Save as a calendar file",
            async () => {
              const f = await get(`/calendar/events/${x.id}/file`);
              save(f.name, f.text);
            },
            {symbol: "download"},
          ),
      x.kind === "event" && !x.outside
        ? button(
            "Change",
            async () => {
              box.close();
              await changeEvent(x.id, again);
            },
            {symbol: "pencil"},
          )
        : null,
      x.outside ? h("p", {class: "muted small"}, "From another calendar. Change it there.") : null,
    ],
    mine && !x.outside
      ? {
          label: "Remove",
          kind: "danger",
          submit: async () => {
            if (away) {
              await del("/calendar/away/" + x.id);
              await again();
            } else await removeEvent(x.id, again);
          },
        }
      : {},
  );
}
const hours = () => {
  const starts = input({type: "time", value: "10:00"}),
    ends = input({type: "time", value: "10:30"});
  together(starts, ends);
  return [field("Starts", starts), field("Ends", ends)];
};
function addEvent(day, again) {
  const title = input({maxlength: 200}),
    date = input({type: "date", value: day}),
    [from, to] = hours(),
    place = input({maxlength: 300}),
    people = input({placeholder: "name@example.com, name@example.com"}),
    text = input({maxlength: 2000});
  dialog(
    "Add an event",
    [
      field("Title", title),
      field("Day", date),
      h("div", {class: "form-row"}, from, to),
      field("Where", place),
      field("Invite", people, "Email addresses, with commas between them. Empty keeps the event only for you."),
      field("Text of the invitation", text),
    ],
    {
      label: "Add",
      submit: async () => {
        const to_ = people.value.split(/[,;\s]+/).filter(Boolean),
          data = {
            title: title.value,
            starts: local(date.value, from.querySelector("input").value),
            ends: local(date.value, to.querySelector("input").value),
            place: place.value,
          };
        if (!to_.length) await post("/events", data);
        else {
          const made = await post("/calendar/invite", {...data, to: to_, text: text.value});
          if (made.sent) toast(`Invitation sent to ${made.sent} ${made.sent === 1 ? "person" : "people"}`);
          else {
            save("invitation.ics", made.file);
            toast("No mail server is set up, so here is the invitation as a file to send yourself");
          }
        }
        await again();
      },
    },
  );
}
function addAway(day, again) {
  const from = input({type: "date", value: day}),
    to = input({type: "date", value: day});
  dialog(
    "When are you away?",
    [
      h("div", {class: "form-row"}, field("First day", from), field("Last day", to)),
      h("p", {class: "muted small"}, "Your team sees the days and no reason. Forecasts name it."),
    ],
    {
      submit: async () => {
        await post("/calendar/away", {starts: from.value, ends: to.value, team: chosenTeam() || null});
        await again();
      },
    },
  );
}
function addLink(again) {
  const name = input({maxlength: 80, placeholder: "Such as Outlook"}),
    address = input({type: "password", placeholder: "https://… .ics", autocomplete: "off"});
  dialog(
    "Show another calendar here",
    [
      field("Name", name),
      field(
        "Address",
        address,
        "In Outlook: Settings, Calendar, Shared calendars, Publish a calendar, then the ICS link. In Google: Settings of the calendar, Secret address in iCal format.",
      ),
      h(
        "p",
        {class: "muted small"},
        "Only you see these events. The address is kept like a password, and AstraForge only reads.",
      ),
    ],
    {
      label: "Add",
      busy: "Reading",
      submit: async () => {
        const made = await post("/calendar/links", {name: name.value, address: address.value, offset: offset()});
        toast(`${made.events} events${made.strange ? `, ${made.strange} could not be read` : ""}`);
        await again();
      },
    },
  );
}
function planRelease(list, day, again) {
  const pick = select(list.map(r => [r.id, `${r.version} to ${r.environment}`])),
    date = input({type: "date", value: day}),
    at = input({type: "time", value: "10:00"});
  dialog(
    "Plan a time for a release",
    [
      field("Release", pick),
      h("div", {class: "form-row"}, field("Day", date), field("Time", at)),
      h("p", {class: "muted small"}, "This only puts it into the calendar. A person still starts it."),
    ],
    {
      submit: async () => {
        const {warning} = await put("/calendar/releases/" + pick.value, {at: local(date.value, at.value)});
        if (warning) toast(warning);
        await again();
      },
    },
  );
}
/** One day of an item that goes on for several days. Its name stands once in each week. */
function bar(x, key, column, again) {
  const node = entry(x, again),
    begins = x.from === key,
    names = begins || column === 0;
  node.classList.add("cal-bar-part");
  if (begins) node.dataset.begins = "";
  if (x.to === key) node.dataset.ends = "";
  if (names) node.style.setProperty("--days", Math.min(7 - column, (utc(x.to) - utc(key)) / DAY + 1));
  else {
    node.replaceChildren();
    node.setAttribute("aria-label", node.title);
    if (node.matches("a,button")) node.tabIndex = -1;
  }
  return node;
}
function month(first, begin, days, items, today, again) {
  const cells = [],
    long = items.filter(x => x.from < x.to);
  let rows = []; // the lines of this week: an item of several days keeps its line, so that it reads as one bar
  for (let n = 0; n < days; n++) {
    if (n % 7 === 0) {
      const start = iso(add(begin, n)),
        end = iso(add(begin, n + 6));
      rows = [];
      for (const x of long
        .filter(x => x.from <= end && x.to >= start)
        .sort((a, b) => (a.from < b.from ? -1 : a.from > b.from ? 1 : a.to > b.to ? -1 : 1)))
        (rows.find(row => row.every(y => y.to < x.from || y.from > x.to)) || (rows.push([]), rows.at(-1))).push(x);
    }
    const d = add(begin, n),
      key = iso(d),
      here = items.filter(x => x.from <= key && x.to >= key),
      other = d.getUTCMonth() !== first.getUTCMonth();
    const lines = rows.slice(0, 3).map(row => row.find(x => x.from <= key && x.to >= key)),
      bars = lines.slice(0, lines.findLastIndex(Boolean) + 1),
      short = here.filter(x => x.from === x.to),
      room = 4 - bars.length;
    const shown_ = [
        ...bars.map(x => (x ? bar(x, key, n % 7, again) : h("span", {class: "cal-gap"}))),
        ...short.slice(0, room).map(x => entry(x, again)),
      ],
      hidden_ = here.length - bars.filter(Boolean).length - Math.min(short.length, room);
    cells.push(
      h(
        "li",
        {
          class: `cal-day${other ? " other" : ""}`,
          "data-today": key === today ? "" : null,
          "data-past": key < today ? "" : null,
          "data-rest": n % 7 > 4 ? "" : null,
          onclick: event => {
            if (event.target === event.currentTarget) addEvent(key, again);
          },
          "aria-label": named(d, {dateStyle: "full"}),
        },
        h(
          "button",
          {
            type: "button",
            class: "cal-number",
            "aria-label": `Add on ${named(d, {day: "numeric", month: "long"})}`,
            onclick: () => addEvent(key, again),
          },
          String(d.getUTCDate()),
        ),
        shown_,
        hidden_ > 0
          ? button(
              `${hidden_} more`,
              () =>
                dialog(
                  named(d, {dateStyle: "full"}),
                  h(
                    "div",
                    {class: "cal-all"},
                    here.map(x => entry(x, again)),
                  ),
                ),
              {class: "link-btn small"},
            )
          : null,
      ),
    );
  }
  return h(
    "div",
    {class: "cal-month"},
    h(
      "div",
      {class: "cal-week muted small", "aria-hidden": "true"},
      [0, 1, 2, 3, 4, 5, 6].map(n => h("span", {}, named(add(begin, n), {weekday: "short"}))),
    ),
    h("ol", {class: "cal-days"}, cells),
  );
}
function agenda(begin, days, items, today, again) {
  const rows = [];
  for (let n = 0; n < days; n++) {
    const key = iso(add(begin, n)),
      here = items.filter(
        x =>
          x.from === key || (n === 0 && x.from < key && x.to >= key) || (key === today && x.from < key && x.to >= key),
      );
    if (here.length || key === today)
      rows.push(
        h(
          "li",
          {"data-today": key === today ? "" : null},
          h(
            "h2",
            {},
            named(utc(key), {weekday: "long", day: "numeric", month: "long"}),
            key === today ? h("span", {class: "tag"}, "Today") : null,
          ),
          here.length
            ? h(
                "div",
                {class: "cal-all"},
                here.map(x => entry(x, again)),
              )
            : h("p", {class: "muted small"}, "Nothing."),
        ),
      );
  }
  return h("ol", {class: "cal-agenda"}, rows);
}
export async function open(which) {
  const now = new Date(),
    first = utc(
      /^\d{4}-\d{2}$/.test(which || "")
        ? which + "-01"
        : iso(new Date(now.getTime() + offset() * 6e4)).slice(0, 7) + "-01",
    ),
    list = narrow.matches || recall("calendar", "month") === "list",
    again = () => open(which);
  const begin = list ? first : add(first, -((first.getUTCDay() + 6) % 7)),
    last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)),
    days = list ? last.getUTCDate() : Math.ceil(((last - begin) / DAY + 1) / 7) * 7;
  const found = await get(
      "/calendar?" + new URLSearchParams({from: iso(begin), until: iso(add(begin, days - 1)), offset: offset()}),
    ),
    hidden = new Set(recall("calendarHidden", [])),
    kinds = Object.keys(NAME).filter(k => found.items.some(x => x.kind === k));
  const go = n => {
      location.hash =
        "calendar/" + iso(new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + n, 1))).slice(0, 7);
    },
    items = found.items.filter(x => !hidden.has(x.kind)),
    day = found.today.slice(0, 7) === iso(first).slice(0, 7) ? found.today : iso(first);
  const box = scroll(
    "Calendar",
    list ? agenda(begin, days, items, found.today, again) : month(first, begin, days, items, found.today, again),
    h(
      "section",
      {class: "cal-foot"},
      h("h2", {}, "Other calendars"),
      found.links.length
        ? h(
            "ul",
            {class: "cal-links"},
            found.links.map(l =>
              h(
                "li",
                {},
                h(
                  "div",
                  {class: "grow"},
                  h("strong", {}, l.name),
                  h(
                    "p",
                    {class: "small muted"},
                    l.error || (l.checked ? `${l.events} events, read ${when(l.checked)}` : "Is being read"),
                  ),
                ),
                iconButton("trash-2", `Remove ${l.name}`, () =>
                  confirmDialog(
                    "Remove this calendar?",
                    "Its events disappear here. The calendar itself stays as it is.",
                    "Remove",
                    async () => {
                      await del("/calendar/links/" + l.id);
                      await again();
                    },
                  ),
                ),
              ),
            ),
          )
        : h(
            "p",
            {class: "muted small"},
            "Bring in Outlook, Google or any calendar with an address, so that everything stands in one place.",
          ),
      button("Add a calendar", () => addLink(again), {symbol: "plus"}),
    ),
  );
  layout({
    main: [
      head(named(first, {month: "long", year: "numeric"}), "", [
        h(
          "div",
          {class: "cal-go"},
          iconButton("chevron-left", "The month before", () => go(-1)),
          button(
            "Today",
            () => {
              location.hash = "calendar";
              if (!which) again();
            },
            {kind: "quiet"},
          ),
          iconButton("chevron-right", "The next month", () => go(1)),
        ),
        h(
          "div",
          {class: "btn-row head-tools"},
          found.waiting.length
            ? button("Plan a release", () => planRelease(found.waiting, day, again), {symbol: "rocket"})
            : null,
          may("work.edit") ? button("I am away", () => addAway(day, again), {symbol: "house"}) : null,
          button("Add an event", () => addEvent(day, again), {symbol: "plus", kind: "primary"}),
        ),
      ]),
      h(
        "div",
        {class: "toolbar cal-bar"},
        kinds.map(k =>
          h(
            "button",
            {
              type: "button",
              class: "chip",
              "data-kind": k,
              "aria-pressed": String(!hidden.has(k)),
              onclick: () => {
                if (hidden.has(k)) hidden.delete(k);
                else hidden.add(k);
                remember("calendarHidden", [...hidden]);
                again();
              },
            },
            NAME[k],
          ),
        ),
        h("span", {class: "grow"}),
        narrow.matches
          ? null
          : h(
              "div",
              {class: "segment", role: "group", "aria-label": "Show as"},
              [
                ["month", "Month"],
                ["list", "List"],
              ].map(([id, label]) =>
                h(
                  "button",
                  {
                    type: "button",
                    "aria-pressed": String(list === (id === "list")),
                    onclick: () => {
                      remember("calendar", id);
                      again();
                    },
                  },
                  label,
                ),
              ),
            ),
      ),
      box,
    ],
  });
  if (shown !== iso(first)) {
    shown = iso(first);
    box.querySelector("[data-today]")?.scrollIntoView({block: "nearest"});
  }
}
