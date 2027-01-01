// SPDX-License-Identifier: AGPL-3.0-only
// Where the history goes, so that a security team sees it in its own tool.
import {button, facts, field, get, h, icon, input, post, put, select, toast, when} from "/js/ui.js";

const PLACE = {
  syslog: "tls://logs.example.com:6514",
  splunk: "https://splunk.example.com:8088",
  sentinel: "https://name.region.ingest.monitor.azure.com",
  https: "https://logs.example.com/events",
};
export async function tab({again}) {
  const s = await get("/feed"),
    on = h("input", {type: "checkbox", checked: s.on}),
    kind = select(Object.entries(s.kinds), s.kind),
    text = (name, more = {}) => input({value: s[name], spellcheck: "false", ...more});
  const address = text("address"),
    tenant = text("tenant"),
    client = text("client"),
    rule = text("rule", {placeholder: "dcr-"}),
    stream = text("stream", {placeholder: "Custom-AstraForge_CL"}),
    secret = input({
      type: "password",
      autocomplete: "new-password",
      placeholder: s.secret ? "Stored. Leave it empty to keep it" : "",
    });
  const azure = h(
    "div",
    {class: "stack"},
    field("Directory (tenant) ID", tenant),
    field("Application (client) ID", client),
    field("Immutable ID of the data collection rule", rule),
    field("Stream", stream),
  );
  const secretField = field("Secret or token", secret),
    change = () => {
      azure.hidden = kind.value !== "sentinel";
      secretField.hidden = kind.value === "syslog";
      address.placeholder = PLACE[kind.value];
    };
  kind.addEventListener("change", change);
  change();
  const save = async () => {
    const made = await put("/feed", {
      on: on.checked,
      kind: kind.value,
      address: address.value,
      tenant: tenant.value,
      client: client.value,
      rule: rule.value,
      stream: stream.value,
      secret: secret.value,
    });
    if (!made.waits) toast("Saved");
    await again();
  };
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "Feed for security tools"),
    h(
      "p",
      {class: "muted"},
      "Every event of the history goes to the tool of your security team within two minutes. When the tool is away, the events wait here and follow later.",
    ),
    s.on
      ? facts([
          ["Last sent", s.last ? when(s.last) : "Not yet"],
          ["Waiting", String(s.waiting)],
          ["Problem", s.error],
        ])
      : null,
    h(
      "p",
      {class: "note"},
      icon("info", true),
      h(
        "span",
        {},
        "An event says who did what, when and to which item, with the title of the item. It never holds the text of a chat, a file or a key. The titles of confidential items are left out.",
      ),
    ),
    h("label", {class: "check-row"}, on, h("span", {}, "Send the history")),
    field("Tool", kind),
    field("Address", address),
    azure,
    secretField,
    h(
      "div",
      {class: "btn-row"},
      button("Save", save, {kind: "primary"}),
      button(
        "Send a test",
        async () => {
          await post("/feed/test");
          toast("The tool took it");
        },
        {busy: "Sending"},
      ),
    ),
  );
}
