// SPDX-License-Identifier: AGPL-3.0-only
import {$, api, button, confirmDialog, del, dialog, empty, facts, field, get, h, head, icon, iconButton, input, layout, may, panel, post, put, recall, remember, say, scroll, select, teamHeader, toast} from "./ui.js";
import {markdown} from "./markdown.js";

const STARTERS = [["file-text", "Review a document", "Review the attached document and list its findings, method and limits."],
  ["workflow", "Design a system", "Help me design a system. Ask me for the requirements first."],
  ["book-open", "Explain a concept", "Explain this concept with a practical example: "],
  ["scale", "Challenge an idea", "Challenge this idea and say what evidence would test it: "]];
const MAX_ATTACHMENT = 400_000;
let models = [], conversations = [], current = null, files = [], stopper = null, draft = "", filter = "";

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
  return [h("div", {class: "head"}, h("h2", {class: "grow"}, "Chat"), iconButton("square-pen", "New conversation", () => { location.hash = "chat"; if (current) open(); })),
    h("div", {class: "list-filter"}, h("span", {class: "input-icon"}, icon("search", true), search)), box];
}
function answer(message, last) {
  const body = h("div", {class: "prose"}, markdown(message.content));
  const notes = {length: "This answer was cut off.", stopped: "You stopped this answer.", filtered: "The provider blocked part of this answer."};
  const actions = h("div", {class: "msg-actions"}, iconButton("copy", "Copy answer", async () => { await navigator.clipboard.writeText(message.content); toast("Copied"); }));
  if (last && ["length", "stopped"].includes(message.finish)) actions.append(button("Continue", () => send("Continue exactly where your last answer stopped. Do not repeat anything.")));
  return h("article", {class: "msg-ai"}, body, notes[message.finish] && h("p", {class: "muted small"}, notes[message.finish]), actions);
}
function render() {
  const items = current?.messages || [], thread = h("div", {class: "thread", id: "thread"}, items.map((m, i) => m.role === "user" ? h("div", {class: "msg-user"}, m.content) : answer(m, i === items.length - 1)));
  const start = h("div", {class: "start start-full"}, h("h1", {}, "What are you working on?"), h("div", {class: "start-list"}, STARTERS.map(([symbol, label, text]) =>
    h("button", {type: "button", onclick: () => { $("#message").value = text; $("#message").focus(); measure(); }}, icon(symbol), label))));
  const noModel = empty("Add an AI model to start", "Use your own API key, your ChatGPT plan, or a free model on this PC.", may("model.manage") && button("Add a model", () => { location.hash = "models"; }, {kind: "primary"}));
  const body = h("div", {class: "scroll", id: "chatScroll", tabindex: "0", role: "region", "aria-label": "Conversation"}, !models.length && !items.length ? noModel : items.length ? thread : start);
  const chosen = models.some(m => m.id === (current?.model_id || recall("model"))) ? current?.model_id || recall("model") : models[0]?.id;
  const box = h("textarea", {id: "message", rows: 2, placeholder: "Ask anything", "aria-label": "Message", value: draft});
  const picker = h("input", {type: "file", multiple: true, hidden: true, onchange: event => attach([...event.target.files]).then(() => { event.target.value = ""; })});
  const composer = h("form", {class: "composer", id: "composer", onsubmit: event => { event.preventDefault(); send(); }}, h("div", {class: "chips", id: "chips", hidden: true}), box,
    h("div", {class: "composer-tools"}, iconButton("paperclip", "Attach a text file", () => picker.click()), iconButton("plug", "Add data from a connection", addData), picker,
      models.length ? h("select", {class: "pick", id: "model", "aria-label": "Model", onchange: event => { remember("model", event.target.value); measure(); }}, models.map(m => h("option", {value: m.id, selected: m.id === chosen}, m.name))) : null,
      h("span", {class: "grow"}), h("button", {class: "send", id: "send", "aria-label": "Send message", disabled: true}, icon("arrow-up"))));
  box.addEventListener("input", measure);
  box.addEventListener("keydown", event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!$("#send").disabled) composer.requestSubmit(); } });
  layout({list: listView(), side: current ? details() : null, main: [
    head(current?.title || "New conversation", "", current ? [iconButton("pencil", "Rename", rename), iconButton("download", "Export as Markdown", save)] : [], {list: true, side: !!current}),
    body, h("div", {class: "composer-wrap"}, h("div", {id: "chatNote"}), composer, h("div", {class: "composer-foot"}, h("span", {}, "Check important answers before you use them."), h("span", {class: "num", id: "room"})))]});
  chips();
  body.scrollTop = body.scrollHeight;
  measure();
}
function details() {
  const model = models.find(m => m.id === current.model_id);
  return panel("Details", facts([["Model", model?.name || "Not chosen"], ["Messages", current.messages.length]]),
    h("div", {class: "stack stack-tight"}, h("div", {class: "row small"}, h("strong", {class: "grow"}, "Context used"), h("span", {class: "num", id: "percent"})), h("div", {class: "meter", id: "meter"}, h("i")),
      h("p", {class: "muted small"}, "Older messages are left out when this is full. You will be told when that happens.")),
    button("Delete conversation", () => confirmDialog("Delete this conversation?", "This cannot be undone.", "Delete", async () => { await del("/conversations/" + current.id); current = null; location.hash = "chat"; await open(); }), {kind: "danger", symbol: "trash-2"}));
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
  let started = false;
  stopper = new AbortController();
  try {
    if (!current) { const made = await post("/conversations", {model}); current = {...made, model_id: model, messages: []}; history.replaceState(null, "", "#chat/" + made.id); }
    const history_ = current.messages;
    current.messages = [...history_, {role: "user", content: text}];
    current.model_id = model;
    if (!forced) { files = []; draft = ""; }
    render();
    const live = h("div", {class: "prose"}, h("p", {class: "thinking"}, "Thinking")), scroller = $("#chatScroll");
    $("#thread").append(h("article", {class: "msg-ai"}, live));
    const stop = h("button", {type: "button", class: "send", id: "stop", "aria-label": "Stop answer", onclick: () => stopper?.abort()}, icon("square"));
    $("#send").replaceWith(stop);
    scroller.scrollTop = scroller.scrollHeight;
    const response = await fetch(`/api/conversations/${current.id}/send`, {method: "POST", headers: {"Content-Type": "application/json", ...teamHeader()}, body: JSON.stringify({model, text}), signal: stopper.signal});
    if (!response.ok) throw new Error((await response.json()).error);
    started = true;
    let reply = "", rest = "", painted = 0, warning = "";
    const reader = response.body.getReader(), decoder = new TextDecoder();
    const paint = () => { const follow = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80; live.replaceChildren(...markdown(reply)); if (follow) scroller.scrollTop = scroller.scrollHeight; painted = performance.now(); };
    const take = line => {
      if (!line.trim()) return;
      const event = JSON.parse(line);
      if (event.type === "text") { reply += event.text; if (performance.now() - painted > 60) paint(); }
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
  if (location.hash.startsWith("#chat") || !location.hash) render();
}
function rename() {
  const name = input({value: current.title, maxlength: 120});
  dialog("Rename conversation", field("Name", name), {submit: async () => { await put("/conversations/" + current.id, {title: name.value}); await refresh(); }});
}
function save() {
  const text = `# ${current.title}\n\n` + current.messages.map(m => `## ${m.role === "user" ? "You" : m.model || "Assistant"}\n\n${m.content}\n`).join("\n");
  download(text, current.title.replace(/[^\p{L}\p{N} _-]+/gu, "").trim().slice(0, 60) + ".md");
}
export function download(text, name) {
  const url = URL.createObjectURL(new Blob([text], {type: "text/plain;charset=utf-8"}));
  h("a", {href: url, download: name}).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export async function open(id) {
  if (stopper) { if (id !== current?.id) stopper.abort(); else return; }
  if (id !== current?.id) { files = []; draft = ""; }
  [models, conversations] = await Promise.all([get("/models"), get("/conversations")]);
  current = id ? await get("/conversations/" + id) : null;
  render();
}
