// SPDX-License-Identifier: AGPL-3.0-only
// The first page: what waits for this person.
import {button, confirmDialog, del, get, h, hasModule, head, icon, layout, level, post, recall, remember, scroll, SEVERITY} from "./ui.js";

const SYMBOL = {exceptions: "shield-alert", changes: "git-compare", releases: "rocket", mine: "list-checks", failing: "circle-alert", sprints: "kanban", unowned: "clock", issues: "shield-alert", ready: "rocket", totals: "users", system: "settings"};
const line = i => h("li", {}, h("a", {href: "#" + i.to, class: "home-line"}, i.severity ? h("span", {class: "level-label"}, level(i.severity), h("span", {class: "sr-only"}, SEVERITY[i.severity])) : null, h("span", {class: "grow"}, h("span", {class: "home-text"}, i.text), i.note ? h("span", {class: "muted small"}, i.note) : null), i.due ? h("span", {class: i.late ? "tag tag-danger" : "tag"}, i.late ? `Late, ${i.due}` : i.due) : i.late ? h("span", {class: "tag tag-danger"}, "Urgent") : null));
const go = (icon_, title, text, to) => h("li", {}, h("a", {href: "#" + to, class: "home-line"}, icon(icon_, true), h("span", {class: "grow"}, h("span", {class: "home-text"}, title), h("span", {class: "muted small"}, text))));
/** For someone new: an example to look at, and the first steps with their own work. */
function start(s, open) {
  const left = s.steps.filter(x => !x.done).length, gone = recall("steps", false);
  if (!s.example && (!left || gone)) return null;
  return h("section", {class: "home-card home-start", "aria-label": "First steps"}, h("header", {}, icon("list-checks", true), h("h2", {class: "grow"}, s.example ? "Look around in the example" : "First steps"), s.example ? null : button("Hide", () => { remember("steps", true); return open(); })),
    s.example ? [h("ul", {}, go("kanban", "Open the board", "Drag a ticket, or open one and read the comment.", `orchestrator/${s.project}/board`), go("git-compare", "See whether a fix worked", "Two findings are fixed, one was only silenced, one file was deleted.", "cops/compare"), go("shield-alert", "Look at the security issues", "Each one has a deadline and can become a ticket.", "cops/issues"), hasModule("reports") ? go("chart", "Look at six weeks of numbers", "Every chart says what it counts.", "reports") : null),
      s.may ? h("p", {class: "home-more"}, button("Remove the example", () => confirmDialog("Remove the example?", "Its project, scans, issues and tests are removed, also tickets that you added to it. Your own work stays.", "Remove", async () => { await del("/example"); await open(); }))) : null]
      : [s.may ? h("div", {class: "home-try"}, h("p", {}, "See how it works first, with an invented shop. You can remove it in one step."), button("Add the example", async () => { await post("/example"); await open(); }, {kind: "primary", symbol: "play", busy: "Making the example"})) : null,
        h("ul", {}, s.steps.map(x => h("li", {}, h("a", {href: "#" + x.to, class: "home-line"}, icon(x.done ? "circle-check" : "square", true), h("span", {class: "grow"}, h("span", {class: "home-text"}, x.title, h("span", {class: "sr-only"}, x.done ? ", done" : ", not done")), h("span", {class: "muted small"}, x.text))))))]);
}
/** The cards, for the page with the chat and for the page of someone who may not use a model. */
export async function view(again = open) {
  const {name, cards, start: first} = await get("/home"), full = cards.filter(c => c.count), rest = cards.filter(c => !c.count);
  return h("div", {class: "home"}, h("p", {class: "home-hello"}, full.length ? `${name === "You" ? "Here is" : name + ", here is"} what waits for you.` : "Nothing waits for you right now."), start(first, again),
    full.map(c => h("section", {class: "home-card", "aria-label": c.title}, h("header", {}, icon(SYMBOL[c.id] || "file-text", true), h("h2", {class: "grow"}, c.title), h("span", {class: "num"}, c.count)), h("ul", {}, c.items.map(line)), c.count > c.items.length ? c.to ? h("a", {class: "home-more", href: "#" + c.to}, `Show all ${c.count}`) : h("p", {class: "muted small home-more"}, `${c.count - c.items.length} more`) : null)),
    rest.length ? h("section", {class: "home-quiet"}, h("h2", {}, "All clear"), h("ul", {}, rest.map(c => h("li", {}, icon("check", true), c.empty)))) : null);
}
export async function open() { layout({main: [head("Home", "", [], {plain: true}), scroll("Home", await view())]}); }
