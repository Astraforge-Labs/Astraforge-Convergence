// SPDX-License-Identifier: AGPL-3.0-only
// The sync of a project with Jira or Azure Boards.
import {showOnce} from "/js/settings.js";
import {
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  field,
  get,
  h,
  icon,
  input,
  may,
  post,
  put,
  scroll,
  select,
  table,
  toast,
  when,
} from "/js/ui.js";

const FIELD = {
    title: "Title",
    description: "Description",
    state: "State",
    type: "Type",
    priority: "Priority",
    owner: "Owner",
    due: "Due",
    points: "Points",
    parent: "Parent",
    sprint: "Sprint",
  },
  OWNER = [
    ["both", "Both, a person decides conflicts"],
    ["here", "AstraForge wins"],
    ["there", "The other side wins"],
    ["off", "Do not sync"],
  ];
const guess = (name, list) => {
  const n = name.toLowerCase().replace(/[^a-z]/g, "");
  return list.find(([, label]) => label.toLowerCase().replace(/[^a-z]/g, "") === n)?.[0];
};
const stage = name =>
  /done|closed|resolved|complete|finish/i.test(name)
    ? 3
    : /review|test|check|verify/i.test(name)
      ? 2
      : /progress|doing|active|dev/i.test(name)
        ? 1
        : 0;

function setUp(project, people, types, sync, connections, again) {
  const now = sync?.settings,
    c = select(
      connections.map(x => [x.id, x.name]),
      sync?.connection_id || connections[0].id,
    ),
    there = input({value: now?.project || "", placeholder: "PAY"}),
    maps = h("div", {class: "stack"}),
    states = project.design.states.map(s => [s.id, s.name]),
    kinds = Object.entries(types),
    own = project.design.fields;
  const flag = (label, on) => {
    const box = h("input", {type: "checkbox", checked: on});
    return [box, h("label", {class: "check-row"}, box, h("span", {}, label))];
  };
  const [comments, commentsRow] = flag("Comments", now ? now.comments : true),
    [files, filesRow] = flag("Files of new items", now ? now.files : false),
    [send, sendRow] = flag("Send new tickets from here", now ? now.send_new : false),
    [active, activeRow] = flag("The sync is on", sync ? sync.active : true),
    points = input({value: now?.points_field || "", placeholder: "customfield_10016"});
  let read = null;
  const load = async () => {
    const found = await post("/syncs/look", {connection: c.value, project: there.value});
    const pick = (names, options, kept, fallback) =>
      names.map(n => [
        n,
        select([["", "Leave out"], ...options], kept ? (kept[n] ?? "") : (guess(n, options) ?? fallback(n)), {
          "aria-label": n,
        }),
      ]);
    const s = pick(
        found.states,
        states,
        now?.states,
        n => project.design.states.find(x => x.category === stage(n))?.id || states[0][0],
      ),
      t = pick(found.types, kinds, now?.types, () => ""),
      o = Object.keys(FIELD).map(f => [
        f,
        select(OWNER, now ? now.owners[f] || "off" : "both", {"aria-label": FIELD[f]}),
      ]),
      p = people.map(x => [
        x.name,
        input({
          value: now?.people?.[x.name] || "",
          "aria-label": x.name,
          placeholder: connections.find(x => x.id === c.value).connector === "jira" ? "Account ID" : "Email",
        }),
      ]);
    const mine = own.map(f => {
      const fit = found.fields.filter(x => x.kind === f.kind || f.kind === "text"),
        kept = Object.entries(now?.fields || {}).find(([, v]) => v.here === f.id)?.[0];
      return [
        f,
        select(
          [["", "Do not sync"], ...fit.map(x => [x.id, x.name])],
          fit.some(x => x.id === kept)
            ? kept
            : now
              ? ""
              : guess(
                  f.name,
                  fit.map(x => [x.id, x.name]),
                ) || "",
          {"aria-label": f.name},
        ),
      ];
    });
    const rows = (list, names) =>
      list.map(([n, box]) => h("div", {class: "map-row"}, h("span", {}, names?.[n] || n), box));
    maps.replaceChildren(
      h("h3", {}, "States there and here"),
      ...rows(s),
      h("h3", {}, "Types there and here"),
      ...rows(t),
      h(
        "details",
        {},
        h("summary", {}, icon("chevron-right", true), "Who wins for each field"),
        h(
          "p",
          {class: "muted small"},
          "A sprint that exists only there is made here with its dates. Starting and closing sprints stays with people.",
        ),
        rows(o, FIELD),
      ),
      ...(own.length
        ? [
            h(
              "details",
              {},
              h("summary", {}, icon("chevron-right", true), "Fields of this board"),
              rows(mine.map(([f, b]) => [f.name, b])),
            ),
          ]
        : []),
      h(
        "details",
        {},
        h("summary", {}, icon("chevron-right", true), "People"),
        h("p", {class: "muted small"}, "Without a match, an owner is shown by name and not sent."),
        rows(p),
      ),
    );
    read = () => ({
      fields: Object.fromEntries(
        mine
          .filter(([, b]) => b.value)
          .map(([f, b]) => [b.value, {here: f.id, kind: found.fields.find(x => x.id === b.value).kind}]),
      ),
      states: Object.fromEntries(s.map(([n, b]) => [n, b.value])),
      types: Object.fromEntries(t.map(([n, b]) => [n, b.value])),
      owners: Object.fromEntries(o.map(([n, b]) => [n, b.value])),
      people: Object.fromEntries(p.filter(x => x[1].value.trim()).map(([n, b]) => [n, b.value.trim()])),
    });
  };
  dialog(
    sync ? "Change the sync" : "Sync with Jira or Azure Boards",
    [
      h(
        "div",
        {class: "form-row"},
        field("Connection", c),
        field("Project there", there, "The project key in Jira, or the project name in Azure DevOps."),
      ),
      button("Read states and types", load, {busy: "Reading"}),
      maps,
      commentsRow,
      filesRow,
      sendRow,
      field("Jira field for points", points, "Leave empty if you do not use points there."),
      activeRow,
      h(
        "p",
        {class: "muted small"},
        "The sync belongs to you when you save it, and does only what you may do in this project.",
      ),
    ],
    {
      wide: true,
      label: "Save sync",
      submit: async () => {
        if (!read) await load();
        await put(`/projects/${project.id}/sync`, {
          connection: c.value,
          project: there.value,
          comments: comments.checked,
          files: files.checked,
          send_new: send.checked,
          active: active.checked,
          points_field: points.value,
          ...read(),
        });
        toast("Sync saved. It starts within two minutes, or press Sync now.");
        await again();
      },
    },
  );
}
function settle(project, item, again) {
  const label = f => FIELD[f] || project.design.fields.find(x => "field:" + x.id === f)?.name || "Field";
  const picks = Object.entries(item.conflict).map(([f, v]) => [
      f,
      v,
      select(
        [
          ["here", "Keep AstraForge"],
          ["there", "Keep the other side"],
        ],
        "here",
        {"aria-label": label(f)},
      ),
    ]),
    show = v => (v === null || v === "" ? "empty" : String(v));
  dialog(
    "Both sides changed this",
    table(
      ["Field", "AstraForge", "Other side", "Keep"],
      picks.map(([f, v, box]) =>
        h(
          "tr",
          {},
          h("td", {}, label(f)),
          h("td", {class: "wrap"}, show(v.here)),
          h("td", {class: "wrap"}, show(v.there)),
          h("td", {}, box),
        ),
      ),
    ),
    {
      wide: true,
      submit: async () => {
        await post(`/sync-items/${item.id}/settle`, {
          choice: Object.fromEntries(picks.map(([f, , box]) => [f, box.value])),
        });
        toast("Settled");
        await again();
      },
    },
  );
}
export async function tab({project, people, types, openTask, again}) {
  const {sync, problems} = await get(`/projects/${project.id}/sync`),
    all = may("connection.read")
      ? (await get("/connections")).filter(c => ["jira", "azure-devops"].includes(c.connector))
      : [],
    manage = may("work.manage") && may("connection.use");
  const start = () =>
    all.length
      ? setUp(project, people, types, sync, all, again)
      : dialog("Sync", h("p", {}, "Add a Jira or Azure DevOps connection first."));
  if (!sync)
    return scroll(
      "Sync",
      empty(
        "Keep this project and Jira or Azure Boards the same",
        "Tickets, states and comments move in both directions. When both sides change the same field, a person decides.",
        manage && button("Set up a sync", start, {kind: "primary"}),
      ),
    );
  const hook = async () => {
    const made = await post(`/syncs/${sync.id}/hook`);
    showOnce(
      "Webhook",
      sync.kind === "jira"
        ? "Add a webhook in Jira for created and updated issues and comments. The secret is shown once."
        : "Add a service hook in Azure DevOps with this address and this HTTP header. It is shown once.",
      {
        Address: location.origin + made.path,
        [sync.kind === "jira" ? "Secret" : "Header"]:
          sync.kind === "jira" ? made.secret : "X-AstraForge-Secret: " + made.secret,
      },
    );
  };
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h(
        "span",
        {class: "muted small"},
        `${sync.items} items with ${sync.settings.project} through ${sync.name || "a removed connection"}. ${sync.ran ? "Last run " + when(sync.ran) : "Not run yet"}.`,
      ),
      sync.active ? null : h("span", {class: "tag"}, "Off"),
      h("span", {class: "grow"}),
      may("work.edit") &&
        button(
          "Sync now",
          async () => {
            await post(`/syncs/${sync.id}/run`);
            toast("Started");
            setTimeout(() => again().catch(() => {}), 2500);
          },
          {symbol: "refresh-cw"},
        ),
      manage && button("Webhook", hook),
      manage && button("Change", start),
      manage &&
        button("Remove", () =>
          confirmDialog("Remove this sync?", "Both sides keep their items.", "Remove sync", async () => {
            await del("/syncs/" + sync.id);
            await again();
          }),
        ),
    ),
    scroll(
      "Sync",
      sync.error
        ? h("div", {class: "pad"}, h("p", {class: "note note-danger"}, icon("info", true), h("span", {}, sync.error)))
        : null,
      problems.length
        ? table(
            ["Item", "Ticket", "What happened", "Action"],
            problems.map(p =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {},
                  /^https/.test(p.url)
                    ? h("a", {href: p.url, target: "_blank", rel: "noopener noreferrer"}, p.key)
                    : p.key,
                ),
                h(
                  "td",
                  {},
                  p.task
                    ? h(
                        "button",
                        {type: "button", class: "link-btn", onclick: () => openTask(p.task)},
                        `#${p.number} ${p.title}`,
                      )
                    : h("span", {class: "muted"}, "None"),
                ),
                h("td", {class: "wrap"}, p.detail),
                h(
                  "td",
                  {},
                  p.state === "conflict" && may("work.edit")
                    ? button("Decide", () => settle(project, p, again), {kind: "primary"})
                    : null,
                ),
              ),
            ),
          )
        : empty("Both sides are the same", "Conflicts and items that could not be moved appear here."),
    ),
  );
}
