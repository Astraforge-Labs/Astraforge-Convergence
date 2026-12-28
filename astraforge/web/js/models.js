// SPDX-License-Identifier: AGPL-3.0-only
import {button, confirmDialog, del, dialog, empty, facts, field, get, h, head, icon, input, layout, link, logo, may, panel, place, post, put, scroll, setSide, table, toast} from "./ui.js";

let models = [], providers = [], signedIn = false, selected = null;
const provider = id => providers.find(p => p.id === id);
const isLocal = m => /^https?:\/\/(127\.|localhost|\[::1\])/.test(m.base_url);

function limits(m = {}) {
  const f = {context: input({type: "number", min: 1024, value: m.context || 8192}), max_output: input({type: "number", min: 64, value: m.max_output || 2048}), temperature: input({type: "number", min: 0, max: 2, step: 0.1, value: m.temperature ?? "", placeholder: "Provider default"})};
  return [f, [h("div", {class: "form-row"}, field("Context size", f.context, "Tokens the model can read at once."), field("Longest answer", f.max_output, "Tokens. Up to half of the context.")), field("Temperature", f.temperature, "Leave empty unless you need it. Some models do not accept it.")]];
}
export function addModel() {
  dialog("Add a model", h("div", {class: "catalog"}, providers.map(p => h("button", {type: "button", onclick: e => { e.target.closest("dialog").close(); p.kind === "chatgpt" && !signedIn ? signIn() : setUp(p); }}, logo(p.logo, p.name), h("span", {}, p.name, h("small", {}, p.key === "none" || p.id === "lmstudio" ? "Runs on your PC" : p.key === "sign-in" ? "Your subscription" : "API key"))))), {wide: true});
}
async function signIn() {
  dialog("Use your ChatGPT plan", [h("p", {}, "You sign in on OpenAI's own page and choose whether AstraForge may use your plan. AstraForge never sees your password."), h("p", {class: "muted small"}, "It works with eligible ChatGPT plans, within your plan's limits. You can set a limit or remove access in ChatGPT settings.")], {label: "Continue to OpenAI", submit: async () => {
    const {url} = await post("/chatgpt/start");
    window.open(url, "_blank", "noopener");
    setTimeout(() => dialog("Finish signing in", h("p", {}, "Complete the sign-in in the new tab, then continue here."), {label: "I have signed in", submit: async () => {
      signedIn = (await get("/status")).chatgpt;
      if (!signedIn) throw new Error("The sign-in is not finished yet.");
      setTimeout(() => setUp(provider("chatgpt")));
    }}));
  }});
}
function setUp(p) {
  const base = input({value: p.base, placeholder: "https://", readonly: !!p.base && !p.local}), key = input({type: "password", autocomplete: "new-password", placeholder: p.key === "optional" ? "Optional" : ""});
  const model = input({list: "found", placeholder: "Press Find models, or type a name"}), name = input({placeholder: "Same as the model"}), found = h("datalist", {id: "found"}), [f, more] = limits();
  const same = models.find(m => m.provider === p.id);
  let known = [];
  if (same && p.key === "required") key.placeholder = `Leave empty to use the key from ${same.name}`;
  const values = () => ({provider: p.id, base_url: base.value, key: key.value, same_key_as: key.value ? undefined : same?.id});
  const find = button("Find models", async () => {
    known = await post("/models/discover", values());
    found.replaceChildren(...known.map(m => h("option", {value: m.id}, m.name)));
    if (known.length === 1) { model.value = known[0].id; fit(); }
    toast(`${known.length} models found. Choose one from the list.`);
    model.focus();
  }, {busy: "Looking"});
  const fit = () => { const m = known.find(k => k.id === model.value); if (m?.context) { f.context.value = m.context; f.max_output.value = Math.min(p.local ? 2048 : 8192, Math.floor(m.context / 2)); } };
  model.addEventListener("change", fit);
  dialog("Add " + p.name, [h("p", {class: "note"}, icon("info", true), h("span", {}, p.help)), p.base && !p.local ? null : field("Address", base), ["required", "optional"].includes(p.key) ? field("API key", key, `Stored on ${place()} only.`) : null, find, field("Model", model), found, field("Name to show", name),
    h("details", {}, h("summary", {}, icon("chevron-right", true), "Limits"), h("div", {class: "stack"}, more)), p.local ? null : h("p", {class: "muted small"}, "What you send to this model leaves AstraForge and is handled under the provider's terms.")],
    {label: "Add model", submit: async () => {
      const made = await post("/models", {...values(), model: model.value, name: name.value, context: f.context.value, max_output: f.max_output.value, temperature: f.temperature.value});
      await open();
      selected = models.find(m => m.id === made.id);
      render();
      toast("Model added. Test it to check that it answers.");
    }});
}
function modelPanel() {
  const m = selected, p = provider(m.provider), name = input({value: m.name}), key = input({type: "password", autocomplete: "new-password", placeholder: "Leave empty to keep the saved key"}), [f, more] = limits(m), result = h("p", {class: "note", hidden: true, role: "status"});
  if (!may("model.manage")) return panel(m.name, facts([["Provider", p.name], ["Model", m.model], ["Context", m.context.toLocaleString()], ["Longest answer", m.max_output.toLocaleString()]]));
  return panel(m.name, h("div", {class: "stack side-form"}, field("Name to show", name), ["required", "optional"].includes(p.key) ? field("New API key", key) : null, more, button("Save changes", async () => { await put("/models/" + m.id, {name: name.value, key: key.value, base_url: m.base_url, context: f.context.value, max_output: f.max_output.value, temperature: f.temperature.value}); toast("Model saved"); await open(); }, {kind: "primary"}),
    button("Test model", async () => { result.hidden = true; const r = await post(`/models/${m.id}/test`); result.hidden = false; result.className = "note note-success"; result.textContent = `It answered in ${r.seconds} seconds: ${r.reply}`; }, {busy: "Waiting for an answer"}), result),
    p.kind === "chatgpt" ? button("Sign out of ChatGPT", async () => { await post("/chatgpt/sign-out"); toast("Signed out"); await open(); }) : null,
    button("Remove model", () => confirmDialog("Remove this model?", `Your conversations stay. The saved key is deleted from ${place()}.`, "Remove", async () => { await del("/models/" + m.id); selected = null; await open(); }), {kind: "danger", symbol: "trash-2"}));
}
function render() {
  layout({side: selected && modelPanel(), main: [head("Models", "", [may("model.manage") && button("Add model", addModel, {kind: "primary", symbol: "plus"})], {side: !!selected}), scroll("Models", models.length ? table(["Name", "Provider", "Model", "Runs", "Context"], models.map(m => h("tr", {"aria-selected": m.id === selected?.id ? "true" : null}, h("td", {}, h("button", {type: "button", class: "link", onclick: () => { selected = m; render(); setSide(modelPanel(), true); }}, m.name)), h("td", {}, h("span", {class: "row"}, logo(provider(m.provider).logo, provider(m.provider).name), provider(m.provider).name)), h("td", {class: "mono"}, h("span", {class: "truncate"}, m.model)), h("td", {}, isLocal(m) ? `On ${place()}` : "Online"), h("td", {class: "num"}, m.context.toLocaleString()))))
    : empty("Add your first AI model", "Use an API key from OpenAI, Claude, Gemini and others, your ChatGPT plan, or a free model on this PC.", may("model.manage") && button("Add model", addModel, {kind: "primary"})))]});
}
export async function open() {
  let status;
  [models, providers, status] = await Promise.all([get("/models"), get("/providers"), get("/status")]);
  signedIn = status.chatgpt;
  selected = models.find(m => m.id === selected?.id) || null;
  render();
}
