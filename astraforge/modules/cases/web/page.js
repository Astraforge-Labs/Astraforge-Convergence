// SPDX-License-Identifier: AGPL-3.0-only
// Legal hold and investigations. Both always need two people.
import {
  area,
  button,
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
  post,
  scroll,
  select,
  table,
  tabs,
  teamHeader,
  toast,
  when,
} from "/js/ui.js";

let tab = "holds",
  data = {},
  asked = []; // investigations of this person that wait for somebody else
const KIND = {person: "Person", team: "Team", project: "Project"},
  today = () => new Date().toLocaleDateString("sv");
const note = text => h("p", {class: "note"}, icon("info", true), h("span", {}, text));

// -- legal hold ---------------------------------------------------------------------------------
function begin(again) {
  const kind = select(Object.entries(KIND), "person"),
    target = select([], ""),
    why = area({rows: 3, maxlength: 1000}),
    tell = h("input", {type: "checkbox"});
  const fill = () =>
    target.replaceChildren(...data.choices[kind.value].map(([id, name]) => h("option", {value: id}, name)));
  kind.addEventListener("change", fill);
  fill();
  dialog(
    "Start a legal hold",
    [
      h("div", {class: "form-row"}, field("What", kind), field("Which one", target)),
      field("Why", why, "The second person reads it."),
      h("label", {class: "check-row"}, tell, h("span", {}, "Tell the people that it is about")),
      note(
        "It counts at once. A second person has to agree within 14 days, or it ends. Until it ends, a copy stays of everything that is deleted or changed: chats, files, documents, tickets, comments, to-dos and calendars.",
      ),
    ],
    {
      label: "Start the hold",
      submit: async () => {
        await post("/holds", {kind: kind.value, target: target.value, reason: why.value, tell: tell.checked});
        await again();
      },
    },
  );
}
function letGo(x, again) {
  const why = area({rows: 3, maxlength: 1000});
  dialog(
    `End hold ${x.number}`,
    [
      field("Why", why, "The second person reads it."),
      note(
        `Then ${x.kept} kept ${x.kept === 1 ? "copy goes" : "copies go"}, unless another hold needs them. This cannot be taken back.`,
      ),
    ],
    {
      label: "Ask to end it",
      kind: "danger",
      submit: async () => {
        await post(`/holds/${x.id}/end`, {reason: why.value});
        await again();
      },
    },
  );
}
const STATE = x =>
  x.ended
    ? h("span", {class: "tag"}, "Ended")
    : x.state === "asked"
      ? h("span", {class: "tag tag-warning"}, "Counts, waits for a second person")
      : h("span", {class: "tag tag-success"}, "Counts");
const holds = again =>
  data.holds.length
    ? table(
        ["Hold", "About", "Why", "State", "Kept copies", "Started", "Action"],
        data.holds.map(x =>
          h(
            "tr",
            {},
            h("td", {class: "num"}, x.number),
            h(
              "td",
              {class: "wrap"},
              h("strong", {}, x.name),
              h("div", {class: "small muted"}, KIND[x.kind] + (x.told ? ", told" : "")),
            ),
            h("td", {class: "wrap"}, x.reason),
            h("td", {}, STATE(x)),
            h("td", {class: "num"}, x.ended ? "" : x.kept.toLocaleString()),
            h(
              "td",
              {class: "wrap"},
              `${x.by_name}${x.second ? " and " + x.second : ""}`,
              h("div", {class: "small muted"}, when(x.created)),
            ),
            h("td", {}, x.state === "counts" ? button("End", () => letGo(x, again)) : null),
          ),
        ),
      )
    : empty(
        "Nothing is on hold",
        "Put a person, a team or a project on hold when a lawyer or an authority says that its data must stay. Nobody can then delete it for good, and no rule about how long data stays reaches it.",
        button("Start a legal hold", () => begin(again), {kind: "primary"}),
      );

// -- investigations --------------------------------------------------------------------------------
function ask(again) {
  const title = input({maxlength: 160}),
    why = area({rows: 3, maxlength: 2000}),
    first = input({type: "date", value: today()}),
    last = input({type: "date", value: today()}),
    words = input({maxlength: 200}),
    days = input({type: "number", min: 1, max: data.longest, value: 30}),
    tell = h("input", {type: "checkbox", checked: true});
  const look = input({placeholder: "Search people", "aria-label": "Search people"}),
    people = data.choices.person.map(([id, name]) => {
      const box = h("input", {type: "checkbox", value: id});
      return [name.toLowerCase(), box, h("label", {class: "check-row"}, box, h("span", {}, name))];
    });
  look.addEventListener("input", () =>
    people.forEach(([name, box, row]) => {
      row.hidden = !box.checked && !name.includes(look.value.trim().toLowerCase());
    }),
  );
  const what = Object.entries(data.what).map(([id, name]) => {
    const box = h("input", {type: "checkbox", checked: true, value: id});
    return [box, h("label", {class: "check-row"}, box, h("span", {}, name))];
  });
  dialog(
    "Open an investigation",
    [
      field("Title", title),
      field("Why", why, "The second person reads it and decides."),
      h(
        "fieldset",
        {class: "stack"},
        h("legend", {}, "About whom"),
        look,
        h(
          "div",
          {class: "case-people"},
          people.map(p => p[2]),
        ),
      ),
      h(
        "fieldset",
        {class: "stack"},
        h("legend", {}, "What is looked at"),
        what.map(w => w[1]),
      ),
      h("div", {class: "form-row"}, field("From", first), field("Until", last), field("Open for days", days)),
      field("Only with one of these words", words, "Leave it empty to see everything in this time."),
      h("label", {class: "check-row"}, tell, h("span", {}, "Tell these people when it ends")),
      note(
        "A second person with this right has to agree. Only the two of you can use it, and each look stands in the history.",
      ),
    ],
    {
      label: "Ask for it",
      wide: true,
      submit: async () => {
        await post("/cases", {
          title: title.value,
          reason: why.value,
          people: people.filter(p => p[1].checked).map(p => p[1].value),
          first: first.value,
          last: last.value,
          words: words.value,
          what: what.filter(w => w[0].checked).map(w => w[0].value),
          days: days.value,
          tell: tell.checked,
        });
        await again();
      },
    },
  );
}
async function save(c) {
  const response = await fetch(`/api/cases/${c.id}/export`, {
    method: "POST",
    headers: {"Content-Type": "application/json", ...teamHeader()},
    body: "{}",
  });
  if (!response.ok) throw new Error((await response.json()).error);
  const link = h("a", {href: URL.createObjectURL(await response.blob()), download: `investigation-${c.number}.zip`});
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
async function look(c) {
  const found = await post(`/cases/${c.id}/search`),
    shown = h("div", {class: "stack"}, h("p", {class: "muted"}, "Choose an item to read it."));
  const read = async i => {
    const r = await post(`/cases/${c.id}/read`, {item: i.id});
    shown.replaceChildren(
      h("h3", {}, r.title),
      h(
        "p",
        {class: "small muted"},
        `${r.person}, ${when(r.time)}${r.gone ? `. The person ${r.gone} it, and a legal hold kept it` : ""}`,
      ),
      h("pre", {class: "case-text", tabindex: 0}, r.text || "Without text"),
    );
    shown.scrollIntoView({block: "nearest"});
  };
  dialog(
    `Investigation ${c.number}: ${c.title}`,
    [
      h(
        "p",
        {class: "muted small"},
        `${found.total} ${found.total === 1 ? "item" : "items"} inside the limits${found.total > found.items.length ? `, the newest ${found.items.length} are shown` : ""}. The export holds all of them.`,
      ),
      found.items.length
        ? table(
            ["What", "Person", "Time", ""],
            found.items.map(i =>
              h(
                "tr",
                {},
                h("td", {class: "wrap"}, h("strong", {}, i.title), h("div", {class: "small muted"}, data.what[i.kind])),
                h("td", {}, i.person),
                h("td", {}, when(i.time), i.gone ? h("div", {class: "small muted"}, i.gone) : null),
                h(
                  "td",
                  {},
                  button("Read", () => read(i)),
                ),
              ),
            ),
          )
        : null,
      found.items.length ? shown : null,
    ],
    {wide: true},
  );
}
function stop(c, again) {
  dialog(
    "End this investigation?",
    h("p", {}, `Nobody can look into it any more.${c.told ? " The people it is about are told now." : ""}`),
    {
      label: "End it",
      kind: "danger",
      submit: async () => {
        await post(`/cases/${c.id}/end`);
        await again();
      },
    },
  );
}
const cases = again => [
  asked.map(w =>
    h(
      "p",
      {class: "note note-warning"},
      icon("clock", true),
      h("span", {}, `${w.title}. It opens as soon as a second person has agreed under Second person.`),
    ),
  ),
  listed(again),
];
const listed = again =>
  data.cases.length
    ? h(
        "ul",
        {class: "case-list page-narrow"},
        data.cases.map(c =>
          h(
            "li",
            {class: "stack"},
            h(
              "div",
              {class: "row"},
              h("strong", {class: "grow"}, `${c.number}. ${c.title}`),
              h("span", {class: c.open ? "tag tag-success" : "tag"}, c.open ? `Open until ${when(c.until)}` : "Ended"),
            ),
            facts([
              ["About", c.people.join(", ")],
              ["Why", c.reason],
              ["Time", `${c.first} until ${c.last}`],
              ["What", c.what.map(w => data.what[w]).join(", ")],
              ["Words", c.words || "No limit"],
              ["Opened by", `${c.by_name} and ${c.second_name}`],
              ["The people", c.told ? "are told when it ends" : "are never told"],
            ]),
            c.open
              ? h(
                  "div",
                  {class: "btn-row"},
                  button("Look into it", () => look(c), {kind: "primary"}),
                  button("Export", () => save(c), {symbol: "download", busy: "Preparing"}),
                  button("End it", () => stop(c, again)),
                )
              : null,
          ),
        ),
      )
    : empty(
        "No investigation of yours",
        "When there is a reason, two people can read what someone keeps private: only inside a time, only with words when you name some, and only until it ends.",
        button("Open an investigation", () => ask(again), {kind: "primary"}),
      );

export async function open(view) {
  tab = view === "cases" ? "cases" : "holds";
  [data, asked] = await Promise.all([get("/cases"), get("/second")]);
  asked = asked.filter(w => w.own && w.kind === "case.open");
  const again = () => open(tab);
  layout({
    main: [
      head(
        "Holds and investigations",
        "",
        [
          tab === "holds"
            ? button("Start a legal hold", () => begin(again), {kind: "primary", symbol: "plus"})
            : button("Open an investigation", () => ask(again), {kind: "primary", symbol: "plus"}),
        ],
        {plain: true},
      ),
      tabs(
        "Holds and investigations",
        [
          ["holds", "Legal hold"],
          ["cases", "Investigations"],
        ],
        tab,
        id => {
          location.hash = "cases/" + id;
        },
      ),
      scroll("Holds and investigations", tab === "holds" ? holds(again) : cases(again)),
    ],
  });
}
