// SPDX-License-Identifier: AGPL-3.0-only
/* Confidential tickets, projects and issues: only the people on a list can see them. Server edition only. */
import {
  button,
  del,
  dialog,
  field,
  get,
  h,
  icon,
  iconButton,
  input,
  place,
  post,
  put,
  select,
  table,
  toast,
  when,
} from "./ui.js";

const WORD = {ticket: "ticket", project: "project", issue: "issue"};
const NOTE = {
  ticket:
    "Everyone else, administrators included, no longer finds this ticket, its comments, files, history or messages.",
  project: "Everyone else, administrators included, no longer finds this project and everything in it.",
  issue:
    "Everyone else, administrators included, no longer finds this issue, also not in later scans. It still counts in totals and still holds back a release.",
};

/** Opens the list of people. `changed` runs after saving. */
export async function closedDialog(kind, id, changed) {
  const now = await get(`/closed/${kind}/${id}`),
    on = h("input", {type: "checkbox", checked: now.closed}),
    boxes = now.could.map(p => [
      p.id,
      h("input", {type: "checkbox", checked: now.people.some(x => x.id === p.id)}),
      p.name,
    ]);
  const list = h(
    "fieldset",
    {class: "check-list", hidden: !now.closed},
    h("legend", {}, "Who can see it"),
    boxes.map(([, box, name]) => h("label", {class: "check-row"}, box, h("span", {}, name))),
  );
  on.addEventListener("change", () => {
    list.hidden = !on.checked;
  });
  dialog(
    `Who can see this ${WORD[kind]}?`,
    [
      h("label", {class: "check-row"}, on, h("span", {}, "Confidential, only for the people I choose")),
      h("p", {class: "muted small"}, NOTE[kind]),
      list,
      h(
        "p",
        {class: "muted small"},
        "You stay on the list. The names are of people whose role lets them see this at all. What left AstraForge before, such as an email, a signed proof or a file, stays where it is.",
      ),
    ],
    now.may
      ? {
          label: "Save",
          submit: async () => {
            await put(`/closed/${kind}/${id}`, {
              closed: on.checked,
              people: boxes.filter(b => b[1].checked).map(b => b[0]),
            });
            toast(on.checked ? "Only the people you chose can see it" : "Your team can see it again");
            await changed();
          },
        }
      : {},
  );
}
/** A role for one project: someone who is not in the team works in this project and sees nothing else. */
export async function guestDialog(project, link) {
  const now = await get(`/projects/${project.id}/guests`),
    names = Object.fromEntries(now.levels),
    body = h("div", {class: "stack"});
  const again = async () => {
    box.close();
    await guestDialog(project, link);
  };
  const kind = select(
      [
        ...(now.people.length ? [["known", "Someone who has an account"]] : []),
        ["new", "Someone new, with an invitation"],
      ],
      now.people.length ? "known" : "new",
    ),
    who = select(
      now.people.map(p => [p.id, `${p.name} (${p.email})`]),
      "",
    ),
    name = input({maxlength: 80}),
    email = input({type: "email"}),
    level = select(now.levels, "comment"),
    ends = input({type: "date"});
  const known = h(
      "div",
      {class: "stack stack-tight"},
      field("Person", who),
      field("Until", ends, "Leave empty for no end date."),
    ),
    fresh = h("div", {class: "form-row"}, field("Name", name), field("Email address", email));
  const change = () => {
    known.hidden = kind.value !== "known";
    fresh.hidden = kind.value === "known";
  };
  kind.addEventListener("change", change);
  change();
  body.append(
    h(
      "p",
      {class: "muted small"},
      "They see this project and its tickets, and nothing else of your team: no code, no issues, no releases, no AI. Confidential tickets stay hidden from them until someone adds them there.",
    ),
  );
  if (now.closed)
    body.append(
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h("span", {}, "This project is confidential. Add a guest under Who can see it as well."),
      ),
    );
  if (now.guests.length || now.waiting.length)
    body.append(
      table(
        ["Name", "May", "Until", "Action"],
        [
          ...now.guests.map(g =>
            h(
              "tr",
              {},
              h("td", {}, h("strong", {}, g.name), h("div", {class: "muted small"}, g.email)),
              h("td", {}, names[g.level]),
              h("td", {class: "muted"}, g.ends ? when(g.ends) : "No end"),
              h(
                "td",
                {},
                iconButton("x", `Remove ${g.name}`, async () => {
                  await del(`/projects/${project.id}/guests/${g.id}`);
                  await again();
                }),
              ),
            ),
          ),
          ...now.waiting.map(g =>
            h(
              "tr",
              {},
              h("td", {}, h("strong", {}, g.name), h("div", {class: "muted small"}, "Invited")),
              h("td", {}, names[g.level]),
              h("td", {class: "muted"}, when(g.expires)),
              h(
                "td",
                {},
                iconButton("x", `Withdraw the invitation of ${g.name}`, async () => {
                  await del("/invitations/" + g.id);
                  await again();
                }),
              ),
            ),
          ),
        ],
      ),
    );
  body.append(h("h3", {}, "Add someone"), kind, known, fresh, field("What they may do", level));
  kind.setAttribute("aria-label", "Who");
  const box = dialog(`Guests of ${project.name}`, [body], {
    wide: true,
    label: "Add",
    submit: async () => {
      const known = kind.value === "known",
        made = await post(
          `/projects/${project.id}/guests`,
          known
            ? {
                person: who.value,
                level: level.value,
                ends: ends.value ? new Date(ends.value + "T23:59:59").getTime() / 1000 : null,
              }
            : {name: name.value, email: email.value, level: level.value},
        );
      if (made.secret)
        link(
          "Invitation ready",
          `Send this link to ${name.value}. It works once, for 7 days, and is not shown again.`,
          "join",
          made.secret,
        );
      else if (known) toast("Added to this project");
    },
  });
}
export const canClose = () => place() === "the server";
export function closedButton(kind, id, closed, changed) {
  return canClose()
    ? button(closed ? "Confidential" : "Who can see it", () => closedDialog(kind, id, changed), {
        symbol: closed ? "lock" : "users",
      })
    : null;
}
export const lock = closed =>
  closed
    ? h(
        "span",
        {class: "lock", title: "Confidential"},
        icon("lock", true),
        h("span", {class: "sr-only"}, "Confidential"),
      )
    : null;
