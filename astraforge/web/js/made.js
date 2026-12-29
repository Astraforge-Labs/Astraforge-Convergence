// SPDX-License-Identifier: AGPL-3.0-only
// Documents and views that people made here. They are private until someone shares them with a team.
import {area, button, confirmDialog, del, dialog, empty, field, get, h, head, icon, iconButton, input, layout, post, put, scroll, select, toast, when} from "./ui.js";
import {download} from "./chat.js";
import {markdown} from "./markdown.js";

const NAME = {document: "Document", view: "View"}, SYMBOL = {document: "file-text", view: "chart"};
let all = null;

function rows(title, items, chosen) {
  return items.length ? h("section", {class: "group"}, h("h3", {}, title), items.map(m => h("a", {class: "item", href: "#made/" + m.id, "aria-current": m.id === chosen ? "true" : null}, icon(SYMBOL[m.kind], true), h("span", {class: "truncate grow"}, m.title), m.pinned ? h("span", {class: "sr-only"}, ", pinned") : null))) : null;
}
const listing = chosen => [h("div", {class: "head"}, h("h2", {class: "grow"}, "Made with you"), iconButton("chart", "New view", view), iconButton("square-pen", "New document", write)), h("div", {class: "scroll"}, rows("Pinned", all.own.filter(m => m.pinned), chosen), rows("Yours", all.own.filter(m => !m.pinned), chosen), rows("Shared with you", all.shared, chosen))];
const view = async () => (await import("./views.js")).create();
export function write() {
  const title = input({maxlength: 160}), text = area({rows: 12, maxlength: 300000});
  dialog("New document", [field("Title", title), field("Text", text, "You can use Markdown: # for a heading, - for a list, ** for bold.")], {label: "Keep", wide: true, submit: async () => { const made = await post("/made", {kind: "document", title: title.value, content: {text: text.value}}); location.hash = "made/" + made.id; }});
}
async function share(m) {
  const {teams} = await get("/me").then(me => me.teams.length || me.everywhere.length === 0 ? me : get("/organization").then(o => ({teams: o.teams.map(t => ({...t, permissions: ["work.edit"]}))}))), able = teams.filter(t => t.permissions.includes("work.edit"));
  const personal = !able.length, to = select([["", "Only me"], ...(personal ? [["personal", "Everyone who uses this copy"]] : able.map(t => [t.id, t.name]))], m.shared ? m.team : "");
  dialog("Share", [field("Who can read it", to), h("p", {class: "muted small"}, m.kind === "view" ? "Everyone sees only the numbers and items that they may see, so a view can look different for two people." : "The team can read the text. Links open only for people who may see the item behind them.")], {label: "Save", submit: async () => { await post(`/made/${m.id}/share`, {team: to.value}); toast(to.value ? "Shared. Copy the address of this page to send it" : "Only you can see it now"); await open(m.id); }});
}
function edit(m) {
  const title = input({value: m.title, maxlength: 160}), text = area({value: m.content.text || "", rows: 18, maxlength: 300000});
  dialog("Change", [field("Title", title), m.kind === "document" ? field("Text", text) : null], {wide: true, submit: async () => { await put("/made/" + m.id, m.kind === "document" ? {title: title.value, content: {...m.content, text: text.value}, version: m.version} : {title: title.value}); await open(m.id); }});
}
export async function open(id) {
  all = await get("/made");
  const stale = all.own.filter(m => m.stale), clear = () => confirmDialog("Delete these views?", stale.map(m => m.title).join(", "), "Delete", async () => { for (const m of stale) await del("/made/" + m.id); await open(); });
  if (!id) return layout({list: listing(), main: [head("Made with you", "", [button("New view", view, {symbol: "chart"}), button("New document", write, {symbol: "plus"})], {list: true}), scroll("Made with you", stale.length ? h("p", {class: "note pad-note"}, `${stale.length === 1 ? "One view was" : `${stale.length} views were`} not opened for 90 days. `, button("Delete", clear, {class: "link-btn"})) : null, all.own.length || all.shared.length ? h("ul", {class: "made-grid"}, [...all.own, ...all.shared].map(m => h("li", {}, h("a", {class: "made", href: "#made/" + m.id}, h("span", {class: "made-icon"}, icon(SYMBOL[m.kind])), h("span", {class: "grow"}, h("strong", {}, m.title), h("span", {class: "small muted"}, `${NAME[m.kind]}${m.own ? "" : " by " + m.author}, ${when(m.updated)}${m.shared && m.own ? ", shared" : ""}`))))))
    : empty("Nothing here yet", "Keep an answer from a chat, write notes after a meeting, put a view together from your numbers, or write a document yourself.", button("Make a view", view, {kind: "primary"}), button("Write a document", write)))]});
  const m = await get("/made/" + id);
  const remove = () => confirmDialog("Delete this?", "It cannot be brought back.", "Delete", async () => { await del("/made/" + id); location.hash = "made"; document.dispatchEvent(new Event("pins")); });
  const tools = m.own ? [button(m.pinned ? "Unpin" : "Pin", async () => { await put("/made/" + id, {pinned: !m.pinned}); await open(id); document.dispatchEvent(new Event("pins")); }), button("Share", () => share(m)), iconButton("pencil", "Change", () => edit(m)), iconButton("trash-2", "Delete", remove)] : [];
  let body, more = [];
  if (m.kind === "view") { const views = await import("./views.js"); [body, more] = await views.parts(m, () => open(id)); }
  else { body = h("article", {class: "prose document"}, markdown(m.content.text, {links: false})); more = [iconButton("download", "Save as Markdown", () => download(`# ${m.title}\n\n${m.content.text}`, m.title.replace(/[^\p{L}\p{N} _-]+/gu, "").trim().slice(0, 60) + ".md"))]; }
  layout({list: listing(id), main: [head(m.title, m.own ? m.shared ? "Shared with your team" : "Only you see this" : `By ${m.author}`, h("div", {class: "btn-row head-tools"}, more, tools), {list: true}), scroll(m.title, body)]});
}
