// SPDX-License-Identifier: AGPL-3.0-only
import {
  approve,
  area,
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
  link,
  logo,
  may,
  moduleParts,
  panel,
  place,
  post,
  put,
  scroll,
  select,
  table,
  toast,
  when,
} from "./ui.js";

let catalog = [],
  connections = [],
  extras = [],
  current = null,
  operation = null,
  rows = null,
  params = {},
  filter = "";
const byId = id => catalog.find(c => c.id === id);

const SIGN_IN = ["jira", "slack"];
/** The person signs in at the other service, and comes back to this page. */
export async function signIn(service, again, personal) {
  const {callback, services} = await get("/connections/sign-in"),
    info = services.find(s => s.id === service),
    id = input({}),
    secret = input({type: "password", autocomplete: "new-password"}),
    name = input({value: again?.name || info.name, maxlength: 80});
  dialog(
    `Sign in to ${info.name}`,
    [
      h("p", {class: "muted small"}, info.help),
      field("Callback address", input({value: callback, readonly: true, onfocus: e => e.target.select()})),
      field("Client ID", id),
      field("Client secret", secret),
      field("Name for this connection", name),
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h("span", {}, "The connection works with your rights there, and stops when you leave this team."),
      ),
    ],
    {
      label: "Continue",
      submit: async () => {
        location.href = (
          await post("/connections/sign-in", {
            service,
            client_id: id.value,
            client_secret: secret.value,
            name: name.value,
            connection: again?.id,
            personal: personal ?? !!again?.personal,
          })
        ).url;
        return false;
      },
    },
  );
}
async function githubApp(done) {
  const id = input({inputmode: "numeric"}),
    key = area({rows: 5, placeholder: "The whole content of the .pem file"}),
    account = input({placeholder: "Your organization on GitHub"}),
    org = input({placeholder: "Leave empty for your own account"});
  const rights =
    "contents=write&pull_requests=write&actions=write&statuses=read&issues=write&metadata=read&webhook_active=false&public=false";
  const make = button("Open the prepared form on GitHub", async () => {
    window.open(
      `https://github.com/${org.value.trim() ? "organizations/" + encodeURIComponent(org.value.trim()) + "/" : ""}settings/apps/new?name=${encodeURIComponent("AstraForge for " + (org.value.trim() || "me"))}&url=${encodeURIComponent(location.origin)}&${rights}`,
      "_blank",
      "noopener",
    );
  });
  dialog(
    "Connect with a GitHub App",
    [
      h(
        "ol",
        {class: "steps-list"},
        h("li", {}, field("Organization", org), make),
        h(
          "li",
          {},
          "On GitHub: create the app, generate a private key, then install the app for the repositories you need.",
        ),
        h(
          "li",
          {},
          field("App ID", id),
          field("Private key", key, "The whole file. It is stored encrypted."),
          field("Installed for", account, "Only needed when it is installed in several places."),
        ),
      ),
    ],
    {
      label: "Connect",
      busy: "Checking",
      submit: async () => {
        const made = await post("/connections/github-app", {app_id: id.value, key: key.value, account: account.value});
        toast("GitHub is connected");
        await done(made);
      },
    },
  );
}
/** What a connection may be used for, whatever its key can open. */
function limitBoxes(info, c) {
  const list = area({rows: 3, placeholder: "Everything that the key can open"}),
    only = h("input", {type: "checkbox", checked: !!c.read_only});
  list.value = c.allowed.join("\n");
  return [
    [
      info.limit
        ? field(
            `${info.limit.word} it may be used for`,
            list,
            `One in each line: ${info.limit.help}. Leave it empty for no limit.`,
          )
        : null,
      info.operations.some(o => o.writes) || info.limit
        ? h(
            "label",
            {class: "check-row"},
            only,
            h(
              "span",
              {},
              place() === "the server"
                ? "For reading only. To let it change something, someone who decides about security has to agree."
                : "For reading only",
            ),
          )
        : null,
    ],
    () => ({
      allowed: info.limit
        ? list.value
            .split("\n")
            .map(x => x.trim())
            .filter(Boolean)
        : [],
      read_only: only.checked,
    }),
  ];
}
/** The list of roles and people of one connection. */
async function changeAccess(c) {
  const now = await get(`/connections/${c.id}/access`),
    identity = now.guard === 2,
    rows = h("div", {class: "stack stack-tight"}),
    everyone = h("input", {type: "radio", name: "guard", checked: now.guard === 0}),
    listed = h("input", {type: "radio", name: "guard", checked: now.guard !== 0});
  const add = e => {
    const who = select(
        [
          ...now.roles.map(([id, name]) => ["role:" + id, `Role: ${name}`]),
          ...now.people.map(([id, name]) => ["person:" + id, name]),
        ],
        e ? `${e.kind}:${e.who}` : "role:developer",
        {"aria-label": "Role or person"},
      ),
      level = select(Object.entries(now.levels), e?.level || "read", {"aria-label": "What they may do"}),
      ends = input({
        type: "date",
        "aria-label": "Until, empty for no end",
        title: "Until. Empty for no end",
        value: e?.ends ? new Date(e.ends * 1000).toISOString().slice(0, 10) : "",
      });
    const row = h(
      "div",
      {class: "grant-row"},
      who,
      level,
      ends,
      iconButton("x", "Remove this line", () => row.remove()),
    );
    row.read = () => {
      const [kind, id] = who.value.split(/:(.*)/s);
      return {
        kind,
        who: id,
        level: level.value,
        ends: ends.value ? new Date(ends.value + "T23:59:59").getTime() / 1000 : null,
      };
    };
    rows.append(row);
  };
  now.entries.forEach(add);
  const list = h(
    "div",
    {class: "stack stack-tight"},
    rows,
    h(
      "div",
      {},
      button("Add a role or a person", () => add(), {symbol: "plus"}),
    ),
    h(
      "p",
      {class: "muted small"},
      "The list never gives more than a role: somebody whose role uses no connections cannot use this one either. What the AI does for a person follows the same list.",
    ),
  );
  const show = () => (list.hidden = !identity && everyone.checked);
  [everyone, listed].forEach(b => b.addEventListener("change", show));
  show();
  dialog(
    `Who may use ${c.name}`,
    [
      identity
        ? h("p", {}, "This is an identity tool, so only IAM administrators may use it, and whoever you add here.")
        : [
            h(
              "label",
              {class: "check-row"},
              everyone,
              h("span", {}, "Everyone in the team whose role uses connections"),
            ),
            h("label", {class: "check-row"}, listed, h("span", {}, "Only these roles and people")),
          ],
      list,
    ],
    {
      wide: true,
      submit: async () => {
        const made = await put(`/connections/${c.id}/access`, {
          guard: identity || listed.checked,
          entries: [...rows.children].map(r => r.read()),
        });
        if (!made.waits) toast("Saved");
        await open(c.id);
      },
    },
  );
}
function changeConnection(c, info) {
  const name = input({value: c.name, maxlength: 80}),
    [limits, readLimits] = limitBoxes(info, c),
    secrets =
      c.config.service || c.config.app
        ? []
        : info.fields
            .filter(f => f.type === "secret")
            .map(f => [
              f,
              input({type: "password", autocomplete: "new-password", placeholder: "Leave empty to keep the saved one"}),
            ]);
  dialog(
    `Change ${c.name}`,
    [field("Name", name), limits, secrets.map(([f, box]) => field(`New ${f.label.toLowerCase()}`, box))],
    {
      label: "Save",
      busy: "Checking",
      submit: async () => {
        const {allowed, read_only} = readLimits();
        await put("/connections/" + c.id, {
          name: name.value,
          ...(info.limit ? {allowed} : {}),
          read_only,
          fields: Object.fromEntries(secrets.map(([f, box]) => [f.id, box.value])),
        });
        toast("Saved");
        await open(c.id);
      },
    },
  );
}
export function connectDialog(info, done) {
  const other = SIGN_IN.includes(info.id)
    ? button("Sign in instead of using a key", async () => {
        const personal = !!own?.checked;
        box.close();
        await signIn(info.id, null, personal);
      })
    : info.id === "github" && place() === "the server"
      ? button("Use a GitHub App", () => {
          box.close();
          githubApp(done);
        })
      : null;
  const boxes = info.fields.map(f => [
      f,
      input({
        type: f.type === "secret" ? "password" : "text",
        value: f.default || "",
        placeholder: f.optional && !f.default ? "Optional" : "",
        autocomplete: f.type === "secret" ? "new-password" : "off",
      }),
    ]),
    name = input({value: info.name, maxlength: 80}),
    [limits, readLimits] = limitBoxes(info, {allowed: [], read_only: place() === "the server"});
  const own =
    may("connection.own") && place() === "the server"
      ? h("input", {type: "checkbox", checked: !may("connection.manage"), disabled: !may("connection.manage")})
      : null;
  const box = dialog(
    "Connect " + info.name,
    [
      other,
      boxes.map(([f, box]) => field(f.label, box, f.help)),
      field("Name for this connection", name),
      limits,
      own
        ? h(
            "label",
            {class: "check-row"},
            own,
            h(
              "span",
              {},
              "Only for me. Nobody else sees or uses it, and what I do with it carries my name in the other tool.",
            ),
          )
        : null,
      info.note && h("p", {class: "note"}, icon("info", true), h("span", {}, info.note)),
      h(
        "p",
        {class: "muted small"},
        `Use an account or key with the fewest permissions you need. Keys stay on ${place()}. `,
        link(info.docs, "Where to find these values"),
      ),
    ],
    {
      label: "Connect",
      busy: "Checking",
      submit: async () => {
        const made = await post("/connections", {
          connector: info.id,
          name: name.value,
          fields: Object.fromEntries(boxes.map(([f, box]) => [f.id, box.value])),
          ...readLimits(),
          personal: !!own?.checked,
        });
        try {
          await post(`/connections/${made.id}/test`);
        } catch (error) {
          await del("/connections/" + made.id);
          throw error;
        }
        toast(`${info.name} is connected`);
        await done(made);
      },
    },
  );
}
/** An explicit secure-form chooser for detected credentials in ordinary chat. */
export async function chooseConnection() {
  if (!may("connection.read") || !(may("connection.manage") || may("connection.own")))
    throw new Error("Ask someone who manages connections.");
  const available = await get("/connectors"),
    wanted = select(available.map(c => [c.id, c.name]));
  dialog(
    "Choose the service",
    [field("Service", wanted), h("p", {class: "muted small"}, "Enter the credential in the next form, not in chat.")],
    {
      label: "Open secure form",
      submit: async () => {
        const info = available.find(c => c.id === wanted.value);
        if (!info) throw new Error("Choose a service.");
        setTimeout(() =>
          connectDialog(info, async () => {
            document.dispatchEvent(new Event("work"));
          }),
        );
      },
    },
  );
}
function paramInputs(op, values = {}) {
  return (op.params || []).map(p => [
    p,
    (p.multiline ? area : input)({value: values[p.id] ?? p.default ?? "", placeholder: p.optional ? "Optional" : ""}),
  ]);
}
const readInputs = boxes => Object.fromEntries(boxes.map(([p, box]) => [p.id, box.value]));

/** Lets the person choose rows from any connection. Used by Chat and by the board. */
export async function pickData(title, label, use, tasksOnly) {
  [catalog, connections] = await Promise.all([get("/connectors"), get("/connections")]);
  const options = connections.flatMap(c =>
    byId(c.connector)
      .operations.filter(o => !o.writes && (!tasksOnly || o.tasks))
      .map(o => [`${c.id}|${o.id}`, `${c.name}: ${o.label}`]),
  );
  if (!options.length)
    return dialog(title, [
      h(
        "p",
        {},
        tasksOnly
          ? "Connect a service with tasks or issues first, such as Jira, GitHub or ServiceNow."
          : "Add a connection first.",
      ),
      button(
        "Go to Connections",
        () => {
          document.querySelector("dialog")?.close();
          location.hash = "connections";
        },
        {kind: "primary"},
      ),
    ]);
  const source = select(options, options[0][0]),
    extra = h("div", {class: "stack stack-tight"}),
    list = h("div", {class: "dialog-scroll", hidden: true, tabindex: "0"});
  let boxes = [],
    found = [];
  const op = () => {
    const [c, o] = source.value.split("|");
    return [c, byId(connections.find(x => x.id === c).connector).operations.find(x => x.id === o)];
  };
  const change = () => {
    boxes = paramInputs(op()[1]);
    extra.replaceChildren(...boxes.map(([p, b]) => field(p.label, b)));
    list.hidden = true;
    found = [];
  };
  source.addEventListener("change", change);
  change();
  const load =
    may("connection.use") &&
    button(
      "Load items",
      async () => {
        const [c, o] = op();
        found = await post(`/connections/${c}/read`, {operation: o.id, params: readInputs(boxes)});
        list.hidden = false;
        list.replaceChildren(
          ...(found.length
            ? [
                h(
                  "label",
                  {class: "check-row"},
                  h("input", {
                    type: "checkbox",
                    checked: true,
                    onchange: e =>
                      list.querySelectorAll("[data-row]").forEach(b => {
                        b.checked = e.target.checked;
                      }),
                  }),
                  h("strong", {}, found.length === 1 ? "Select the item" : `Select all ${found.length} items`),
                ),
                ...found.map((r, i) =>
                  h(
                    "label",
                    {class: "check-row"},
                    h("input", {type: "checkbox", checked: true, "data-row": i}),
                    h("span", {class: "truncate"}, [r.key, r.title].filter(Boolean).join(" ")),
                  ),
                ),
              ]
            : [h("p", {class: "pad muted"}, "Nothing was found.")]),
        );
      },
      {busy: "Loading"},
    );
  dialog(title, [field("From", source), extra, load, list], {
    label,
    submit: async () => {
      const picked = [...list.querySelectorAll("[data-row]:checked")].map(b => found[b.dataset.row]);
      if (!picked.length) throw new Error("Load items and choose at least one.");
      await use(picked, source.selectedOptions[0].textContent);
    },
  });
}
function listView() {
  return [
    h(
      "div",
      {class: "head"},
      h("h2", {class: "grow"}, "Connections"),
      may("connection.manage") &&
        h(
          "button",
          {
            type: "button",
            class: "icon-btn",
            "aria-label": "Add a connection",
            onclick: () => {
              location.hash = "connections";
            },
          },
          icon("plus"),
        ),
    ),
    h(
      "div",
      {class: "scroll"},
      h(
        "section",
        {class: "group"},
        h("h3", {}, "Connected"),
        connections.length
          ? connections.map(c =>
              h(
                "button",
                {
                  type: "button",
                  class: "item",
                  "aria-current": c.id === current?.id ? "true" : null,
                  onclick: () => {
                    location.hash = "connections/" + c.id;
                  },
                },
                logo(byId(c.connector).logo, byId(c.connector).name),
                h("span", {class: "truncate grow"}, c.name),
                h("span", {
                  class: `dot ${c.status === "working" ? "dot-success" : c.status === "failing" ? "dot-danger" : ""}`,
                  title: c.status,
                }),
              ),
            )
          : h("p", {class: "muted small"}, "Nothing connected yet."),
      ),
    ),
  ];
}
function catalogView() {
  const box = h("div"),
    search = input({placeholder: "Find a service", "aria-label": "Find a service", value: filter});
  const fill = () => {
    filter = search.value;
    const shown = catalog.filter(c => (c.name + c.category).toLowerCase().includes(filter.toLowerCase())),
      groups = [...new Set(shown.map(c => c.category))];
    box.replaceChildren(
      ...groups.map(g =>
        h(
          "section",
          {class: "catalog-group"},
          h("h2", {}, g),
          h(
            "div",
            {class: "catalog"},
            shown
              .filter(c => c.category === g)
              .map(c =>
                h(
                  "button",
                  {
                    type: "button",
                    onclick: () =>
                      connectDialog(c, async made => {
                        location.hash = "connections/" + made.id;
                      }),
                  },
                  logo(c.logo, c.name),
                  h(
                    "span",
                    {},
                    c.name,
                    h("small", {}, `${c.operations.length} ${c.operations.length === 1 ? "action" : "actions"}`),
                  ),
                ),
              ),
          ),
        ),
      ),
      ...(shown.length
        ? []
        : [empty("No match", "This service is not available yet. docs/CONNECTORS.md explains how to add one.")]),
    );
  };
  search.addEventListener("input", fill);
  fill();
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: "input-icon"}, icon("search", true), search),
      h(
        "span",
        {class: "muted small"},
        `${catalog.length} services. Built from each service's documentation, not yet tested with live accounts.`,
      ),
    ),
    scroll(
      "Services",
      box,
      catalog.some(c => c.category === "Identity")
        ? h(
            "p",
            {class: "pad muted small"},
            "Identity tools are connected here to read from them. To let people sign in with Entra ID or Okta, open Administration, Single sign-on.",
          )
        : h(
            "p",
            {class: "pad muted small"},
            "Identity tools such as Entra ID and Okta are set up by an IAM administrator. An administrator gives that role under Teams.",
          ),
    ),
  );
}
function connectionView() {
  const info = byId(current.connector),
    reads = info.operations.filter(o => !o.writes),
    writes = info.operations.filter(o => o.writes);
  operation = info.operations.includes(operation) ? operation : reads[0];
  const boxes = paramInputs(operation, params),
    result = h("div", {class: "view"});
  const show = () =>
    result.replaceChildren(
      scroll(
        "Results",
        rows === null
          ? empty("Load data", "Choose an action and press Load.")
          : rows.length
            ? table(
                ["Name", "Key", "Status", "Details"],
                rows.map(r =>
                  h(
                    "tr",
                    {},
                    h(
                      "td",
                      {},
                      h("span", {class: "truncate"}, r.url ? link(r.url, r.title || r.key || "Open") : r.title),
                    ),
                    h("td", {class: "mono"}, h("span", {class: "truncate"}, r.key)),
                    h("td", {}, r.status),
                    h("td", {class: "muted"}, h("span", {class: "truncate"}, r.detail)),
                  ),
                ),
              )
            : empty("Nothing was found", "The service returned no items for this request."),
      ),
    );
  const load = async () => {
    params = readInputs(boxes);
    rows = await post(`/connections/${current.id}/read`, {operation: operation.id, params});
    show();
  };
  show();
  const loadButton = button("Load", load, {kind: "primary", busy: "Loading"});
  return h(
    "form",
    {
      class: "view",
      onsubmit: e => {
        e.preventDefault();
        loadButton.click();
      },
    },
    h(
      "div",
      {class: "toolbar"},
      select(
        reads.map(o => [o.id, o.label]),
        operation.id,
        {
          class: "select select-auto",
          "aria-label": "Action",
          onchange: e => {
            operation = info.operations.find(o => o.id === e.target.value);
            rows = null;
            render();
          },
        },
      ),
      boxes.map(([p, b]) => {
        b.classList.add("select-auto");
        b.setAttribute("aria-label", p.label);
        b.placeholder = p.label;
        return b;
      }),
      loadButton,
      h("span", {class: "grow"}),
      may("connection.change") &&
        !current.read_only &&
        current.level === "change" &&
        writes.map(o => button(o.label, () => write(o))),
    ),
    result,
  );
}
function write(op) {
  const boxes = paramInputs(op),
    connection = current;
  dialog(
    op.label,
    boxes.map(([p, b]) => field(p.label, b)),
    {
      label: "Review",
      submit: async () => {
        const ticket = await post(`/connections/${connection.id}/prepare`, {
          operation: op.id,
          params: readInputs(boxes),
        });
        setTimeout(() => approve(ticket, facts(ticket.details.map(d => [d.label, d.value])), op.label));
      },
    },
  );
}
function render() {
  if (!current)
    return layout({
      list: listView(),
      main:
        may("connection.manage") || may("connection.own")
          ? [head("Add a connection", "", [], {list: true}), catalogView()]
          : [
              head("Connections", "", [], {list: true}),
              scroll(
                "Connections",
                empty(
                  "Choose a connection",
                  connections.length
                    ? "Pick one on the left to load data from it."
                    : "Your team has no connections yet. Ask a tech lead or an administrator to add one.",
                ),
              ),
            ],
    });
  const info = byId(current.connector),
    mine = current.manage || (current.personal && may("connection.own"));
  layout({
    list: listView(),
    main: [
      head(current.name, "", [], {list: true, side: true}),
      current.level
        ? connectionView()
        : scroll(
            "Results",
            empty(
              "You set this up, and do not use it",
              "Only the people on its list read or change something through it. You can change the list, its key and its limits.",
            ),
          ),
    ],
    side: panel(
      "Connection",
      facts([
        ["Service", info.name],
        ["Status", {working: "Working", failing: "Not working", untested: "Not tested"}[current.status]],
        ["Last checked", current.checked && when(current.checked)],
        ["Used for", current.allowed.length ? current.allowed.join(", ") : "Everything that its key can open"],
        ["May change things", current.read_only ? "No, reading only" : "Yes, after a yes"],
        [
          "Who may use it",
          current.personal
            ? ""
            : [
                "Everyone in the team whose role uses connections",
                "The people on its list",
                "IAM administrators, and the people on its list",
              ][current.guard],
        ],
        ["Belongs to", current.personal ? "You alone" : `The team, kept by ${current.owner || "nobody"}`],
        ["Key saved", when(current.keyed)],
        ...(current.config.signed_name ? [["Signed in by", current.config.signed_name]] : []),
        ...(current.config.account ? [["GitHub App for", current.config.account]] : []),
        ...Object.entries(current.config)
          .filter(([k]) => info.fields.some(f => f.id === k))
          .map(([k, v]) => [info.fields.find(f => f.id === k)?.label, v]),
      ]),
      h(
        "div",
        {class: "stack stack-tight"},
        mine && button("Change", () => changeConnection(current, info), {symbol: "pencil"}),
        current.people && button("Who may use it", () => changeAccess(current), {symbol: "users"}),
        mine &&
          button(
            "Test connection",
            async () => {
              await post(`/connections/${current.id}/test`);
              toast("The connection works");
              await open(current.id);
            },
            {busy: "Testing"},
          ),
        link(info.docs, "Service documentation"),
      ),
      extras,
      info.note && h("p", {class: "note"}, icon("info", true), h("span", {}, info.note)),
      mine && current.config.service ? button("Sign in again", () => signIn(current.config.service, current)) : null,
      mine &&
        button(
          "Remove connection",
          () =>
            confirmDialog(
              "Remove this connection?",
              `The saved key for ${current.name} will be deleted from ${place()}. Unpublished code drafts for it will be deleted too. Revoke the key in ${info.name} if you no longer need it.`,
              "Remove",
              async () => {
                await del("/connections/" + current.id);
                location.hash = "connections";
              },
            ),
          {kind: "danger", symbol: "trash-2"},
        ),
    ),
  });
}
export async function open(id, state, code, refused) {
  if (id === "signed-in") {
    // back from the other service
    history.replaceState(null, "", "#connections");
    try {
      const made = await post("/connections/sign-in/finish", {state, [refused ? "error" : "code"]: code});
      toast("Connected");
      id = made.id;
      history.replaceState(null, "", "#connections/" + id);
    } catch (error) {
      toast(error.message);
      id = null;
    }
  }
  [catalog, connections] = await Promise.all([get("/connectors"), get("/connections?settings=1")]);
  const next = connections.find(c => c.id === id) || null;
  if (next?.id !== current?.id) {
    rows = null;
    operation = null;
    params = {};
  }
  extras = next?.level
    ? await Promise.all((await moduleParts("connection")).map(m => m.connection(next, () => open(next.id))))
    : [];
  current = next;
  render();
  if (!next && byId(id))
    connectDialog(byId(id), async made => {
      location.hash = "connections/" + made.id;
    });
}
