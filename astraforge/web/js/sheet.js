// SPDX-License-Identifier: AGPL-3.0-only
// A table with formulas: to read, and to change like a small spreadsheet. The server calculates it.
import {button, get, h, input, put, toast} from "./ui.js";

const MOST = 200; // rows that can be changed on the page
export const letters = n => {
  let out = "";
  for (; n >= 0; n = Math.floor(n / 26) - 1) out = String.fromCharCode(65 + (n % 26)) + out;
  return out;
};
const show = v =>
  v === null || v === undefined
    ? ""
    : v === true
      ? "TRUE"
      : v === false
        ? "FALSE"
        : typeof v === "number"
          ? String(+v.toFixed(10))
          : String(v).replace(/^'(?==)/, "");
const wide = rows => Math.max(1, ...rows.map(r => r.length));

/** The table as it looks now. `values` are the results, sheet by sheet. */
export function grid(values, name) {
  const box = h("div", {class: "sheet-box"}),
    tabs = h("div", {class: "tabs sheet-tabs", role: "tablist", "aria-label": "Sheets"});
  const pick = n => {
    const {rows} = values[n],
      columns = wide(rows);
    [...tabs.children].forEach((t, i) => t.setAttribute("aria-selected", String(i === n)));
    box.replaceChildren(
      h(
        "div",
        {class: "sheet-scroll", tabindex: "0", role: "region", "aria-label": `${name}, ${values[n].name}`},
        h(
          "table",
          {class: "sheet"},
          h(
            "thead",
            {},
            h(
              "tr",
              {},
              h("td"),
              Array.from({length: columns}, (_, c) => h("th", {scope: "col"}, letters(c))),
            ),
          ),
          h(
            "tbody",
            {},
            rows.map((r, i) =>
              h(
                "tr",
                {},
                h("th", {scope: "row"}, i + 1),
                Array.from({length: columns}, (_, c) =>
                  h(
                    "td",
                    {class: typeof r[c] === "number" ? "num" : /^#[A-Z/0!]+$/.test(r[c] || "") ? "sheet-error" : null},
                    show(r[c]),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  };
  if (values.length > 1)
    tabs.append(...values.map((s, n) => h("button", {type: "button", role: "tab", onclick: () => pick(n)}, s.name)));
  pick(0);
  return h("div", {class: "sheet-view"}, values.length > 1 ? tabs : null, box);
}
export const read = async m => grid((await get(`/made/${m.id}/values`)).sheets, m.title);

/** Every cell is a field. What was copied in Excel can be pasted, and fills the cells beside and below. */
const open = new Map(); // tables that are being changed. Someone who looks at another page finds their cells again
export function change(m, done) {
  if (open.get(m.id)?.version !== m.version)
    open.set(m.id, {
      version: m.version,
      sheets: m.content.sheets.map(s => ({name: s.name, rows: s.rows.map(r => [...r])})),
    });
  const {sheets} = open.get(m.id),
    leave = () => {
      open.delete(m.id);
      return done();
    },
    box = h("div", {class: "sheet-box"}),
    names = h("div", {class: "tabs sheet-tabs", role: "tablist", "aria-label": "Sheets"});
  let at = 0;
  const node = h("div", {class: "sheet-view", "data-unsaved": true});
  const set = (r, c, value) => {
    const rows = sheets[at].rows;
    while (rows.length <= r) rows.push([]);
    while (rows[r].length < c) rows[r].push(null);
    rows[r][c] = value === "" ? null : value;
  };
  const draw = focus => {
    const {rows} = sheets[at],
      columns = wide(rows),
      many = Math.min(MOST, Math.max(rows.length, 1));
    names.replaceChildren(
      ...sheets.map((s, n) =>
        h(
          "button",
          {
            type: "button",
            role: "tab",
            "aria-selected": String(n === at),
            onclick: () => {
              at = n;
              draw();
            },
          },
          s.name,
        ),
      ),
    );
    const cell = (r, c) => {
      const box = input({
        value: show(rows[r]?.[c]),
        "aria-label": letters(c) + (r + 1),
        "data-cell": `${r}:${c}`,
        class: "sheet-cell",
      });
      box.addEventListener("change", () => set(r, c, box.value));
      box.addEventListener("keydown", e => {
        const to = {ArrowDown: [r + 1, c], ArrowUp: [r - 1, c], Enter: [r + 1, c]}[e.key];
        if (!to) return;
        e.preventDefault();
        set(r, c, box.value);
        node.querySelector(`[data-cell="${to.join(":")}"]`)?.focus();
      });
      box.addEventListener("paste", e => {
        const text = e.clipboardData.getData("text/plain");
        if (!/[\t\n]/.test(text.trimEnd())) return;
        e.preventDefault();
        text
          .replace(/\r/g, "")
          .replace(/\n$/, "")
          .split("\n")
          .forEach((line, i) =>
            line.split("\t").forEach((v, j) => {
              if (c + j < 60) set(r + i, c + j, v);
            }),
          );
        draw([r, c]);
      });
      return h("td", {}, box);
    };
    box.replaceChildren(
      ...[
        h(
          "div",
          {class: "sheet-scroll"},
          h(
            "table",
            {class: "sheet"},
            h(
              "thead",
              {},
              h(
                "tr",
                {},
                h("td"),
                Array.from({length: columns}, (_, c) => h("th", {scope: "col"}, letters(c))),
              ),
            ),
            h(
              "tbody",
              {},
              Array.from({length: many}, (_, r) =>
                h(
                  "tr",
                  {},
                  h("th", {scope: "row"}, r + 1),
                  Array.from({length: columns}, (_, c) => cell(r, c)),
                ),
              ),
            ),
          ),
        ),
        rows.length > MOST
          ? h(
              "p",
              {class: "muted small"},
              `The first ${MOST} of ${rows.length} rows can be changed here. For the others ask the AI, or save the table as Excel.`,
            )
          : null,
      ].filter(Boolean),
    );
    if (focus) node.querySelector(`[data-cell="${focus.join(":")}"]`)?.focus();
  };
  const save = async () => {
    await put("/made/" + m.id, {content: {sheets}, version: m.version});
    toast("Saved");
    await leave();
  };
  node.append(
    h(
      "div",
      {class: "btn-row sheet-tools"},
      button("Save", save, {kind: "primary"}),
      button("Cancel", leave),
      button(
        "Add a row",
        () => {
          sheets[at].rows.push([]);
          draw([Math.min(sheets[at].rows.length, MOST) - 1, 0]);
        },
        {symbol: "plus"},
      ),
      button(
        "Add a column",
        () => {
          const c = wide(sheets[at].rows);
          if (c >= 60) return;
          set(0, c, "");
          sheets[at].rows[0][c] = "";
          draw([0, c]);
        },
        {symbol: "plus"},
      ),
      button(
        "Add a sheet",
        () => {
          sheets.push({name: `Sheet ${sheets.length + 1}`, rows: [[]]});
          at = sheets.length - 1;
          draw([0, 0]);
        },
        {symbol: "plus"},
      ),
    ),
    names,
    box,
    h("p", {class: "muted small"}, "A formula starts with =, such as =SUM(B2:B9). You can paste cells from Excel."),
  );
  draw();
  return node;
}
