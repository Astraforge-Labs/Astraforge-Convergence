// SPDX-License-Identifier: AGPL-3.0-only
// Views: pages put together from blocks. The server reads each number again with the rights of the person who looks.
import {
  alongside,
  area,
  button,
  dialog,
  field,
  get,
  h,
  icon,
  iconButton,
  input,
  may,
  post,
  put,
  select,
  table,
  toast,
} from "./ui.js";
import {amount, bars, burndown, chart, chartTable, pairs, timeline} from "./chart.js";
import {markdown} from "./markdown.js";

const item = (ref, title) =>
  ref
    ? h("a", {href: `#open/${ref[0]}/${ref[1]}`}, ref[0] === "ticket" ? `${ref[2]} ${title}` : title)
    : h("span", {}, title);
const facts = b =>
  b.facts?.length
    ? h(
        "ul",
        {class: "block-facts muted"},
        b.facts.map(f => h("li", {}, f)),
      )
    : null;
const nothing = text => h("p", {class: "muted"}, text);
const more = b =>
  b.total > b.rows.length ? h("p", {class: "small muted"}, `${b.rows.length} of ${b.total.toLocaleString()}`) : null;
function measured(b) {
  const measure = {name: b.measure, kind: b.kind},
    box = h("div", {}, chart(measure, b.points));
  let asTable = false;
  const change = h(
    "button",
    {
      type: "button",
      class: "link-btn no-print",
      "aria-pressed": "false",
      onclick: () => {
        asTable = !asTable;
        change.setAttribute("aria-pressed", String(asTable));
        box.replaceChildren(
          asTable
            ? h(
                "div",
                {class: "chart-table", tabindex: "0", role: "region", "aria-label": `Values of ${b.title}`},
                chartTable(measure, b.points),
              )
            : chart(measure, b.points),
        );
      },
    },
    "Table",
  );
  return [
    h(
      "p",
      {class: "measure-total"},
      amount(measure, b.total),
      h("span", {class: "muted small"}, b.kind === "stock" ? "at the end" : `in ${b.days} days`),
    ),
    box,
    facts(b),
    h("p", {}, change),
  ];
}
/** What a block shows. The server decides which of these forms it has. */
function shown(b) {
  if (b.none) return nothing(b.none);
  if (b.text !== undefined) return h("div", {class: "prose"}, markdown(b.text, {links: false}));
  if (b.value !== undefined)
    return [
      h("p", {class: "block-value"}, typeof b.value === "number" ? b.value.toLocaleString() : b.value),
      b.note ? h("p", {class: "small muted"}, b.note) : null,
    ];
  if (b.bars)
    return b.bars.length
      ? b.show === "table"
        ? table(
            [b.head, b.unit],
            b.bars.map(([name, n]) => h("tr", {}, h("td", {}, name), h("td", {class: "num"}, n.toLocaleString()))),
          )
        : bars(b.bars, b.unit)
      : nothing("Nothing found.");
  if (b.lanes)
    return h(
      "div",
      {class: "block-lanes", tabindex: "0", role: "region", "aria-label": b.title},
      b.lanes.map(lane =>
        h(
          "section",
          {class: "block-lane"},
          h("h3", {}, `${lane.name} (${lane.total})`),
          h(
            "ul",
            {},
            lane.rows.map(r => h("li", {}, item(r.ref, r.title), h("div", {class: "small muted"}, r.note))),
          ),
          lane.total > lane.rows.length
            ? h("p", {class: "small muted"}, `and ${lane.total - lane.rows.length} more`)
            : null,
        ),
      ),
    );
  if (b.pairs) return [pairs(b.pairs, b.names), facts(b)];
  if (b.left)
    return [b.days.length > 1 ? burndown(b, b.wide && matchMedia("(min-width:900px)").matches) : null, facts(b)];
  if (b.lines) return timeline(b, x => item(x.ref, x.ref?.[0] === "ticket" ? x.ref[3] : x.name));
  if (b.points) return measured(b);
  if (!b.rows?.length) return nothing("Nothing found.");
  if (b.show === "list")
    return [
      h(
        "ul",
        {class: "block-list"},
        b.rows.map(r =>
          h(
            "li",
            {},
            item(r.ref, r.title),
            h(
              "span",
              {class: "small muted"},
              b.columns
                .map((c, i) =>
                  r.cells[i] === "" || r.cells[i] === null
                    ? ""
                    : c === "Due"
                      ? `due ${r.cells[i]}`
                      : String(r.cells[i]),
                )
                .filter(Boolean)
                .join(", "),
            ),
          ),
        ),
      ),
      more(b),
    ];
  return [
    h(
      "div",
      {class: "block-table", tabindex: "0", role: "region", "aria-label": b.title},
      table(
        ["Item", ...b.columns],
        b.rows.map(r =>
          h(
            "tr",
            {},
            h("td", {}, item(r.ref, r.title)),
            r.cells.map(c =>
              h(
                "td",
                {class: typeof c === "number" ? "num" : null},
                c === null ? "" : typeof c === "number" ? c.toLocaleString() : c,
              ),
            ),
          ),
        ),
      ),
    ),
    more(b),
    facts(b),
  ];
}

const LABEL = {
  state: "State",
  project: "Project",
  type: "Type",
  owner: "Owner contains",
  text: "Words",
  under: "Below the ticket, such as PAY-3",
  mine: "Only mine",
  late: "Only late",
  no_owner: "Only without an owner",
  running_sprint: "Only in the running sprint",
  days: "Only from the last days",
  severity: "At least this severity",
  repository: "Repository contains",
  environment: "Environment",
  failed: "Only failed",
};
const word = text => text[0].toUpperCase() + text.slice(1);
/** The form for a block. What it asks for depends on what the block shows. */
async function editor(m, at, again) {
  const info = await get("/views"),
    blocks = m.content.blocks,
    old = at === null ? {show: "chart", of: "tickets", by: "stage", filter: {}} : blocks[at],
    box = h("div", {class: "form-parts"}),
    read = {};
  const show = select(
      info.blocks.map(b => [b.id, b.title]),
      old.show,
      {onchange: draw},
    ),
    title = input({value: old.title || "", maxlength: 120, placeholder: "What this shows"}),
    of = select(
      info.sources.map(s => [s.id, s.title]),
      old.of || "tickets",
      {onchange: draw},
    ),
    wide = h("input", {type: "checkbox", checked: Boolean(old.wide)});
  const place = select(
    [
      ...blocks.map((b, i) => [String(i), `${i + 1}`]),
      ...(at === null ? [[String(blocks.length), `${blocks.length + 1}`]] : []),
    ],
    String(at ?? blocks.length),
  );
  const add = (name, label, control, help, value = () => control.value) => {
    read[name] = value;
    return field(label, control, help);
  };
  const check = (name, label, on) => {
    const c = h("input", {type: "checkbox", checked: Boolean(on)});
    read[name] = () => c.checked;
    return h("label", {class: "check-row"}, c, h("span", {}, label));
  };
  function draw() {
    Object.keys(read).forEach(k => delete read[k]);
    const parts = info.blocks.find(b => b.id === show.value).parts,
      source = info.sources.find(s => s.id === of.value) || info.sources[0],
      filter = old.of === source?.id || !old.of ? old.filter || {} : {},
      tickets = show.value === "board" ? info.sources.find(s => s.id === "tickets") : source,
      out = [];
    if (parts.includes("of")) out.push(field("About", of));
    if (parts.includes("measure"))
      out.push(
        add(
          "measure",
          "Measure",
          select(
            info.measures.map(x => [x.id, x.name]),
            old.measure,
          ),
        ),
      );
    if (parts.includes("project"))
      out.push(
        add(
          "project_id",
          "Project",
          select(
            [
              ...(["trend", "total", "timeline"].includes(show.value)
                ? [["", "All that I may see"]]
                : old.under
                  ? [["", old.under_name]]
                  : []),
              ...info.projects.map(p => [p.id, p.name]),
            ],
            old.project_id,
          ),
        ),
      );
    if (parts.includes("by"))
      out.push(
        add(
          "by",
          "Count in groups",
          select(
            [...(show.value === "table" ? [["", "No, one line for each item"]] : []), ...Object.entries(source.groups)],
            at === null && show.value === "table" ? "" : old.by,
          ),
        ),
      );
    if (parts.includes("count"))
      out.push(
        add(
          "count",
          "Count",
          select(
            [
              ["", "Items"],
              ["points", "Points of tickets"],
            ],
            old.count,
          ),
        ),
      );
    if (parts.includes("sprint")) out.push(check("sprint", "Only the running sprint", old.sprint));
    if (parts.includes("until"))
      out.push(
        add("until", "Deadline", input({type: "date", value: old.until || ""}), "Empty takes the end of the sprint."),
      );
    if (parts.includes("back"))
      out.push(
        add(
          "days",
          "Period",
          select(
            [
              ["30", "30 days"],
              ["90", "90 days"],
              ["180", "Half a year"],
              ["365", "One year"],
            ],
            String(old.days || 90),
          ),
        ),
      );
    if (parts.includes("days"))
      out.push(add("days", "Days ahead", input({type: "number", min: 7, max: 365, value: old.days || 60})));
    if (parts.includes("step"))
      out.push(
        add(
          "step",
          "Step",
          select(
            [
              ["day", "Day"],
              ["week", "Week"],
              ["month", "Month"],
            ],
            old.step || "week",
          ),
        ),
      );
    if (parts.includes("most"))
      out.push(add("most", "At most", input({type: "number", min: 1, max: 100, value: old.most || 10})));
    if (parts.includes("text"))
      out.push(
        add(
          "text",
          "Text",
          area({rows: 8, value: old.text || "", maxlength: 8000}),
          "You can use Markdown. Everyone who may open this view can read it.",
        ),
      );
    if (parts.includes("filter"))
      out.push(
        h(
          "fieldset",
          {class: "form-parts"},
          h("legend", {}, "Only show"),
          Object.entries(tickets.filters)
            .filter(([name]) => show.value !== "board" || name !== "state")
            .map(([name, form]) => {
              const key = "filter." + name,
                had = filter[name];
              if (form === "true") return check(key, LABEL[name], had);
              if (form === "days")
                return add(key, LABEL[name], input({type: "number", min: 1, max: 1100, value: had || ""}));
              if (form === "words" && name === "project")
                return add(
                  key,
                  LABEL[name],
                  select(
                    [["", "All"], ...info.projects.map(p => [p.id, p.name])],
                    filter.project_id || info.projects.find(p => p.name === had)?.id || "",
                  ),
                );
              return add(
                key,
                LABEL[name],
                form === "words"
                  ? input({value: had || "", maxlength: 100})
                  : select([["", name === "state" ? "Normal" : "All"], ...form.map(x => [x, word(x)])], had || ""),
              );
            }),
        ),
      );
    box.replaceChildren(...out);
  }
  draw();
  dialog(
    at === null ? "Add a block" : "Change this block",
    [
      field("Show", show),
      field("Title", title),
      box,
      h("label", {class: "check-row"}, wide, h("span", {}, "Use the whole width")),
      blocks.length + (at === null) > 1 ? field("Place", place) : null,
    ],
    {
      wide: true,
      label: at === null ? "Add" : "Save",
      submit: async () => {
        const block = {
          show: show.value,
          title: title.value || info.blocks.find(b => b.id === show.value).title,
          of: of.value,
          wide: wide.checked,
          filter: {},
        };
        for (const [name, value] of Object.entries(read)) {
          if (name === "filter.project") {
            const id = value();
            if (id) Object.assign(block.filter, {project_id: id, project: info.projects.find(p => p.id === id).name});
          } else if (name.startsWith("filter.")) block.filter[name.slice(7)] = value();
          else block[name] = value();
        }
        if (show.value === "burndown" && !block.project_id && old.under) block.under = old.under;
        if (old.columns && old.of === of.value) block.columns = old.columns;
        const next = blocks.filter((_, i) => i !== at);
        next.splice(+place.value, 0, block);
        await save(m, {blocks: next}, again);
      },
    },
  );
}
async function save(m, content, again) {
  await put("/made/" + m.id, {content, version: m.version});
  await again();
}

/** The page of a view and what stands in its head. */
export async function parts(m, again) {
  const {blocks} = await get(`/made/${m.id}/read`),
    before = m.content.before;
  const card = (b, i) =>
    h(
      "section",
      {class: b.wide ? "block wide" : "block", "aria-label": b.title},
      h(
        "header",
        {},
        h("h2", {class: "grow"}, b.title),
        b.place
          ? h(
              "a",
              {
                class: "icon-btn no-print",
                href: "#" + b.place,
                title: "Open this page",
                "aria-label": `${b.title}: open the page`,
              },
              icon("arrow-right", true),
            )
          : null,
        m.own
          ? [
              iconButton("pencil", `Change ${b.title}`, () => editor(m, i, again)),
              iconButton("trash-2", `Remove ${b.title}`, () =>
                blocks.length === 1
                  ? toast("A view needs at least one block.")
                  : save(m, {blocks: m.content.blocks.filter((_, j) => j !== i)}, again),
              ),
            ]
          : null,
      ),
      shown(b),
    );
  const report = async () => {
    const made = await post(`/made/${m.id}/report`);
    toast("Kept as a document");
    location.hash = alongside("made/" + made.id);
  };
  return [
    h("div", {class: "view-grid"}, blocks.map(card)),
    [
      m.own ? button("Add a block", () => editor(m, null, again), {symbol: "plus"}) : null,
      m.own && before ? iconButton("history", "Back to the version before", () => save(m, before, again)) : null,
      iconButton("refresh-cw", "Read the numbers again", again),
      button("Write a report", report),
      iconButton("download", "Print or save as PDF", () => print()),
    ],
  ];
}
/** Ready-made views, and an empty one to put together by hand. */
export async function create() {
  const info = await get("/views"),
    project = select(info.projects.map(p => [p.id, p.name])),
    title = input({maxlength: 160, placeholder: "Such as: Our week"});
  const start = [
      ...info.ready.filter(r => !r.project || info.projects.length).map(r => [r.id, r.title, r.about, r.project]),
      ["", "Put one together yourself", "Start with one block and add others", false],
    ],
    choice = start.map(([id, name, about], i) => [
      id,
      h("input", {type: "radio", name: "ready", checked: !i, onchange: draw}),
      name,
      about,
    ]),
    rest = h("div", {class: "form-parts"});
  function draw() {
    const id = choice.find(c => c[1].checked)[0];
    rest.replaceChildren(
      ...[start.find(s => s[0] === id)[3] ? field("Project", project) : null, id ? null : field("Title", title)].filter(
        Boolean,
      ),
    );
  }
  draw();
  dialog(
    "New view",
    [
      h(
        "fieldset",
        {class: "check-list"},
        h("legend", {}, "Start with"),
        choice.map(([, box, name, about]) =>
          h(
            "label",
            {class: "check-row"},
            box,
            h("span", {}, h("strong", {}, name), h("small", {class: "muted"}, " " + about)),
          ),
        ),
      ),
      rest,
      may("model.use")
        ? h(
            "p",
            {class: "muted small"},
            "You can also describe it to the AI: “Show me how the payments work goes until March”.",
          )
        : null,
    ],
    {
      wide: true,
      label: "Create",
      submit: async () => {
        const id = choice.find(c => c[1].checked)[0],
          needs = start.find(s => s[0] === id)[3];
        const made = id
          ? await post("/views/" + id, needs ? {project: project.value} : {})
          : await post("/made", {
              kind: "view",
              title: title.value,
              content: {
                blocks: [
                  {
                    show: "number",
                    of: info.sources[0]?.id || "tickets",
                    title: `Open ${info.sources[0]?.title.toLowerCase() || "tickets"}`,
                  },
                ],
              },
            });
        location.hash = "made/" + made.id;
      },
    },
  );
}
