// SPDX-License-Identifier: AGPL-3.0-only
// The design of a board: types, states, limits, moves, own fields and what a card shows.
import {button, dialog, h, icon, iconButton, input, put, select, toast} from "./ui.js";

const CATEGORY = [
    ["0", "Proposed"],
    ["1", "In progress"],
    ["2", "Resolved"],
    ["3", "Completed"],
  ],
  KIND = [
    ["text", "Text"],
    ["number", "Number"],
    ["date", "Date"],
    ["choice", "Choice"],
    ["checkbox", "Yes or no"],
  ];
const TYPES = [
  ["epic", "Epic"],
  ["feature", "Feature"],
  ["story", "Story"],
  ["task", "Task"],
  ["bug", "Bug"],
  ["finding", "Finding"],
];
const CARD = [
    ["type", "Type"],
    ["priority", "Priority"],
    ["owner", "Owner"],
    ["points", "Points"],
    ["due", "Late"],
    ["links", "Linked work"],
    ["parent", "Parent"],
  ],
  OWN = [
    ["description", "Description"],
    ["owner", "Owner"],
    ["points", "Points"],
    ["due", "Due"],
  ];
const tick = (list, chosen) =>
  list.map(([id, text]) => [id, h("input", {type: "checkbox", checked: chosen.includes(id)}), text]);
const rowsOf = boxes => boxes.map(([, box, text]) => h("label", {class: "tick"}, box, text));
const part = (title, open, ...body) =>
  h(
    "details",
    {open},
    h("summary", {}, icon("chevron-right", true), title),
    h("div", {class: "stack stack-tight"}, body),
  );

export function designBoard(project, done) {
  const d = project.design,
    types = tick(TYPES, d.types),
    states = h("div", {class: "stack stack-tight"}),
    fields = h("div", {class: "stack stack-tight"});
  let made = 0;
  const swap = (row, step) => {
    const other = step < 0 ? row.previousElementSibling : row.nextElementSibling;
    if (other) {
      step < 0 ? other.before(row) : other.after(row);
      row.querySelector("input").focus();
    }
  };
  const stateRow = s => {
    const id = s.id || `n${Date.now().toString(36)}${made++}`,
      name = input({value: s.name || "", maxlength: 60, placeholder: "Name", "aria-label": "Name of the state"}),
      category = select(CATEGORY, String(s.category ?? 1), {"aria-label": "Category"}),
      limit = input({
        type: "number",
        min: 1,
        max: 999,
        value: s.limit || "",
        placeholder: "No limit",
        "aria-label": "Limit",
      });
    const row = h(
      "div",
      {class: "state-row"},
      name,
      category,
      limit,
      iconButton("arrow-up", "Move up", () => swap(row, -1)),
      iconButton("x", "Remove this state", () => {
        row.remove();
        refresh();
      }),
    );
    row.read = () => ({id, name: name.value, category: Number(category.value), limit: limit.value || null});
    name.addEventListener("change", () => refresh());
    return row;
  };
  const fieldRow = f => {
    const id = f.id || `f${Date.now().toString(36)}${made++}`,
      name = input({value: f.name || "", maxlength: 60, placeholder: "Name", "aria-label": "Name of the field"}),
      kind = select(KIND, f.kind || "text", {"aria-label": "Kind"}),
      choices = input({
        value: (f.choices || []).join(", "),
        placeholder: "Low, High",
        "aria-label": "Choices",
        hidden: f.kind !== "choice",
      });
    kind.addEventListener("change", () => {
      choices.hidden = kind.value !== "choice";
    });
    const row = h(
      "div",
      {class: "state-row"},
      name,
      kind,
      choices,
      iconButton("x", "Remove this field", () => {
        row.remove();
        refresh();
      }),
    );
    row.read = () => ({id, name: name.value, kind: kind.value, choices: choices.value.split(",")});
    name.addEventListener("change", () => refresh());
    return row;
  };
  states.append(...d.states.map(stateRow));
  fields.append(...d.fields.map(fieldRow));
  const rules = h("div", {class: "stack stack-tight"}),
    cards = h("div", {class: "ticks"}),
    any = h("input", {type: "checkbox", checked: d.moves === null});
  let need = {...d.required},
    moves = d.moves,
    shown = d.card,
    boxes = {},
    moveBoxes = {},
    cardBoxes = [];
  const keep = () => {
    for (const [s, list] of Object.entries(boxes)) need[s] = list.filter(b => b[1].checked).map(b => b[0]);
    if (Object.keys(moveBoxes).length)
      moves = Object.fromEntries(
        Object.entries(moveBoxes).map(([s, list]) => [s, list.filter(b => b[1].checked).map(b => b[0])]),
      );
    if (cardBoxes.length) shown = cardBoxes.filter(b => b[1].checked).map(b => b[0]);
  };
  const refresh = first => {
    if (!first) keep();
    const now = [...states.children].map(r => r.read()),
      extra = [...fields.children]
        .map(r => r.read())
        .filter(f => f.name.trim())
        .map(f => [f.id, f.name]);
    boxes = Object.fromEntries(now.map(s => [s.id, tick([...OWN, ...extra], need[s.id] || [])]));
    moveBoxes = any.checked
      ? {}
      : Object.fromEntries(
          now.map(s => [
            s.id,
            tick(
              now.filter(t => t.id !== s.id).map(t => [t.id, t.name]),
              moves ? moves[s.id] || [] : now.map(t => t.id),
            ),
          ]),
        );
    rules.replaceChildren(
      ...now.map(s =>
        h(
          "fieldset",
          {class: "rule"},
          h("legend", {}, s.name || "New state"),
          h("div", {class: "ticks"}, h("span", {class: "muted small"}, "Needs:"), rowsOf(boxes[s.id])),
          any.checked
            ? null
            : h("div", {class: "ticks"}, h("span", {class: "muted small"}, "Next:"), rowsOf(moveBoxes[s.id])),
        ),
      ),
    );
    cardBoxes = tick([...CARD, ...extra], shown);
    cards.replaceChildren(...rowsOf(cardBoxes));
  };
  any.addEventListener("change", () => refresh());
  refresh(true);
  dialog(
    "Board design",
    [
      part(
        "States and limits",
        true,
        h(
          "p",
          {class: "muted small"},
          "Order them from left to right. The category is what reports count, so you can rename a state at any time. A limit says how many tickets a column may hold.",
        ),
        states,
        h(
          "div",
          {},
          button(
            "Add state",
            () => {
              const all = [...states.children];
              const row = stateRow({category: 1});
              all.find(r => r.read().category > 1) || null
                ? all.find(r => r.read().category > 1).before(row)
                : states.append(row);
              row.querySelector("input").focus();
            },
            {symbol: "plus"},
          ),
        ),
      ),
      part("Types of items", false, h("div", {class: "ticks"}, rowsOf(types))),
      part(
        "Own fields",
        false,
        fields,
        h(
          "div",
          {},
          button(
            "Add field",
            () => {
              const row = fieldRow({});
              fields.append(row);
              row.querySelector("input").focus();
            },
            {symbol: "plus"},
          ),
        ),
      ),
      part("Rules", false, h("label", {class: "tick"}, any, "Any move is allowed"), rules),
      part("Cards show", false, cards),
    ],
    {
      wide: true,
      label: "Save design",
      submit: async () => {
        keep();
        await put(`/projects/${project.id}/design`, {
          version: d.version,
          states: [...states.children].map(r => r.read()),
          types: types.filter(t => t[1].checked).map(t => t[0]),
          fields: [...fields.children].map(r => r.read()),
          required: need,
          moves: any.checked ? null : moves,
          card: shown,
        });
        toast("Board saved");
        await done();
      },
    },
  );
}
