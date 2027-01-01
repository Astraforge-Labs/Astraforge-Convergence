// SPDX-License-Identifier: AGPL-3.0-only
// Microsoft Purview: what the company enters, and whether it works.
import {button, facts, field, get, h, icon, input, post, put, select, toast} from "/js/ui.js";

export async function tab({again}) {
  const s = await get("/purview"),
    on = h("input", {type: "checkbox", checked: s.on}),
    tenant = input({value: s.tenant, spellcheck: "false", placeholder: "00000000-0000-0000-0000-000000000000"}),
    client = input({value: s.client, spellcheck: "false", placeholder: "00000000-0000-0000-0000-000000000000"}),
    secret = input({
      type: "password",
      autocomplete: "new-password",
      placeholder: s.secret ? "Stored. Leave it empty to keep it" : "",
    }),
    away = select(
      [
        ["stop", "Stop the question"],
        ["go", "Go on without it"],
      ],
      s.away,
    ),
    result = h("div", {"aria-live": "polite"});
  const save = async () => {
    const made = await put("/purview", {
      on: on.checked,
      tenant: tenant.value,
      client: client.value,
      secret: secret.value,
      away: away.value,
    });
    if (!made.waits) toast("Saved");
    await again();
  };
  const test = async () => {
    const r = await post("/purview/test");
    result.replaceChildren(
      facts([
        ["A question of yours", r.question],
        ["An answer to you", r.answer],
      ]),
    );
  };
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "Microsoft Purview"),
    h(
      "p",
      {class: "muted"},
      "For companies that use Entra ID and have rules in Purview. Purview then says whether a question may go to a model, and keeps questions and answers for its own search, holds and investigations.",
    ),
    h(
      "p",
      {class: "note"},
      icon("info", true),
      h(
        "span",
        {},
        "When this is on, the text of each question to a model, with its files, and of each answer goes to Microsoft. What the AI looks up in AstraForge does not. People are found by their email address.",
      ),
    ),
    h("label", {class: "check-row"}, on, h("span", {}, "Ask Purview")),
    field("Directory (tenant) ID", tenant),
    field("Application (client) ID", client),
    field(
      "Secret of the application",
      secret,
      "The application needs the rights ProtectionScopes.Compute.User, Content.Process.User and User.ReadBasic.All in Microsoft Graph, as application permissions with the consent of an administrator.",
    ),
    field("When Purview does not answer", away),
    h("div", {class: "btn-row"}, button("Save", save, {kind: "primary"}), button("Try it", test, {busy: "Asking"})),
    result,
  );
}
