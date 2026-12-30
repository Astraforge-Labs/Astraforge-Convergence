// SPDX-License-Identifier: AGPL-3.0-only
/* Confidential tickets, projects and issues: only the people on a list can see them. Server edition only. */
import {button, dialog, get, h, icon, place, put, toast} from "./ui.js";

const WORD = {ticket: "ticket", project: "project", issue: "issue"};
const NOTE = {ticket: "Everyone else, administrators included, no longer finds this ticket, its comments, files, history or messages.",
  project: "Everyone else, administrators included, no longer finds this project and everything in it.",
  issue: "Everyone else, administrators included, no longer finds this issue, also not in later scans. It still counts in totals and still holds back a release."};

/** Opens the list of people. `changed` runs after saving. */
export async function closedDialog(kind, id, changed) {
  const now = await get(`/closed/${kind}/${id}`), on = h("input", {type: "checkbox", checked: now.closed}), boxes = now.could.map(p => [p.id, h("input", {type: "checkbox", checked: now.people.some(x => x.id === p.id)}), p.name]);
  const list = h("fieldset", {class: "check-list", hidden: !now.closed}, h("legend", {}, "Who can see it"), boxes.map(([, box, name]) => h("label", {class: "check-row"}, box, h("span", {}, name))));
  on.addEventListener("change", () => { list.hidden = !on.checked; });
  dialog(`Who can see this ${WORD[kind]}?`, [h("label", {class: "check-row"}, on, h("span", {}, "Confidential, only for the people I choose")), h("p", {class: "muted small"}, NOTE[kind]), list, h("p", {class: "muted small"}, "You stay on the list. The names are of people whose role lets them see this at all. What left AstraForge before, such as an email, a signed proof or a file, stays where it is.")],
    now.may ? {label: "Save", submit: async () => { await put(`/closed/${kind}/${id}`, {closed: on.checked, people: boxes.filter(b => b[1].checked).map(b => b[0])}); toast(on.checked ? "Only the people you chose can see it" : "Your team can see it again"); await changed(); }} : {});
}
export const canClose = () => place() === "the server";
export function closedButton(kind, id, closed, changed) {
  return canClose() ? button(closed ? "Confidential" : "Who can see it", () => closedDialog(kind, id, changed), {symbol: closed ? "lock" : "users"}) : null;
}
export const lock = closed => closed ? h("span", {class: "lock", title: "Confidential"}, icon("lock", true), h("span", {class: "sr-only"}, "Confidential")) : null;
