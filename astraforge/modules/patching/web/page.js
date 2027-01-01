// SPDX-License-Identifier: AGPL-3.0-only
// What is old, what attackers use now, and when an update fits. Nothing on this page installs anything.
import {
  asked,
  button,
  chosenTeam,
  confirmDialog,
  del,
  dialog,
  empty,
  facts,
  field,
  filterBar,
  get,
  h,
  head,
  iconButton,
  input,
  keepAsked,
  layout,
  link,
  may,
  post,
  put,
  scroll,
  select,
  settle,
  table,
  toast,
  when,
} from "/js/ui.js";
import {planCard} from "/js/agree.js";

const TAG = {
  attacked: "tag-danger",
  weak: "tag-warning",
  ended: "tag-warning",
  update: "",
  major: "",
  current: "tag-success",
  unknown: "",
};
const state = i => h("span", {class: "tag " + TAG[i.state]}, i.text);
const day = text =>
  text ? new Date(text + "T00:00:00Z").toLocaleDateString([], {dateStyle: "medium", timeZone: "UTC"}) : "";
const advisory = a =>
  h(
    "li",
    {},
    h("strong", {}, a.cves[0] || a.id),
    " ",
    a.text,
    a.attack
      ? h("p", {class: "small plan-note"}, `Attackers use it. On the list of CISA since ${day(a.attack)}.`)
      : null,
    h(
      "p",
      {class: "small muted"},
      link(`https://osv.dev/vulnerability/${encodeURIComponent(a.id)}`, `osv.dev, ${day(a.date) || "no date"}`),
      a.fixed.length ? `. Ends with ${a.fixed.join(" or ")}.` : ". No version that ends it is listed.",
    ),
  );

let page = null;
async function prepare(item, what) {
  const {projects} = what === "ticket" ? await get("/views") : {projects: []};
  if (what === "ticket" && !projects.length) return toast("Make a project first, so that the ticket has a place.");
  const show = plan =>
    dialog(what === "ticket" ? "Create a ticket" : "Prepare the update", h("div", {}, planCard(plan)), {wide: true});
  if (what !== "ticket") return show(await post(`/patching/items/${item.id}/plan`, {what}));
  const project = select(projects.map(p => [p.name, p.name]));
  dialog("Create a ticket", [field("Project", project)], {
    label: "Next",
    submit: async () => {
      const plan = await post(`/patching/items/${item.id}/plan`, {what, project: project.value});
      setTimeout(() => show(plan));
    },
  });
}
/** One item: where, how and when. */
async function details(id) {
  const i = await get("/patching/items/" + id);
  return [
    head(i.name, "", [
      iconButton("x", "Close", () => {
        location.hash = "patching";
      }),
    ]),
    scroll(
      i.name,
      h(
        "div",
        {class: "pad patch-side"},
        h("p", {}, state(i)),
        facts([
          ["Where", i.where],
          ["Now", i.version || "Unknown"],
          ...(i.better ? [["Recommended", i.better + (i.better_date ? `, ${day(i.better_date)}` : "")]] : []),
          ...(i.newest ? [["Newest", i.newest + (i.newest_date ? `, ${day(i.newest_date)}` : "")]] : []),
          ...(i.ends ? [["Supported until", day(i.ends) || i.ends]] : []),
        ]),
        i.unsure ? h("p", {class: "small muted"}, i.unsure) : null,
        i.about.length
          ? h(
              "section",
              {},
              h("h3", {}, "Known weaknesses"),
              h("ul", {class: "patch-about"}, i.about.map(advisory)),
              i.better && !i.fixed
                ? h("p", {class: "small plan-note"}, "The recommended version does not end all of them.")
                : null,
            )
          : null,
        h(
          "section",
          {},
          h("h3", {}, "How"),
          h(
            "ol",
            {},
            i.steps.map(s => h("li", {}, s)),
          ),
        ),
        h("section", {}, h("h3", {}, "When"), h("p", {}, i.when)),
        h(
          "div",
          {class: "btn-row"},
          i.editable && may("code.edit")
            ? button("Prepare the update", () => prepare(i, "update"), {kind: "primary"})
            : null,
          may("work.edit") && !["current", "unknown"].includes(i.state)
            ? button("Create a ticket", () => prepare(i, "ticket"))
            : null,
        ),
        h(
          "p",
          {class: "small muted"},
          `Looked at ${when(i.checked)}. Versions come from deps.dev, support from endoflife.date.`,
        ),
      ),
    ),
  ];
}
async function addRepository(again) {
  const hosts = !may("connection.read")
    ? []
    : (await get("/connections")).filter(c => ["github", "gitlab", "azure-devops"].includes(c.connector));
  if (!hosts.length)
    return dialog("Add a repository", h("p", {}, "Connect GitHub, GitLab or Azure DevOps first."), {
      label: "Open Connections",
      submit: async () => {
        location.hash = "connections";
      },
    });
  const connection = select(hosts.map(c => [c.id, c.name])),
    repo = input({placeholder: "owner/name", maxlength: 200}),
    branch = input({placeholder: "The main one", maxlength: 200});
  dialog(
    "Add a repository",
    [
      field("Connection", connection),
      field("Repository", repo),
      field("Branch", branch),
      h(
        "p",
        {class: "muted small"},
        "AstraForge reads the lists of libraries every week. Their names and versions go to deps.dev and osv.dev, and nothing else.",
      ),
    ],
    {
      label: "Add",
      busy: "Reading",
      submit: async () => {
        const made = await post("/patching/places", {
          connection: connection.value,
          repo: repo.value,
          branch: branch.value,
        });
        await settle(made);
        await again();
      },
    },
  );
}
const save = (name, text) => {
  const url = URL.createObjectURL(new Blob([text], {type: "text/plain"})),
    a = h("a", {href: url, download: name});
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
const kit = system =>
  button(
    system === "linux" ? "Script for Linux" : "Script for Windows",
    async () => {
      const k = await get("/patching/kits/" + system);
      save(k.name, k.text);
    },
    {symbol: "download"},
  );
function addMachine(again) {
  const name = input({maxlength: 80, placeholder: "Such as web-1"});
  dialog(
    "Add a machine",
    [
      field("Name", name),
      h("p", {class: "muted small"}, "A small script on the machine tells which updates are missing. It only reads."),
    ],
    {
      label: "Add",
      submit: async () => {
        const made = await post("/patching/machines", {name: name.value, team: chosenTeam() || null}),
          address = location.origin + made.path,
          secure = location.protocol === "https:";
        await again();
        setTimeout(() =>
          dialog(
            "Set up " + name.value,
            [
              h(
                "ol",
                {class: "patch-steps"},
                h(
                  "li",
                  {},
                  "Put the script on the machine. ",
                  h("div", {class: "btn-row"}, kit("linux"), kit("windows")),
                ),
                secure
                  ? h(
                      "li",
                      {},
                      "Save this key in a file that only administrators can read. It is shown only now.",
                      h("p", {class: "mono wrap"}, made.key),
                    )
                  : h(
                      "li",
                      {},
                      "Run the script there with ",
                      h("code", {}, "file report.json"),
                      " on Linux or ",
                      h("code", {}, "-File report.json"),
                      " on Windows.",
                    ),
                secure
                  ? h(
                      "li",
                      {},
                      "Run it once, and then each day.",
                      h("p", {class: "mono wrap"}, `./report-linux.sh ${address} /etc/astraforge/report-key`),
                      h(
                        "p",
                        {class: "mono wrap"},
                        `.\\Report-Windows.ps1 -Address ${address} -KeyFile C:\\ProgramData\\AstraForge\\report-key.txt -Daily 07:30`,
                      ),
                    )
                  : h("li", {}, "Open the machine in this list and bring in the file."),
              ),
            ],
            {wide: true},
          ),
        );
      },
    },
  );
}
function bring(machine, again) {
  const file = h("input", {type: "file", accept: ".json,application/json"});
  dialog("Report of " + machine.name, [field("File from the script", file)], {
    label: "Bring in",
    submit: async () => {
      if (!file.files[0]) throw new Error("Choose the file first.");
      await settle(await post(`/patching/machines/${machine.id}/report`, {text: await file.files[0].text()}));
      await again();
    },
  });
}
function own(o, again) {
  const newer = o.known?.newer,
    body = o.ready
      ? [
          h(
            "p",
            {},
            `Version ${o.ready} is here and its signature is right. Make a backup, then run the update on this machine.`,
          ),
          h("p", {class: "mono wrap"}, o.folder),
        ]
      : newer
        ? [
            h("p", {}, `Version ${o.known.version} is out${o.known.security ? " and repairs a weakness" : ""}.`),
            o.known.notes ? h("p", {class: "muted small"}, o.known.notes) : null,
          ]
        : [
            h(
              "p",
              {},
              o.known
                ? "This is the newest version that AstraForge knows."
                : "AstraForge has not looked for a newer version yet.",
            ),
          ];
  return h(
    "section",
    {class: "group-box"},
    h("h2", {}, `AstraForge ${o.version}`),
    body,
    o.keys
      ? null
      : h(
          "p",
          {class: "small muted"},
          "No key for releases is trusted yet, so nothing can be loaded. The guide explains how to set one.",
        ),
    h(
      "div",
      {class: "btn-row"},
      button("Where releases come from", () => {
        const address = input({value: o.address, placeholder: "https://"});
        dialog(
          "Where releases come from",
          [field("Address", address, "A folder on the web with release.json and its signature. Empty turns this off.")],
          {
            submit: async () => {
              await put("/patching/own", {address: address.value});
              await again();
            },
          },
        );
      }),
      o.address && o.keys
        ? button("Look for a new version", async () => {
            await post("/patching/own/find");
            await again();
          })
        : null,
      newer && o.address && o.keys && !o.ready
        ? button(
            "Load it",
            () =>
              confirmDialog(
                `Load version ${o.known.version}?`,
                "Each file is checked against the signature. Nothing is installed.",
                "Load",
                async () => {
                  await post("/patching/own/fetch");
                  await again();
                },
              ),
            {kind: "primary"},
          )
        : null,
    ),
  );
}
const group = (title, items) =>
  items.length
    ? h(
        "section",
        {},
        h("h2", {class: "patch-title"}, `${title} (${items.length})`),
        h(
          "div",
          {class: "block-table", tabindex: "0", role: "region", "aria-label": title},
          table(
            ["What", "Where", "Now", "Recommended", "State"],
            items
              .slice(0, 300)
              .map(i =>
                h(
                  "tr",
                  {},
                  h("td", {}, h("a", {href: "#patching/" + i.id}, i.name)),
                  h("td", {}, i.where),
                  h("td", {}, i.version),
                  h("td", {}, i.better || (i.newest ? `Only ${i.newest}` : "None")),
                  h("td", {}, state(i)),
                ),
              ),
          ),
        ),
      )
    : null;

export async function open(id) {
  page = await get("/patching");
  const again = () => open(id),
    given = asked(),
    word = given.get("text") || "",
    only = given.get("state") || "",
    urgent = given.get("urgent");
  const items = page.items.filter(
    i =>
      (!only || i.state === only) &&
      (!urgent || ["attacked", "weak", "ended"].includes(i.state)) &&
      word
        .toLowerCase()
        .split(/\s+/)
        .every(w => `${i.name} ${i.where}`.toLowerCase().includes(w)),
  );
  const pick = select(
    [
      ["", "Everything"],
      ["urgent", "Urgent"],
      ["attacked", "Used in attacks"],
      ["weak", "Known weakness"],
      ["ended", "Support has ended"],
      ["update", "Update"],
      ["major", "New main version"],
    ],
    urgent ? "urgent" : only,
    {
      "aria-label": "Show",
      onchange: () =>
        filter({state: pick.value === "urgent" ? "" : pick.value, urgent: pick.value === "urgent" ? "1" : ""}),
    },
  );
  const search = input({
      type: "search",
      value: word,
      placeholder: "Search",
      "aria-label": "Search updates",
      onchange: () => filter({text: search.value}),
    }),
    filter = change => {
      keepAsked({text: word, state: only, urgent, ...change}, "patching");
      open(id);
    };
  const run = may("scan.run"),
    nothing = !page.places.length && !page.machines.length && !page.issues.length;
  const said = [
    word && `“${word}”`,
    urgent ? "urgent" : only && pick.selectedOptions[0].textContent.toLowerCase(),
  ].filter(Boolean);
  layout({
    main: [
      head(
        "Patching",
        "",
        run
          ? [
              button("Add a repository", () => addRepository(again), {symbol: "plus"}),
              button("Add a machine", () => addMachine(again), {symbol: "layers"}),
            ]
          : [],
        {side: Boolean(id)},
      ),
      nothing ? null : h("div", {class: "toolbar patch-bar"}, search, pick),
      said.length
        ? filterBar(said, items.length, () => {
            keepAsked({}, "patching");
            open(id);
          })
        : null,
      scroll(
        "Patching",
        nothing && !page.own
          ? empty("Nothing to look at yet", "Add a repository or a machine to see what is old.")
          : h(
              "div",
              {class: "patching"},
              nothing
                ? empty(
                    "Nothing to look at yet",
                    "Add a repository to see which libraries are old, or a machine to see which updates are missing.",
                  )
                : null,
              page.issues.length
                ? h(
                    "section",
                    {},
                    h("h2", {class: "patch-title"}, `Issues that attackers use (${page.issues.length})`),
                    h(
                      "ul",
                      {class: "block-list"},
                      page.issues.map(i =>
                        h(
                          "li",
                          {},
                          h("a", {href: "#open/issue/" + i.id}, i.title),
                          h(
                            "span",
                            {class: "small muted"},
                            `${i.cve}, on the list of CISA since ${day(i.added)}, ${i.repo}`,
                          ),
                        ),
                      ),
                    ),
                  )
                : null,
              group(
                "Urgent",
                items.filter(i => ["attacked", "weak", "ended"].includes(i.state)),
              ),
              group(
                "Can wait for a good day",
                items.filter(i => !["attacked", "weak", "ended"].includes(i.state)),
              ),
              !nothing && !items.length
                ? h(
                    "p",
                    {class: "pad"},
                    said.length ? "Nothing fits to this filter." : "Everything that was looked at is up to date.",
                  )
                : null,
              page.places.length
                ? h(
                    "section",
                    {},
                    h("h2", {class: "patch-title"}, "Repositories"),
                    h(
                      "ul",
                      {class: "patch-list"},
                      page.places.map(p =>
                        h(
                          "li",
                          {},
                          h(
                            "div",
                            {class: "grow"},
                            h("strong", {}, p.repo),
                            h(
                              "p",
                              {class: "small muted"},
                              p.error ||
                                (p.checked
                                  ? `Branch ${p.branch}, ${p.libraries} libraries, looked at ${when(p.checked)}`
                                  : "Is being read"),
                            ),
                          ),
                          run
                            ? [
                                button("Look now", async () => {
                                  await settle(await post(`/patching/places/${p.id}/look`));
                                  await again();
                                }),
                                iconButton("trash-2", `Stop looking at ${p.repo}`, () =>
                                  confirmDialog(
                                    "Stop looking at this repository?",
                                    "What was found about it goes away. The repository stays as it is.",
                                    "Stop",
                                    async () => {
                                      await del("/patching/places/" + p.id);
                                      await again();
                                    },
                                  ),
                                ),
                              ]
                            : null,
                        ),
                      ),
                    ),
                  )
                : null,
              page.machines.length
                ? h(
                    "section",
                    {},
                    h("h2", {class: "patch-title"}, "Machines"),
                    h(
                      "ul",
                      {class: "patch-list"},
                      page.machines.map(m =>
                        h(
                          "li",
                          {},
                          h(
                            "div",
                            {class: "grow"},
                            h("strong", {}, m.name),
                            h(
                              "p",
                              {class: "small muted"},
                              m.reported
                                ? `${m.system}. ${m.waiting} ${m.waiting === 1 ? "update" : "updates"}, ${m.security} for security.${m.restart ? " Waits for a restart." : ""} Report of ${when(m.reported)}`
                                : "Has not sent a report yet",
                            ),
                            m.silent
                              ? h(
                                  "p",
                                  {class: "small plan-note"},
                                  "No report for two weeks. Look whether the job still runs.",
                                )
                              : null,
                          ),
                          run
                            ? [
                                button("Bring in a report", () => bring(m, again)),
                                iconButton("trash-2", `Remove ${m.name}`, () =>
                                  confirmDialog(
                                    "Remove this machine?",
                                    "Its key stops working, and what it reported goes away.",
                                    "Remove",
                                    async () => {
                                      await del("/patching/machines/" + m.id);
                                      await again();
                                    },
                                  ),
                                ),
                              ]
                            : null,
                        ),
                      ),
                    ),
                  )
                : null,
              page.own ? own(page.own, again) : null,
              h(
                "p",
                {class: "small muted"},
                page.attacks_read
                  ? `The list of attacks from CISA was read ${when(page.attacks_read)}.`
                  : "The list of attacks from CISA is read once a day, as soon as there is something to compare.",
              ),
            ),
      ),
    ],
    side: id ? await details(id) : null,
  });
}
