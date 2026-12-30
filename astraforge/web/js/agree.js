// SPDX-License-Identifier: AGPL-3.0-only
// What the AI has prepared: a page that it opens, and changes that wait for a yes. The yes counts for exactly what is shown here.
import {ApiError, button, get, h, icon, link, post, toast} from "./ui.js";
import {refLink} from "./markdown.js";

const STATE = {done: ["Done", "tag-success"], conflict: ["Changed meanwhile", "tag-warning"], failed: ["Not done", "tag-danger"], undone: ["Taken back", ""], kept: ["Left alone", "tag-warning"]};
const SHOWN = 8;

export const showLink = s => h("a", {class: "show-link", href: "#" + s.place}, icon("arrow-right", true), h("span", {class: "grow"}, h("strong", {}, s.title), s.note ? h("span", {class: "muted small"}, s.note) : null));
/** Changed lines of a file, as the server has compared them. */
export function diffView(rows) {
  if (!rows.length) return h("p", {class: "pad muted"}, "No changes.");
  return h("div", {class: "diff"}, rows.map(r => r.kind === "@" ? h("div", {class: "gap"}, h("span"), h("span"), h("span")) : h("div", {class: r.kind === "+" ? "add" : r.kind === "-" ? "del" : ""}, h("span", {}, r.number), h("span", {}, r.kind.trim()), h("span", {}, r.text))));
}
const value = v => v === "" || v === null || v === undefined ? "empty" : String(v);
const line = c => h("li", {}, h("div", {class: "grow"}, h("span", {}, c.text, c.item ? [" ", refLink([c.item.kind, c.item.id, c.item.label, c.item.title])] : null),
  c.fields.length ? h("ul", {class: "plan-fields small muted"}, c.fields.map(([name, old, now]) => h("li", {}, old === null ? `${name}: ${value(now)}` : [`${name}: `, h("s", {}, value(old)), " to ", h("span", {class: "plan-new"}, value(now))]))) : null, c.diff?.length ? h("details", {class: "plan-diff", open: c.diff.length < 24}, h("summary", {class: "small"}, "See the lines"), h("div", {class: "dialog-scroll", tabindex: "0", role: "region", "aria-label": "Changed lines"}, diffView(c.diff))) : null, c.note ? h("p", {class: "small plan-note"}, c.note) : null, c.url ? h("p", {class: "small"}, link(c.url, "Open it")) : null), STATE[c.state] ? h("span", {class: "tag " + STATE[c.state][1]}, STATE[c.state][0]) : null);

/** The card of a plan. It reads the plan again, so it always shows what is true now. */
export function planCard(given) {
  const box = h("section", {class: "agree", "aria-label": "Prepared changes"});
  const id = given.id || given;
  let all = false, timer;
  const load = async () => { try { draw(await get("/plans/" + id)); } catch (error) { if (error instanceof ApiError && error.status === 404) box.replaceChildren(h("p", {class: "muted small"}, "This plan does not exist any more.")); else box.replaceChildren(h("p", {class: "error-text"}, error.message)); } };
  const go = (what, after) => async () => { draw(await post(`/plans/${id}/${what}`)); if (after) toast(after); document.dispatchEvent(new Event("work")); };
  function draw(p) {
    clearTimeout(timer);
    const shown = all ? p.changes : p.changes.slice(0, SHOWN), waiting = p.status === "waiting", busy = ["running", "undoing"].includes(p.status);
    box.dataset.state = p.status;
    box.replaceChildren(...[h("header", {}, h("h3", {class: "grow"}, waiting ? p.title + "?" : p.title), busy ? h("span", {class: "tag"}, `${p.finished} of ${p.total}`) : null),
      h("p", {class: "muted small"}, {waiting: "Nothing has changed yet.", running: "Working on it. You can leave this page.", undoing: "Taking it back.", done: p.failed ? `${p.done} of ${p.total} done.` : "All done.", stopped: `Stopped after ${p.done} of ${p.total}.`, undone: "Taken back.", expired: "This waited too long. Ask again.", refused: "You said no. Nothing has changed."}[p.status]),
      h("ul", {class: "agree-list"}, shown.map(line)), p.changes.length > shown.length ? button(`Show all ${p.changes.length}`, () => { all = true; draw(p); }) : null,
      waiting ? h("p", {class: "small muted"}, p.undo) : null,
      h("div", {class: "btn-row"}, waiting ? [button(p.label, go("yes"), {kind: "primary"}), button("No", go("no"))] : null, busy && p.status === "running" ? button("Stop", go("stop")) : null, p.can_undo ? button("Undo", go("undo", "Taken back where nothing had changed since"), {symbol: "history"}) : null)].filter(Boolean));
    if (busy) timer = setTimeout(() => { if (box.isConnected) load(); }, 1200);
  }
  if (given.changes) draw(given); else load();
  return box;
}
