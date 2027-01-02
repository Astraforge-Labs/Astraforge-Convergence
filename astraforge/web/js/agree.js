// SPDX-License-Identifier: AGPL-3.0-only
// What the AI has prepared: a page that it opens, and changes that it has made or that wait for a yes. The yes counts for exactly what is shown here.
import {ApiError, button, get, h, icon, link, may, post} from "./ui.js";
import {saveLinks} from "./files.js";
import {refLink} from "./markdown.js";
import {connectDialog} from "./connections.js";
import {openSetup} from "./models.js";

const STATE = {
  done: ["Done", "tag-success"],
  conflict: ["Changed meanwhile", "tag-warning"],
  failed: ["Not done", "tag-danger"],
  undone: ["Taken back", ""],
  kept: ["Left alone", "tag-warning"],
};
const SHOWN = 8;

export function showLink(s) {
  if (s.setup) {
    const box = h(
      "section",
      {class: "show-link setup-card"},
      icon("plug", true),
      h("div", {class: "grow"}, h("strong", {}, s.title), h("span", {class: "muted small"}, s.note)),
    );
    if (s.place === "models") {
      if (may("model.manage") && may("model.read"))
        box.append(
          button(
            "Open secure form",
            () =>
              openSetup(s.setup, async () => {
                box.replaceChildren(
                  icon("check", true),
                  h(
                    "div",
                    {class: "grow"},
                    h("strong", {}, "Model added"),
                    h("a", {href: "#models"}, "Manage and test model"),
                  ),
                );
              }),
            {kind: "primary"},
          ),
        );
      else box.append(h("p", {class: "muted small"}, "Ask someone who manages models."));
      return box;
    }
    if (may("connection.read") && (may("connection.manage") || may("connection.own")))
      box.append(
        button(
          "Open secure form",
          async () => {
            const info = (await get("/connectors")).find(c => c.id === s.setup);
            if (!info) throw new Error("This service is no longer available. Open Connections for other services.");
            connectDialog(info, async made => {
              box.replaceChildren(
                icon("check", true),
                h(
                  "div",
                  {class: "grow"},
                  h("strong", {}, info.name + " connected"),
                  h("a", {href: "#connections/" + made.id}, "Manage connection"),
                ),
              );
              document.dispatchEvent(new Event("work"));
            });
          },
          {kind: "primary"},
        ),
      );
    else box.append(h("p", {class: "muted small"}, "Ask someone who manages connections."));
    return box;
  }
  return h(
    "a",
    {class: "show-link", href: "#" + s.place},
    icon("arrow-right", true),
    h("span", {class: "grow"}, h("strong", {}, s.title), s.note ? h("span", {class: "muted small"}, s.note) : null),
  );
}
/** Changed lines of a file, as the server has compared them. */
export function diffView(rows) {
  if (!rows.length) return h("p", {class: "pad muted"}, "No changes.");
  return h(
    "div",
    {class: "diff"},
    rows.map(r =>
      r.kind === "@"
        ? h("div", {class: "gap"}, h("span"), h("span"), h("span"))
        : h(
            "div",
            {class: r.kind === "+" ? "add" : r.kind === "-" ? "del" : ""},
            h("span", {}, r.number),
            h("span", {}, r.kind.trim()),
            h("span", {}, r.text),
          ),
    ),
  );
}
const value = v => (v === "" || v === null || v === undefined ? "empty" : String(v));
/** Something new does not repeat its own name, and a task is what every new ticket is. */
const worth = c =>
  c.fields.filter(([name, old, now]) => old !== null || (now !== c.text && !(name === "Type" && now === "Task")));
const line = c =>
  h(
    "li",
    {},
    h(
      "div",
      {class: "grow"},
      h(
        "span",
        {},
        c.text,
        c.item && c.item.label !== c.text ? [" ", refLink([c.item.kind, c.item.id, c.item.label, c.item.title])] : null,
      ),
      worth(c).length
        ? h(
            "ul",
            {class: "plan-fields small muted"},
            worth(c).map(([name, old, now]) =>
              h(
                "li",
                {},
                old === null
                  ? `${name}: ${value(now)}`
                  : [`${name}: `, h("s", {}, value(old)), " to ", h("span", {class: "plan-new"}, value(now))],
              ),
            ),
          )
        : null,
      c.diff?.length
        ? h(
            "details",
            {class: "plan-diff", open: c.diff.length < 24},
            h("summary", {class: "small"}, "See the lines"),
            h(
              "div",
              {class: "dialog-scroll", tabindex: "0", role: "region", "aria-label": "Changed lines"},
              diffView(c.diff),
            ),
          )
        : null,
      c.note ? h("p", {class: "small plan-note"}, c.note) : null,
      c.url ? h("p", {class: "small"}, link(c.url, "Open it")) : null,
      c.made
        ? h(
            "div",
            {class: "made-links"},
            h("a", {class: "btn btn-primary", href: "#made/" + c.made.id}, "Open"),
            saveLinks(c.made),
          )
        : null,
    ),
    STATE[c.state] ? h("span", {class: "tag " + STATE[c.state][1]}, STATE[c.state][0]) : null,
  );

const TEXT = {
  waiting: "Nothing has changed yet.",
  running: "Working on it. You can leave this page.",
  undoing: "Taking it back.",
  undone: "Taken back.",
  expired: "This waited too long. Ask again.",
  refused: "You said no. Nothing has changed.",
};
/** The card of a plan. It reads the plan again, so it always shows what is true now. A small change that is done gets one line. */
export function planCard(given) {
  const box = h("section", {class: "agree", "aria-label": "Changes"});
  const id = given.id || given;
  let all = false,
    timer,
    approvedHere = false,
    last = given.changes ? given : null;
  const load = async () => {
    try {
      draw(await get("/plans/" + id));
    } catch (error) {
      if (error instanceof ApiError && error.status === 404)
        box.replaceChildren(h("p", {class: "muted small"}, "This plan does not exist any more."));
      else box.replaceChildren(h("p", {class: "error-text"}, error.message));
    }
  };
  const go = (what, body) => async () => {
    let result;
    try {
      result = await post(`/plans/${id}/${what}`, body);
    } catch (error) {
      await load(); // more may have been added to it
      throw error;
    }
    if (what === "yes") approvedHere = true;
    if (what === "no") document.dispatchEvent(new CustomEvent("objective-plan", {detail: {id, done: false}}));
    draw(result);
    document.dispatchEvent(new Event("work"));
  };
  const look = () => {
    if (!box.isConnected) return ["work", "touched"].forEach(e => document.removeEventListener(e, look));
    if (last?.undo_until) load();
  }; // something may have changed since, and then the link goes
  function draw(p) {
    clearTimeout(timer);
    if (last?.status !== p.status || !box.childElementCount)
      document.dispatchEvent(new CustomEvent("plan-state", {detail: {id, waits: p.status === "waiting"}}));
    last = p;
    const waiting = p.status === "waiting",
      busy = ["running", "undoing"].includes(p.status),
      quick = p.direct && p.status === "done" && !p.failed,
      most = quick ? 4 : SHOWN,
      left = p.undo_until * 1000 - Date.now();
    const plain =
        quick &&
        p.total === 1 &&
        !p.changes[0].note &&
        !p.changes[0].diff.length &&
        !p.changes[0].made &&
        (p.title.includes(p.changes[0].text) || (!p.changes[0].fields.length && !p.changes[0].item)),
      shown = all ? p.changes : p.changes.slice(0, most),
      kept = p.changes.filter(c => c.state === "kept").length;
    const undo = left > 0 ? button("Undo", go("undo"), {class: "link-btn"}) : null,
      lost = waiting && p.undo.includes("bring it back");
    box.dataset.state = p.status;
    box.toggleAttribute("data-quick", quick);
    box.replaceChildren(
      ...[
        h(
          "header",
          {},
          quick ? icon("check", true) : null,
          h("h3", {class: "grow"}, waiting ? p.title + "?" : p.title),
          busy ? h("span", {class: "tag"}, `${p.finished} of ${p.total}`) : null,
          quick ? undo : null,
        ),
        quick
          ? null
          : h(
              "p",
              {class: "muted small"},
              p.status === "done"
                ? p.failed
                  ? `${p.done} of ${p.total} done.`
                  : "Done."
                : p.status === "stopped"
                  ? `Stopped after ${p.done} of ${p.total}.`
                  : p.status === "undone" && kept
                    ? kept === p.total
                      ? "Left as it is."
                      : `Taken back, except ${kept}.`
                    : TEXT[p.status],
              waiting && p.why ? ` ${p.why}` : null,
            ),
        plain
          ? null
          : h(
              "ul",
              {class: "agree-list"},
              shown.map(c => line(quick && c.state === "done" ? {...c, state: ""} : c)),
            ),
        !plain && p.changes.length > shown.length
          ? button(`Show all ${p.changes.length}`, () => {
              all = true;
              draw(p);
            })
          : null,
        waiting
          ? h(
              "p",
              {class: lost ? "small agree-warn" : "small muted"},
              lost ? icon("circle-alert", true) : null,
              h("span", {}, p.undo),
            )
          : null,
        p.can_force ? h("p", {class: "small muted"}, "Bringing it back overwrites what was changed since.") : null,
        waiting || p.status === "running" || p.can_force || (undo && !quick)
          ? h(
              "div",
              {class: "btn-row"},
              waiting
                ? [
                    button(p.label, go("yes", {seen: p.total}), {kind: lost ? "danger" : "primary"}),
                    button("No", go("no")),
                  ]
                : null,
              p.status === "running" ? button("Stop", go("stop")) : null,
              p.can_force ? button("Bring it back anyway", go("undo", {all: true})) : null,
              quick ? null : undo,
            )
          : null,
      ].filter(Boolean),
    );
    if (approvedHere && p.status !== "waiting" && !busy) {
      approvedHere = false;
      document.dispatchEvent(new CustomEvent("objective-plan", {detail: {id, done: p.status === "done" && !p.failed}}));
    }
    if (busy)
      timer = setTimeout(() => {
        if (box.isConnected) load();
      }, 1200);
    else if (left > 0)
      timer = setTimeout(() => {
        if (box.isConnected) draw({...p, undo_until: 0});
      }, left);
  }
  if (last) draw(last);
  else load();
  ["work", "touched"].forEach(e => document.addEventListener(e, look));
  return box;
}
