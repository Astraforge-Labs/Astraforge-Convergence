// SPDX-License-Identifier: AGPL-3.0-only
import {
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  facts,
  field,
  get,
  h,
  head,
  icon,
  iconButton,
  input,
  layout,
  may,
  panel,
  post,
  put,
  say,
  scroll,
  select,
  setSide,
  table,
  tabs,
  toast,
  when,
} from "./ui.js";
import {permissionBoxes, showOnce} from "./settings.js";

const EVERYWHERE = "*";
let tab = "team",
  org = {divisions: [], teams: []},
  team = null,
  members = [],
  waiting = [],
  roles = [],
  names = {},
  me = null,
  person = null,
  people = [],
  areas = [],
  role = null,
  signOn = {providers: [], redirect: ""},
  provisioning = {clients: []},
  clients = [];

const can = permission =>
  me.everywhere.includes(permission) || me.teams.find(t => t.id === team?.id)?.permissions.includes(permission);
const roleName = id => roles.find(r => r.id === id)?.name || id,
  teamName = id =>
    id === EVERYWHERE
      ? "Everywhere"
      : org.teams.find(t => t.id === id)?.name ||
        (org.divisions.some(d => d.id === id)
          ? `every team of ${org.divisions.find(d => d.id === id).name}`
          : "Another team");
const places = () => [
  [EVERYWHERE, "Everywhere"],
  ...org.divisions.map(d => [d.id, `Every team of ${d.name}`]),
  ...org.teams.map(t => [t.id, t.name]),
];
const roleBox = (value = "developer") =>
  select(
    roles.map(r => [r.id, r.name]),
    value,
  );
const until = e => (e.value ? new Date(e.value + "T23:59:59").getTime() / 1000 : null);

export function secretLink(title, text, kind, secret) {
  const address = `${location.origin}/#${kind}=${secret}`,
    box = input({value: address, readonly: true, "aria-label": "Link"});
  dialog(title, [
    h("p", {}, text),
    box,
    h(
      "div",
      {class: "btn-row"},
      button(
        "Copy link",
        async () => {
          await navigator.clipboard.writeText(address);
          say("Link copied");
          toast("Link copied");
        },
        {symbol: "copy", kind: "primary"},
      ),
    ),
  ]);
}
function listView() {
  const item = t =>
    h(
      "button",
      {
        type: "button",
        class: "item",
        "aria-current": t.id === team?.id && tab === "team" ? "true" : null,
        onclick: () => {
          location.hash = "teams/team/" + t.id;
        },
      },
      h("span", {class: "truncate grow"}, t.name),
      h("span", {class: "num muted", title: "Members"}, t.people),
    );
  const loose = org.teams.filter(t => !org.divisions.some(d => d.id === t.division));
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow"}, "Teams"),
      may("org.manage") ? iconButton("plus", "New team", newTeam) : null,
    ),
    h(
      "div",
      {class: "scroll"},
      org.divisions.map(d =>
        h("section", {class: "group"}, h("h3", {}, d.name), org.teams.filter(t => t.division === d.id).map(item)),
      ),
      loose.length
        ? h("section", {class: "group"}, h("h3", {}, org.divisions.length ? "No division" : "Teams"), loose.map(item))
        : null,
      org.teams.length ? null : h("p", {class: "muted small pad"}, "No teams yet."),
    ),
  ];
}
function newTeam() {
  const name = input({maxlength: 80}),
    division = select([["", "None"], ...org.divisions.map(d => [d.id, d.name]), ["new", "New division"]], ""),
    fresh = input({maxlength: 80}),
    extra = h("div", {hidden: true}, field("Name of the new division", fresh));
  division.addEventListener("change", () => {
    extra.hidden = division.value !== "new";
  });
  dialog("New team", [field("Team name", name), field("Division", division), extra], {
    label: "Create team",
    submit: async () => {
      const into = division.value === "new" ? (await post("/divisions", {name: fresh.value})).id : division.value;
      const made = await post("/teams", {name: name.value, division: into});
      document.dispatchEvent(new Event("teams"));
      location.hash = "teams/team/" + made.id;
    },
  });
}
function invite() {
  const name = input({maxlength: 80}),
    email = input({type: "email"}),
    pick = roleBox();
  dialog(`Invite to ${team.name}`, [field("Name", name), field("Email address", email), field("Role", pick)], {
    label: "Make invitation",
    submit: async () => {
      const made = await post(`/teams/${team.id}/invitations`, {
        name: name.value,
        email: email.value,
        role: pick.value,
      });
      await load();
      if (made.secret)
        secretLink(
          "Invitation ready",
          `Send this link to ${name.value}. It works once, for 7 days, and is not shown again.`,
          "join",
          made.secret,
        );
    },
  });
}
async function addMember() {
  const all = (await get("/people")).filter(p => p.status === "active"),
    who = select(
      all.map(p => [p.id, `${p.name} (${p.email})`]),
      "",
    ),
    pick = roleBox(),
    ends = input({type: "date"});
  dialog(
    `Add to ${team.name}`,
    [field("Person", who), field("Role", pick), field("Until", ends, "Leave empty for no end date.")],
    {
      label: "Add",
      submit: async () => {
        await post(`/teams/${team.id}/members`, {person: who.value, role: pick.value, ends: until(ends)});
        await load();
      },
    },
  );
}
function remove(m) {
  confirmDialog(
    "Remove this role?",
    `${m.name} will no longer be ${m.role_name} in ${team.name}. This works from the next click.`,
    "Remove role",
    async () => {
      await del(`/teams/${team.id}/members/${m.id}/${m.role}`);
      await load();
    },
  );
}
function teamView() {
  if (!team)
    return scroll(
      "Team",
      empty(
        "Start with a team",
        "Work, connections, models and scans belong to a team. Other teams cannot see them.",
        may("org.manage") && button("New team", newTeam, {kind: "primary"}),
      ),
    );
  const manage = can("team.manage");
  const totals = h("input", {
    type: "checkbox",
    checked: !!team.totals_only,
    onchange: async () => {
      await put(`/teams/${team.id}/totals-only`, {on: totals.checked});
      toast("Saved");
      await load();
    },
  });
  return scroll(
    "Members",
    h(
      "div",
      {class: "stack"},
      manage
        ? h(
            "label",
            {class: "check-row pad stay"},
            totals,
            h(
              "span",
              {},
              "Managers see only totals here, not single tickets. It counts for people whose only role in this team is Manager.",
            ),
          )
        : null,
      members.length
        ? table(
            ["Name", "Role", "From", "Until", ...(manage ? ["Action"] : [])],
            members.map(m =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {},
                  h("strong", {}, m.name),
                  h("div", {class: "muted small"}, m.email),
                  m.status === "disabled" ? h("span", {class: "tag tag-warning"}, "Disabled") : null,
                ),
                h("td", {}, m.role_name),
                h(
                  "td",
                  {class: "muted"},
                  {manual: "Added by hand", invitation: "Invitation", setup: "Setup"}[m.source] || m.source,
                ),
                h("td", {class: "muted"}, m.ends ? when(m.ends) : "No end"),
                manage
                  ? h(
                      "td",
                      {},
                      button("Remove", () => remove(m)),
                    )
                  : null,
              ),
            ),
          )
        : empty(
            "Nobody is in this team yet",
            "Invite someone, or add a person who already has an account.",
            manage && button("Invite someone", invite, {kind: "primary"}),
          ),
      waiting.length
        ? h(
            "section",
            {},
            h("h2", {class: "pad"}, "Waiting invitations"),
            table(
              ["Name", "Role", "Ends", "Action"],
              waiting.map(i =>
                h(
                  "tr",
                  {},
                  h("td", {}, h("strong", {}, i.name), h("div", {class: "muted small"}, i.email)),
                  h("td", {}, i.role),
                  h("td", {class: "muted"}, when(i.expires)),
                  h(
                    "td",
                    {},
                    button("Withdraw", async () => {
                      await del("/invitations/" + i.id);
                      await load();
                    }),
                  ),
                ),
              ),
            ),
          )
        : null,
    ),
  );
}
function peopleView() {
  const search = input({placeholder: "Filter people", "aria-label": "Filter people"}),
    rows = h("tbody");
  const fill = () =>
    rows.replaceChildren(
      ...people
        .filter(p => (p.name + p.email).toLowerCase().includes(search.value.toLowerCase()))
        .slice(0, 500)
        .map(p =>
          h(
            "tr",
            {"aria-selected": p.id === person?.id ? "true" : null},
            h(
              "td",
              {},
              h(
                "button",
                {
                  type: "button",
                  class: "link truncate",
                  onclick: () => {
                    person = p;
                    setSide(personPanel(), true);
                    fill();
                  },
                },
                p.name,
              ),
            ),
            h("td", {class: "muted"}, p.email),
            h(
              "td",
              {},
              p.roles.map(r => `${roleName(r.role)}, ${teamName(r.team)}`).join("; ") ||
                h("span", {class: "tag tag-warning"}, "No role"),
            ),
            h(
              "td",
              {class: "muted"},
              p.signs_in.map(w => ({password: "Password", company: "Company"})[w]).join(" and ") || "Not yet",
            ),
            h("td", {}, p.status === "active" ? "Active" : h("span", {class: "tag tag-warning"}, "Disabled")),
          ),
        ),
    );
  search.addEventListener("input", fill);
  fill();
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: "input-icon"}, icon("search", true), search),
      h("span", {class: "muted small"}, `${people.length} ${people.length === 1 ? "person" : "people"}`),
    ),
    scroll(
      "People",
      h(
        "table",
        {class: "grid-table"},
        h(
          "thead",
          {},
          h(
            "tr",
            {},
            ["Name", "Email", "Roles", "Signs in with", "Status"].map(t => h("th", {scope: "col"}, t)),
          ),
        ),
        rows,
      ),
    ),
  );
}
function personPanel() {
  const p = person,
    active = p.status === "active";
  const give = () => {
    const where = select(places(), org.teams[0]?.id || EVERYWHERE),
      pick = roleBox(),
      ends = input({type: "date"});
    dialog(
      `Give ${p.name} a role`,
      [field("Role", pick), field("Team", where), field("Until", ends, "Leave empty for no end date.")],
      {
        label: "Give role",
        submit: async () => {
          await post(`/teams/${encodeURIComponent(where.value)}/members`, {
            person: p.id,
            role: pick.value,
            ends: until(ends),
          });
          await load();
        },
      },
    );
  };
  const handOver = async () => {
    const owns = await get(`/people/${p.id}/owns`),
      rest = people.filter(x => x.id !== p.id && x.status === "active"),
      to = select(
        rest.map(x => [x.id, x.name]),
        rest[0]?.id,
      );
    const lines = [
      [owns.connections, "connection of a team", "connections of teams"],
      [owns.service_accounts, "service account", "service accounts"],
      [owns.confidential, "confidential item", "confidential items"],
      [
        owns.waiting,
        "request that waits for a second person. It ends",
        "requests that wait for a second person. They end",
      ],
      [
        owns.personal,
        "own connection. It is removed with its key",
        "own connections. They are removed with their keys",
      ],
    ]
      .filter(l => l[0])
      .map(([n, one, many]) => `${n} ${n === 1 ? one : many}`)
      .concat(owns.more.map(m => `${m.name}: ${m.count}`));
    dialog(
      `Hand over the work of ${p.name}`,
      lines.length
        ? [
            h(
              "ul",
              {},
              lines.map(l => h("li", {}, l)),
            ),
            field("Goes to", to),
            h(
              "p",
              {class: "muted small"},
              "Confidential items go along only when the role of the new person lets them see them, never to an administrator, and after a second administrator agreed.",
            ),
          ]
        : h("p", {}, `Nothing depends on ${p.name}.`),
      lines.length
        ? {
            label: "Hand over",
            submit: async () => {
              const made = await post(`/people/${p.id}/hand-over`, {to: to.value});
              if (!made.waits) toast("Handed over");
              await load();
            },
          }
        : {},
    );
  };
  return panel(
    "Person",
    h("strong", {}, p.name),
    facts([
      ["Email", p.email],
      ["Status", active ? "Active" : "Disabled"],
    ]),
    h(
      "div",
      {class: "side-list"},
      h("h3", {}, "Roles"),
      p.roles.map(r =>
        h(
          "div",
          {class: "row-line"},
          h("span", {class: "grow"}, `${roleName(r.role)}, ${teamName(r.team)}`),
          iconButton("x", `Remove ${roleName(r.role)}, ${teamName(r.team)}`, async () => {
            await del(`/teams/${encodeURIComponent(r.team)}/members/${p.id}/${r.role}`);
            await load();
          }),
        ),
      ),
    ),
    h(
      "div",
      {class: "stack stack-tight"},
      active && button("Give a role", give, {symbol: "plus"}),
      active &&
        button(
          "Reset sign-in",
          async () => {
            const made = await post(`/people/${p.id}/reset`);
            if (made.secret)
              secretLink(
                "Reset link ready",
                `Send this link to ${p.name} in a way you trust. It works once, for 24 hours.`,
                "reset",
                made.secret,
              );
          },
          {symbol: "key-round"},
        ),
      active ? null : button("Hand over work", handOver, {symbol: "users"}),
      active
        ? button(
            "Disable",
            () =>
              confirmDialog(
                `Disable ${p.name}?`,
                "They are signed out at once and cannot sign in. Their work stays. Hand it over afterwards, so that connections and service accounts keep working.",
                "Disable",
                async () => {
                  await put("/people/" + p.id, {status: "disabled"});
                  await load();
                },
              ),
            {kind: "danger"},
          )
        : button("Enable", async () => {
            await put("/people/" + p.id, {status: "active"});
            await load();
          }),
    ),
  );
}
function editRole(from, copy) {
  const name = input({value: copy ? `${from.name} copy` : from?.name || "", maxlength: 80}),
    boxes = Object.entries(names).map(([id, text]) => [
      id,
      h("input", {type: "checkbox", checked: !!from?.permissions.includes(id)}),
      text,
    ]);
  dialog(
    from && !copy ? "Edit role" : "New role",
    [
      field("Name", name),
      h("p", {class: "muted small"}, "A right that needs another one brings it along when you save."),
      areas.map(a =>
        h(
          "fieldset",
          {class: "check-list"},
          h("legend", {}, a.name),
          a.permissions
            .map(id => boxes.find(b => b[0] === id))
            .map(([, box, text]) => h("label", {class: "check-row"}, box, h("span", {}, text))),
        ),
      ),
    ],
    {
      wide: true,
      label: "Save role",
      submit: async () => {
        const body = {name: name.value, permissions: boxes.filter(b => b[1].checked).map(b => b[0])},
          made = from && !copy ? await put("/roles/" + from.id, body) : await post("/roles", body);
        await load();
        role = roles.find(r => r.id === made.id);
        render();
      },
    },
  );
}
function rolePanel() {
  return panel(
    "Role",
    h("strong", {}, role.name),
    h(
      "p",
      {class: "muted small"},
      role.built_in ? "Built in. It cannot be changed, but you can copy it." : "Made by your organization.",
    ),
    areas
      .map(a => [a.name, a.permissions.filter(p => role.permissions.includes(p))])
      .filter(a => a[1].length)
      .map(([name, list]) =>
        h(
          "div",
          {class: "side-list"},
          h("h3", {}, name),
          list.map(p => h("div", {}, names[p])),
        ),
      ),
    may("org.roles")
      ? h(
          "div",
          {class: "btn-row"},
          button("Copy", () => editRole(role, true), {symbol: "copy"}),
          role.built_in ? null : button("Edit", () => editRole(role), {symbol: "pencil"}),
          role.built_in
            ? null
            : button(
                "Remove",
                () =>
                  confirmDialog(
                    "Remove this role?",
                    `${role.name} disappears from the list. This works only when nobody has it.`,
                    "Remove role",
                    async () => {
                      await del("/roles/" + role.id);
                      role = null;
                      await load();
                    },
                  ),
                {kind: "danger"},
              ),
        )
      : null,
  );
}
function rolesView() {
  return scroll(
    "Roles",
    table(
      ["Role", "Kind", "Permissions"],
      roles.map(r =>
        h(
          "tr",
          {"aria-selected": r.id === role?.id ? "true" : null},
          h(
            "td",
            {},
            h(
              "button",
              {
                type: "button",
                class: "link",
                onclick: () => {
                  role = r;
                  render();
                  setSide(rolePanel(), true);
                },
              },
              r.name,
            ),
          ),
          h("td", {class: "muted"}, r.built_in ? "Built in" : "Own"),
          h("td", {class: "num"}, r.permissions.length),
        ),
      ),
    ),
  );
}
async function whyView() {
  if (!team) return scroll("Access", empty("There is no team yet", "Create a team first."));
  const known = may("org.manage") ? people.map(p => [p.id, p.name]) : [...new Map(members.map(m => [m.id, m.name]))];
  if (!known.length) return scroll("Access", empty("Nobody is in this team yet", "Add members first."));
  const who = select(known, known[0][0]),
    what = select(Object.entries(names), "work.read"),
    where = select(
      org.teams.map(t => [t.id, t.name]),
      team.id,
      {
        onchange: () => {
          location.hash = "teams/access/" + where.value;
        },
      },
    ),
    answer = h("div", {role: "status"});
  const ask = async () => {
    const found = await get(
        `/teams/${team.id}/why?${new URLSearchParams({person: who.value, permission: what.value})}`,
      ),
      name = who.selectedOptions[0].textContent;
    answer.replaceChildren(
      h(
        "p",
        {class: found.length ? "note note-success" : "note"},
        icon(found.length ? "circle-check" : "info", true),
        h(
          "span",
          {},
          found.length
            ? `Yes. ${name} has this right in ${team.name} through:`
            : `No. ${name} has no role that gives this right in ${team.name}.`,
        ),
      ),
      found.length
        ? h(
            "ul",
            {},
            found.map(f =>
              h(
                "li",
                {},
                `${f.role}${f.everywhere ? ", everywhere" : f.division ? `, in every team of ${f.division}` : ""}${f.ends ? ", until " + when(f.ends) : ""}`,
              ),
            ),
          )
        : "",
    );
  };
  return scroll(
    "Access",
    h(
      "div",
      {class: "page-narrow stack"},
      h("h2", {}, "Why can someone do this?"),
      h("div", {class: "form-row"}, field("Person", who), field("Team", where)),
      field("Permission", what),
      h("div", {class: "btn-row"}, button("Check", ask, {kind: "primary"})),
      answer,
    ),
  );
}
const KINDS = {
  entra: ["Entra ID", "https://login.microsoftonline.com/YOUR-TENANT-ID/v2.0", "roles", "oid"],
  okta: ["Okta", "https://YOUR-COMPANY.okta.com", "groups", "sub"],
  other: ["Another provider", "", "groups", "sub"],
};
function editProvider(p) {
  const kind = select(
      Object.entries(KINDS).map(([id, k]) => [id, k[0]]),
      "entra",
    ),
    v = p || {
      name: KINDS.entra[0],
      issuer: "",
      client_id: "",
      claim: KINDS.entra[2],
      match_claim: KINDS.entra[3],
      add_people: true,
      enabled: true,
      mappings: [],
    };
  const f = {
    name: input({value: v.name, maxlength: 80}),
    issuer: input({value: v.issuer, placeholder: KINDS.entra[1]}),
    client_id: input({value: v.client_id}),
    secret: input({
      type: "password",
      autocomplete: "new-password",
      placeholder: p ? "Leave empty to keep the saved secret" : "",
    }),
    claim: input({value: v.claim}),
    match_claim: input({value: v.match_claim}),
  };
  const add = h("input", {type: "checkbox", checked: v.add_people}),
    on = h("input", {type: "checkbox", checked: v.enabled}),
    rows = h("div", {class: "stack stack-tight"});
  const mapping = m => {
    const value = input({value: m?.value || "", placeholder: "Group or app role", "aria-label": "Group or app role"}),
      pickTeam = select(places(), m?.team || org.teams[0]?.id || EVERYWHERE, {"aria-label": "Team"}),
      pick = roleBox(m?.role);
    pick.setAttribute("aria-label", "Role");
    const row = h(
      "div",
      {class: "map-row"},
      value,
      pickTeam,
      pick,
      iconButton("x", "Remove this mapping", () => row.remove()),
    );
    row.read = () => ({value: value.value, team: pickTeam.value, role: pick.value});
    return row;
  };
  rows.append(...v.mappings.map(mapping));
  kind.addEventListener("change", () => {
    const k = KINDS[kind.value];
    f.name.value = k[0] === "Another provider" ? "" : k[0];
    f.issuer.placeholder = k[1];
    f.claim.value = k[2];
    f.match_claim.value = k[3];
  });
  dialog(
    p ? "Edit company sign-in" : "Add company sign-in",
    [
      p ? null : field("Provider", kind),
      field("Name on the button", f.name),
      field("Issuer", f.issuer, "The address of your tenant at the provider."),
      h("div", {class: "form-row"}, field("Client ID", f.client_id), field("Client secret", f.secret)),
      field("Redirect address to enter at the provider", input({value: signOn.redirect, readonly: true})),
      h(
        "details",
        {},
        h("summary", {}, icon("chevron-right", true), "Claims"),
        h(
          "div",
          {class: "form-row"},
          field("Claim with groups or roles", f.claim),
          field("Claim that matches provisioned people", f.match_claim),
        ),
      ),
      h(
        "div",
        {class: "stack stack-tight"},
        h("h3", {}, "Who gets which role"),
        h(
          "p",
          {class: "muted small"},
          "People without a match get no access. Entra ID sends app roles by value and groups by object ID.",
        ),
        rows,
        h(
          "div",
          {},
          button("Add mapping", () => rows.append(mapping()), {symbol: "plus"}),
        ),
      ),
      h(
        "label",
        {class: "check-row"},
        add,
        h("span", {}, "Add people at their first sign-in. Turn this off when SCIM adds them."),
      ),
      h("label", {class: "check-row"}, on, h("span", {}, "People can sign in this way")),
    ],
    {
      wide: true,
      label: "Save",
      busy: "Checking the provider",
      submit: async () => {
        const body = {
          ...Object.fromEntries(Object.entries(f).map(([k, box]) => [k, box.value])),
          add_people: add.checked,
          enabled: on.checked,
          mappings: [...rows.children].map(r => r.read()).filter(m => m.value.trim()),
        };
        p ? await put("/identity/providers/" + p.id, body) : await post("/identity/providers", body);
        await load();
      },
    },
  );
}
function secretsDialog(made) {
  const row = (label, value) => {
    const box = input({value, readonly: true});
    return h(
      "div",
      {class: "copy-row"},
      field(label, box),
      iconButton("copy", "Copy " + label.toLowerCase(), async () => {
        await navigator.clipboard.writeText(value);
        toast("Copied");
      }),
    );
  };
  dialog(
    "Save these values now",
    [
      h("p", {}, "They are shown once. Use either the token, or the client ID and secret with the token address."),
      row("SCIM address", provisioning.address),
      row("Bearer token", made.token),
      row("Token address", provisioning.token_address),
      row("Client ID", made.client_id),
      row("Client secret", made.client_secret),
    ],
    {wide: true},
  );
}
function addProvisioning() {
  const name = input({maxlength: 80, placeholder: "SailPoint"}),
    kind = select(
      [
        ["everyone", "Governs all accounts and roles, such as SailPoint"],
        ...signOn.providers.map(p => [p.id, `Adds people for ${p.name}`]),
      ],
      signOn.providers[0]?.id || "everyone",
    );
  dialog(
    "Add provisioning",
    [
      field("Name", name),
      field(
        "What it does",
        kind,
        "A governance tool sees every account, and one group for each role in each team. Other tools see only the people and groups they add, and the mappings of the company sign-in decide the roles.",
      ),
    ],
    {
      label: "Add",
      submit: async () => {
        const made = await post("/identity/provisioning", {
          name: name.value,
          everyone: kind.value === "everyone",
          provider: kind.value === "everyone" ? null : kind.value,
        });
        await load();
        secretsDialog(made);
      },
    },
  );
}
function provisioningTable() {
  const list = provisioning.clients;
  return h(
    "section",
    {},
    h(
      "div",
      {class: "pad row-line"},
      h("h2", {class: "grow"}, "Provisioning with SCIM"),
      button("Add provisioning", addProvisioning, {symbol: "plus"}),
    ),
    list.length
      ? table(
          ["Name", "Kind", "Last used", "Status", "Action"],
          list.map(c =>
            h(
              "tr",
              {},
              h("td", {}, h("strong", {}, c.name)),
              h(
                "td",
                {},
                c.everyone ? "Governs all accounts" : signOn.providers.find(p => p.id === c.provider)?.name || "",
              ),
              h("td", {class: "muted"}, c.used ? when(c.used) : "Never"),
              h("td", {}, c.paused ? h("span", {class: "tag tag-warning"}, "Paused") : "On"),
              h(
                "td",
                {},
                h(
                  "div",
                  {class: "btn-row"},
                  c.paused
                    ? button("Resume", () =>
                        confirmDialog(
                          `Resume ${c.name}?`,
                          "It took access from unusually many people within a day, so AstraForge stopped it. Check the tool first. After you resume, it can go on for one hour without this limit.",
                          "Resume",
                          async () => {
                            await post(`/identity/provisioning/${c.id}/resume`);
                            await load();
                          },
                        ),
                      )
                    : null,
                  button("Remove", () =>
                    confirmDialog(
                      `Remove ${c.name}?`,
                      "Its token stops working at once. The people it added stay.",
                      "Remove",
                      async () => {
                        await del("/identity/provisioning/" + c.id);
                        await load();
                      },
                    ),
                  ),
                ),
              ),
            ),
          ),
        )
      : h(
          "p",
          {class: "pad muted"},
          "A tool such as Entra ID, Okta or SailPoint can add people, change their access and disable them.",
        ),
  );
}
function addClient() {
  const name = input({maxlength: 80, placeholder: "Build pipeline"}),
    days = select(
      [
        ["30", "30 days"],
        ["90", "90 days"],
        ["180", "Half a year"],
        ["366", "One year"],
      ],
      "180",
    ),
    [list, read] = permissionBoxes(names, ["scan.run", "scan.read"]);
  dialog(
    "New service account",
    [
      h("div", {class: "form-row"}, field("Name", name), field("Ends after", days)),
      list,
      h(
        "p",
        {class: "muted small"},
        "You own it. It can never approve or decide anything. Then give it a role in each team under People. It can do only what both its roles and this list allow.",
      ),
    ],
    {
      wide: true,
      label: "Create",
      submit: async () => {
        const made = await post("/clients", {name: name.value, scopes: read(), days: days.value});
        await load();
        showOnce(
          "Save these values now",
          "They are shown once. The tool gets a token that lasts one hour from the token address.",
          {
            "Token address": location.origin + "/oauth/token",
            "Client ID": made.client_id,
            "Client secret": made.client_secret,
          },
        );
      },
    },
  );
}
function renewClient(c) {
  const days = select(
    [
      ["30", "30 days"],
      ["90", "90 days"],
      ["180", "Half a year"],
      ["366", "One year"],
    ],
    "180",
  );
  dialog(
    `Renew ${c.name}`,
    [
      h("p", {}, "It gets a new secret, and you become its owner. The secret before stops working at once."),
      field("Ends after", days),
    ],
    {
      label: "Renew",
      submit: async () => {
        const made = await post(`/clients/${c.id}/renew`, {days: days.value});
        await load();
        showOnce("Save these values now", "They are shown once.", {
          "Token address": location.origin + "/oauth/token",
          "Client ID": made.client_id,
          "Client secret": made.client_secret,
        });
      },
    },
  );
}
function clientTable() {
  return h(
    "section",
    {},
    h(
      "div",
      {class: "pad row-line"},
      h("h2", {class: "grow"}, "Service accounts"),
      button("New service account", addClient, {symbol: "plus"}),
    ),
    clients.length
      ? table(
          ["Name", "Permissions", "Owner", "Ends", "Action"],
          clients.map(c =>
            h(
              "tr",
              {},
              h("td", {}, h("strong", {}, c.name)),
              h("td", {class: "num"}, c.scopes.length),
              h("td", {}, c.owner || h("span", {class: "tag tag-warning"}, "Nobody")),
              h("td", {class: "muted"}, c.ends ? when(c.ends) : h("span", {class: "tag tag-warning"}, "Never")),
              h(
                "td",
                {},
                h(
                  "div",
                  {class: "btn-row"},
                  button("Renew", () => renewClient(c)),
                  button("Remove", () =>
                    confirmDialog(`Remove ${c.name}?`, "Its tokens stop working at once.", "Remove", async () => {
                      await del("/clients/" + c.id);
                      await load();
                    }),
                  ),
                ),
              ),
            ),
          ),
        )
      : h(
          "p",
          {class: "pad muted"},
          "A pipeline or script that does not belong to one person gets an account of its own.",
        ),
  );
}
function signOnView() {
  if (!signOn.providers.length)
    return scroll(
      "Company sign-in",
      empty(
        "Let people use their company account",
        "Connect Entra ID, Okta, Ping, Keycloak or another OpenID Connect provider. Groups or app roles decide who gets which role.",
        button("Add company sign-in", () => editProvider(), {kind: "primary"}),
      ),
      provisioningTable(),
      clientTable(),
    );
  return scroll(
    "Company sign-in",
    h(
      "div",
      {class: "stack"},
      table(
        ["Name", "Issuer", "Mappings", "Status", "Action"],
        signOn.providers.map(p =>
          h(
            "tr",
            {},
            h("td", {}, h("button", {type: "button", class: "link", onclick: () => editProvider(p)}, p.name)),
            h("td", {class: "muted"}, h("span", {class: "truncate"}, p.issuer)),
            h("td", {class: "num"}, p.mappings.length),
            h("td", {}, p.enabled ? "On" : h("span", {class: "tag"}, "Off")),
            h(
              "td",
              {},
              button("Remove", () =>
                confirmDialog(
                  `Remove ${p.name}?`,
                  "People lose the roles they got through it and are signed out. Their work stays. Whoever turned off their password needs a reset link from you.",
                  "Remove",
                  async () => {
                    await del("/identity/providers/" + p.id);
                    await load();
                  },
                ),
              ),
            ),
          ),
        ),
      ),
      provisioningTable(),
      clientTable(),
    ),
  );
}
async function render() {
  const shown = [
    ["team", "Members"],
    ...(may("org.manage") ? [["people", "People"]] : []),
    ["roles", "Roles"],
    ...(can("team.manage") || may("org.manage") ? [["access", "Check access"]] : []),
    ...(may("org.signin") ? [["signin", "Company sign-in"]] : []),
  ];
  if (!shown.some(t => t[0] === tab)) tab = "team";
  const body =
      tab === "people"
        ? peopleView()
        : tab === "roles"
          ? rolesView()
          : tab === "access"
            ? await whyView()
            : tab === "signin"
              ? signOnView()
              : teamView(),
    side = tab === "people" && person ? personPanel() : tab === "roles" && role ? rolePanel() : null;
  const actions =
    tab === "team" && team && can("team.manage")
      ? [
          may("org.manage") ? button("Add person", addMember, {symbol: "plus"}) : null,
          button("Invite", invite, {kind: "primary"}),
        ]
      : tab === "roles" && may("org.roles")
        ? [button("New role", () => editRole(null), {kind: "primary", symbol: "plus"})]
        : tab === "signin" && signOn.providers.length
          ? [button("Add company sign-in", () => editProvider(), {kind: "primary", symbol: "plus"})]
          : [];
  layout({
    list: listView(),
    side,
    main: [
      head(tab === "team" ? team?.name || "Teams" : "Organization", "", actions, {
        plain: true,
        list: true,
        side: !!side,
      }),
      tabs("Teams", shown, tab, id => {
        location.hash = `teams/${id}${team ? "/" + team.id : ""}`;
      }),
      body,
    ],
  });
}
async function load(id) {
  let list;
  [org, list, me] = await Promise.all([get("/organization"), get("/roles"), get("/me")]);
  roles = list.roles;
  names = list.permissions;
  areas = list.areas;
  team = org.teams.find(t => t.id === (id || team?.id)) || org.teams[0] || null;
  [members, waiting, people] = await Promise.all([
    team ? get(`/teams/${team.id}/members`) : [],
    team && can("team.manage") ? get(`/teams/${team.id}/invitations`) : [],
    may("org.manage") ? get("/people") : [],
  ]);
  if (may("org.signin"))
    [signOn, provisioning, clients] = await Promise.all([
      get("/identity/providers"),
      get("/identity/provisioning"),
      get("/clients"),
    ]);
  person = people.find(p => p.id === person?.id) || null;
  await render();
}
export async function open(view, id) {
  tab = view || "team";
  await load(id);
}
