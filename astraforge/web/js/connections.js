// SPDX-License-Identifier: AGPL-3.0-only
import {$, approve, area, button, confirmDialog, del, dialog, empty, facts, field, get, h, head, icon, input, layout, link, logo, may, panel, place, post, scroll, select, table, toast, when} from "./ui.js";
import {showOnce} from "./settings.js";

let catalog = [], connections = [], watched = [], current = null, operation = null, rows = null, params = {}, filter = "";
const byId = id => catalog.find(c => c.id === id);

const HOSTS = ["github", "gitlab", "azure-devops"], SAMPLE = {github: "organization/repository", gitlab: "group/project", "azure-devops": "project/repository"};
const SIGN_IN = ["jira", "slack"];
/** The person signs in at the other service, and comes back to this page. */
export async function signIn(service, again) {
  const {callback, services} = await get("/connections/sign-in"), info = services.find(s => s.id === service), id = input({}), secret = input({type: "password", autocomplete: "new-password"}), name = input({value: again?.name || info.name, maxlength: 80});
  dialog(`Sign in to ${info.name}`, [h("p", {class: "muted small"}, info.help), field("Callback address", input({value: callback, readonly: true, onfocus: e => e.target.select()})), field("Client ID", id), field("Client secret", secret), field("Name for this connection", name), h("p", {class: "note"}, icon("info", true), h("span", {}, "The connection works with your rights there, and stops when you leave this team."))], {label: "Continue", submit: async () => { location.href = (await post("/connections/sign-in", {service, client_id: id.value, client_secret: secret.value, name: name.value, connection: again?.id})).url; return false; }});
}
async function githubApp(done) {
  const id = input({inputmode: "numeric"}), key = area({rows: 5, placeholder: "The whole content of the .pem file"}), account = input({placeholder: "Your organization on GitHub"}), org = input({placeholder: "Leave empty for your own account"});
  const rights = "contents=write&pull_requests=write&actions=write&statuses=read&issues=write&metadata=read&webhook_active=false&public=false";
  const make = button("Open the prepared form on GitHub", async () => { window.open(`https://github.com/${org.value.trim() ? "organizations/" + encodeURIComponent(org.value.trim()) + "/" : ""}settings/apps/new?name=${encodeURIComponent("AstraForge for " + (org.value.trim() || "me"))}&url=${encodeURIComponent(location.origin)}&${rights}`, "_blank", "noopener"); });
  dialog("Connect with a GitHub App", [h("ol", {class: "steps-list"}, h("li", {}, field("Organization", org), make), h("li", {}, "On GitHub: create the app, generate a private key, then install the app for the repositories you need."), h("li", {}, field("App ID", id), field("Private key", key, "The whole file. It is stored encrypted."), field("Installed for", account, "Only needed when it is installed in several places.")))], {label: "Connect", busy: "Checking", submit: async () => { const made = await post("/connections/github-app", {app_id: id.value, key: key.value, account: account.value}); toast("GitHub is connected"); await done(made); }});
}
export function connectDialog(info, done) {
  const other = SIGN_IN.includes(info.id) ? button("Sign in instead of using a key", async () => { box.close(); await signIn(info.id); }) : info.id === "github" && place() === "the server" ? button("Use a GitHub App", () => { box.close(); githubApp(done); }) : null;
  const boxes = info.fields.map(f => [f, input({type: f.type === "secret" ? "password" : "text", value: f.default || "", placeholder: f.optional && !f.default ? "Optional" : "", autocomplete: f.type === "secret" ? "new-password" : "off"})]), name = input({value: info.name, maxlength: 80});
  const box = dialog("Connect " + info.name, [other, boxes.map(([f, box]) => field(f.label, box, f.help)), field("Name for this connection", name), info.note && h("p", {class: "note"}, icon("info", true), h("span", {}, info.note)),
    h("p", {class: "muted small"}, `Use an account or key with the fewest permissions you need. Keys stay on ${place()}. `, link(info.docs, "Where to find these values"))], {label: "Connect", busy: "Checking", submit: async () => {
    const made = await post("/connections", {connector: info.id, name: name.value, fields: Object.fromEntries(boxes.map(([f, box]) => [f.id, box.value]))});
    try { await post(`/connections/${made.id}/test`); } catch (error) { await del("/connections/" + made.id); throw error; }
    toast(`${info.name} is connected`);
    await done(made);
  }});
}
function paramInputs(op, values = {}) { return (op.params || []).map(p => [p, (p.multiline ? area : input)({value: values[p.id] ?? p.default ?? "", placeholder: p.optional ? "Optional" : ""})]); }
const readInputs = boxes => Object.fromEntries(boxes.map(([p, box]) => [p.id, box.value]));

/** Lets the person choose rows from any connection. Used by Chat and by the board. */
export async function pickData(title, label, use, tasksOnly) {
  [catalog, connections] = await Promise.all([get("/connectors"), get("/connections")]);
  const options = connections.flatMap(c => byId(c.connector).operations.filter(o => !o.writes && (!tasksOnly || o.tasks)).map(o => [`${c.id}|${o.id}`, `${c.name}: ${o.label}`]));
  if (!options.length) return dialog(title, [h("p", {}, tasksOnly ? "Connect a service with tasks or issues first, such as Jira, GitHub or ServiceNow." : "Add a connection first."), button("Go to Connections", () => { document.querySelector("dialog")?.close(); location.hash = "connections"; }, {kind: "primary"})]);
  const source = select(options, options[0][0]), extra = h("div", {class: "stack stack-tight"}), list = h("div", {class: "dialog-scroll", hidden: true, tabindex: "0"});
  let boxes = [], found = [];
  const op = () => { const [c, o] = source.value.split("|"); return [c, byId(connections.find(x => x.id === c).connector).operations.find(x => x.id === o)]; };
  const change = () => { boxes = paramInputs(op()[1]); extra.replaceChildren(...boxes.map(([p, b]) => field(p.label, b))); list.hidden = true; found = []; };
  source.addEventListener("change", change);
  change();
  const load = may("connection.use") && button("Load items", async () => {
    const [c, o] = op();
    found = await post(`/connections/${c}/read`, {operation: o.id, params: readInputs(boxes)});
    list.hidden = false;
    list.replaceChildren(...(found.length ? [h("label", {class: "check-row"}, h("input", {type: "checkbox", checked: true, onchange: e => list.querySelectorAll("[data-row]").forEach(b => { b.checked = e.target.checked; })}), h("strong", {}, found.length === 1 ? "Select the item" : `Select all ${found.length} items`)), ...found.map((r, i) => h("label", {class: "check-row"}, h("input", {type: "checkbox", checked: true, "data-row": i}), h("span", {class: "truncate"}, [r.key, r.title].filter(Boolean).join(" "))))] : [h("p", {class: "pad muted"}, "Nothing was found.")]));
  }, {busy: "Loading"});
  dialog(title, [field("From", source), extra, load, list], {label, submit: async () => {
    const picked = [...list.querySelectorAll("[data-row]:checked")].map(b => found[b.dataset.row]);
    if (!picked.length) throw new Error("Load items and choose at least one.");
    await use(picked, source.selectedOptions[0].textContent);
  }});
}
function listView() {
  return [h("div", {class: "head"}, h("h2", {class: "grow"}, "Connections"), may("connection.manage") && h("button", {type: "button", class: "icon-btn", "aria-label": "Add a connection", onclick: () => { location.hash = "connections"; }}, icon("plus"))),
    h("div", {class: "scroll"}, h("section", {class: "group"}, h("h3", {}, "Connected"), connections.length ? connections.map(c => h("button", {type: "button", class: "item", "aria-current": c.id === current?.id ? "true" : null, onclick: () => { location.hash = "connections/" + c.id; }}, logo(byId(c.connector).logo, byId(c.connector).name), h("span", {class: "truncate grow"}, c.name), h("span", {class: `dot ${c.status === "working" ? "dot-success" : c.status === "failing" ? "dot-danger" : ""}`, title: c.status}))) : h("p", {class: "muted small"}, "Nothing connected yet.")))];
}
function catalogView() {
  const box = h("div"), search = input({placeholder: "Find a service", "aria-label": "Find a service", value: filter});
  const fill = () => {
    filter = search.value;
    const shown = catalog.filter(c => (c.name + c.category).toLowerCase().includes(filter.toLowerCase())), groups = [...new Set(shown.map(c => c.category))];
    box.replaceChildren(...groups.map(g => h("section", {class: "catalog-group"}, h("h2", {}, g), h("div", {class: "catalog"}, shown.filter(c => c.category === g).map(c => h("button", {type: "button", onclick: () => connectDialog(c, async made => { location.hash = "connections/" + made.id; })}, logo(c.logo, c.name), h("span", {}, c.name, h("small", {}, `${c.operations.length} ${c.operations.length === 1 ? "action" : "actions"}`))))))), ...(shown.length ? [] : [empty("No match", "This service is not available yet. docs/CONNECTORS.md explains how to add one.")]));
  };
  search.addEventListener("input", fill);
  fill();
  return h("div", {class: "view"}, h("div", {class: "toolbar"}, h("span", {class: "input-icon"}, icon("search", true), search), h("span", {class: "muted small"}, `${catalog.length} services. Built from each service's documentation, not yet tested with live accounts.`)), scroll("Services", box));
}
function connectionView() {
  const info = byId(current.connector), reads = info.operations.filter(o => !o.writes), writes = info.operations.filter(o => o.writes);
  operation = info.operations.includes(operation) ? operation : reads[0];
  const boxes = paramInputs(operation, params), result = h("div", {class: "view"});
  const show = () => result.replaceChildren(scroll("Results", rows === null ? empty("Load data", "Choose an action and press Load.") : rows.length ? table(["Name", "Key", "Status", "Details"], rows.map(r => h("tr", {}, h("td", {}, h("span", {class: "truncate"}, r.url ? link(r.url, r.title || r.key || "Open") : r.title)), h("td", {class: "mono"}, h("span", {class: "truncate"}, r.key)), h("td", {}, r.status), h("td", {class: "muted"}, h("span", {class: "truncate"}, r.detail))))) : empty("Nothing was found", "The service returned no items for this request.")));
  const load = async () => { params = readInputs(boxes); rows = await post(`/connections/${current.id}/read`, {operation: operation.id, params}); show(); };
  show();
  const loadButton = button("Load", load, {kind: "primary", busy: "Loading"});
  return h("form", {class: "view", onsubmit: e => { e.preventDefault(); loadButton.click(); }}, h("div", {class: "toolbar"}, select(reads.map(o => [o.id, o.label]), operation.id, {class: "select select-auto", "aria-label": "Action", onchange: e => { operation = info.operations.find(o => o.id === e.target.value); rows = null; render(); }}), boxes.map(([p, b]) => { b.classList.add("select-auto"); b.setAttribute("aria-label", p.label); b.placeholder = p.label; return b; }), loadButton, h("span", {class: "grow"}), may("connection.change") && writes.map(o => button(o.label, () => write(o)))), result);
}
function write(op) {
  const boxes = paramInputs(op), connection = current;
  dialog(op.label, boxes.map(([p, b]) => field(p.label, b)), {label: "Review", submit: async () => {
    const ticket = await post(`/connections/${connection.id}/prepare`, {operation: op.id, params: readInputs(boxes)});
    setTimeout(() => approve(ticket, facts(ticket.details.map(d => [d.label, d.value])), op.label));
  }});
}
/** Repositories whose branches, pull requests, commits and runs find their tickets by themselves. */
function watchedList() {
  const edit = may("connection.use") && may("work.edit"), again = () => open(current.id);
  const add = () => { const repo = input({placeholder: SAMPLE[current.connector]}); dialog("Watch a repository", [h("p", {}, "Branches, pull requests, commits and pipeline runs that name a ticket, such as PAY-12, are linked to it. It looks every five minutes, with your rights."), field("Repository", repo)], {label: "Watch", busy: "Checking", submit: async () => { await post(`/connections/${current.id}/repositories`, {repo: repo.value}); toast("Watching. The first look goes back 30 days."); await again(); }}); };
  const hook = async w => {
    const made = await post(`/repositories/${w.id}/hook`), secret = {github: ["In the repository on GitHub, add a webhook for pushes and pull requests with the content type application/json.", "Secret", made.secret], gitlab: ["In the project on GitLab, add a webhook for push, merge request and pipeline events.", "Secret token", made.secret], "azure-devops": ["In Azure DevOps, add a service hook of the kind Web Hooks with this HTTP header.", "Header", "X-AstraForge-Secret: " + made.secret]}[made.kind];
    await again();
    showOnce("Webhook", secret[0] + " It is shown once.", {Address: location.origin + made.path, [secret[1]]: secret[2]});
  };
  const remove = w => confirmDialog("Stop watching?", `Links from ${w.repo} stay on their tickets. New work is not linked any more.`, "Stop watching", async () => { await del("/repositories/" + w.id); await again(); });
  return h("div", {class: "stack stack-tight"}, h("h3", {}, "Watched repositories"), watched.length ? watched.map(w => h("div", {class: "stack stack-tight small"}, h("strong", {class: "wrap"}, w.repo), h("div", {class: "muted"}, `${w.ran ? "Last look " + when(w.ran) : "Not looked yet"}. ${w.found} ${w.found === 1 ? "link" : "links"} found. ${w.hook ? "Has a webhook. " : ""}${place() === "the server" ? `Uses the rights of ${w.owner}.` : ""}`), w.error ? h("p", {class: "note note-danger"}, icon("info", true), h("span", {}, w.error)) : null,
    edit ? h("div", {class: "btn-row"}, button("Look now", async () => { await post(`/repositories/${w.id}/run`); toast("Started"); setTimeout(() => again().catch(() => {}), 2500); }), place() === "the server" ? button(w.hook ? "New webhook" : "Webhook", () => hook(w)) : null, button("Stop", () => remove(w))) : null)) : h("p", {class: "muted small"}, "None yet. Work in a watched repository is linked to its tickets."), edit ? button("Watch a repository", add, {symbol: "plus"}) : null);
}
function render() {
  if (!current) return layout({list: listView(), main: may("connection.manage") ? [head("Add a connection", "", [], {list: true}), catalogView()] : [head("Connections", "", [], {list: true}), scroll("Connections", empty("Choose a connection", connections.length ? "Pick one on the left to load data from it." : "Your team has no connections yet. Ask a tech lead or an administrator to add one."))]});
  const info = byId(current.connector);
  layout({list: listView(), main: [head(current.name, "", [], {list: true, side: true}), connectionView()], side: panel("Connection", facts([["Service", info.name], ["Status", {working: "Working", failing: "Not working", untested: "Not tested"}[current.status]], ["Last checked", current.checked && when(current.checked)], ...(current.config.signed_name ? [["Signed in by", current.config.signed_name]] : []), ...(current.config.account ? [["GitHub App for", current.config.account]] : []), ...Object.entries(current.config).filter(([k]) => info.fields.some(f => f.id === k)).map(([k, v]) => [info.fields.find(f => f.id === k)?.label, v])]),
    h("div", {class: "stack stack-tight"}, may("connection.manage") && button("Test connection", async () => { await post(`/connections/${current.id}/test`); toast("The connection works"); await open(current.id); }, {busy: "Testing"}), link(info.docs, "Service documentation")), HOSTS.includes(info.id) ? watchedList() : null, info.note && h("p", {class: "note"}, icon("info", true), h("span", {}, info.note)),
    may("connection.manage") && current.config.service ? button("Sign in again", () => signIn(current.config.service, current)) : null,
    may("connection.manage") && button("Remove connection", () => confirmDialog("Remove this connection?", `The saved key for ${current.name} will be deleted from ${place()}. Unpublished code drafts for it will be deleted too. Revoke the key in ${info.name} if you no longer need it.`, "Remove", async () => { await del("/connections/" + current.id); location.hash = "connections"; }), {kind: "danger", symbol: "trash-2"}))});
}
export async function open(id, state, code, refused) {
  if (id === "signed-in") {  // back from the other service
    history.replaceState(null, "", "#connections");
    try { const made = await post("/connections/sign-in/finish", {state, [refused ? "error" : "code"]: code}); toast("Connected"); id = made.id; history.replaceState(null, "", "#connections/" + id); }
    catch (error) { toast(error.message); id = null; }
  }
  [catalog, connections] = await Promise.all([get("/connectors"), get("/connections")]);
  const next = connections.find(c => c.id === id) || null;
  if (next?.id !== current?.id) { rows = null; operation = null; params = {}; }
  watched = next && HOSTS.includes(next.connector) ? await get(`/connections/${next.id}/repositories`) : [];
  current = next;
  render();
  if (!next && byId(id)) connectDialog(byId(id), async made => { location.hash = "connections/" + made.id; });
}
