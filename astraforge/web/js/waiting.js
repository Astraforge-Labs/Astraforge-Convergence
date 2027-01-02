// SPDX-License-Identifier: AGPL-3.0-only
// Changes that need a second person: weaker protection, strong rights and serious findings that are said to be nothing.
import {area, button, dialog, empty, field, get, h, head, layout, post, scroll, table, toast, when} from "./ui.js";
import {secretLink} from "./teams.js";

const KIND = {
  environment: "Release protection",
  "environment.remove": "Release protection",
  "environment.unlock": "Release protection",
  "freeze.end": "Release protection",
  "issue.wrong": "Security finding",
  "role.give": "Rights",
  "role.change": "Rights",
  "person.invite": "New person",
  "person.reset": "Sign-in",
  "signin.mappings": "Rights",
  "signin.passwords": "Sign-in",
  "person.hand_over": "Rights",
  "connection.access": "Connection",
  "connection.write": "Connection",
  "hold.start": "Legal hold",
  "hold.end": "Legal hold",
  "case.open": "Investigation",
  careful: "Sensitive data",
  purview: "Sensitive data",
  feed: "Updates",
};

function decide(w, yes, again) {
  const note = area({rows: 3});
  dialog(
    yes ? "Agree to this?" : "Refuse this?",
    [
      h("p", {}, h("strong", {}, w.title)),
      h(
        "ul",
        {},
        w.lines.map(l => h("li", {}, l)),
      ),
      h(
        "p",
        {class: "muted small"},
        `${w.asked_name} asked for it. ${yes ? "It happens as soon as you agree, and the history names both of you." : "Nothing changes."}`,
      ),
      field("Note", note),
    ],
    {
      label: yes ? "Agree" : "Refuse",
      kind: yes ? "primary" : "danger",
      submit: async () => {
        const made = await post(`/second/${w.id}/decide`, {yes, note: note.value});
        await again();
        if (made.secret)
          setTimeout(() =>
            secretLink(
              w.kind === "person.reset" ? "Reset link ready" : "Invitation ready",
              `Send this link to the person it is for. It works once and is not shown again.`,
              w.kind === "person.reset" ? "reset" : "join",
              made.secret,
            ),
          );
        else toast(yes ? "Agreed" : "Refused");
      },
    },
  );
}
export async function open() {
  const list = await get("/second"),
    ours = list.filter(w => !w.own),
    mine = list.filter(w => w.own);
  const rows = (items, actions) =>
    table(
      ["What", "Kind", "Asked by", "Ends", "Action"],
      items.map(w =>
        h(
          "tr",
          {},
          h(
            "td",
            {class: "wrap"},
            h("strong", {}, w.title),
            w.lines.map(l => h("div", {class: "small muted"}, l)),
          ),
          h("td", {}, KIND[w.kind] || "Change"),
          h("td", {}, w.asked_name, h("div", {class: "muted small"}, when(w.created))),
          h("td", {class: "muted"}, when(w.expires)),
          h("td", {}, h("div", {class: "btn-row"}, actions(w))),
        ),
      ),
    );
  layout({
    main: [
      head("Second person", "", [], {plain: true}),
      scroll(
        "Second person",
        h(
          "div",
          {class: "stack"},
          ours.length
            ? h(
                "section",
                {},
                h("h2", {class: "pad"}, "Waits for you"),
                rows(ours, w => [
                  button("Agree", () => decide(w, true, open), {kind: "primary"}),
                  button("Refuse", () => decide(w, false, open)),
                ]),
              )
            : null,
          mine.length
            ? h(
                "section",
                {},
                h("h2", {class: "pad"}, "You asked"),
                rows(mine, w =>
                  button("Take back", async () => {
                    await post(`/second/${w.id}/decide`, {yes: false});
                    toast("Taken back");
                    await open();
                  }),
                ),
              )
            : null,
          list.length
            ? null
            : empty(
                "Nothing waits for a second person",
                "When someone weakens a protection, gives strong rights or calls a serious finding harmless, someone else has to agree. That waits here.",
              ),
        ),
      ),
    ],
  });
}
