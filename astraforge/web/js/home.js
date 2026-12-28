// SPDX-License-Identifier: AGPL-3.0-only
// The first page: what waits for this person.
import {get, h, head, icon, layout, level, scroll, SEVERITY} from "./ui.js";

const SYMBOL = {exceptions: "shield-alert", changes: "git-compare", releases: "rocket", mine: "list-checks", failing: "circle-alert", sprints: "kanban", unowned: "clock", issues: "shield-alert", ready: "rocket", evidence: "file-text", totals: "users", system: "settings"};
const line = i => h("li", {}, h("a", {href: "#" + i.to, class: "home-line"}, i.severity ? h("span", {class: "level-label"}, level(i.severity), h("span", {class: "sr-only"}, SEVERITY[i.severity])) : null, h("span", {class: "grow"}, h("span", {class: "home-text"}, i.text), i.note ? h("span", {class: "muted small"}, i.note) : null), i.due ? h("span", {class: i.late ? "tag tag-danger" : "tag"}, i.late ? `Late, ${i.due}` : i.due) : i.late ? h("span", {class: "tag tag-danger"}, "Urgent") : null));
export async function open() {
  const {name, cards} = await get("/home"), full = cards.filter(c => c.count), rest = cards.filter(c => !c.count);
  layout({main: [head("Home", "", [], {plain: true}), scroll("Home", h("div", {class: "home"}, h("p", {class: "home-hello"}, full.length ? `${name === "You" ? "Here is" : name + ", here is"} what waits for you.` : "Nothing waits for you right now."),
    full.map(c => h("section", {class: "home-card", "aria-label": c.title}, h("header", {}, icon(SYMBOL[c.id] || "info", true), h("h2", {class: "grow"}, c.title), h("span", {class: "num"}, c.count)), h("ul", {}, c.items.map(line)), c.count > c.items.length ? c.to ? h("a", {class: "home-more", href: "#" + c.to}, `Show all ${c.count}`) : h("p", {class: "muted small home-more"}, `${c.count - c.items.length} more`) : null)),
    rest.length ? h("section", {class: "home-quiet"}, h("h2", {}, "All clear"), h("ul", {}, rest.map(c => h("li", {}, icon("check", true), c.empty)))) : null))]});
}
