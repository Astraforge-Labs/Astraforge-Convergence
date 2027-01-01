// SPDX-License-Identifier: AGPL-3.0-only
// Administration, Single sign-on: the identity providers of the company, and whether passwords still count.
import {
  button,
  confirmDialog,
  del,
  dialog,
  facts,
  field,
  get,
  h,
  icon,
  iconButton,
  input,
  logo,
  post,
  put,
  select,
  toast,
  when,
} from "./ui.js";

const EVERYWHERE = "*";
const KINDS = {
  entra: {
    name: "Entra ID",
    label: "Entra SSO",
    logo: "",
    place: "Tenant ID",
    example: "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
    help: "In Entra ID it stands under Overview.",
    claims: ["roles", "oid"],
    gate: "Entra ID lets in everyone of your tenant, with its guests. To choose people yourself, open Enterprise apps, your app, Properties, and set Assignment required to Yes.",
    steps:
      "In Entra ID, open App registrations and make a new one for this organization only. Choose the platform Web and paste the redirect address. Then make a client secret and copy its value.",
  },
  okta: {
    name: "Okta",
    label: "Okta SSO",
    logo: "okta",
    place: "Okta address",
    example: "example.okta.com",
    help: "The address where your people sign in to Okta.",
    claims: ["groups", "sub"],
    gate: "Okta lets in only the people and groups that you assign to the app.",
    steps:
      "In Okta, make an app integration with OpenID Connect and the type Web Application. Paste the redirect address, and assign the people who may sign in.",
  },
  other: {
    name: "Another provider",
    label: "",
    logo: "",
    place: "Issuer",
    example: "https://login.example.com",
    help: "The address of your tenant at the provider. SAML works through Keycloak, see docs/PROVISIONING.md.",
    claims: ["groups", "sub"],
    steps:
      "Register AstraForge at your provider as a web application with OpenID Connect, and paste the redirect address there.",
  },
};
let signOn = {providers: [], redirect: "", only: {on: false, emergency: [], able: [], shut_out: []}},
  places = [],
  teams = [],
  roles = [],
  again = () => {};

const people = list => {
  const names = list.slice(0, 8).map(p => p.name);
  return names.join(", ") + (list.length > 8 ? ` and ${list.length - 8} more` : "");
};
const redirectRow = () =>
  h(
    "div",
    {class: "copy-row"},
    field("Redirect address for your provider", input({value: signOn.redirect, readonly: true})),
    iconButton("copy", "Copy the redirect address", async () => {
      await navigator.clipboard.writeText(signOn.redirect);
      toast("Copied");
    }),
  );

function mappingRow(m) {
  const value = input({value: m?.value || "", placeholder: "Group or app role", "aria-label": "Group or app role"}),
    team = select(places, m?.team || places[1]?.[0] || EVERYWHERE, {"aria-label": "Team"}),
    role = select(roles, m?.role || "developer", {"aria-label": "Role"});
  const row = h(
    "div",
    {class: "grant-row"},
    value,
    team,
    role,
    iconButton("x", "Remove this mapping", () => row.remove()),
  );
  row.read = () => ({value: value.value, team: team.value, role: role.value});
  return row;
}
/** The settings of one provider. `p` is one that exists, or only its kind. */
function edit(p) {
  const kind = KINDS[p.kind],
    label = input({value: p.name ?? kind.label, maxlength: 80, placeholder: "Company SSO"}),
    shown = h("small", {}),
    place = input({value: p.place || "", placeholder: kind.example}),
    client = input({value: p.client_id || ""}),
    secret = input({
      type: "password",
      autocomplete: "new-password",
      placeholder: p.id ? "Leave empty to keep the saved secret" : "",
    }),
    claim = input({value: p.claim || kind.claims[0]}),
    match = input({value: p.match_claim || kind.claims[1]}),
    adds = select(
      [
        ["everyone", "Everyone whom the provider lets in"],
        ["mapped", "Only people with a mapped group or role"],
        ["nobody", "Nobody, I invite or provision people"],
      ],
      p.add_people || "everyone",
    ),
    rows = h("div", {class: "stack stack-tight"}, (p.mappings || []).map(mappingRow));
  const preview = () => (shown.textContent = `The button says: Login with ${label.value.trim() || "…"}`);
  label.addEventListener("input", preview);
  preview();
  dialog(
    p.id ? `Settings of ${p.name}` : `Add ${kind.name}`,
    [
      h("p", {class: "muted"}, kind.steps),
      redirectRow(),
      h(
        "div",
        {class: "form-row"},
        field(kind.place, place, kind.help),
        h("label", {class: "field"}, "Name on the button", label, shown),
      ),
      h(
        "div",
        {class: "form-row"},
        field("Client ID", client),
        field("Client secret", secret, "Kept encrypted, and never shown again."),
      ),
      field("Who gets an account at the first sign-in", adds, kind.gate),
      h(
        "details",
        {open: !!p.mappings?.length},
        h("summary", {}, icon("chevron-right", true), "Roles from groups of your provider"),
        h(
          "div",
          {class: "stack stack-tight"},
          h(
            "p",
            {class: "muted small"},
            "Leave this empty to give roles in AstraForge only. Entra ID sends app roles by value and groups by object ID.",
          ),
          rows,
          h(
            "div",
            {},
            button("Add mapping", () => rows.append(mappingRow()), {symbol: "plus"}),
          ),
          h(
            "div",
            {class: "form-row"},
            field("Claim with groups or roles", claim),
            field("Claim that matches provisioned people", match),
          ),
        ),
      ),
    ],
    {
      wide: true,
      busy: "Checking the address",
      submit: async () => {
        const body = {
          kind: p.kind,
          name: label.value,
          place: place.value,
          client_id: client.value,
          secret: secret.value,
          claim: claim.value,
          match_claim: match.value,
          add_people: adds.value,
          mappings: [...rows.children].map(r => r.read()).filter(m => m.value.trim()),
        };
        const made = p.id ? await put("/identity/providers/" + p.id, body) : await post("/identity/providers", body);
        if (!made.waits) toast(p.id ? "Saved" : "Saved. Test it next");
        await again();
      },
    },
  );
}
/** Also a second one of the same kind, for a company that has joined another one. */
function choose() {
  const kind = select(
    Object.entries(KINDS).map(([id, k]) => [id, k.name]),
    "entra",
  );
  dialog(
    "Add a provider",
    field("Provider", kind, "You can add the same one twice, such as two tenants of Entra ID."),
    {label: "Go on", submit: async () => setTimeout(() => edit({kind: kind.value}))},
  );
}
/** A real sign-in in a window of its own. The page waits for its result, and nobody is signed in by it. */
async function test(p) {
  const view = window.open("", "astraforge-test", "popup,width=560,height=720");
  if (!view) throw new Error("Your browser did not open the window. Allow pop-ups for this page, and try again.");
  view.document.title = "One moment";
  try {
    const answer = await fetch("/auth/sso/start", {
        method: "POST",
        headers: {"content-type": "application/json"},
        body: JSON.stringify({provider: p.id, test: true}),
      }),
      reply = await answer.json();
    if (!answer.ok) throw new Error(reply.error);
    view.location = reply.url;
  } catch (failure) {
    view.close();
    throw failure;
  }
  for (let tries = 0; tries < 300; tries++) {
    await new Promise(done => setTimeout(done, 2000));
    const now = (await get("/identity/providers")).providers.find(x => x.id === p.id);
    if (now && now.tested !== p.tested) {
      toast(`${p.name} works${now.enabled ? "" : ". Now you can enable it"}`);
      return again();
    }
    if (view.closed) return again();
  }
}
const turn = async (p, on) => {
  await put(`/identity/providers/${p.id}/enabled`, {on});
  toast(`${p.name} is ${on ? "on" : "off"}`);
  await again();
};
function turnOff(p) {
  confirmDialog(
    `Turn off ${p.name}?`,
    [
      "Everyone who signed in through it is signed out, and its button goes away. The settings stay, so you can turn it on again.",
      p.shut_out.length
        ? ` These people have no other way to sign in: ${people(p.shut_out)}.`
        : " Everyone has another way to sign in.",
    ].join(""),
    "Turn it off",
    () => turn(p, false),
  );
}
function card(p) {
  const kind = KINDS[p.kind];
  return h(
    "section",
    {class: "provider", "aria-label": p.name},
    h(
      "div",
      {class: "row-line"},
      p.kind === "other" ? icon("shield-check") : logo(kind.logo, kind.name),
      h("h3", {class: "grow"}, p.name),
      h("span", {class: p.enabled ? "tag tag-success" : "tag"}, p.enabled ? "Enabled" : "Off"),
    ),
    facts([
      [kind.place, p.place],
      ["Client ID", p.client_id],
      ["Client secret", "Saved, never shown again"],
      ["Last test", p.tested ? `Passed, ${when(p.tested)}` : h("span", {class: "tag tag-warning"}, "Not tested yet")],
      ["Connected", p.people === 1 ? "1 person" : `${p.people} people`],
      [
        "New people",
        {everyone: "Get an account", mapped: "Only with a mapped role", nobody: "Are not added"}[p.add_people],
      ],
      ["Mappings", p.mappings.length ? String(p.mappings.length) : "None, roles are given in AstraForge"],
    ]),
    h(
      "div",
      {class: "btn-row"},
      p.enabled
        ? button("Turn off", () => turnOff(p))
        : button("Enable", () => turn(p, true), {
            kind: p.tested ? "primary" : "",
            disabled: !p.tested,
            title: p.tested ? "" : "Test the sign-in first",
          }),
      button("Test sign-in", () => test(p), {kind: p.tested ? "" : "primary"}),
      button("Settings", () => edit(p)),
      button("Remove", () =>
        confirmDialog(
          `Remove ${p.name}?`,
          "Its settings are deleted, and people lose the roles that came through its groups. Their accounts and their work stay." +
            (p.shut_out.length ? ` These people have no other way to sign in: ${people(p.shut_out)}.` : ""),
          "Remove",
          async () => {
            await del("/identity/providers/" + p.id);
            await again();
          },
        ),
      ),
    ),
  );
}
const offer = id =>
  h(
    "section",
    {class: "provider", "aria-label": KINDS[id].name},
    h("div", {class: "row-line"}, logo(KINDS[id].logo, KINDS[id].name), h("h3", {class: "grow"}, KINDS[id].name)),
    h("p", {class: "muted"}, `Let people sign in with their ${KINDS[id].name} account.`),
    h(
      "div",
      {class: "btn-row"},
      button(`Add ${KINDS[id].name}`, () => edit({kind: id}), {symbol: "plus"}),
    ),
  );
function onlyCompany() {
  const {only} = signOn,
    boxes = only.able.map(p => [
      p,
      h("input", {type: "checkbox", checked: only.emergency.includes(p.id) || only.able.length === 1}),
    ]),
    warning = h("p", {class: "note"}),
    chosen = () => boxes.filter(([, box]) => box.checked).map(([p]) => p.id);
  const warn = () => {
    const out = only.shut_out.filter(p => !chosen().includes(p.id));
    warning.replaceChildren(
      icon(out.length ? "circle-alert" : "circle-check", true),
      h(
        "span",
        {},
        out.length
          ? `${out.length === 1 ? "One person has" : `${out.length} people have`} not connected a company account yet and could not sign in any more: ${people(out)}.`
          : "Everyone else has connected their company account.",
      ),
    );
  };
  boxes.forEach(([, box]) => box.addEventListener("change", warn));
  warn();
  dialog(
    "Use only the company sign-in?",
    [
      h("p", {}, "Passwords of AstraForge stop working, and whoever came in with one is signed out."),
      h("h3", {}, "Emergency administrators"),
      h(
        "p",
        {class: "muted small"},
        "One or two administrators keep their password, for the day when your provider does not answer. Two are safer.",
      ),
      h(
        "div",
        {class: "stack stack-tight"},
        boxes.map(([p, box]) => h("label", {class: "check-row"}, box, h("span", {}, p.name))),
      ),
      warning,
    ],
    {
      label: "Use only the company sign-in",
      kind: "danger",
      submit: async () => {
        await put("/identity/only-company", {on: true, emergency: chosen()});
        toast("Only the company sign-in counts now");
        await again();
      },
    },
  );
}
/** What everybody has from the first minute, before somebody gives them a role. */
function newcomers() {
  const now = signOn.newcomers,
    name = (list, id) => list.find(([key]) => key === id)?.[1] || "";
  const change = () => {
    const team = select([["own", "No team, only their own things"], ...teams], now.team),
      role = select(roles, now.role),
      which = field(
        "Role in this team",
        role,
        "A member sees nothing of the team yet. Roles that approve, or that run the organization, cannot be chosen here.",
      ),
      show = () => (which.hidden = team.value === "own");
    team.addEventListener("change", show);
    show();
    dialog(
      "What new people start with",
      [
        h(
          "p",
          {class: "muted"},
          "Everyone who comes in for the first time gets this by themselves. A team called Everyone is a good place for what all may see. People who are here already keep what they have.",
        ),
        field("Team", team),
        which,
      ],
      {
        submit: async () => {
          const own = team.value === "own";
          await put("/identity/newcomers", {place: team.value, role: own ? "member" : role.value});
          toast("Saved");
          await again();
        },
      },
    );
  };
  return h(
    "section",
    {class: "setting-group"},
    h(
      "div",
      {class: "setting"},
      h(
        "div",
        {},
        h("h3", {}, "What new people start with"),
        h(
          "p",
          {},
          now.team === "own"
            ? "Their own chat, to-dos, calendar and files. They see the work of a team as soon as you give them a role there."
            : `${name(roles, now.role)} in ${name(teams, now.team)}. You can give more at any time.`,
        ),
      ),
      button("Change", change),
    ),
  );
}
function passwords() {
  const {only, providers} = signOn,
    able = providers.some(p => p.enabled),
    kept = only.able.filter(p => only.emergency.includes(p.id));
  return h(
    "section",
    {class: "setting-group"},
    h(
      "div",
      {class: "setting"},
      h(
        "div",
        {},
        h("h3", {}, "Only the company sign-in"),
        h(
          "p",
          {},
          only.on
            ? `On. Only ${people(kept)} can still use a password, for emergencies.`
            : able
              ? "Off. People can sign in with their company account or with a password."
              : "Enable a provider first. Until then, people sign in with a password.",
        ),
      ),
      only.on
        ? button("Allow passwords again", async () => {
            const made = await put("/identity/only-company", {on: false});
            if (!made.waits) toast("Passwords count again");
            await again();
          })
        : button("Turn on", onlyCompany, {disabled: !able}),
    ),
  );
}
export async function singleSignOn(refresh, server) {
  if (!server)
    return h(
      "div",
      {class: "page-narrow stack"},
      h("h2", {}, "Single sign-on"),
      h("p", {}, "This copy runs on one computer for one person and has no sign-in, so there is nothing to connect."),
      h(
        "p",
        {},
        "In the server edition, people sign in here with Entra ID, Okta or another provider, and keep their work and roles.",
      ),
      h("p", {class: "muted small"}, "Start with the file docs/START_HERE.md in the folder of AstraForge."),
    );
  again = refresh;
  let organization, list;
  [signOn, organization, list] = await Promise.all([get("/identity/providers"), get("/organization"), get("/roles")]);
  teams = organization.teams.map(t => [t.id, t.name]);
  places = [
    [EVERYWHERE, "Everywhere"],
    ...organization.teams.map(t => [t.id, t.name]),
    ...organization.divisions.map(d => [d.id, `Every team of ${d.name}`]),
  ];
  roles = list.roles.map(r => [r.id, r.name]);
  const there = kind => signOn.providers.some(p => p.kind === kind);
  return h(
    "div",
    {class: "page-wide"},
    h(
      "section",
      {class: "stack"},
      h(
        "div",
        {class: "row-line"},
        h("h2", {class: "grow"}, "Single sign-on"),
        button("Add a provider", choose, {symbol: "plus"}),
      ),
      h(
        "p",
        {class: "muted"},
        "Save as many providers as you need. Each one that is enabled gets a button on the sign-in page. Nobody signs in through one before its test has passed.",
      ),
      h("div", {class: "providers"}, signOn.providers.map(card), ["entra", "okta"].filter(k => !there(k)).map(offer)),
    ),
    newcomers(),
    passwords(),
  );
}
