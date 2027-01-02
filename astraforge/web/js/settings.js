// SPDX-License-Identifier: AGPL-3.0-only
import {
  $,
  button,
  confirmDialog,
  del,
  dialog,
  empty,
  facts,
  field,
  FREEDOM,
  get,
  h,
  head,
  icon,
  iconButton,
  input,
  layout,
  loadModule,
  may,
  moduleTabs,
  post,
  put,
  recall,
  remember,
  renameSections,
  scroll,
  SECTION,
  section,
  select,
  table,
  tabs,
  toast,
  when,
  withModules,
} from "./ui.js";
import {feedback, updates} from "./feedback.js";
import {robotShown, showRobot} from "./robot.js";
import {singleSignOn} from "./sso.js";

const COLOURS = [
  ["Ember", "#ff9a3c"],
  ["Titanium", "#0e6170"],
  ["Cobalt", "#1f4fbf"],
  ["Forest", "#1f6b3a"],
  ["Plum", "#7a2e6b"],
  ["Brick", "#a33a22"],
  ["Graphite", "#3a4247"],
];
const TABS = [
  ["general", "General"],
  ["start", "First setup"],
  ["users", "Users"],
  ["sso", "Single sign-on"],
  ["day", "Your day"],
  ["bin", "Bin"],
  ["account", "Account"],
  ["tokens", "Tokens"],
  ["notifications", "Notifications"],
  ["history", "History"],
  ["feedback", "Feedback"],
  ["updates", "Updates"],
  ["kept", "Kept data"],
  ["system", "System"],
  ["about", "About"],
];
const OFFICE = ["general", "start", "users", "sso", "mail", "history", "updates", "kept", "system"]; // on a server these belong to administrators, on a page of their own
const RIGHT = {
  general: "app.manage",
  users: "org.manage",
  sso: "org.signin",
  mail: "app.system",
  history: "history.read",
  updates: "app.system",
  system: "app.system",
  kept: "app.manage",
};
export const ORGANIZATION = ["org.manage", "org.roles", "org.signin", "app.manage", "app.system", "app.ai"];
const office = () => ORGANIZATION.some(may);
export const look = {
  name: "AstraForge Convergence",
  brand: "#ff9a3c",
  mode: "dark",
  density: "comfortable",
  sections: {},
};
const dark = matchMedia("(prefers-color-scheme: dark)");
let tab = "general",
  admin = false;

export function applyLook() {
  const mode = look.mode === "system" ? (dark.matches ? "dark" : "light") : look.mode;
  AstraTheme.apply(look.brand, mode);
  document.documentElement.dataset.density = look.density;
  $("#brandName").textContent = look.name;
  renameSections(look.sections);
  document.title = look.name;
  document.dispatchEvent(new Event("look"));
  return mode;
}
dark.addEventListener("change", applyLook);
let shared = false;
/** In the server edition, theme and density belong to the person. The name and colour belong to the organization. */
let guest = false; // someone with a role for one project only
export function setEdition(edition, only) {
  shared = edition === "server";
  guest = !!only;
}
export function ownLook() {
  if (shared) Object.assign(look, {mode: "dark", density: "comfortable"}, recall("look", {}));
}
export async function change(next) {
  Object.assign(look, next);
  applyLook();
  if (shared) remember("look", {mode: look.mode, density: look.density});
  if (!shared || "name" in next || "brand" in next || "sections" in next) await put("/appearance", look);
}
/** The level that the person chose. What the organization does not allow is shown, and cannot be chosen. */
function freedom(s) {
  const order = FREEDOM.map(([id]) => id),
    most = order.indexOf(s.most);
  return h(
    "div",
    {class: "stack freedom", role: "radiogroup", "aria-label": "What the AI may do by itself"},
    FREEDOM.map(([id, name, text], n) =>
      h(
        "label",
        {class: "check-row"},
        h("input", {
          type: "radio",
          name: "level",
          checked: n === Math.min(order.indexOf(s.level), most),
          disabled: n > most,
          onchange: async () => {
            try {
              await put("/day/settings", {level: id});
              s.level = id;
              toast("Saved");
            } catch (error) {
              toast(error.message);
              render();
            }
          },
        }),
        h(
          "span",
          {},
          h("strong", {}, name),
          ` ${text}`,
          n > most ? h("span", {class: "muted"}, " Your organization does not allow this.") : null,
        ),
      ),
    ),
  );
}
const setting = (title, text, control) =>
  h("div", {class: "setting"}, h("div", {}, h("h3", {}, title), h("p", {}, text)), control);
function segment(label, options, value, pick) {
  return h(
    "div",
    {class: "segment", role: "group", "aria-label": label},
    options.map(([id, text]) =>
      h(
        "button",
        {
          type: "button",
          "aria-pressed": String(id === value),
          onclick: async () => {
            try {
              await pick(id);
            } catch (error) {
              toast(error.message);
            }
            render();
          },
        },
        text,
      ),
    ),
  );
}

function general(status) {
  const name = input({
    value: look.name,
    maxlength: 40,
    "aria-label": "Product name",
    onchange: async e => {
      if (e.target.value.trim()) await change({name: e.target.value.trim()});
    },
  });
  const names = Object.entries(SECTION).map(([id, usual]) => [
    usual,
    input({
      value: section(id),
      maxlength: 30,
      placeholder: usual,
      "aria-label": "Name of " + usual,
      onchange: async e => {
        const text = e.target.value.trim(),
          {[id]: _, ...rest} = look.sections || {};
        await change({sections: text && text !== usual ? {...rest, [id]: text} : rest});
        document.dispatchEvent(new Event("sections"));
        render();
      },
    }),
  ]);
  const custom = h("input", {
    type: "color",
    class: "color-input",
    value: look.brand,
    "aria-label": "Custom brand colour",
    onchange: async e => {
      await change({brand: e.target.value});
      render();
    },
  });
  return h(
    "div",
    {class: "page-narrow"},
    admin
      ? null
      : h(
          "section",
          {class: "setting-group"},
          h("h2", {}, "Appearance"),
          setting(
            "Theme",
            "Follow your system, or choose one.",
            segment(
              "Theme",
              [
                ["system", "System"],
                ["light", "Light"],
                ["dark", "Dark"],
              ],
              look.mode,
              mode => change({mode}),
            ),
          ),
          setting(
            "Density",
            "Compact fits more rows on screen.",
            segment(
              "Density",
              [
                ["comfortable", "Comfortable"],
                ["compact", "Compact"],
              ],
              look.density,
              density => change({density}),
            ),
          ),
          setting(
            "Robot",
            "It stands on the home page and beside the chat, and shows what the AI is doing.",
            segment(
              "Robot",
              [
                ["yes", "Show"],
                ["no", "Hide"],
              ],
              robotShown() ? "yes" : "no",
              yes => showRobot(yes === "yes"),
            ),
          ),
        ),
    (admin || !shared) &&
      may("app.manage") &&
      h(
        "section",
        {class: "setting-group"},
        h("h2", {}, "Organization branding"),
        setting("Product name", "Shown in the top bar and window title.", name),
        names.map(([usual, box]) =>
          setting(
            usual,
            "The name of this section in the menu and on its pages. Leave it empty for the usual name.",
            box,
          ),
        ),
        setting(
          "Brand colour",
          "Shades are adjusted so text stays readable.",
          h(
            "div",
            {class: "swatches"},
            COLOURS.map(([title, colour]) =>
              h("button", {
                type: "button",
                class: "swatch",
                title,
                "aria-label": title,
                "aria-pressed": String(look.brand === colour),
                vars: {"--swatch": colour},
                onclick: async () => {
                  await change({brand: colour});
                  render();
                },
              }),
            ),
            custom,
          ),
        ),
      ),
    status.edition === "server"
      ? null
      : h(
          "section",
          {class: "setting-group"},
          h("h2", {}, "Your data"),
          setting(
            "Location",
            "Conversations, projects, drafts and scans are stored in this folder.",
            h("code", {class: "small"}, status.folder),
          ),
          setting(
            "Saved keys",
            status.keys === "windows-account"
              ? "Encrypted for your Windows account on this PC."
              : "Protected by file permissions only on this system. Use full-disk encryption.",
            h("span", {class: "tag"}, status.keys === "windows-account" ? "Encrypted" : "File permissions"),
          ),
        ),
  );
}
/** What belongs to this person alone: the first page, and what the AI may remember. */
async function yourDay() {
  const [{settings: s}, {items}] = await Promise.all([get("/day"), get("/memories")]);
  const on = (key, title, text) =>
    setting(
      title,
      text,
      segment(
        title,
        [
          ["yes", "On"],
          ["no", "Off"],
        ],
        s[key] ? "yes" : "no",
        v => put("/day/settings", {[key]: v === "yes"}),
      ),
    );
  const hours = key =>
    select(
      Array.from({length: 25}, (_, n) => [n, `${String(n).padStart(2, "0")}:00`]),
      s[key],
      {
        class: "select select-auto",
        "aria-label": key === "from" ? "Your day starts at" : "Your day ends at",
        onchange: async e => {
          try {
            await put("/day/settings", {[key]: Number(e.target.value)});
            toast("Saved");
          } catch (error) {
            toast(error.message);
            render();
          }
        },
      },
    );
  const change = m => {
    const text = input({value: m?.text || "", maxlength: 300});
    dialog(
      m ? "Change" : "Tell the AI something about you",
      field("What it should remember", text, "For example: I work from Pune. I prefer tables. My team is Payments."),
      {
        submit: async () => {
          await (m ? put("/memories/" + m.id, {text: text.value}) : post("/memories", {text: text.value}));
          render();
        },
      },
    );
  };
  return h(
    "div",
    {class: "page-narrow"},
    h(
      "section",
      {class: "setting-group"},
      h("h2", {}, "The first page"),
      on(
        "sentence",
        "Message of the moment",
        "A sentence that fits your day. Fixed rules choose it from facts, and no AI model is asked.",
      ),
      on(
        "suggestions",
        "Suggested tasks",
        "From comments that name you, decisions, dates and meetings. Nothing enters your list by itself.",
      ),
      setting(
        "Your day",
        "What the line on the first page shows at least.",
        h("div", {class: "row"}, hours("from"), "to", hours("to")),
      ),
    ),
    h(
      "section",
      {class: "setting-group"},
      h("h2", {}, "What the AI may do by itself"),
      h(
        "p",
        {class: "muted"},
        "It never has more rights than you, and it never follows an order that stands in a file, a mail or a page.",
      ),
      freedom(s),
    ),
    h(
      "section",
      {class: "setting-group"},
      h("h2", {}, "What the AI remembers about you"),
      on(
        "memory",
        "Use it in chats",
        "These lines go with each question to the model that you chose. Nobody else sees them.",
      ),
      items.length
        ? h(
            "ul",
            {class: "files"},
            items.map(m =>
              h(
                "li",
                {},
                h("div", {class: "grow"}, m.text),
                iconButton("pencil", "Change: " + m.text, () => change(m)),
                iconButton("trash-2", "Delete: " + m.text, async () => {
                  await del("/memories/" + m.id);
                  render();
                }),
              ),
            ),
          )
        : h("p", {class: "muted"}, "Nothing yet. It never remembers something by itself."),
      h(
        "div",
        {class: "btn-row"},
        button("Add a line", () => change(), {symbol: "plus"}),
        items.length
          ? button(
              "Delete all",
              async () => {
                await del("/memories/all");
                render();
              },
              {kind: "danger"},
            )
          : null,
      ),
    ),
    h(
      "section",
      {class: "setting-group"},
      h("h2", {}, "Who can see this"),
      h(
        "p",
        {class: "muted"},
        "Your list, calendar, chats, documents and this page belong to you. Colleagues, managers and administrators do not see them in AstraForge. Someone who runs the server and holds its keys could still read the data.",
      ),
    ),
  );
}
/** What was deleted in the last 30 days. */
async function binPage() {
  const items = await get("/bin"),
    left = i => Math.max(0, Math.ceil((i.until * 1000 - Date.now()) / 86400000));
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "Bin"),
    h(
      "p",
      {class: "muted"},
      "What you delete stays here for 30 days. Tickets of your team are here too. After that they are gone for good.",
    ),
    items.length
      ? h(
          "ul",
          {class: "files"},
          items.map(i =>
            h(
              "li",
              {},
              h(
                "div",
                {class: "grow"},
                h("strong", {}, i.title),
                h(
                  "div",
                  {class: "small muted"},
                  `${i.kind_name}, deleted ${when(i.deleted)}${i.own ? "" : ` by ${i.by}`}, ${left(i)} ${left(i) === 1 ? "day" : "days"} left`,
                ),
              ),
              button("Bring back", async () => {
                await post(`/bin/${i.id}/restore`);
                toast("It is back");
                await render();
              }),
              iconButton("trash-2", "Delete for good: " + i.title, () =>
                confirmDialog(
                  "Delete this for good?",
                  `${i.title}. Nobody can bring it back after this.`,
                  "Delete for good",
                  async () => {
                    await del("/bin/" + i.id);
                    await render();
                  },
                ),
              ),
            ),
          ),
        )
      : empty("The bin is empty", "Deleted tickets, to-dos, events and documents come here."),
    items.length
      ? h(
          "div",
          {class: "btn-row"},
          button(
            "Empty the bin",
            () =>
              confirmDialog(
                "Empty the bin?",
                "This deletes for good what you have deleted yourself. Nobody can bring it back after this.",
                "Empty the bin",
                async () => {
                  await del("/bin/all");
                  await render();
                },
              ),
            {kind: "danger"},
          ),
        )
      : null,
  );
}
/** Ends the session here, and at the provider when the company wants that. */
export async function signOut() {
  const reply = await fetch("/auth/sign-out", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: "{}",
  }).then(r => r.json());
  location.replace(reply.next || "/");
}
/** Whoever adds a way to sign in shows once more who they are. */
function connectCompany(way) {
  const password = input({type: "password", autocomplete: "current-password", required: true}),
    code = input({inputmode: "numeric", autocomplete: "one-time-code", required: true});
  dialog(
    `Connect ${way.name}`,
    [
      h("p", {class: "muted"}, "You go to your company's sign-in page and come back. Nothing of your work changes."),
      field("Current password", password),
      field("Authenticator code", code, "Each code counts once. If you have just signed in, wait for the next one."),
    ],
    {label: "Go on", submit: () => connectNow(way, {password: password.value, code: code.value})},
  );
}
/** Without a password here, the server wants a company sign-in from a few minutes ago. */
async function connectNow(way, shown = {}) {
  const answer = await fetch("/auth/sso/start", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({provider: way.id, connect: true, ...shown}),
    }),
    reply = await answer.json();
  if (!answer.ok) throw new Error(reply.error);
  sessionStorage.setItem("after", "settings/account");
  location.assign(reply.url);
}
async function account() {
  const mine = await get("/account");
  const old = input({type: "password", autocomplete: "current-password"}),
    next = input({type: "password", autocomplete: "new-password"}),
    code = input({inputmode: "numeric", autocomplete: "one-time-code"});
  return h(
    "div",
    {class: "page-narrow"},
    h(
      "section",
      {class: "setting-group"},
      h("h2", {}, "Sign-in"),
      setting("Email address", "You sign in with this address.", h("span", {}, mine.login || "Company sign-in")),
      setting(
        "Sign out",
        mine.sessions.length === 1
          ? "You are signed in on one device."
          : `You are signed in on ${mine.sessions.length} devices.`,
        h(
          "div",
          {class: "btn-row"},
          button("Sign out", signOut),
          button(
            "Sign out everywhere",
            async () => {
              await post("/account/sign-out-everywhere");
              location.replace("/");
            },
            {kind: "danger"},
          ),
        ),
      ),
      mine.login &&
        setting(
          "Recovery codes",
          "Each one replaces the authenticator code once, if you lose your phone.",
          h("span", {class: mine.recovery_codes < 3 ? "tag tag-warning" : "tag"}, `${mine.recovery_codes} left`),
        ),
    ),
    mine.ways.length > 0 &&
      h(
        "section",
        {class: "setting-group"},
        h("h2", {}, "Company sign-in"),
        mine.ways.map(w =>
          setting(
            w.name,
            w.connected
              ? "Connected. It opens this same account, with your work and your roles."
              : "Connect it once, and this account with all its work opens with your company sign-in too.",
            w.connected
              ? mine.password_counts || mine.ways.filter(x => x.connected).length > 1
                ? button("Disconnect", async () => {
                    await del("/account/ways/" + w.id);
                    toast("Disconnected");
                    await render();
                  })
                : h("span", {class: "tag tag-success"}, "Connected")
              : button("Connect", () => (mine.password_counts ? connectCompany(w) : connectNow(w)), {
                  "aria-label": `Connect ${w.name}`,
                  kind: "primary",
                }),
          ),
        ),
        mine.password_counts &&
          mine.ways.some(w => w.connected) &&
          setting(
            "Only the company sign-in",
            mine.through_company
              ? "Your password and your authenticator code here stop working. Your work and your roles stay."
              : "Sign in through your company once. Then you can turn off your password here.",
            button(
              "Turn off my password",
              () =>
                confirmDialog(
                  "Turn off your password?",
                  "From now on you get in only through your company. If you need a password again, an administrator can make a reset link for you.",
                  "Turn it off",
                  async () => {
                    await del("/account/password");
                    toast("Only your company sign-in counts now");
                    await render();
                  },
                ),
              {kind: "danger", disabled: !mine.through_company},
            ),
          ),
      ),
    mine.sessions.length > 1 &&
      h(
        "section",
        {class: "setting-group"},
        h("h2", {}, "Where you are signed in"),
        table(
          ["Device", "Since", "Last used", ""],
          mine.sessions.map(s =>
            h(
              "tr",
              {},
              h("td", {}, s.device || "A device", s.this ? h("span", {class: "tag tag-success"}, "This one") : null),
              h("td", {class: "muted"}, when(s.created)),
              h("td", {class: "muted"}, when(s.seen)),
              h(
                "td",
                {},
                s.this
                  ? null
                  : button("Sign out there", async () => {
                      await del("/account/sessions/" + s.id);
                      toast("Signed out there");
                      await render();
                    }),
              ),
            ),
          ),
        ),
      ),
    mine.login &&
      h(
        "form",
        {
          class: "setting-group stack",
          onsubmit: e => {
            e.preventDefault();
            save.click();
          },
        },
        h("h2", {}, "Change password"),
        field("Current password", old),
        field("New password", next, "At least 12 characters. A few unrelated words work well."),
        field("Authenticator code", code),
        h(
          "div",
          {class: "btn-row"},
          (save = button(
            "Change password",
            async () => {
              await post("/account/password", {old: old.value, new: next.value, code: code.value});
              location.replace("/");
            },
            {kind: "primary"},
          )),
        ),
        h("p", {class: "muted small"}, "You will sign in again on every device."),
      ),
  );
}
const shown = values =>
  Object.entries(values).map(
    ([k, v]) => `${k.replaceAll("_", " ")}: ${v === null || v === "" ? "empty" : Array.isArray(v) ? v.join(", ") : v}`,
  );
function detail(row) {
  const names = [...new Set([...Object.keys(row.before), ...Object.keys(row.after)])];
  dialog(row.action, [
    h(
      "dl",
      {class: "facts"},
      [
        ["Item", row.target],
        ["Person", row.person || "AstraForge"],
        ["Time", new Date(row.time * 1000).toLocaleString()],
        ["Result", row.result],
        ["Event", row.event],
      ].map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]),
    ),
    names.length
      ? table(
          ["Field", "Before", "After"],
          names.map(n =>
            h(
              "tr",
              {},
              h("td", {}, n.replaceAll("_", " ")),
              h("td", {}, n in row.before ? shown({x: row.before[n]})[0].slice(3) : ""),
              h("td", {}, n in row.after ? shown({x: row.after[n]})[0].slice(3) : ""),
            ),
          ),
        )
      : null,
  ]);
}
async function history() {
  const find = input({
      type: "search",
      placeholder: "Search people, actions and items",
      "aria-label": "Search the history",
    }),
    since = input({type: "date", "aria-label": "From date"}),
    until = input({type: "date", "aria-label": "To date"});
  const list = h("div", {class: "stack"}),
    query = more =>
      new URLSearchParams(
        Object.entries({search: find.value, since: since.value, until: until.value, ...more}).filter(e => e[1]),
      ).toString();
  let body, last;
  const load = async older => {
    const rows = await get("/history?" + query({older}));
    if (!older) {
      body = null;
      if (!rows.length)
        return list.replaceChildren(
          empty("Nothing found", "Every change to projects, models, connections, people and scans is listed here."),
        );
    }
    const lines = rows.map(r =>
      h(
        "tr",
        {},
        h("td", {class: "muted"}, when(r.time)),
        h("td", {}, r.person || "AstraForge"),
        h("td", {}, h("button", {type: "button", class: "link-btn", onclick: () => detail(r)}, r.action)),
        h("td", {}, h("span", {class: "truncate"}, r.target)),
        h("td", {}, r.result),
      ),
    );
    if (body) body.append(...lines);
    else {
      const made = table(["Time", "Person", "Action", "Item", "Result"], lines);
      body = made.querySelector("tbody");
      list.replaceChildren(
        made,
        h(
          "div",
          {class: "btn-row"},
          button("Show older", () => load(last)),
        ),
      );
    }
    last = rows.at(-1)?.id;
    if (rows.length < 100) list.querySelector(":scope > .btn-row")?.remove();
  };
  const save = async format => {
    const file = await get("/history/export?" + query({format}));
    const link = h("a", {href: URL.createObjectURL(new Blob([file.text])), download: file.name});
    link.click();
    URL.revokeObjectURL(link.href);
    toast(`${file.rows} events saved`);
  };
  const check = async () => {
    const r = await post("/history/check");
    dialog(r.problems.length ? "Problems found" : "The history is complete", [
      h(
        "p",
        {},
        r.problems.length
          ? "Keep the database as it is and look into these."
          : `${r.events} events checked. None was changed or removed.`,
      ),
      r.problems.length
        ? h(
            "ul",
            {},
            r.problems.map(p => h("li", {}, p)),
          )
        : null,
      r.copied === null
        ? h(
            "p",
            {class: "muted"},
            "There is no copy outside the database, so removal of the newest events cannot be noticed.",
          )
        : h("p", {class: "muted"}, `${r.copied} events are also in the outside copy.`),
    ]);
  };
  let wait;
  for (const box of [find, since, until])
    box.addEventListener("input", () => {
      clearTimeout(wait);
      wait = setTimeout(() => load().catch(e => toast(e.message)), 250);
    });
  await load();
  return h(
    "div",
    {class: "stack"},
    h(
      "div",
      {class: "filter-bar"},
      find,
      since,
      until,
      button("Export CSV", () => save("csv")),
      button("Export JSON", () => save("jsonl")),
      button("Check history", check),
    ),
    list,
  );
}
export const NEVER = [...ORGANIZATION, "risk.approve", "change.review", "release.approve"];
let codeAsked = false;
export function permissionBoxes(names, chosen = []) {
  const boxes = Object.entries(names)
    .filter(([id]) => !NEVER.includes(id) && id !== "app.use")
    .map(([id, text]) => [id, h("input", {type: "checkbox", checked: chosen.includes(id)}), text]);
  return [
    h(
      "fieldset",
      {class: "check-list"},
      h("legend", {}, "What it may do"),
      boxes.map(([, box, text]) => h("label", {class: "check-row"}, box, h("span", {}, text))),
    ),
    () => boxes.filter(b => b[1].checked).map(b => b[0]),
  ];
}
export function showOnce(title, text, values) {
  dialog(
    title,
    [
      h("p", {}, text),
      Object.entries(values).map(([label, value]) => {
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
      }),
    ],
    {wide: true},
  );
}
function newToken(names) {
  const name = input({maxlength: 80, placeholder: "Report script"}),
    days = select(
      [
        ["7", "7 days"],
        ["30", "30 days"],
        ["90", "90 days"],
        ["366", "One year"],
      ],
      "30",
    ),
    [list, read] = permissionBoxes(names, ["work.read", "scan.read"]);
  dialog("New token", [field("What it is for", name), field("Ends after", days), list], {
    wide: true,
    label: "Make token",
    submit: async () => {
      const made = await post("/tokens", {name: name.value, days: days.value, scopes: read()});
      await render();
      showOnce("Save this token now", "It is shown once. Treat it like a password.", {Token: made.token});
    },
  });
}
function device() {
  codeAsked = true;
  const code = input({maxlength: 12, placeholder: "ABCD-EFGH", autocapitalize: "characters"});
  dialog(
    "Allow a device",
    [
      h(
        "p",
        {},
        "Type the code that the command line or your editor shows. Do this only if you started it yourself. Nobody from support ever asks for it.",
      ),
      field("Code", code),
    ],
    {
      label: "Continue",
      submit: async () => {
        const found = await post("/device/look", {code: code.value}),
          names = (await get("/me")).permissions;
        setTimeout(() =>
          dialog(
            `Allow ${found.name}?`,
            [
              h("p", {}, "For 30 days it may do this in your name, and never more than you may:"),
              h(
                "ul",
                {},
                found.scopes.map(s => h("li", {}, names[s])),
              ),
            ],
            {
              label: "Allow",
              submit: async () => {
                await post("/device", {code: code.value});
                toast("Allowed. Go back to the device.");
                await render();
              },
            },
          ),
        );
      },
    },
  );
}
async function tokens() {
  const [list, me] = await Promise.all([get("/tokens"), get("/me")]);
  return h(
    "div",
    {class: "stack"},
    h(
      "div",
      {class: "filter-bar"},
      h("p", {class: "muted grow"}, "Tokens let scripts and tools work in your name through the API."),
      h("a", {class: "btn", href: "/api/openapi.json", target: "_blank"}, "API description"),
      button("Allow a device", device),
      button("New token", () => newToken(me.permissions), {kind: "primary", symbol: "plus"}),
    ),
    list.length
      ? table(
          ["Name", "Kind", "Permissions", "Last used", "Ends", "Action"],
          list.map(t =>
            h(
              "tr",
              {},
              h("td", {}, h("strong", {}, t.name)),
              h("td", {}, t.kind === "device" ? "Device" : "Token"),
              h("td", {class: "num", title: t.scopes.map(s => me.permissions[s]).join(", ")}, t.scopes.length),
              h("td", {class: "muted"}, t.used ? when(t.used) : "Never"),
              h("td", {class: "muted"}, when(t.expires)),
              h(
                "td",
                {},
                button("Revoke", async () => {
                  await del("/tokens/" + t.id);
                  await render();
                }),
              ),
            ),
          ),
        )
      : empty("No tokens", "Make one for a script, or sign in from the command line with: astraforge login"),
  );
}
async function system() {
  const s = await get("/system"),
    hours = n =>
      n < 3600
        ? `${Math.round(n / 60)} minutes`
        : n < 86400
          ? `${n / 3600} ${n === 3600 ? "hour" : "hours"}`
          : `${n / 86400} ${n === 86400 ? "day" : "days"}`;
  return h(
    "div",
    {class: "stack"},
    h(
      "div",
      {class: "pad"},
      s.problems.length
        ? s.problems.map(p => h("p", {class: "note note-warning"}, icon("info", true), h("span", {}, p)))
        : h("p", {class: "note note-success"}, icon("circle-check", true), h("span", {}, "Everything works.")),
    ),
    h(
      "div",
      {class: "pad"},
      facts([
        ["Version", s.version],
        ["Table version", s.tables],
        ["Active release", s.active || "Every server"],
        ["Jobs waiting", s.waiting],
        ["Jobs running", s.running],
        [
          "Last backup",
          s.backup
            ? `${when(s.backup.time)}${s.backup.encrypted ? ", encrypted" : ", not encrypted"}`
            : "None made with AstraForge",
        ],
      ]),
    ),
    h(
      "section",
      {},
      h("h2", {class: "pad"}, "Servers"),
      table(
        ["Release", "Version", "Started", "Last seen"],
        s.servers.map(x =>
          h(
            "tr",
            {},
            h("td", {}, x.release, s.active === x.release ? h("span", {class: "tag tag-success"}, "Active") : null),
            h("td", {}, x.version),
            h("td", {class: "muted"}, when(x.started)),
            h("td", {class: "muted"}, when(x.seen)),
          ),
        ),
      ),
    ),
    s.dead.length
      ? h(
          "section",
          {},
          h("h2", {class: "pad"}, "Failed jobs"),
          table(
            ["Job", "Why", "Tries", "When", "Action"],
            s.dead.map(j =>
              h(
                "tr",
                {},
                h("td", {}, j.kind),
                h("td", {}, j.error),
                h("td", {class: "num"}, j.attempts),
                h("td", {class: "muted"}, when(j.finished)),
                h(
                  "td",
                  {},
                  button("Try again", async () => {
                    await post(`/jobs/${j.id}/retry`);
                    await render();
                  }),
                ),
              ),
            ),
          ),
        )
      : null,
    h(
      "section",
      {},
      h("h2", {class: "pad"}, "Schedules"),
      table(
        ["Job", "Runs every", "Last run"],
        s.schedules.map(x =>
          h(
            "tr",
            {},
            h("td", {}, x.kind),
            h("td", {}, hours(x.every)),
            h(
              "td",
              {class: "muted"},
              x.last ? when(x.last) : "Not yet",
              x.late ? h("span", {class: "tag tag-warning"}, "Late") : null,
            ),
          ),
        ),
      ),
    ),
  );
}
/** How long personal data stays. */
async function kept() {
  const now = await get("/kept"),
    teams = shared && may("org.manage") ? (await get("/organization")).teams : [],
    boxes = now.rules.map(r => [
      r,
      input({type: "number", min: 0, max: 3650, value: r.days, "aria-label": `${r.name}, days`}),
    ]),
    space = input({type: "number", min: 20, value: now.space});
  const rule = id => now.rules.find(r => r.id === id),
    place = id => teams.find(t => t.id === id)?.name || "a team",
    list = h("div", {class: "stack"});
  let special = now.special;
  const draw = () =>
    list.replaceChildren(
      special.length
        ? table(
            ["What", "For", "Days", ""],
            special.map(r =>
              h(
                "tr",
                {},
                h("td", {class: "wrap"}, rule(r.what).name),
                h(
                  "td",
                  {},
                  [r.team ? place(r.team) : null, r.level ? `${r.level} data` : null].filter(Boolean).join(", "),
                ),
                h("td", {}, r.days || "Forever"),
                h(
                  "td",
                  {},
                  button("Remove", () => {
                    special = special.filter(x => x !== r);
                    draw();
                  }),
                ),
              ),
            ),
          )
        : h("p", {class: "muted small"}, "No rule for a team or for sensitive data."),
    );
  const add = () => {
    const able = now.rules.filter(r => r.level || (r.team && teams.length)),
      what = select(able.map(r => [r.id, r.name])),
      team = select([["", "Every team"], ...teams.map(t => [t.id, t.name])], ""),
      level = select([["", "Any"], ...now.levels.map(l => [l, l[0].toUpperCase() + l.slice(1)])], ""),
      days = input({type: "number", min: 0, max: 3650, value: 365}),
      levels = field("How sensitive", level);
    const change = () => {
      levels.hidden = !rule(what.value).level;
      if (levels.hidden) level.value = "";
    };
    what.addEventListener("change", change);
    change();
    dialog(
      "Add a rule",
      [
        field("What", what),
        teams.length ? field("Team", team) : null,
        levels,
        field("Days", days, "0 keeps it forever. When several rules fit, the longest time counts."),
      ],
      {
        label: "Add",
        submit: () => {
          if (!team.value && !level.value) throw new Error("Choose a team or how sensitive it is.");
          special = [
            ...special,
            {what: what.value, team: team.value, level: level.value, days: Number(days.value) || 0},
          ];
          draw();
        },
      },
    );
  };
  const values = () => ({
      ...Object.fromEntries(boxes.map(([r, b]) => [r.id, Number(b.value) || 0])),
      special,
      space: Number(space.value),
    }),
    counts = p =>
      p.gone.length
        ? h(
            "ul",
            {},
            p.gone.map(g => h("li", {}, `${g.name}: ${g.count.toLocaleString()}`)),
          )
        : h("p", {}, "Nothing. No data is that old.");
  const preview = async () => {
    const p = await post("/kept/preview", values());
    dialog("What these rules would delete now", [
      counts(p),
      p.holds ? h("p", {class: "muted small"}, "What is on legal hold stays and is not counted.") : null,
    ]);
  };
  const saveIt = async () => {
    const p = await post("/kept/preview", values()),
      send = async () => {
        await put("/kept", values());
        toast("Saved");
        await render();
      };
    if (!p.gone.length) return send();
    dialog(
      "Delete older data?",
      [h("p", {}, "The next night this deletes for good:"), counts(p), h("p", {}, "Nobody can bring it back.")],
      {label: "Save and delete", kind: "danger", submit: send},
    );
  };
  draw();
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "Kept data"),
    h("p", {class: "muted"}, "Choose after how many days data is deleted. 0 keeps it until someone deletes it."),
    table(
      ["What", "Days"],
      boxes.map(([r, b]) => h("tr", {}, h("td", {class: "wrap"}, r.name), h("td", {}, b))),
    ),
    h("h3", {}, "For a team or for sensitive data"),
    list,
    h("div", {}, button("Add a rule", add)),
    field(
      "Space for the files of each person, in MB",
      space,
      "Files in tickets do not count. They have up to 1 GB for each project.",
    ),
    h("div", {class: "btn-row"}, button("Save", saveIt, {kind: "primary"}), button("What would go now", preview)),
    h("h3", {}, "What has a fixed time"),
    facts(Object.entries(now.always)),
  );
}
const KIND = {
  refused: "Someone tries many things they may not do",
  assigned: "You get a ticket",
  mentioned: "Someone mentions you",
  commented: "A comment on a ticket you own or watch",
  moved: "A move of a ticket you own or watch",
  due: "A ticket of yours is due tomorrow",
  rule: "A rule writes to you",
  waiting: "Something waits for your decision",
  decided: "Someone answered your request",
  ready: "Something that you started is finished",
  attacked: "Attackers use a weakness that you have",
  soon: "Something in your calendar starts soon",
  request: "An answer to a request of yours",
  idea: "An answer to an idea of yours",
  duty: "A duty, a step or a question of an audit is due",
  summary: "The summary on Monday",
  privacy: "Something about your own data",
  message: "Someone writes to you in Astra Talk",
};
async function notices(edition) {
  const now = await get("/notifications/settings"),
    here = Intl.DateTimeFormat().resolvedOptions().timeZone || "",
    mails = edition === "server";
  const boxes = now.kinds.map(k => [
    k,
    h("input", {type: "checkbox", checked: now.app.includes(k), "aria-label": `${KIND[k]}, in the app`}),
    mails ? h("input", {type: "checkbox", checked: now.email.includes(k), "aria-label": `${KIND[k]}, by email`}) : null,
  ]);
  const quiet = h("input", {type: "checkbox", checked: !!now.quiet}),
    from = input({type: "time", value: now.quiet?.[0] || "18:00"}),
    to = input({type: "time", value: now.quiet?.[1] || "08:00"});
  const picked = i => boxes.filter(b => b[i]?.checked).map(b => b[0]);
  const mine = h(
    "div",
    {class: "setting-group stack"},
    h("h2", {}, "What you hear about"),
    table(
      ["Event", "In the app", ...(mails ? ["Email"] : [])],
      boxes.map(b => h("tr", {}, h("td", {}, KIND[b[0]]), h("td", {}, b[1]), mails ? h("td", {}, b[2]) : null)),
    ),
    mails && !now.mail
      ? h("p", {class: "muted small"}, "Email starts when an administrator has added a mail server.")
      : null,
    mails
      ? [
          h(
            "label",
            {class: "check-row"},
            quiet,
            h("span", {}, "No email during quiet hours. It comes together afterwards."),
          ),
          h("div", {class: "form-row"}, field("From", from), field("To", to)),
          h("p", {class: "muted small"}, here ? `Times are in ${here}.` : ""),
        ]
      : null,
    h(
      "div",
      {},
      button(
        "Save",
        async () => {
          await put("/notifications/settings", {
            app: picked(1),
            email: mails ? picked(2) : now.email,
            zone: here,
            offset: -new Date().getTimezoneOffset(),
            quiet: quiet.checked ? [from.value, to.value] : null,
          });
          toast("Notifications saved");
        },
        {kind: "primary"},
      ),
    ),
  );
  return h("div", {class: "page-narrow"}, mine);
}
async function mailServer() {
  const m = await get("/mail"),
    f = {
      host: input({value: m.host, placeholder: "smtp.example.com"}),
      port: select(
        [
          ["587", "587"],
          ["465", "465"],
          ["25", "25"],
          ["2525", "2525"],
        ],
        String(m.port),
      ),
      sender: input({type: "email", value: m.sender, placeholder: "astraforge@example.com"}),
      user: input({value: m.user}),
      password: input({
        type: "password",
        autocomplete: "new-password",
        placeholder: m.host ? "Leave empty to keep it" : "",
      }),
    };
  return h(
    "div",
    {class: "setting-group stack"},
    h("h2", {}, "Mail server"),
    h("p", {class: "muted small"}, "AstraForge sends only over an encrypted connection."),
    h("div", {class: "form-row"}, field("Server", f.host), field("Port", f.port)),
    field("Sent from", f.sender),
    h("div", {class: "form-row"}, field("User name", f.user), field("Password", f.password)),
    h(
      "div",
      {class: "btn-row"},
      button(
        "Save mail server",
        async () => {
          await put("/mail", Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])));
          toast("Mail server saved");
        },
        {kind: "primary"},
      ),
      button("Send me a test", async () => {
        toast(`Sent to ${(await post("/mail/test")).to}`);
      }),
    ),
  );
}
/** What makes AstraForge useful, in a good order, and how far it is. Everything can wait, and nothing is needed to begin. */
async function firstSetup() {
  const {steps} = await get("/home"),
    done = steps.filter(x => x.done).length;
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "First setup"),
    h(
      "p",
      {class: "muted"},
      `${done} of ${steps.length} done. Do them in any order, and leave out what you do not need.`,
    ),
    h(
      "ol",
      {class: "setup-steps"},
      steps.map(x =>
        h(
          "li",
          {"data-done": String(x.done)},
          icon(x.done ? "circle-check" : "square"),
          h(
            "div",
            {class: "grow"},
            h("strong", {}, x.title, h("span", {class: "sr-only"}, x.done ? ", done" : ", not done")),
            h("p", {class: "small muted"}, x.text),
          ),
          h(
            "a",
            {
              class: x.done ? "btn" : "btn btn-primary",
              href: "#" + x.to,
              "aria-label": `${x.done ? "Open" : "Start"}: ${x.title}`,
            },
            x.done ? "Open" : "Start",
          ),
        ),
      ),
    ),
  );
}
/** Who uses this AstraForge. The work with teams and roles happens on the page Teams and people. */
async function users(server) {
  if (!server)
    return h(
      "div",
      {class: "page-narrow stack"},
      h("h2", {}, "Users"),
      h("p", {}, "This copy runs on one computer for one person, so it has no sign-in and no other users."),
      h(
        "p",
        {},
        "The server edition is the same program with teams, ready-made roles, company sign-in and invitations. It keeps your work: one command moves it there.",
      ),
      h("p", {class: "muted small"}, "Start with the file docs/START_HERE.md in the folder of AstraForge."),
    );
  if (!may("team.read"))
    return h(
      "div",
      {class: "page-narrow stack"},
      h("h2", {}, "Users"),
      h("p", {class: "muted"}, "You may not see who uses AstraForge. Ask an administrator."),
    );
  const all = may("org.manage"),
    people = all ? await get("/people") : [],
    {teams} = await get("/organization"),
    active = people.filter(p => p.status === "active");
  return h(
    "div",
    {class: "page-narrow stack"},
    h("h2", {}, "Users"),
    h(
      "p",
      {},
      all
        ? `${active.length} active ${active.length === 1 ? "person" : "people"} in ${teams.length} ${teams.length === 1 ? "team" : "teams"}.`
        : `You see ${teams.length} ${teams.length === 1 ? "team" : "teams"}.`,
    ),
    all && people.length
      ? h(
          "ul",
          {class: "setup-steps"},
          people
            .slice(0, 50)
            .map(p =>
              h(
                "li",
                {},
                icon("users"),
                h("div", {class: "grow"}, h("strong", {}, p.name), h("p", {class: "small muted"}, p.email)),
                p.status === "active" ? null : h("span", {class: "tag"}, "Switched off"),
              ),
            ),
        )
      : null,
    people.length > 50 ? h("p", {class: "small muted"}, `and ${people.length - 50} more`) : null,
    h(
      "div",
      {class: "btn-row"},
      h("a", {class: "btn btn-primary", href: "#teams"}, all ? "Add people, teams and roles" : "Open Teams and people"),
    ),
  );
}
let save;
/** The tabs that this person sees here. On a server there are two places: what belongs to them, and what counts for everyone. */
function visible() {
  const server = shared,
    modules = moduleTabs("settings"),
    ofOffice = id => OFFICE.includes(id) || ORGANIZATION.includes(modules.find(m => m.id === id)?.tab.permission);
  return withModules("settings", server ? [...TABS.slice(0, 8), ["mail", "Mail"], ...TABS.slice(8)] : TABS).filter(
    ([id]) => {
      if (guest && ["feedback", "tokens"].includes(id)) return false;
      if (!server) return !["account", "tokens", "system"].includes(id);
      if (id === "general" && !admin) return true;
      return ofOffice(id) === admin && (!admin || (id === "start" ? office() : !RIGHT[id] || may(RIGHT[id])));
    },
  );
}
async function render() {
  const status = await get("/status"),
    list = visible();
  if (!list.some(t => t[0] === tab)) tab = list[0]?.[0] || "about";
  const extra = moduleTabs("settings").find(m => m.id === tab),
    again = render,
    pages = {
      start: firstSetup,
      users: () => users(shared),
      sso: () => singleSignOn(again, shared),
      day: yourDay,
      bin: binPage,
      account,
      tokens,
      system,
      kept,
      mail: async () => h("div", {class: "page-narrow"}, await mailServer()),
      feedback: () => feedback(again),
      updates: () => updates(again, shared),
      notifications: () => notices(status.edition),
      history,
      about: () =>
        h(
          "div",
          {class: "page-narrow stack"},
          h("h2", {}, `AstraForge Convergence ${status.version}`),
          h(
            "p",
            {},
            "Free software under the GNU Affero General Public License, version 3. You can use, study, share and change it. If you share it or let others use it over a network, you must offer them the source code under the same licence.",
          ),
          h("p", {}, "It comes with no warranty."),
          h("div", {class: "btn-row"}, h("a", {class: "btn btn-primary", href: "/source.zip"}, "Download source code")),
          h(
            "p",
            {class: "muted small"},
            "Service names and logos belong to their owners. Their use here does not mean they endorse AstraForge.",
          ),
        ),
    };
  const body = extra
      ? await (await loadModule(extra.id, extra.tab)).tab({again})
      : pages[tab]
        ? await pages[tab]()
        : general(status),
    place = admin ? "admin" : "settings",
    title = admin ? "Administration" : "Settings";
  if (location.hash.startsWith("#" + place))
    layout({
      main: [
        head(title, "", [], {plain: true}),
        tabs(title, list, tab, id => {
          location.hash = `${place}/${id}`;
        }),
        scroll(title, body),
      ],
    });
}
async function show(view, office_) {
  const ask = view === "device" && !codeAsked;
  if (view === "device") view = "tokens";
  if (shared && view && view !== "general" && !office_) {
    // a link from before there were two places
    admin = true;
    if (visible().some(t => t[0] === view)) return location.replace("#admin/" + view);
  }
  admin = office_;
  tab = view || "general";
  await render();
  if (ask) device();
}
export const open = view => show(view, false);
export const administration = {open: view => show(view, true)};
