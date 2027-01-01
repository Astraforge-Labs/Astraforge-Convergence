// SPDX-License-Identifier: AGPL-3.0-only
// Rules of a project and what they did.
import {
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  field,
  get,
  h,
  iconButton,
  input,
  may,
  post,
  PRIORITY,
  put,
  scroll,
  select,
  table,
  when,
} from "/js/ui.js";

const TRIGGER = [
  ["added", "a ticket is added"],
  ["moved", "a ticket moves"],
  ["changed", "a ticket changes"],
  ["commented", "someone comments"],
  ["linked", "work is linked, such as a run or a scan"],
  ["daily", "a day begins, for every open ticket"],
];
const FIELD = [
  ["type", "Type"],
  ["priority", "Priority"],
  ["state", "State"],
  ["owner", "Owner"],
  ["due_in", "Days until due"],
  ["age", "Days without a change"],
  ["status", "Result of linked work"],
  ["label", "Name of linked work"],
];
const SIGN = [
    ["is", "is"],
    ["is_not", "is not"],
    ["at_least", "is at least"],
    ["at_most", "is at most"],
    ["contains", "contains"],
  ],
  ACTION = [
    ["move", "Move it to"],
    ["assign", "Give it to"],
    ["priority", "Set priority to"],
    ["comment", "Comment"],
    ["tell", "Notify"],
  ];
const text = (list, id) => list.find(x => x[0] === id)?.[1] || id,
  TAG = {done: "tag tag-success", stopped: "tag tag-warning", refused: "tag tag-danger", failed: "tag tag-danger"};

export async function tab({project, people, types, openTask, again}) {
  const {rules, runs} = await get(`/projects/${project.id}/rules`),
    states = project.design.states.map(s => [s.id, s.name]),
    levels = PRIORITY.map((p, i) => [String(i), p]).slice(1);
  const say = (kind, value) =>
    kind === "state" || kind === "move"
      ? text(states, value)
      : kind === "priority"
        ? PRIORITY[value]
        : kind === "type"
          ? types[value] || value
          : value === "owner" && kind === "tell"
            ? "the owner and watchers"
            : value;
  const valueBox = (kind, value) =>
    kind === "state" || kind === "move"
      ? select(states, value || states[0][0], {"aria-label": "Value"})
      : kind === "priority"
        ? select(levels, value || "3", {"aria-label": "Value"})
        : kind === "type"
          ? select(Object.entries(types), value || "task", {"aria-label": "Value"})
          : kind === "tell"
            ? select([["owner", "The owner and watchers"], ...people.map(p => [p.name, p.name])], value || "owner", {
                "aria-label": "Value",
              })
            : kind === "assign"
              ? select(
                  people.map(p => [p.name, p.name]),
                  value,
                  {"aria-label": "Value"},
                )
              : input({
                  value: value || "",
                  "aria-label": "Value",
                  type: ["due_in", "age"].includes(kind) ? "number" : "text",
                });
  const edit = rule => {
    const name = input({value: rule?.name || "", maxlength: 60}),
      trigger = select(TRIGGER, rule?.trigger || "moved"),
      active = h("input", {type: "checkbox", checked: rule ? rule.active : true}),
      tests = h("div", {class: "stack stack-tight"}),
      steps = h("div", {class: "stack stack-tight"});
    const row = (into, kinds, label, kind, sign, value) => {
      const what = select(kinds, kind, {"aria-label": label}),
        how = sign === undefined ? null : select(SIGN, sign, {"aria-label": "Comparison"});
      let box = valueBox(kind, value);
      const line = h(
        "div",
        {class: "state-row"},
        what,
        how,
        box,
        iconButton("x", "Remove", () => line.remove()),
      );
      what.addEventListener("change", () => {
        const next = valueBox(what.value);
        box.replaceWith(next);
        box = next;
      });
      line.read = () => ({kind: what.value, sign: how?.value, value: box.value});
      into.append(line);
    };
    rule?.conditions.forEach(c => row(tests, FIELD, "Field", c.field, c.sign, c.value));
    rule
      ? rule.actions.forEach(a => row(steps, ACTION, "Action", a.do, undefined, a.value))
      : row(steps, ACTION, "Action", "tell");
    const box = dialog(
      rule ? "Change rule" : "New rule",
      [
        field("Name", name),
        field("When", trigger),
        h("h3", {}, "Only if"),
        tests,
        h(
          "div",
          {},
          button("Add condition", () => row(tests, FIELD, "Field", "state", "is"), {symbol: "plus"}),
        ),
        h("h3", {}, "Then"),
        steps,
        h(
          "div",
          {},
          button("Add action", () => row(steps, ACTION, "Action", "comment"), {symbol: "plus"}),
        ),
        h("label", {class: "check-row"}, active, h("span", {}, "This rule is on")),
        h(
          "p",
          {class: "muted small"},
          "The rule belongs to you when you save it. It can do only what you may do in this project, and it stops working if you lose that right.",
        ),
        rule &&
          button(
            "Remove rule",
            () => {
              box.close();
              confirmDialog("Remove this rule?", rule.name, "Remove rule", async () => {
                await del("/rules/" + rule.id);
                await again();
              });
            },
            {kind: "danger"},
          ),
      ],
      {
        wide: true,
        label: "Save rule",
        submit: async () => {
          const data = {
            name: name.value,
            trigger: trigger.value,
            active: active.checked,
            conditions: [...tests.children]
              .map(r => r.read())
              .map(r => ({field: r.kind, sign: r.sign, value: r.value})),
            actions: [...steps.children].map(r => r.read()).map(r => ({do: r.kind, value: r.value})),
          };
          rule ? await put("/rules/" + rule.id, data) : await post(`/projects/${project.id}/rules`, data);
          await again();
        },
      },
    );
  };
  const sentence = r =>
    `When ${text(TRIGGER, r.trigger)}${r.conditions.length ? " and " + r.conditions.map(c => `${text(FIELD, c.field).toLowerCase()} ${text(SIGN, c.sign)} ${say(c.field, c.value)}`).join(" and ") : ""}: ${r.actions.map(a => `${text(ACTION, a.do).toLowerCase()} ${say(a.do, a.value)}`).join(", ")}.`;
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: "muted small"}, "Rules do small steps for you when something happens."),
      h("span", {class: "grow"}),
      may("work.manage") && button("Add rule", () => edit(), {kind: "primary", symbol: "plus"}),
    ),
    scroll(
      "Rules",
      rules.length
        ? table(
            ["Rule", "What it does", "Owner", "On"],
            rules.map(r =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {},
                  may("work.manage")
                    ? h("button", {type: "button", class: "link-btn", onclick: () => edit(r)}, r.name)
                    : r.name,
                ),
                h("td", {class: "wrap"}, sentence(r)),
                h("td", {}, r.owner),
                h("td", {}, r.active ? "On" : h("span", {class: "muted"}, "Off")),
              ),
            ),
          )
        : empty(
            "No rules yet",
            "For example: when a linked test run fails, notify the owner.",
            may("work.manage") && button("Add rule", () => edit(), {kind: "primary"}),
          ),
      runs.length
        ? h(
            "section",
            {},
            h("h2", {class: "pad"}, "What the rules did"),
            table(
              ["Time", "Rule", "Ticket", "Result", "Detail"],
              runs.map(r =>
                h(
                  "tr",
                  {},
                  h("td", {class: "muted"}, when(r.time)),
                  h("td", {}, r.rule),
                  h(
                    "td",
                    {},
                    r.task
                      ? h(
                          "button",
                          {type: "button", class: "link-btn", onclick: () => openTask(r.task)},
                          `#${r.number} ${r.title}`,
                        )
                      : h("span", {class: "muted"}, "Deleted"),
                  ),
                  h("td", {}, h("span", {class: TAG[r.result]}, r.result)),
                  h("td", {class: "wrap"}, r.detail),
                ),
              ),
            ),
          )
        : null,
    ),
  );
}
