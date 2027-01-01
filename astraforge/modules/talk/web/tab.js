// SPDX-License-Identifier: AGPL-3.0-only
// Astra Talk for oneself, and for whoever manages the app also for everyone.
import {button, get, h, icon, may, put, toast} from "/js/ui.js";

export async function tab({again}) {
  const s = await get("/talk-settings"),
    box = on => h("input", {type: "checkbox", checked: on}),
    out = box(!s.out),
    on = box(s.on),
    everyone = box(s.everyone),
    teams = (s.teams || []).map(t => [t, box(!s.teams_off.includes(t.id))]);
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "Astra Talk"),
    h("p", {class: "muted"}, "Messages between colleagues, in groups, and beside a ticket, a release or an issue."),
    h(
      "label",
      {class: "check-row"},
      out,
      h("span", {}, "I want to use it. When this is off, nobody can write to you."),
    ),
    h(
      "div",
      {class: "btn-row"},
      button(
        "Save",
        async () => {
          await put("/talk/out", {out: !out.checked});
          toast("Saved");
          document.dispatchEvent(new Event("talked"));
          await again();
        },
        {kind: may("app.manage") ? "" : "primary"},
      ),
    ),
    may("app.manage")
      ? [
          h("h2", {}, "For everyone"),
          h(
            "p",
            {class: "note"},
            icon("info", true),
            h(
              "span",
              {},
              "Only the people in a conversation can read it. You cannot. It is private, and not end-to-end encrypted: whoever runs the server or its database could read it, and an investigation by two people can. Tell your people before you turn it on.",
            ),
          ),
          h("label", {class: "check-row"}, on, h("span", {}, "Astra Talk is on")),
          h(
            "label",
            {class: "check-row"},
            everyone,
            h(
              "span",
              {},
              "Everyone may write to everyone. When this is off, people write to colleagues of their own teams.",
            ),
          ),
          teams.length
            ? h(
                "fieldset",
                {},
                h("legend", {}, "Teams that use it"),
                teams.map(([t, b]) => h("label", {class: "check-row"}, b, h("span", {}, t.name))),
              )
            : null,
          h(
            "div",
            {class: "btn-row"},
            button(
              "Save for everyone",
              async () => {
                await put("/talk-settings", {
                  on: on.checked,
                  everyone: everyone.checked,
                  teams_off: teams.filter(([, b]) => !b.checked).map(([t]) => t.id),
                });
                toast("Saved");
                document.dispatchEvent(new Event("talked"));
                await again();
              },
              {kind: "primary"},
            ),
          ),
        ]
      : null,
  );
}
