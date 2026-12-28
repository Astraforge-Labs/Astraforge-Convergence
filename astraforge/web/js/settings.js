// SPDX-License-Identifier: AGPL-3.0-only
import {$, button, empty, field, get, h, head, input, layout, may, post, put, scroll, table, tabs, toast, when} from "./ui.js";

const COLOURS = [["Titanium", "#0e6170"], ["Cobalt", "#1f4fbf"], ["Forest", "#1f6b3a"], ["Plum", "#7a2e6b"], ["Brick", "#a33a22"], ["Graphite", "#3a4247"]];
const TABS = [["general", "General"], ["account", "Account"], ["activity", "Activity"], ["about", "About"]];
export const look = {name: "AstraForge Convergence", brand: "#0e6170", mode: "system", density: "comfortable"};
const dark = matchMedia("(prefers-color-scheme: dark)");
let tab = "general";

export function applyLook() {
  const mode = look.mode === "system" ? (dark.matches ? "dark" : "light") : look.mode;
  AstraTheme.apply(look.brand, mode);
  document.documentElement.dataset.density = look.density;
  $("#brandName").textContent = look.name;
  document.title = look.name;
  document.dispatchEvent(new Event("look"));
  return mode;
}
dark.addEventListener("change", applyLook);
export async function change(next) { Object.assign(look, next); applyLook(); await put("/appearance", look); }
const setting = (title, text, control) => h("div", {class: "setting"}, h("div", {}, h("h3", {}, title), h("p", {}, text)), control);
function segment(label, options, value, pick) { return h("div", {class: "segment", role: "group", "aria-label": label}, options.map(([id, text]) => h("button", {type: "button", "aria-pressed": String(id === value), onclick: async () => { try { await pick(id); } catch (error) { toast(error.message); } render(); }}, text))); }

function general(status) {
  const name = input({value: look.name, maxlength: 40, "aria-label": "Product name", onchange: async e => { if (e.target.value.trim()) await change({name: e.target.value.trim()}); }});
  const custom = h("input", {type: "color", class: "color-input", value: look.brand, "aria-label": "Custom brand colour", onchange: async e => { await change({brand: e.target.value}); render(); }});
  return h("div", {class: "page-narrow"}, h("section", {class: "setting-group"}, h("h2", {}, "Appearance"), setting("Theme", "Follow Windows, or choose one.", segment("Theme", [["system", "System"], ["light", "Light"], ["dark", "Dark"]], look.mode, mode => change({mode}))), setting("Density", "Compact fits more rows on screen.", segment("Density", [["comfortable", "Comfortable"], ["compact", "Compact"]], look.density, density => change({density})))),
    may("app.manage") && h("section", {class: "setting-group"}, h("h2", {}, "Organization branding"), setting("Product name", "Shown in the top bar and window title.", name), setting("Brand colour", "Shades are adjusted so text stays readable.", h("div", {class: "swatches"}, COLOURS.map(([title, colour]) => h("button", {type: "button", class: "swatch", title, "aria-label": title, "aria-pressed": String(look.brand === colour), vars: {"--swatch": colour}, onclick: async () => { await change({brand: colour}); render(); }})), custom))),
    status.edition === "server" ? null : h("section", {class: "setting-group"}, h("h2", {}, "Your data"), setting("Location", "Conversations, projects, drafts and scans are stored in this folder.", h("code", {class: "small"}, status.folder)), setting("Saved keys", status.keys === "windows-account" ? "Encrypted for your Windows account on this PC." : "Protected by file permissions only on this system. Use full-disk encryption.", h("span", {class: "tag"}, status.keys === "windows-account" ? "Encrypted" : "File permissions"))));
}
async function account() {
  const mine = await get("/account");
  const old = input({type: "password", autocomplete: "current-password"}), next = input({type: "password", autocomplete: "new-password"}), code = input({inputmode: "numeric", autocomplete: "one-time-code"});
  return h("div", {class: "page-narrow"}, h("section", {class: "setting-group"}, h("h2", {}, "Sign-in"), setting("Email address", "You sign in with this address.", h("span", {}, mine.login || "Company sign-in")),
    setting("Sessions", mine.sessions === 1 ? "You are signed in on one device." : `You are signed in on ${mine.sessions} devices.`, h("div", {class: "btn-row"}, button("Sign out", async () => { await fetch("/auth/sign-out", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"}); location.replace("/"); }), button("Sign out everywhere", async () => { await post("/account/sign-out-everywhere"); location.replace("/"); }, {kind: "danger"}))),
    mine.login && setting("Recovery codes", "Each one replaces the authenticator code once, if you lose your phone.", h("span", {class: mine.recovery_codes < 3 ? "tag tag-warning" : "tag"}, `${mine.recovery_codes} left`))),
    mine.login && h("form", {class: "setting-group stack", onsubmit: e => { e.preventDefault(); save.click(); }}, h("h2", {}, "Change password"), field("Current password", old), field("New password", next, "At least 12 characters. A few unrelated words work well."), field("Authenticator code", code), h("div", {class: "btn-row"}, save = button("Change password", async () => { await post("/account/password", {old: old.value, new: next.value, code: code.value}); location.replace("/"); }, {kind: "primary"})), h("p", {class: "muted small"}, "You will sign in again on every device.")));
}
let save;
async function render() {
  const status = await get("/status");
  let body;
  const shown = TABS.filter(t => (t[0] !== "account" || status.edition === "server") && (t[0] !== "activity" || may("history.read")));
  if (tab === "account" && status.edition === "server") body = await account();
  else if (tab === "activity" && may("history.read")) {
    const rows = await get("/activity");
    body = rows.length ? table(["Time", "Action", "Item", "Result"], rows.map(r => h("tr", {}, h("td", {class: "muted"}, when(r.time)), h("td", {}, r.action), h("td", {}, h("span", {class: "truncate"}, r.target)), h("td", {}, r.result)))) : empty("Nothing yet", "Changes to connections, models and outside services are listed here.");
  } else if (tab === "about") {
    body = h("div", {class: "page-narrow stack"}, h("h2", {}, `AstraForge Convergence ${status.version}`), h("p", {}, "Free software under the GNU Affero General Public License, version 3. You can use, study, share and change it. If you share it or let others use it over a network, you must offer them the source code under the same licence."), h("p", {}, "It comes with no warranty."), h("div", {class: "btn-row"}, h("a", {class: "btn btn-primary", href: "/source.zip"}, "Download source code")), h("p", {class: "muted small"}, "Service names and logos belong to their owners. Their use here does not mean they endorse AstraForge."));
  } else body = general(status);
  if (location.hash.startsWith("#settings")) layout({main: [head("Settings", "", [], {plain: true}), tabs("Settings", shown, tab, id => { location.hash = "settings/" + id; }), scroll("Settings", body)]});
}
export async function open(view) { tab = TABS.some(t => t[0] === view) ? view : "general"; await render(); }
