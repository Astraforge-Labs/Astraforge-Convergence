// SPDX-License-Identifier: AGPL-3.0-only
// The files that a person gave to a chat. Only this person sees them.
import {
  act,
  ApiError,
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
} from "./ui.js";

const MOST = 20 * 1024 * 1024,
  WIDEST = 2000;
export const LOOK = {pdf: "PDF", docx: "Word", xlsx: "Excel", pptx: "PowerPoint", picture: "Picture", text: "Text"};
export const size = n =>
  n < 1024
    ? `${n} B`
    : n < 1048576
      ? `${Math.round(n / 1024)} KB`
      : n < 1048576000
        ? `${(n / 1048576).toFixed(1)} MB`
        : `${+(n / 1073741824).toFixed(1)} GB`;
const address = f => `/api/my-files/${f.id}/content`;
/** A small picture of a picture, and otherwise a sign for the kind. */
export const face = f =>
  f.look === "picture" && f.id && !f.gone
    ? h("img", {class: "face", src: address(f), alt: "", loading: "lazy"})
    : icon(f.look === "xlsx" ? "chart" : f.look === "text" ? "file-code" : "file-text", true);

/** Photos often hold the place where they were taken. Drawing them again takes that out, and makes them small enough for the model. */
async function lighter(file) {
  const photo = file.type === "image/jpeg";
  if (!photo && !(["image/png", "image/webp"].includes(file.type) && file.size > 3_500_000)) return file;
  try {
    const picture = await createImageBitmap(file),
      part = Math.min(1, WIDEST / Math.max(picture.width, picture.height)),
      canvas = h("canvas", {width: Math.round(picture.width * part), height: Math.round(picture.height * part)}),
      pen = canvas.getContext("2d");
    pen.fillStyle = "#fff";
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.drawImage(picture, 0, 0, canvas.width, canvas.height);
    const made = await new Promise(done => canvas.toBlob(done, "image/jpeg", 0.9));
    return made ? new File([made], file.name.replace(/\.(png|webp)$/i, ".jpg"), {type: "image/jpeg"}) : file;
  } catch {
    return file;
  } // the server says what is wrong with it
}
export async function upload(given, conversation) {
  const file = await lighter(given);
  if (file.size > MOST) throw new Error(`${file.name} is larger than 20 MB.`);
  const data = await new Promise((done, failed) => {
    const r = new FileReader();
    r.onload = () => done(String(r.result).split(",")[1] || "");
    r.onerror = () => failed(new Error(`${file.name} could not be read.`));
    r.readAsDataURL(file);
  });
  return post("/my-files", {name: file.name, data, conversation});
}
/** Files that were dropped on a part of the page, or pasted into it. */
export function takes(node, use) {
  let inside = 0;
  const show = on => node.classList.toggle("dropping", on),
    holds = e => [...(e.dataTransfer?.types || [])].includes("Files");
  node.addEventListener("dragenter", e => {
    if (holds(e)) {
      e.preventDefault();
      inside++;
      show(true);
    }
  });
  node.addEventListener("dragover", e => {
    if (holds(e)) e.preventDefault();
  });
  node.addEventListener("dragleave", e => {
    if (holds(e) && --inside <= 0) {
      inside = 0;
      show(false);
    }
  });
  node.addEventListener("drop", e => {
    if (!holds(e)) return;
    e.preventDefault();
    inside = 0;
    show(false);
    use([...e.dataTransfer.files]);
  });
  node.addEventListener("paste", e => {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) {
      e.preventDefault();
      use(files);
    }
  });
}
/** The files of a message. One that was deleted keeps its name. */
export const shown = files =>
  files?.length
    ? h(
        "div",
        {class: "msg-files"},
        files.map(f =>
          f.gone
            ? h(
                "span",
                {class: "chip", title: "This file was deleted"},
                face(f),
                h("span", {class: "truncate"}, f.name),
                h("span", {class: "muted"}, "deleted"),
              )
            : h(
                "a",
                {class: f.look === "picture" ? "msg-picture" : "chip", href: "#files/" + f.id, title: f.name},
                f.look === "picture"
                  ? h("img", {src: address(f), alt: f.name, loading: "lazy"})
                  : [face(f), h("span", {class: "truncate"}, f.name)],
              ),
        ),
      )
    : null;

/** Lets someone choose from what is there already. */
export async function choose(use) {
  const {files} = await get("/my-files");
  if (!files.length) return toast("You have no files yet. Add one with the paper clip.");
  const boxes = files.slice(0, 100).map(f => [f, h("input", {type: "checkbox"})]),
    search = input({placeholder: "Search", "aria-label": "Search your files"});
  const rows = boxes.map(([f, box]) =>
    h(
      "label",
      {class: "check-row"},
      box,
      face(f),
      h("span", {class: "grow truncate"}, f.name),
      h("span", {class: "muted small"}, when(f.created)),
    ),
  );
  search.addEventListener("input", () =>
    rows.forEach((r, n) => {
      r.hidden = !boxes[n][0].name.toLowerCase().includes(search.value.toLowerCase());
    }),
  );
  dialog("Add from my files", [search, h("div", {class: "file-choice"}, rows)], {
    label: "Add",
    submit: () => use(boxes.filter(([, box]) => box.checked).map(([f]) => f)),
  });
}

const FORMATS = {
  docx: ["Word", "To write on"],
  pdf: ["PDF", "To send or print"],
  xlsx: ["Excel", "The tables, with their formulas"],
  md: ["Markdown", "Plain text"],
  csv: ["CSV", "The first sheet as plain text"],
};
/** Gets a file from the server. When it cannot be made, the reason is shown and nothing is saved. */
async function fetchFile(path) {
  const answer = await fetch("/api" + path);
  if (!answer.ok)
    throw new ApiError((await answer.json().catch(() => ({}))).error || "The file could not be made.", answer.status);
  hand(
    await answer.blob(),
    decodeURIComponent((answer.headers.get("Content-Disposition") || "").split("UTF-8''")[1] || "file"),
  );
}
function hand(content, name) {
  const url = URL.createObjectURL(content);
  h("a", {href: url, download: name}).click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
export const download = (text, name) => hand(new Blob([text], {type: "text/plain;charset=utf-8"}), name);
/** "Save as": `path` makes the address for a format. */
export function saveAs(kinds, path, title = "Save as") {
  const box = h(
    "div",
    {class: "save-as"},
    kinds.map(k => {
      const node = h(
        "button",
        {type: "button", class: "btn"},
        icon("download", true),
        h("span", {}, h("strong", {}, FORMATS[k][0]), h("small", {}, FORMATS[k][1])),
      );
      node.addEventListener(
        "click",
        act(node, async () => {
          await fetchFile(path(k));
          box.closest("dialog").close();
        }),
      );
      return node;
    }),
  );
  dialog(title, box);
}
/** Small buttons for a document or a table that the AI has made. */
export const saveLinks = made =>
  h(
    "span",
    {class: "btn-row"},
    (made.kind === "sheet" ? ["xlsx", "pdf"] : ["docx", "pdf"]).map(k =>
      button(FORMATS[k][0], () => fetchFile(`/made/${made.id}/file/${k}`), {symbol: "download"}),
    ),
  );

let words = "",
  kind = "",
  again;
async function add(list) {
  for (const f of list) {
    toast(`Adding ${f.name}`);
    try {
      await upload(f);
    } catch (error) {
      toast(error.message);
      await page();
      return;
    }
  }
  toast(list.length === 1 ? "File added" : `${list.length} files added`);
  await page();
}
const picker = () =>
  h("input", {
    type: "file",
    multiple: true,
    hidden: true,
    onchange: e => {
      const list = [...e.target.files];
      e.target.value = "";
      add(list);
    },
  });
function remove(f, then) {
  confirmDialog(
    "Delete this file?",
    `${f.name} is deleted for good, also for the AI. Conversations keep its name.`,
    "Delete",
    async () => {
      await del("/my-files/" + f.id);
      await then();
      toast("File deleted");
    },
  );
}
async function page() {
  const {files, made, space} = await get(`/my-files?text=${encodeURIComponent(words)}&look=${kind}`),
    pick = picker(),
    part = Math.min(100, Math.round((space.used / space.limit) * 100));
  const search = input({
      value: words,
      placeholder: "Search names and text",
      "aria-label": "Search names and text",
      type: "search",
    }),
    looks = select([["", "Every kind"], ["made", "Made in AstraForge"], ...Object.entries(LOOK)], kind, {
      "aria-label": "Kind",
    });
  const fill = async () => {
    [words, kind] = [search.value.trim(), looks.value];
    await page();
    const box = document.querySelector(".file-search input");
    box?.focus();
    box?.setSelectionRange(words.length, words.length);
  };
  search.addEventListener("input", () => {
    clearTimeout(again);
    again = setTimeout(fill, 300);
  });
  looks.addEventListener("change", fill);
  const own = m =>
    h(
      "tr",
      {},
      h(
        "td",
        {class: "wrap"},
        h(
          "a",
          {class: "file-name", href: "#made/" + m.id},
          icon(m.look === "sheet" ? "list-checks" : "file-text", true),
          h("span", {}, m.name),
        ),
      ),
      h("td", {class: "muted"}, m.look === "sheet" ? "Table" : "Document"),
      h("td", {class: "num"}, size(m.size)),
      h("td", {class: "muted"}, when(m.created)),
      h(
        "td",
        {class: "wrap"},
        m.talk ? h("a", {href: "#chat/" + m.conversation_id}, m.talk) : h("span", {class: "muted"}, "No chat"),
      ),
      h(
        "td",
        {},
        iconButton("download", "Save " + m.name + " as a file", () =>
          saveAs(m.look === "sheet" ? ["xlsx", "csv", "pdf"] : ["docx", "pdf", "md"], k => `/made/${m.id}/file/${k}`),
        ),
      ),
    );
  const given = f =>
    h(
      "tr",
      {},
      h("td", {class: "wrap"}, h("a", {class: "file-name", href: "#files/" + f.id}, face(f), h("span", {}, f.name))),
      h("td", {class: "muted"}, LOOK[f.look]),
      h("td", {class: "num"}, size(f.size)),
      h("td", {class: "muted"}, when(f.created)),
      h(
        "td",
        {class: "wrap"},
        f.conversation_id
          ? h("a", {href: "#chat/" + f.conversation_id}, f.talk)
          : h("span", {class: "muted"}, "No chat"),
      ),
      h(
        "td",
        {},
        h(
          "div",
          {class: "btn-row"},
          h(
            "a",
            {
              class: "icon-btn",
              href: address(f),
              download: f.name,
              title: "Download",
              "aria-label": "Download " + f.name,
            },
            icon("download"),
          ),
          iconButton("trash-2", "Delete " + f.name, () => remove(f, page)),
        ),
      ),
    );
  const list =
    files.length || made.length
      ? table(
          ["Name", "Kind", "Size", "Changed", "Came with", "Action"],
          [...files.map(f => [f.created, given(f)]), ...made.map(m => [m.created, own(m)])]
            .sort((a, b) => b[0] - a[0])
            .map(r => r[1]),
        )
      : words || kind
        ? empty("Nothing found", "No file has these words in its name or its text.")
        : empty(
            "No files yet",
            "What you give to a chat stays here, and so does what it makes for you: documents, tables, pictures and every kind of text or code. Only you can see it.",
            button("Add files", () => pick.click(), {kind: "primary"}),
          );
  const body = scroll(
    "My files",
    h(
      "div",
      {class: "filter-bar file-search"},
      h("span", {class: "input-icon grow"}, icon("search", true), search),
      looks,
      h(
        "div",
        {class: "file-space"},
        h("div", {class: "meter", vars: {"--value": part + "%"}, "data-state": part > 90 ? "near" : ""}, h("i")),
        h("span", {class: "muted small num"}, `${size(space.used)} of ${size(space.limit)}`),
      ),
    ),
    list,
    pick,
  );
  takes(body, add);
  layout({
    main: [
      head("My files", "Only you see this list", [
        button("Add files", () => pick.click(), {kind: "primary", symbol: "plus"}),
      ]),
      body,
    ],
  });
}
export async function open(id) {
  if (!id || id.startsWith("?")) {
    if (id) words = new URLSearchParams(id.slice(1)).get("text") || "";
    return page();
  }
  const f = await get("/my-files/" + id);
  const rename = () => {
    const name = input({value: f.name, maxlength: 150});
    dialog("Rename", field("Name", name), {
      submit: async () => {
        await put("/my-files/" + id, {name: name.value});
        await open(id);
      },
    });
  };
  const about = [
    LOOK[f.look],
    f.pages
      ? `${f.pages} ${f.look === "xlsx" ? (f.pages === 1 ? "sheet" : "sheets") : f.look === "pptx" ? "slides" : f.pages === 1 ? "page" : "pages"}`
      : "",
    size(f.size),
    "added " + when(f.created),
  ]
    .filter(Boolean)
    .join(", ");
  const ask = async () => (await import("./chat.js")).hand([f]);
  layout({
    main: [
      head(
        f.name,
        about,
        h(
          "div",
          {class: "btn-row head-tools"},
          may("model.use") ? button("Ask about it", ask, {kind: "primary"}) : null,
          h("a", {class: "btn", href: address(f), download: f.name}, "Download"),
          iconButton("pencil", "Rename", rename),
          iconButton("trash-2", "Delete", () =>
            remove(f, () => {
              location.hash = "files";
            }),
          ),
        ),
      ),
      scroll(
        f.name,
        h(
          "div",
          {class: "file-page"},
          h(
            "p",
            {},
            h("a", {href: "#files"}, "All my files"),
            f.conversation_id ? [" · ", h("a", {href: "#chat/" + f.conversation_id}, "The chat it came with")] : null,
          ),
          f.note ? h("p", {class: "note"}, icon("info", true), h("span", {}, f.note)) : null,
          f.look === "picture"
            ? h("img", {class: "file-picture", src: address(f), alt: f.name})
            : f.text
              ? [
                  f.look === "text" ? null : h("p", {class: "muted small"}, "This is the text that the AI reads."),
                  h("pre", {class: "file-text"}, f.text),
                  f.letters > f.text.length
                    ? h(
                        "p",
                        {class: "muted small"},
                        `These are the first ${f.text.length.toLocaleString()} of ${f.letters.toLocaleString()} letters. Download the file to see all of it.`,
                      )
                    : null,
                ]
              : null,
        ),
      ),
    ],
  });
}
