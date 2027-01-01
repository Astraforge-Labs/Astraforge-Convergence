// SPDX-License-Identifier: AGPL-3.0-only
// Files that a team shares, in folders.
import {
  area,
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
  may,
  post,
  put,
  scroll,
  select,
  table,
  toast,
  when,
} from "/js/ui.js";
import {LOOK, face, size, takes} from "/js/files.js";
import {markdown} from "/js/markdown.js";

const address = i => `/api/shelf-items/${i.id}/content`,
  MOST = 20 * 1024 * 1024;
const read = file =>
  new Promise((done, failed) => {
    const r = new FileReader();
    r.onload = () => done(String(r.result).split(",")[1] || "");
    r.onerror = () => failed(new Error(`${file.name} could not be read.`));
    r.readAsDataURL(file);
  });
const kinds = i => [LOOK[i.look], size(i.size)].filter(Boolean).join(", ");
let all = [],
  words = "";

function listing(current) {
  const teams = [...new Set(all.map(s => s.team_name))];
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow"}, "Team files"),
      may("work.edit") ? iconButton("plus", "New folder", newShelf) : null,
    ),
    h(
      "div",
      {class: "scroll"},
      teams.map(team =>
        h(
          "section",
          {class: "group"},
          h("h3", {}, team),
          all
            .filter(s => s.team_name === team)
            .map(s =>
              h(
                "a",
                {class: "item", href: "#shelves/" + s.id, "aria-current": s.id === current ? "true" : null},
                icon("folder", true),
                h("span", {class: "truncate grow"}, s.name),
                h("span", {class: "muted small"}, s.items || ""),
              ),
            ),
        ),
      ),
    ),
  ];
}
async function newShelf() {
  const me = await get("/me"),
    teams = me.everywhere.includes("work.edit")
      ? (await get("/organization")).teams
      : me.teams.filter(t => t.permissions.includes("work.edit")),
    team = select(teams.map(t => [t.id, t.name])),
    name = input({maxlength: 80, placeholder: "Contracts"});
  if (!teams.length) return toast("You may not change the files of any team.");
  dialog(
    "New team folder",
    [
      field("Team", team),
      field("Name", name),
      h(
        "p",
        {class: "muted small"},
        "Everyone in the team who sees its projects can read it. Who may change tickets may change the files.",
      ),
    ],
    {
      label: "Make the folder",
      submit: async () => {
        const made = await post("/shelves", {team: team.value, name: name.value});
        location.hash = "shelves/" + made.id;
      },
    },
  );
}
async function addFiles(shelf, files, again) {
  for (const f of files) {
    if (f.size > MOST) {
      toast(`${f.name} is larger than 20 MB.`);
      continue;
    }
    toast("Adding " + f.name);
    try {
      await post(`/shelves/${shelf.id}/items`, {name: f.name, data: await read(f)});
    } catch (error) {
      toast(error.message);
      break;
    }
  }
  await again();
}
async function fromMine(shelf, again) {
  const [{files}, made] = await Promise.all([get("/my-files"), get("/made")]),
    rows = [
      ...files.map(f => ["file", f.id, f.name, face(f)]),
      ...made.own.filter(m => m.kind !== "view").map(m => ["document", m.id, m.title, icon("file-text", true)]),
    ];
  if (!rows.length) return toast("You have no files and no documents yet.");
  const boxes = rows.map(r => h("input", {type: "checkbox"}));
  dialog(
    "Add a copy of something of yours",
    [
      h("p", {class: "muted small"}, "The team gets a copy. Yours stays as it is."),
      h(
        "div",
        {class: "file-choice"},
        rows.map((r, n) => h("label", {class: "check-row"}, boxes[n], r[3], h("span", {class: "grow truncate"}, r[2]))),
      ),
    ],
    {
      label: "Add",
      submit: async () => {
        for (const [n, r] of rows.entries())
          if (boxes[n].checked) await post(`/shelves/${shelf.id}/items`, {[r[0]]: r[1]});
        await again();
      },
    },
  );
}
function write(shelf, again) {
  const name = input({maxlength: 140}),
    text = area({rows: 16, maxlength: 300000});
  dialog(
    "New document",
    [field("Name", name), field("Text", text, "A line that starts with # is a heading, one with - a list.")],
    {
      wide: true,
      submit: async () => {
        const made = await post(`/shelves/${shelf.id}/items`, {name: name.value, text: text.value});
        location.hash = `shelves/${shelf.id}/${made.id}`;
      },
    },
  );
}
function removed(shelf, again) {
  dialog(
    "Deleted in the last 30 days",
    h(
      "ul",
      {class: "plain-list stack"},
      shelf.removed.map(i =>
        h(
          "li",
          {class: "row"},
          face({look: i.look}),
          h(
            "span",
            {class: "grow"},
            i.name,
            h("div", {class: "small muted"}, `By ${i.removed_by}, ${when(i.removed)}`),
          ),
          shelf.may
            ? button("Bring back", async event => {
                await post(`/shelf-items/${i.id}/restore`);
                event.target.closest("dialog").close();
                await again();
              })
            : null,
        ),
      ),
    ),
  );
}
async function folder(id) {
  const shelf = await get(`/shelves/${id}${words ? "?text=" + encodeURIComponent(words) : ""}`),
    again = () => open(id),
    pick = h("input", {
      type: "file",
      multiple: true,
      hidden: true,
      onchange: event => addFiles(shelf, [...event.target.files], again),
    });
  const search = input({
    value: words,
    placeholder: "Search names and texts",
    "aria-label": "Search this folder",
    onkeydown: event => {
      if (event.key === "Enter") {
        words = search.value.trim();
        again();
      }
    },
  });
  const rename = () => {
    const name = input({value: shelf.name, maxlength: 80});
    dialog("Rename the folder", field("Name", name), {
      submit: async () => {
        await put("/shelves/" + id, {name: name.value});
        await again();
      },
    });
  };
  const body = scroll(
    shelf.name,
    h(
      "div",
      {class: "shelf-drop"},
      h(
        "div",
        {class: "toolbar"},
        h("span", {class: "input-icon"}, icon("search", true), search),
        h("span", {class: "grow"}),
        h("span", {class: "muted small"}, `${size(shelf.space.used)} of ${size(shelf.space.limit)} used by the team`),
        shelf.removed.length ? button(`Deleted (${shelf.removed.length})`, () => removed(shelf, again)) : null,
      ),
      shelf.items.length
        ? table(
            ["Name", "Kind", "Changed", "By"],
            shelf.items.map(i =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {},
                  h(
                    "a",
                    {class: "row", href: `#shelves/${id}/${i.id}`},
                    face({look: i.look}),
                    h("span", {class: "truncate"}, i.name),
                  ),
                ),
                h("td", {}, kinds(i)),
                h("td", {class: "muted"}, when(i.updated)),
                h("td", {}, i.author),
              ),
            ),
          )
        : empty(
            words ? "Nothing fits" : "Nothing here yet",
            words
              ? "Look with other words, or clear the search."
              : shelf.may
                ? "Drop files here, add something of yours, or write a document."
                : "Someone who may change this folder can add files.",
          ),
    ),
    pick,
  );
  if (shelf.may) takes(body, files => addFiles(shelf, files, again));
  layout({
    list: listing(id),
    main: [
      head(
        shelf.name,
        "",
        shelf.may
          ? [
              button("Add files", () => pick.click(), {kind: "primary", symbol: "plus"}),
              button("Add from mine", () => fromMine(shelf, again)),
              button("Write a document", () => write(shelf, again)),
              iconButton("pencil", "Rename the folder", rename),
              iconButton("trash-2", "Delete the folder", () =>
                confirmDialog("Delete this folder?", "Only an empty folder can be deleted.", "Delete", async () => {
                  await del("/shelves/" + id);
                  location.hash = "shelves";
                }),
              ),
            ]
          : [],
        {list: true},
      ),
      body,
    ],
  });
}
async function file(shelf, id) {
  const f = await get("/shelf-items/" + id),
    again = () => file(shelf, id),
    pick = h("input", {
      type: "file",
      hidden: true,
      onchange: async event => {
        const given = event.target.files[0];
        if (!given) return;
        try {
          await put("/shelf-items/" + id, {data: await read(given), name: f.name, version: f.version});
          toast("This version counts now");
        } catch (error) {
          toast(error.message);
        }
        await again();
      },
    });
  const edit = () => {
    const text = area({value: f.text, rows: 20, maxlength: 300000});
    dialog(f.name, field("Text", text), {
      wide: true,
      submit: async () => {
        await put("/shelf-items/" + id, {text: text.value, name: f.name, version: f.version});
        await again();
      },
    });
  };
  const move = () => {
    const name = input({value: f.name, maxlength: 150}),
      to = select(
        all.filter(s => s.team === f.team).map(s => [s.id, s.name]),
        f.shelf,
      );
    dialog("Rename or move", [field("Name", name), field("Folder", to)], {
      submit: async () => {
        await put("/shelf-items/" + id, {name: name.value, shelf: to.value});
        location.hash = `shelves/${to.value}/${id}`;
        if (to.value === shelf) await again();
      },
    });
  };
  const versions = () =>
    dialog(
      "Earlier versions",
      h(
        "ul",
        {class: "plain-list stack"},
        f.versions.map(v =>
          h(
            "li",
            {class: "row"},
            h(
              "span",
              {class: "grow"},
              `Version ${v.version}, ${size(v.size)}`,
              h("div", {class: "small muted"}, `${v.author}, ${when(v.created)}`),
            ),
            h("a", {class: "btn", href: `${address(f)}?version=${v.version}`, download: v.name}, "Download"),
          ),
        ),
      ),
    );
  const ask = async () => {
    const mine = await post(`/shelf-items/${id}/own`);
    (await import("/js/chat.js")).hand([mine]);
  };
  layout({
    list: listing(shelf),
    main: [
      head(
        f.name,
        `${kinds(f)}, version ${f.version} by ${f.author}, ${when(f.updated)}`,
        [
          may("model.use") ? button("Ask about it", ask, {kind: "primary"}) : null,
          h("a", {class: "btn", href: address(f), download: f.name}, "Download"),
          f.may && f.writable && !f.longer ? button("Change", edit) : null,
          f.may ? button("New version", () => pick.click()) : null,
          f.versions.length ? iconButton("history", "Earlier versions", versions) : null,
          f.may ? iconButton("pencil", "Rename or move", move) : null,
          f.may
            ? iconButton("trash-2", "Delete", () =>
                confirmDialog("Delete this file?", "It can come back for 30 days.", "Delete", async () => {
                  await del("/shelf-items/" + id);
                  location.hash = "shelves/" + shelf;
                }),
              )
            : null,
        ],
        {list: true},
      ),
      scroll(
        f.name,
        h(
          "div",
          {class: "shelf-page stack"},
          h("p", {}, h("a", {href: "#shelves/" + shelf}, `All files in ${f.shelf_name}`)),
          f.note ? h("p", {class: "note"}, icon("info", true), h("span", {}, f.note)) : null,
          f.look === "picture"
            ? h("img", {class: "file-picture", src: address(f), alt: f.name})
            : !f.text
              ? empty("Nothing to show", "Download the file to see it.")
              : /\.md$/i.test(f.name)
                ? h("div", {class: "prose document"}, markdown(f.text, {links: false}))
                : h("pre", {class: "file-text shelf-text", tabindex: 0}, f.text),
        ),
        pick,
      ),
    ],
  });
}
export async function open(id, item) {
  ({shelves: all} = await get("/shelves"));
  if (id && item) return file(id, item);
  if (id) return folder(id);
  words = "";
  layout({
    list: all.length ? listing() : null,
    main: [
      head(
        "Team files",
        "",
        may("work.edit") ? [button("New folder", newShelf, {kind: "primary", symbol: "plus"})] : [],
        {list: !!all.length},
      ),
      scroll(
        "Team files",
        all.length
          ? empty("Choose a folder", "Each folder belongs to one team. Everyone in it can read what it holds.")
          : empty(
              "No team folder yet",
              "A folder holds the files and documents that a team works with. Everyone in the team can read them, and earlier versions stay.",
              may("work.edit") ? button("Make the first folder", newShelf, {kind: "primary"}) : null,
            ),
      ),
    ],
  });
}
