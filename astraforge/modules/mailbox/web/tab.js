// SPDX-License-Identifier: AGPL-3.0-only
// The administrator says once which application people sign in to. Each person then connects the own mailbox.
import {button, field, get, h, icon, input, put, select, toast} from "/js/ui.js";

const HELP = {
  outlook:
    "In Entra ID, register an application with a web address for the way back. Delegated permissions: User.Read and Mail.ReadBasic, or Mail.Read to show the text.",
  teams:
    "The same application can do this too. Delegated permissions: User.Read and Chat.Read. Microsoft offers nothing smaller that shows who wrote.",
  gmail:
    "In the Google Cloud console, make an OAuth client of the type web application. For your own Workspace, choose the audience Internal. Google calls these scopes restricted: other audiences need a review by Google.",
  slack: "At api.slack.com/apps, make an app with the user scope search:read and turn on PKCE.",
};
export async function tab({again}) {
  const {callback, kinds} = await get("/mail-apps");
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "Mail and chats"),
    h(
      "p",
      {class: "muted"},
      "Say once which application people sign in to. Then each person can connect the own mailbox. AstraForge only reads, and nobody sees the mail of someone else, you neither.",
    ),
    h(
      "p",
      {class: "note"},
      icon("info", true),
      h(
        "span",
        {},
        "The address for the way back, which each service asks for: ",
        h("span", {class: "mono"}, callback),
      ),
    ),
    kinds.map(k => {
      const client = input({value: k.client, spellcheck: "false"}),
        secret = input({
          type: "password",
          autocomplete: "new-password",
          placeholder: k.secret ? "Stored. Leave it empty to keep it" : "",
        }),
        tenant = input({value: k.tenant, spellcheck: "false"}),
        level = select(
          [
            ["basic", "Only sender, subject and time"],
            ["full", "Also the text, when the person opens a mail or asks the AI"],
          ],
          k.level,
        );
      return h(
        "details",
        {open: !!k.client},
        h(
          "summary",
          {},
          icon("chevron-right", true),
          k.name,
          k.client ? h("span", {class: "tag tag-success"}, "On") : null,
        ),
        h(
          "div",
          {class: "stack"},
          h("p", {class: "muted small"}, HELP[k.id]),
          k.tenants ? field("Directory (tenant) ID", tenant) : null,
          field("Client ID", client, "Leave it empty to turn this off."),
          field("Client secret", secret),
          k.levels
            ? field(
                "What AstraForge may read",
                level,
                "People who are connected already have to connect again to give more.",
              )
            : null,
          h(
            "div",
            {class: "btn-row"},
            button(
              "Save",
              async () => {
                await put("/mail-apps/" + k.id, {
                  client: client.value,
                  secret: secret.value,
                  tenant: tenant.value,
                  level: level.value,
                });
                toast("Saved");
                await again();
              },
              {kind: "primary"},
            ),
          ),
        ),
      );
    }),
  );
}
