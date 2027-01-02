// SPDX-License-Identifier: AGPL-3.0-only
// A button for each release: link or make a change request or an incident.
import {approve, button, dialog, facts, field, get, h, input, may, post, select} from "/js/ui.js";

async function add(r, again) {
  const all = may("connection.read") ? (await get("/connections")).filter(c => c.connector === "servicenow") : [];
  if (!all.length) return dialog("ServiceNow", h("p", {}, "Add a ServiceNow connection first."));
  const c = select(
      all.map(x => [x.id, x.name]),
      all[0].id,
    ),
    number = input({placeholder: "CHG0030001"}),
    waiting = ["asked", "approved"].includes(r.state),
    make = (label, kind) =>
      button(label, async () => {
        const t = await post(`/releases/${r.id}/outside/prepare`, {connection: c.value, kind});
        box.close();
        approve(t, facts(t.details.map(d => [d.label, d.value])), "Create", again);
      });
  const box = dialog(
    `ServiceNow for ${r.version}`,
    [
      field("Connection", c),
      field(waiting ? "Change or incident" : "Incident", number, "Link the same number again to read its state."),
      may("connection.change")
        ? h(
            "div",
            {class: "btn-row"},
            waiting ? make("Create a change request", "change") : null,
            (r.emergency || r.state === "failed") && !r.links.some(l => l.label.startsWith("INC"))
              ? make("Create an incident", "incident")
              : null,
          )
        : null,
    ],
    {
      label: "Link",
      submit: async () => {
        await post(`/releases/${r.id}/outside`, {connection: c.value, number: number.value});
        await again();
      },
    },
  );
}
let connected = false;
/** Asked each time before the releases are shown, so that nobody gets a button that leads nowhere. */
export async function before() {
  connected = may("connection.read") && (await get("/connections")).some(c => c.connector === "servicenow");
}
export function release(r, again) {
  return connected &&
    (["asked", "approved", "failed"].includes(r.state) || r.emergency) &&
    r.state !== "refused" &&
    may("connection.use")
    ? button("ServiceNow", () => add(r, again))
    : null;
}
