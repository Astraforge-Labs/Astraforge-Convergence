// SPDX-License-Identifier: AGPL-3.0-only
// Documents and views that people made here. They are private until someone shares them with a team.
import {
  area,
  bin,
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
  post,
  put,
  scroll,
  select,
  toast,
  when,
} from "./ui.js";
import {saveAs} from "./files.js";
import * as sheet from "./sheet.js";
import {markdown} from "./markdown.js";

const NAME = {document: "Document", sheet: "Table", view: "View"},
  SYMBOL = {document: "file-text", sheet: "list-checks", view: "chart"};
let all = null;

function rows(title, items, chosen) {
  return items.length
    ? h(
        "section",
        {class: "group"},
        h("h3", {}, title),
        items.map(m =>
          h(
            "a",
            {class: "item", href: "#made/" + m.id, "aria-current": m.id === chosen ? "true" : null},
            icon(SYMBOL[m.kind], true),
            h("span", {class: "truncate grow"}, m.title),
            m.pinned ? h("span", {class: "sr-only"}, ", pinned") : null,
          ),
        ),
      )
    : null;
}
const listing = chosen => [
  h(
    "div",
    {class: "head"},
    h("h2", {class: "grow"}, "Made with you"),
    iconButton("square-pen", "Make something new", something),
  ),
  h(
    "div",
    {class: "scroll"},
    rows(
      "Pinned",
      all.own.filter(m => m.pinned),
      chosen,
    ),
    rows(
      "Yours",
      all.own.filter(m => !m.pinned),
      chosen,
    ),
    rows("Shared with you", all.shared, chosen),
  ),
];
const something = () => {
  const choice = ([symbol, name, about, make]) =>
    h(
      "button",
      {
        type: "button",
        class: "btn",
        onclick: e => {
          e.target.closest("dialog").close();
          make();
        },
      },
      icon(symbol, true),
      h("span", {}, h("strong", {}, name), h("small", {}, about)),
    );
  dialog(
    "Make something new",
    h(
      "div",
      {class: "save-as"},
      [
        ["file-text", "Document", "Text with headings, lists and tables", write],
        ["list-checks", "Table", "Rows and columns with formulas", tabled],
        ["chart", "View", "Numbers and lists from AstraForge", view],
      ].map(choice),
    ),
  );
};
const view = async () => (await import("./views.js")).create();
export function write() {
  const title = input({maxlength: 160}),
    text = area({rows: 12, maxlength: 300000});
  dialog(
    "New document",
    [field("Title", title), field("Text", text, "You can use Markdown: # for a heading, - for a list, ** for bold.")],
    {
      label: "Keep",
      wide: true,
      submit: async () => {
        const made = await post("/made", {kind: "document", title: title.value, content: {text: text.value}});
        location.hash = "made/" + made.id;
      },
    },
  );
}
function tabled() {
  const title = input({maxlength: 160});
  dialog("New table", field("Title", title), {
    label: "Make it",
    submit: async () => {
      const made = await post("/made", {
        kind: "sheet",
        title: title.value,
        content: {sheets: [{name: "Sheet 1", rows: Array.from({length: 8}, () => ["", "", "", ""])}]},
      });
      editing = made.id;
      location.hash = "made/" + made.id;
    },
  });
}
let editing = null; // the table that is being changed
/** What it looked like before. Going back keeps the present version too. */
async function versions(m) {
  const list = await get(`/made/${m.id}/versions`),
    shown = h("div", {class: "version-view"});
  if (!list.length) return toast("There are no earlier versions yet.");
  const look = async v => {
    const old = await get(`/made/${m.id}/versions/${v.version}`);
    shown.replaceChildren(
      h(
        "div",
        {class: "btn-row"},
        button(
          `Go back to version ${v.version}`,
          async () => {
            await post(`/made/${m.id}/versions/${v.version}`);
            shown.closest("dialog").close();
            toast("This version counts again");
            await open(m.id);
          },
          {kind: "primary"},
        ),
      ),
      h("h3", {}, old.title),
      old.values
        ? sheet.grid(old.values, old.title)
        : m.kind === "document"
          ? h("div", {class: "prose document"}, markdown(old.content.text, {links: false}))
          : h("p", {class: "muted"}, `A view with ${old.content.blocks.length} blocks.`),
    );
  };
  dialog(
    "Earlier versions",
    h(
      "div",
      {class: "versions"},
      h(
        "ul",
        {},
        list.map(v =>
          h(
            "li",
            {},
            button(`Version ${v.version}`, () => look(v), {class: "link-btn"}),
            h("span", {class: "muted small"}, when(v.created)),
          ),
        ),
      ),
      shown,
    ),
    {wide: true},
  );
}
async function share(m) {
  const {teams} = await get("/me").then(me =>
      me.teams.length || me.everywhere.length === 0
        ? me
        : get("/organization").then(o => ({teams: o.teams.map(t => ({...t, permissions: ["work.edit"]}))})),
    ),
    able = teams.filter(t => t.permissions.includes("work.edit"));
  const personal = !able.length,
    to = select(
      [["", "Only me"], ...(personal ? [["personal", "Everyone who uses this copy"]] : able.map(t => [t.id, t.name]))],
      m.shared ? m.team : "",
    );
  dialog(
    "Share",
    [
      field("Who can read it", to),
      h(
        "p",
        {class: "muted small"},
        m.kind === "view"
          ? "Everyone sees only the numbers and items that they may see, so a view can look different for two people."
          : "The team can read the text. Links open only for people who may see the item behind them.",
      ),
    ],
    {
      label: "Save",
      submit: async () => {
        await post(`/made/${m.id}/share`, {team: to.value});
        toast(to.value ? "Shared. Copy the address of this page to send it" : "Only you can see it now");
        await open(m.id);
      },
    },
  );
}
function edit(m) {
  const title = input({value: m.title, maxlength: 160}),
    text = area({value: m.content.text || "", rows: 18, maxlength: 300000});
  dialog("Change", [field("Title", title), m.kind === "document" ? field("Text", text) : null], {
    wide: m.kind === "document",
    submit: async () => {
      await put(
        "/made/" + m.id,
        m.kind === "document"
          ? {title: title.value, content: {...m.content, text: text.value}, version: m.version}
          : {title: title.value},
      );
      await open(m.id);
    },
  });
}
export async function open(id) {
  all = await get("/made");
  const stale = all.own.filter(m => m.stale),
    clear = () =>
      confirmDialog("Move these views to the bin?", stale.map(m => m.title).join(", "), "Move to the bin", async () => {
        for (const m of stale) await del("/made/" + m.id);
        await open();
      });
  if (!id)
    return layout({
      list: listing(),
      main: [
        head(
          "Made with you",
          "",
          [
            button("New view", view, {symbol: "chart"}),
            button("New table", tabled, {symbol: "list-checks"}),
            button("New document", write, {symbol: "plus"}),
          ],
          {list: true},
        ),
        scroll(
          "Made with you",
          stale.length
            ? h(
                "p",
                {class: "note pad-note"},
                `${stale.length === 1 ? "One view was" : `${stale.length} views were`} not opened for 90 days. `,
                button("Delete", clear, {class: "link-btn"}),
              )
            : null,
          all.own.length || all.shared.length
            ? h(
                "ul",
                {class: "made-grid"},
                [...all.own, ...all.shared].map(m =>
                  h(
                    "li",
                    {},
                    h(
                      "a",
                      {class: "made", href: "#made/" + m.id},
                      h("span", {class: "made-icon"}, icon(SYMBOL[m.kind])),
                      h(
                        "span",
                        {class: "grow"},
                        h("strong", {}, m.title),
                        h(
                          "span",
                          {class: "small muted"},
                          `${NAME[m.kind]}${m.own ? "" : " by " + m.author}, ${when(m.updated)}${m.shared && m.own ? ", shared" : ""}`,
                        ),
                      ),
                    ),
                  ),
                ),
              )
            : empty(
                "Nothing here yet",
                "Keep an answer from a chat, write notes after a meeting, put a view together from your numbers, or write a document yourself.",
                button("Make a view", view, {kind: "primary"}),
                button("Write a document", write),
              ),
        ),
      ],
    });
  const m = await get("/made/" + id);
  const remove = () =>
    bin("/made/" + id, async () => {
      location.hash = "made";
      await open();
      document.dispatchEvent(new Event("pins"));
    });
  const tools = m.own
    ? [
        button(m.pinned ? "Unpin" : "Pin", async () => {
          await put("/made/" + id, {pinned: !m.pinned});
          await open(id);
          document.dispatchEvent(new Event("pins"));
        }),
        button("Share", () => share(m)),
        iconButton("history", "Earlier versions", () => versions(m)),
        iconButton("pencil", m.kind === "sheet" ? "Rename" : "Change", () => edit(m)),
        iconButton("trash-2", "Delete", remove),
      ]
    : [];
  let body,
    more = [];
  if (m.kind === "view") {
    const views = await import("./views.js");
    [body, more] = await views.parts(m, () => open(id));
  } else {
    const save = kinds => button("Save as", () => saveAs(kinds, k => `/made/${id}/file/${k}`), {symbol: "download"});
    if (m.kind === "sheet") {
      const now = editing === id && m.own;
      body = now
        ? sheet.change(m, () => {
            editing = null;
            return open(id);
          })
        : await sheet.read(m);
      more = now
        ? []
        : [
            m.own
              ? button("Change cells", () => {
                  editing = id;
                  return open(id);
                })
              : null,
            save(["xlsx", "csv", "pdf"]),
          ];
    } else {
      body = h("article", {class: "prose document"}, markdown(m.content.text, {links: false}));
      more = [save(["docx", "pdf", "md"]), button("Print", () => print())];
    }
  }
  layout({
    list: listing(id),
    main: [
      head(
        m.title,
        m.own ? (m.shared ? "Shared with your team" : "Only you see this") : `By ${m.author}`,
        h("div", {class: "btn-row head-tools"}, more, tools),
        {list: true},
      ),
      scroll(m.title, body),
    ],
  });
}
