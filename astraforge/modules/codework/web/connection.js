// SPDX-License-Identifier: AGPL-3.0-only
// The list of watched repositories on the page of a code host.
import {showOnce} from "/js/settings.js";
import {button, confirmDialog, del, dialog, field, get, h, icon, input, may, place, post, toast, when} from "/js/ui.js";

const HOSTS = ["github", "gitlab", "azure-devops"],
  SAMPLE = {github: "organization/repository", gitlab: "group/project", "azure-devops": "project/repository"};
/** Repositories whose branches, pull requests, commits and runs find their tickets by themselves. */
export async function connection(current, again) {
  if (!HOSTS.includes(current.connector)) return null;
  const watched = await get(`/connections/${current.id}/repositories`),
    edit = may("connection.use") && may("work.edit");
  const add = () => {
    const repo = input({placeholder: SAMPLE[current.connector]});
    dialog(
      "Watch a repository",
      [
        h(
          "p",
          {},
          "Branches, pull requests, commits and pipeline runs that name a ticket, such as PAY-12, are linked to it. It looks every five minutes, with your rights.",
        ),
        field("Repository", repo),
      ],
      {
        label: "Watch",
        busy: "Checking",
        submit: async () => {
          await post(`/connections/${current.id}/repositories`, {repo: repo.value});
          toast("Watching. The first look goes back 30 days.");
          await again();
        },
      },
    );
  };
  const hook = async w => {
    const made = await post(`/repositories/${w.id}/hook`),
      secret = {
        github: [
          "In the repository on GitHub, add a webhook for pushes and pull requests with the content type application/json.",
          "Secret",
          made.secret,
        ],
        gitlab: [
          "In the project on GitLab, add a webhook for push, merge request and pipeline events.",
          "Secret token",
          made.secret,
        ],
        "azure-devops": [
          "In Azure DevOps, add a service hook of the kind Web Hooks with this HTTP header.",
          "Header",
          "X-AstraForge-Secret: " + made.secret,
        ],
      }[made.kind];
    await again();
    showOnce("Webhook", secret[0] + " It is shown once.", {
      Address: location.origin + made.path,
      [secret[1]]: secret[2],
    });
  };
  const remove = w =>
    confirmDialog(
      "Stop watching?",
      `Links from ${w.repo} stay on their tickets. New work is not linked any more.`,
      "Stop watching",
      async () => {
        await del("/repositories/" + w.id);
        await again();
      },
    );
  return h(
    "div",
    {class: "stack stack-tight"},
    h("h3", {}, "Watched repositories"),
    watched.length
      ? watched.map(w =>
          h(
            "div",
            {class: "stack stack-tight small"},
            h("strong", {class: "wrap"}, w.repo),
            h(
              "div",
              {class: "muted"},
              `${w.ran ? "Last look " + when(w.ran) : "Not looked yet"}. ${w.found} ${w.found === 1 ? "link" : "links"} found. ${w.hook ? "Has a webhook. " : ""}${place() === "the server" ? `Uses the rights of ${w.owner}.` : ""}`,
            ),
            w.error ? h("p", {class: "note note-danger"}, icon("info", true), h("span", {}, w.error)) : null,
            edit
              ? h(
                  "div",
                  {class: "btn-row"},
                  button("Look now", async () => {
                    await post(`/repositories/${w.id}/run`);
                    toast("Started");
                    setTimeout(() => again().catch(() => {}), 2500);
                  }),
                  place() === "the server" ? button(w.hook ? "New webhook" : "Webhook", () => hook(w)) : null,
                  button("Stop", () => remove(w)),
                )
              : null,
          ),
        )
      : h("p", {class: "muted small"}, "None yet. Work in a watched repository is linked to its tickets."),
    edit ? button("Watch a repository", add, {symbol: "plus"}) : null,
  );
}
