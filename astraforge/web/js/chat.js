// SPDX-License-Identifier: AGPL-3.0-only
// One conversation at a time, shown on its own page, on the first page, or beside any other page.
import {$, button, confirmDialog, del, dialog, facts, field, get, h, head, icon, iconButton, input, layout, may, offset, panel, post, put, recall, remember, say, showTalk, teamHeader, toast} from "./ui.js";
import * as home from "./home.js";
import {planCard, showLink} from "./agree.js";
import {markdown} from "./markdown.js";

const STARTERS = [["list-checks", "What needs me today?", "app.use"], ["clock", "Which tickets are late, and who owns them?", "work.read"], ["shield-alert", "What are our worst open security issues, and who owns them?", "scan.read"], ["rocket", "What stands in the way of the next release?", "pipeline.read"]];
const MAX_ATTACHMENT = 400_000;
let models = [], conversations = [], current = null, files = [], stopper = null, draft = "", filter = "", where = "page", day = null;  // where: "page", "home" or "side"

function group(seconds) {
  const day = new Date(seconds * 1000).setHours(0, 0, 0, 0), today = new Date().setHours(0, 0, 0, 0), gap = Math.round((today - day) / 86400000);
  return gap <= 0 ? "Today" : gap === 1 ? "Yesterday" : gap < 7 ? "Previous 7 days" : "Earlier";
}
function listView() {
  const box = h("div", {class: "scroll"}), search = input({placeholder: "Filter conversations", "aria-label": "Filter conversations", value: filter});
  const fill = () => {
    filter = search.value;
    const shown = conversations.filter(c => c.title.toLowerCase().includes(filter.toLowerCase())), groups = Map.groupBy ? Map.groupBy(shown, c => group(c.updated)) : shown.reduce((m, c) => m.set(group(c.updated), [...(m.get(group(c.updated)) || []), c]), new Map());
    box.replaceChildren(...[...groups].map(([name, items]) => h("section", {class: "group"}, h("h3", {}, name), items.map(c =>
      h("button", {type: "button", class: "item", "aria-current": c.id === current?.id ? "true" : null, onclick: () => { location.hash = "chat/" + c.id; }}, h("span", {class: "truncate"}, c.title))))));
    if (!shown.length) box.append(h("p", {class: "muted small pad"}, conversations.length ? "Nothing matches." : "No conversations yet."));
  };
  search.addEventListener("input", fill);
  fill();
  return [h("div", {class: "head"}, h("h2", {class: "grow"}, "Chat"), iconButton("square-pen", "New conversation", () => { current = null; location.hash = "home"; })),
    h("div", {class: "list-filter"}, h("span", {class: "input-icon"}, icon("search", true), search)), box];
}
const looks = list => h("div", {class: "looks small muted"}, icon("search", true), h("span", {}, "Looked at: " + list.map(([title, count]) => `${title} (${count})`).join(", ")));
/** Items that the answer names by a number which AstraForge did not give out. */
const unknown = m => m.work?.looks?.length ? [...m.content.replace(/`[^`]*`/g, "").matchAll(/\[(\d{1,4}(?:\s*,\s*\d{1,4})*)\](?!\()/g)].flatMap(x => x[1].split(",")).filter(n => !m.work.refs?.[n.trim()]).length : 0;
function answer(message, last, links) {
  const body = h("div", {class: "prose"}, markdown(message.content, {refs: message.work?.refs, links})), wrong = unknown(message);
  const notes = {length: "This answer was cut off.", stopped: "You stopped this answer.", filtered: "The provider blocked part of this answer."};
  const actions = h("div", {class: "msg-actions"}, iconButton("copy", "Copy answer", async () => { await navigator.clipboard.writeText(message.content); toast("Copied"); }), iconButton("file-text", "Keep as a document", () => keep(message)));
  if (last && ["length", "stopped"].includes(message.finish)) actions.append(button("Continue", () => send("Continue exactly where your last answer stopped. Do not repeat anything.")));
  return h("article", {class: "msg-ai"}, message.work?.looks?.length ? looks(message.work.looks) : null, body, (message.work?.shows || []).map(showLink), (message.work?.plans || []).map(id => planCard(id)), wrong ? h("p", {class: "note note-warning"}, icon("info", true), h("span", {}, "This answer names something that AstraForge did not look up. Check it before you rely on it.")) : null, notes[message.finish] && h("p", {class: "muted small"}, notes[message.finish]), actions);
}
const chosenModel = () => models.some(m => m.id === (current?.model_id || recall("model"))) ? current?.model_id || recall("model") : models[0]?.id;
/** The box to write in. There is only one of them on the screen. */
function composer(placeholder) {
  const box = h("textarea", {id: "message", rows: 2, placeholder, "aria-label": "Message", value: draft}), chosen = chosenModel();
  const picker = h("input", {type: "file", multiple: true, hidden: true, onchange: event => attach([...event.target.files]).then(() => { event.target.value = ""; })});
  const form = h("form", {class: "composer", id: "composer", onsubmit: event => { event.preventDefault(); send(); }}, h("div", {class: "chips", id: "chips", hidden: true}), box,
    h("div", {class: "composer-tools"}, iconButton("paperclip", "Attach a text file", () => picker.click()), iconButton("plug", "Add data from a connection", addData), picker,
      models.length ? h("select", {class: "pick", id: "model", "aria-label": "Model", onchange: event => { remember("model", event.target.value); measure(); }}, models.map(m => h("option", {value: m.id, selected: m.id === chosen}, m.name))) : null,
      h("span", {class: "grow"}), h("button", {class: "send", id: "send", "aria-label": "Send message", disabled: true}, icon("arrow-up"))));
  box.addEventListener("input", measure);
  box.addEventListener("keydown", event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!$("#send").disabled) form.requestSubmit(); } });
  return h("div", {class: "composer-wrap", hidden: !models.length}, h("div", {id: "chatNote"}), form, h("div", {class: "composer-foot"}, h("span", {}, "It sees only what you may see. Check important answers."), h("span", {class: "num", id: "room"})));
}
function thread() {
  const items = current?.messages || [], links = !items.some(m => m.work?.looks?.length);
  return h("div", {class: "scroll", id: "chatScroll", tabindex: "0", role: "region", "aria-label": "Conversation"}, items.length ? h("div", {class: "thread", id: "thread"}, items.map((m, i) => m.role === "user" ? h("div", {class: "msg-user"}, m.content) : answer(m, i === items.length - 1, links)))
    : h("div", {class: "thread talk-start"}, h("p", {class: "muted"}, "Ask about what you see here, or for something else."), STARTERS.filter(x => may(x[2])).map(([symbol, text]) => h("button", {type: "button", class: "btn", onclick: () => send(text)}, icon(symbol, true), text))));
}
const noModel = () => models.length ? null : h("div", {class: "home-try ask-model"}, h("p", {}, h("strong", {}, "Add an AI model, then ask for what you need here."), " A strong online model works best, with an API key or your ChatGPT plan. Choose one on your own machine when your data may not leave it."), may("model.manage") && button("Add a model", () => { location.hash = "models"; }, {kind: "primary"}));
/** Shows the end, also when a card below the answer needs a moment to load. It stops as soon as the person moves. */
function atEnd(scroller) {
  const down = () => { scroller.scrollTop = scroller.scrollHeight; }, watch = new ResizeObserver(down), stop = () => watch.disconnect();
  down();
  watch.observe(scroller.firstElementChild);
  for (const name of ["wheel", "touchmove", "keydown", "pointerdown"]) scroller.addEventListener(name, stop, {once: true, passive: true});
  setTimeout(stop, 4000);
}
function render() {
  if (where === "home" && !current) home.show(day, {box: composer(day.sentence.rule === "after" ? "Write what was said and decided" : "What do you need?"), again: () => open(), ask: text => send(text), write: text => { draft = text; $("#message").value = text; $("#message").focus(); measure(); }, missing: noModel(), models: models.length});
  else if (where === "side") {
    showTalk([h("div", {class: "head"}, h("h2", {class: "grow truncate"}, current?.title || "Chat"), current ? iconButton("square-pen", "New conversation", () => { current = null; draft = ""; render(); }) : null, current ? iconButton("external-link", "Open on its own page", () => { location.hash = "chat/" + current.id; }) : null, iconButton("x", "Close chat", () => { closeSide(); $("#askBtn")?.focus(); })),
      ...(models.length ? [thread(), composer("What do you need?")] : [h("div", {class: "scroll"}, noModel())])]);
  } else layout({list: listView(), side: current ? details() : null, main: [
    head(current?.title || "Chat", "", current ? [iconButton("pencil", "Rename", rename), iconButton("download", "Export as Markdown", save)] : [], {list: true, side: !!current}), noModel(), thread(), composer("What do you need?")]});
  chips();
  const scroller = $("#chatScroll");
  if (scroller) scroller.scrollTop = 0;
  if (scroller && current?.messages.length) atEnd(scroller);
  measure();
}
/** Keeps an answer as an own document. The numbers of the links become plain names, because a document has no conversation behind it. */
function keep(message) {
  const text = named(message), first = text.split("\n").find(l => l.trim()) || current.title;
  const title = input({value: first.replace(/[#*`|]/g, "").trim().slice(0, 80), maxlength: 160});
  dialog("Keep as a document", [field("Title", title), h("p", {class: "muted small"}, "Only you see it, until you share it.")], {label: "Keep", submit: async () => { const made = await post("/made", {kind: "document", title: title.value, content: {text}, conversation: current.id}); toast("Kept under Made with you"); location.hash = "made/" + made.id; }});
}
const named = m => m.content.replace(/\[(\d{1,4})\](?!\()/g, (all, n) => m.work?.refs?.[n] ? `(${m.work.refs[n][2]})` : all);
function details() {
  const model = models.find(m => m.id === current.model_id);
  return panel("Details", facts([["Model", model?.name || "Not chosen"], ["Messages", current.messages.length]]),
    h("div", {class: "stack stack-tight"}, h("div", {class: "row small"}, h("strong", {class: "grow"}, "Context used"), h("span", {class: "num", id: "percent"})), h("div", {class: "meter", id: "meter"}, h("i")),
      h("p", {class: "muted small"}, "Older messages are left out when this is full. You will be told when that happens.")),
    button("Delete conversation", () => confirmDialog("Delete this conversation?", "This cannot be undone.", "Delete", async () => { await del("/conversations/" + current.id); current = null; location.hash = "home"; }), {kind: "danger", symbol: "trash-2"}));
}
function fullText(text = $("#message")?.value || "") { return [text.trim(), ...files.map(f => `--- Attached: ${f.name} ---\n${f.text}\n--- End of ${f.name} ---`)].filter(Boolean).join("\n\n"); }
let measureTimer, measureCount = 0;
function measure() {
  const box = $("#message");
  if (!box) return;
  draft = box.value;
  box.style.setProperty("height", "auto");
  box.style.setProperty("height", Math.min(box.scrollHeight, 200) + "px");
  const text = fullText(), ready = models.length && text && !stopper;
  if (!stopper) $("#send").disabled = !ready;
  clearTimeout(measureTimer);
  if (!models.length) return;
  const run = ++measureCount;
  measureTimer = setTimeout(async () => {
    try {
      const r = await post("/room", {conversation: current?.id, model: $("#model").value, text});
      if (run !== measureCount || !$("#room")) return;
      const share = Math.round(r.used / r.room * 100);
      $("#room").textContent = `About ${r.used.toLocaleString()} of ${r.room.toLocaleString()} tokens`;
      if ($("#meter")) { $("#percent").textContent = share + "%"; $("#meter").style.setProperty("--value", Math.min(share, 100) + "%"); $("#meter").dataset.state = share >= 100 ? "over" : share > 80 ? "near" : ""; }
      if (!stopper) { $("#send").disabled = !text || !r.fits; note(r.fits ? r.omitted ? `${r.omitted} older messages will be left out to make room.` : "" : r.reason, !r.fits); }
    } catch { /* the send button still reports real problems */ }
  }, 250);
}
function note(text, bad) { $("#chatNote")?.replaceChildren(...(text ? [h("p", {class: `note ${bad ? "note-danger" : "note-warning"}`, role: bad ? "alert" : null}, icon("info", true), h("span", {}, text))] : [])); }
function chips() {
  const box = $("#chips");
  if (!box) return;
  box.hidden = !files.length;
  box.replaceChildren(...files.map((f, i) => h("span", {class: "chip"}, icon("file-text", true), h("span", {class: "truncate"}, f.name), h("button", {type: "button", "aria-label": "Remove " + f.name, onclick: () => { files.splice(i, 1); chips(); measure(); $("#message").focus(); }}, icon("x", true)))));
}
async function attach(chosen) {
  for (const file of chosen) {
    if (file.size > MAX_ATTACHMENT) { toast(`${file.name} is larger than 400 KB.`); continue; }
    const text = await file.text();
    if (text.includes("\u0000") || text.includes("\uFFFD\uFFFD")) { toast(`${file.name} is not a text file. PDF and Office files are not supported yet.`); continue; }
    files.push({name: file.name.replace(/[\r\n]/g, " "), text});
  }
  chips();
  measure();
}
async function addData() {
  const {pickData} = await import("./connections.js");
  pickData("Add data to this message", "Add to message", (rows, source) => {
    files.push({name: source, text: rows.map(r => [r.key, r.title, r.status, r.detail, r.url].filter(Boolean).join(" | ")).join("\n")});
    chips();
    measure();
  });
}
async function send(forced) {
  const text = forced || fullText(), model = $("#model")?.value;
  if (!text || !model || stopper) return;
  const typed = $("#message").value, sentFiles = files;
  const from = where === "side" ? location.hash.slice(1) : where === "home" && day?.sentence.about ? "event/" + day.sentence.about : "";
  let started = false, going = "";
  stopper = new AbortController();
  try {
    if (!current) {
      const made = await post("/conversations", {model});
      current = {...made, model_id: model, messages: []};
      if (where !== "side") {
        if (where === "home") history.pushState(null, "", "#chat/" + made.id); else history.replaceState(null, "", "#chat/" + made.id);
        if (day?.sentence.rule === "after" && where === "home") post(`/events/${day.sentence.about}/answer`, {answer: "nothing"}).catch(() => {});
        [where, conversations] = ["page", await get("/conversations")];
        document.dispatchEvent(new Event("moved"));
      }
    }
    const history_ = current.messages;
    current.messages = [...history_, {role: "user", content: text}];
    current.model_id = model;
    if (!forced) { files = []; draft = ""; }
    render();
    const live = h("div", {class: "prose"}, h("p", {class: "thinking"}, "Thinking")), seen = [], scroller = $("#chatScroll");
    $("#thread").append(h("article", {class: "msg-ai"}, live));
    const stop = h("button", {type: "button", class: "send", id: "stop", "aria-label": "Stop answer", onclick: () => stopper?.abort()}, icon("square"));
    $("#send").replaceWith(stop);
    scroller.scrollTop = scroller.scrollHeight;
    const response = await fetch(`/api/conversations/${current.id}/send`, {method: "POST", headers: {"Content-Type": "application/json", ...teamHeader()}, body: JSON.stringify({model, text, offset: offset(), page: from}), signal: stopper.signal});
    if (!response.ok) throw new Error((await response.json()).error);
    started = true;
    let reply = "", rest = "", painted = 0, warning = "";
    const parts = [];
    const reader = response.body.getReader(), decoder = new TextDecoder();
    const paint = () => { const follow = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80; live.replaceChildren(...(seen.length ? [looks(seen)] : []), ...markdown(reply, {links: false}), ...parts); if (follow) scroller.scrollTop = scroller.scrollHeight; painted = performance.now(); };
    const take = line => {
      if (!line.trim()) return;
      const event = JSON.parse(line);
      if (event.type === "text") { reply += event.text; if (performance.now() - painted > 60) paint(); }
      if (event.type === "again") { reply = ""; live.replaceChildren(h("p", {class: "thinking"}, "Looking it up")); }
      if (event.type === "show") { parts.push(showLink(event)); if (event.open) going = event.place; }
      if (event.type === "plan") { parts.push(planCard(event.plan)); if (event.plan.status !== "waiting") document.dispatchEvent(new Event("work")); }
      if (event.type === "look") { seen.push([event.title, event.count]); live.replaceChildren(looks(seen), h("p", {class: "thinking"}, "Reading")); }
      if (event.type === "start" && (event.omitted || event.shortened)) warning = event.omitted ? `${event.omitted} older messages were left out to make room.` : "An earlier message was shortened to make room.";
      if (event.type === "error") throw new Error(event.error);
    };
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      rest += decoder.decode(value, {stream: true});
      const lines = rest.split("\n");
      rest = lines.pop();
      lines.forEach(take);
    }
    take(rest);
    paint();
    say("Answer ready");
    await refresh();
    if (warning) note(warning);
    if (going) await goThere(going);
  } catch (error) {
    if (!started && !forced) { draft = typed; files = sentFiles; }
    await new Promise(r => setTimeout(r, 150));  // let the server save the part that arrived
    await refresh();
    if (error.name !== "AbortError") note(error.message, true);
  } finally { stopper = null; measure(); }
}
async function refresh() {
  stopper = null;
  conversations = await get("/conversations");
  if (current) current = await get("/conversations/" + current.id);
  if (where === "side" ? !$("#talk").hidden : /^#(chat|home)?(\/|$)/.test(location.hash) || !location.hash) render();
}
function rename() {
  const name = input({value: current.title, maxlength: 120});
  dialog("Rename conversation", field("Name", name), {submit: async () => { await put("/conversations/" + current.id, {title: name.value}); await refresh(); }});
}
function save() {
  const text = `# ${current.title}\n\n` + current.messages.map(m => `## ${m.role === "user" ? "You" : m.model || "Assistant"}\n\n${named(m)}\n`).join("\n");
  download(text, current.title.replace(/[^\p{L}\p{N} _-]+/gu, "").trim().slice(0, 60) + ".md");
}
export function download(text, name) {
  const url = URL.createObjectURL(new Blob([text], {type: "text/plain;charset=utf-8"}));
  h("a", {href: url, download: name}).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
/** "Show me" opens the page, and the conversation goes along beside it. Unsaved work is never left. */
async function goThere(place) {
  if (document.querySelector("dialog[open]") || document.querySelector("[data-unsaved]")) return;
  if (location.hash.slice(1) === place) return void window.dispatchEvent(new HashChangeEvent("hashchange"));  // the same page, perhaps with a changed view
  if (where !== "side") { where = "side"; remember("talk", true); }
  location.hash = place;
}
/** A conversation on its own page, or the first page with the day. */
export async function open(id) {
  if (stopper) { if (id !== current?.id) stopper.abort(); else if (where === "page") return; }
  if (id !== current?.id) { files = []; draft = ""; }
  closeSide(true);
  [models, conversations] = await Promise.all([get("/models"), get("/conversations")]);
  if (id === "list" && conversations.length) return location.replace("#chat/" + conversations[0].id);
  [current, day] = await Promise.all([id && id !== "list" ? get("/conversations/" + id) : null, id ? null : home.load()]);
  where = id ? "page" : "home";
  render();
}
/** The chat beside a page. The conversation goes on from page to page. */
export async function openSide() {
  if (where !== "side") { files = []; draft = ""; }
  [models, where] = [await get("/models"), "side"];
  remember("talk", true);
  render();
  $("#message")?.focus();
}
export function closeSide(moving) { if (!moving) remember("talk", false); if (where === "side") where = "page"; showTalk(null); }
/** After the page has changed: the chat stays beside it when it was open. */
export async function follow() {
  if (!recall("talk", false) || !may("model.use")) return;
  if (where === "side" && !$("#talk").hidden) return;
  models = await get("/models");
  where = "side";
  render();
}
