// SPDX-License-Identifier: AGPL-3.0-only
import {
  area,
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
  input,
  layout,
  logo,
  may,
  panel,
  place,
  post,
  put,
  scroll,
  select,
  setSide,
  table,
  tabs,
  toast,
  when,
} from "./ui.js";

let models = [],
  providers = [],
  signedIn = false,
  selected = null;
const provider = id => providers.find(p => p.id === id);
/** The provider of a saved model. It can be one that this edition does not offer, and the page must open all the same. */
const providerOf = m => provider(m.provider) || {id: m.provider, name: m.provider, logo: "", kind: m.provider, key: ""};
const isLocal = m => /^https?:\/\/(127\.|localhost|\[::1\])/.test(m.base_url);

const LEVELS = [
  ["public", "Public"],
  ["internal", "Internal"],
  ["confidential", "Confidential"],
  ["restricted", "Restricted, everything"],
];
let tab = "models",
  policy = {},
  careful = {},
  usage = null,
  teams = [],
  everywhere = false;
function rules(m = {}, local) {
  const f = {
    max_sensitivity: select(LEVELS, m.max_sensitivity || (local ? "restricted" : "internal")),
    autonomy: select([["", "As the person chose"], ...FREEDOM.map(([id, name]) => [id, name])], m.autonomy || ""),
    price_in: input({type: "number", min: 0, step: "any", value: m.price_in ?? "", placeholder: "Not set"}),
    price_out: input({type: "number", min: 0, step: "any", value: m.price_out ?? "", placeholder: "Not set"}),
  };
  return [
    f,
    [
      field(
        "Most sensitive data it may see",
        f.max_sensitivity,
        "Code of an application with a higher sensitivity is not sent to it.",
      ),
      field(
        "The most it may do by itself",
        f.autonomy,
        "A small model misunderstands more often. When nothing is set, its changes wait unless your own words say exactly the same.",
      ),
      h(
        "div",
        {class: "form-row"},
        field("Price to read", f.price_in, "For one million tokens."),
        field("Price to write", f.price_out),
      ),
    ],
  ];
}
function sharing(m) {
  if (!everywhere) return [() => ({}), null];
  const boxes = teams.map(t => [t.id, h("input", {type: "checkbox", checked: !!m?.teams?.includes(t.id)}), t.name]);
  const all = h("input", {type: "checkbox", checked: !m || !m.teams?.length}),
    list = h(
      "fieldset",
      {class: "check-list", hidden: all.checked},
      h("legend", {}, "Teams"),
      boxes.map(([, b, n]) => h("label", {class: "check-row"}, b, h("span", {}, n))),
    );
  all.addEventListener("change", () => {
    list.hidden = all.checked;
  });
  return [
    () => ({team: "*", teams: all.checked ? [] : boxes.filter(b => b[1].checked).map(b => b[0])}),
    [h("label", {class: "check-row"}, all, h("span", {}, "Every team may use it")), list],
  ];
}
function limits(m = {}, local = false) {
  const f = {
    context: input({type: "number", min: 1024, value: m.context || 8192}),
    max_output: input({type: "number", min: 64, value: m.max_output || 2048}),
    temperature: input({
      type: "number",
      min: 0,
      max: 2,
      step: 0.1,
      value: m.temperature ?? "",
      placeholder: "Provider default",
    }),
    sees: h("input", {type: "checkbox", checked: !!m.sees}),
  };
  const contextHint = local
    ? h(
        "div",
        {class: "note note-warning"},
        h(
          "span",
          {},
          "Complex requests work better with more context. If the model and your available memory support it, try 16,384 tokens.",
        ),
        button("Use 16,384", () => {
          f.context.value = 16384;
          f.context.dispatchEvent(new Event("input"));
        }),
      )
    : null;
  if (contextHint) {
    const check = () => {
      contextHint.hidden = Number(f.context.value) >= 16384;
    };
    f.context.addEventListener("input", check);
    check();
  }
  return [
    f,
    [
      h(
        "div",
        {class: "form-row"},
        field("Context size", f.context, "Tokens the model can read at once."),
        field("Longest answer", f.max_output, "Tokens. Up to half of the context."),
      ),
      contextHint,
      field("Temperature", f.temperature, "Leave empty unless you need it. Some models do not accept it."),
      h("label", {class: "check-row"}, f.sees, h("span", {}, "Can look at pictures")),
    ],
  ];
}
export function addModel() {
  const one = p =>
    h(
      "button",
      {
        type: "button",
        onclick: e => {
          e.target.closest("dialog").close();
          p.kind === "chatgpt" && !signedIn ? signIn() : setUp(p);
        },
      },
      logo(p.logo, p.name),
      h(
        "span",
        {},
        p.name,
        h(
          "small",
          {},
          p.id === "custom"
            ? "Your own address"
            : p.local
              ? "Runs on your machine"
              : p.key === "sign-in"
                ? "Your subscription"
                : "API key",
        ),
      ),
    );
  const group = (title, text, list, tag) =>
    h(
      "section",
      {class: "stack stack-tight"},
      h("h3", {class: "row"}, title, tag ? h("span", {class: "tag tag-best"}, tag) : null),
      h("p", {class: "muted small"}, text),
      h("div", {class: "catalog"}, list.map(one)),
    );
  dialog(
    "Add a model",
    h(
      "div",
      {class: "stack"},
      group(
        "A strong online model",
        "It understands more, asks less and makes fewer mistakes. Choose the strongest one that your provider offers. What you ask goes to that provider, which may charge for it.",
        providers.filter(p => !p.local),
        "Recommended",
      ),
      group(
        "A model on your own machine",
        "For organizations whose data may not leave. What you ask stays on that machine, and the answers are simpler.",
        providers.filter(p => p.local),
      ),
    ),
    {wide: true},
  );
}
async function signIn(done) {
  dialog(
    "Use your ChatGPT plan",
    [
      h(
        "p",
        {},
        "You sign in on OpenAI's own page and choose whether AstraForge may use your plan. AstraForge never sees your password.",
      ),
      h(
        "p",
        {class: "muted small"},
        "It works with eligible ChatGPT plans, within your plan's limits. You can set a limit or remove access in ChatGPT settings.",
      ),
    ],
    {
      label: "Continue to OpenAI",
      submit: async () => {
        const {url} = await post("/chatgpt/start");
        window.open(url, "_blank", "noopener");
        setTimeout(() =>
          dialog("Finish signing in", h("p", {}, "Complete the sign-in in the new tab, then continue here."), {
            label: "I have signed in",
            submit: async () => {
              signedIn = (await get("/status")).chatgpt;
              if (!signedIn) throw new Error("The sign-in is not finished yet.");
              setTimeout(() => setUp(provider("chatgpt"), done));
            },
          }),
        );
      },
    },
  );
}
function setUp(p, done) {
  const base = input({value: p.base, placeholder: "https://", readonly: !!p.base && !p.local}),
    key = input({type: "password", autocomplete: "new-password", placeholder: p.key === "optional" ? "Optional" : ""});
  const model = input({list: "found", placeholder: "Press Find models, or type a name"}),
    name = input({placeholder: "Same as the model"}),
    found = h("datalist", {id: "found"}),
    [f, more] = limits({sees: !p.local}, !!p.local),
    [r, ruleFields] = rules({}, p.local),
    [share, shareFields] = sharing();
  const same = models.find(m => m.provider === p.id && (m.team !== "*" || everywhere)); // the key of the organization is not theirs to use
  let known = [];
  if (same && p.key === "required") key.placeholder = `Leave empty to use the key from ${same.name}`;
  const values = () => ({
    provider: p.id,
    base_url: base.value,
    key: key.value,
    same_key_as: key.value ? undefined : same?.id,
  });
  const find = button(
    "Find models",
    async () => {
      known = await post("/models/discover", values());
      found.replaceChildren(...known.map(m => h("option", {value: m.id}, m.name)));
      if (known.length === 1) {
        model.value = known[0].id;
        fit();
      }
      toast(`${known.length} models found. Choose one from the list.`);
      model.focus();
    },
    {busy: "Looking"},
  );
  const fit = () => {
    const m = known.find(k => k.id === model.value);
    if (m?.sees !== undefined) f.sees.checked = m.sees;
    if (m?.context) {
      f.context.value = m.context;
      f.context.dispatchEvent(new Event("input"));
      f.max_output.value = Math.min(p.local ? 2048 : 8192, Math.floor(m.context / 2));
    }
  };
  model.addEventListener("change", fit);
  dialog(
    "Add " + p.name,
    [
      h("p", {class: "note"}, icon("info", true), h("span", {}, p.help)),
      p.base && !p.local ? null : field("Address", base),
      ["required", "optional"].includes(p.key) ? field("API key", key, `Stored on ${place()} only.`) : null,
      find,
      field("Model", model),
      found,
      field("Name to show", name),
      h("details", {}, h("summary", {}, icon("chevron-right", true), "Limits"), h("div", {class: "stack"}, more)),
      h("details", {}, h("summary", {}, icon("chevron-right", true), "Rules"), h("div", {class: "stack"}, ruleFields)),
      shareFields,
      p.local
        ? null
        : h(
            "p",
            {class: "muted small"},
            "What you send to this model leaves AstraForge and is handled under the provider's terms.",
          ),
    ],
    {
      label: "Add model",
      submit: async () => {
        const made = await post("/models", {
          ...values(),
          model: model.value,
          name: name.value,
          sees: f.sees.checked,
          context: f.context.value,
          max_output: f.max_output.value,
          temperature: f.temperature.value,
          max_sensitivity: r.max_sensitivity.value,
          autonomy: r.autonomy.value,
          price_in: r.price_in.value,
          price_out: r.price_out.value,
          ...share(),
        });
        if (done) await done(made);
        else {
          await open();
          selected = models.find(m => m.id === made.id);
          render();
        }
        toast("Model added. Test it to check that it answers.");
      },
    },
  );
}
function modelPanel() {
  const m = selected,
    p = providerOf(m),
    name = input({value: m.name}),
    key = input({type: "password", autocomplete: "new-password", placeholder: "Leave empty to keep the saved key"}),
    [f, more] = limits(m, !!p.local),
    [r, ruleFields] = rules(m),
    [share, shareFields] = m.team === "*" ? sharing(m) : [() => ({}), null],
    result = h("p", {class: "note", hidden: true, role: "status"});
  if (!may("model.manage") || (m.team === "*" && !everywhere))
    return panel(
      m.name,
      facts([
        ["Provider", p.name],
        ["Model", m.model],
        ["Context", m.context.toLocaleString()],
        ["Longest answer", m.max_output.toLocaleString()],
        ["May see data up to", m.max_sensitivity],
      ]),
    );
  return panel(
    m.name,
    h(
      "div",
      {class: "stack side-form"},
      field("Name to show", name),
      ["required", "optional"].includes(p.key) ? field("New API key", key) : null,
      more,
      ruleFields,
      shareFields,
      button(
        "Save changes",
        async () => {
          await put("/models/" + m.id, {
            name: name.value,
            key: key.value,
            base_url: m.base_url,
            sees: f.sees.checked,
            context: f.context.value,
            max_output: f.max_output.value,
            temperature: f.temperature.value,
            max_sensitivity: r.max_sensitivity.value,
            autonomy: r.autonomy.value,
            price_in: r.price_in.value,
            price_out: r.price_out.value,
            ...share(),
          });
          toast("Model saved");
          await open();
        },
        {kind: "primary"},
      ),
      button(
        "Test model",
        async () => {
          result.hidden = true;
          const r = await post(`/models/${m.id}/test`);
          result.hidden = false;
          result.className = "note note-success";
          result.textContent = `It answered in ${r.seconds} seconds: ${r.reply}`;
        },
        {busy: "Waiting for an answer"},
      ),
      result,
    ),
    p.kind === "chatgpt"
      ? button("Sign out of ChatGPT", async () => {
          await post("/chatgpt/sign-out");
          toast("Signed out");
          await open();
        })
      : null,
    button(
      "Remove model",
      () =>
        confirmDialog(
          "Remove this model?",
          `Your conversations stay. The saved key is deleted from ${place()}.`,
          "Remove",
          async () => {
            await del("/models/" + m.id);
            selected = null;
            await open();
          },
        ),
      {kind: "danger", symbol: "trash-2"},
    ),
  );
}
const money = n => n.toLocaleString(undefined, {maximumFractionDigits: 2});
function usageView() {
  const byTeam = {};
  for (const r of usage.rows) {
    const t = (byTeam[r.team] ||= {name: r.team_name, tokens: 0, cost: 0});
    t.tokens += r.tokens_in + r.tokens_out;
    t.cost += r.cost;
  }
  if (may("app.ai"))
    for (const t of teams.length ? teams : [{id: "personal", name: "This PC"}])
      byTeam[t.id] ||= {name: t.name, tokens: 0, cost: 0};
  const edit = (id, t) => {
    const now = usage.limits[id] || {},
      tokens = input({type: "number", min: 0, value: now.tokens || ""}),
      cost = input({type: "number", min: 0, step: "any", value: now.cost || ""}),
      each = input({type: "number", min: 0, value: now.person_tokens || ""});
    dialog(
      `Monthly limit for ${t.name}`,
      [
        field("Tokens", tokens, "Leave empty for no limit."),
        field("Cost", cost, "In the currency of the prices that you entered for the models."),
        field("Tokens for each person", each, "So that one person or one goal cannot use up everything."),
      ],
      {
        label: "Save limit",
        submit: async () => {
          await put("/ai/limits/" + id, {tokens: tokens.value, cost: cost.value, person_tokens: each.value});
          await open("usage");
        },
      },
    );
  };
  const list = Object.entries(byTeam);
  return scroll(
    "Usage",
    h(
      "div",
      {class: "stack"},
      h("p", {class: "pad muted"}, `Since ${when(usage.since)}. Only size and cost are recorded, never the text.`),
      list.length
        ? table(
            [
              "Team",
              "Tokens",
              "Token limit",
              "For each person",
              "Cost",
              "Cost limit",
              ...(may("app.ai") ? ["Action"] : []),
            ],
            list.map(([id, t]) => {
              const l = usage.limits[id] || {},
                near = (l.tokens && t.tokens >= l.tokens * 0.8) || (l.cost && t.cost >= l.cost * 0.8);
              return h(
                "tr",
                {},
                h(
                  "td",
                  {},
                  h("strong", {}, t.name),
                  near ? h("span", {class: "tag tag-warning"}, "Near the limit") : null,
                ),
                h("td", {class: "num"}, t.tokens.toLocaleString()),
                h("td", {class: "num"}, l.tokens?.toLocaleString() || "None"),
                h("td", {class: "num"}, l.person_tokens?.toLocaleString() || "None"),
                h("td", {class: "num"}, money(t.cost)),
                h("td", {class: "num"}, l.cost ? money(l.cost) : "None"),
                may("app.ai") && !["*", "own"].includes(id)
                  ? h(
                      "td",
                      {},
                      button("Set limit", () => edit(id, t)),
                    )
                  : null,
              );
            }),
          )
        : empty("Nothing used this month", "Uses of AI models appear here with their size and cost."),
      usage.rows.length
        ? table(
            ["Team", "Model", "Used for", "Times", "Tokens read", "Tokens written", "Cost"],
            usage.rows.map(r =>
              h(
                "tr",
                {},
                h("td", {}, r.team_name),
                h("td", {}, r.model),
                h("td", {}, r.purpose),
                h("td", {class: "num"}, r.uses),
                h("td", {class: "num"}, r.tokens_in.toLocaleString()),
                h("td", {class: "num"}, r.tokens_out.toLocaleString()),
                h("td", {class: "num"}, money(r.cost)),
              ),
            ),
          )
        : null,
    ),
  );
}
const DOES = {off: "Do nothing", warn: "Ask the person first", hide: "Take it out", block: "Stop the message"};
/** Passwords, card numbers and the like, before text goes to a model or a team. */
function sensitive() {
  const kinds = careful.kinds,
    act_ = value =>
      select(
        careful.actions.map(a => [a, DOES[a]]),
        value,
      ),
    rows = kinds.map(k => [k, act_(k.action), select(LEVELS, k.upto)]);
  const send = async change => {
    careful = {...careful, ...(await put("/careful", change))};
    if (!careful.waits) toast("Rules saved");
    await open("rules");
  };
  const own = () => {
    const lines = area({
        rows: 5,
        value: careful.own.map(o => `${o.name}: ${o.mask}`).join("\n"),
        placeholder: "Employee number: EMP-######",
        spellcheck: "false",
      }),
      fine = area({rows: 3, value: careful.fine.join("\n"), placeholder: "ORD-################", spellcheck: "false"});
    dialog(
      "Patterns of your organization",
      [
        field(
          "Find these too",
          lines,
          "One in each line: a name, a colon and the form. # is a digit, @ is a letter, and everything else stands for itself.",
        ),
        field(
          "Never a finding",
          fine,
          "Forms that look like a card number or an account and are none, such as your order numbers. One in each line.",
        ),
      ],
      {
        submit: async () => {
          const parts = lines.value
            .split("\n")
            .filter(l => l.trim())
            .map(l => {
              const at = l.lastIndexOf(": ");
              return {name: at < 0 ? "" : l.slice(0, at), mask: at < 0 ? l : l.slice(at + 2)};
            });
          await send({own: parts, fine: fine.value.split("\n").filter(l => l.trim())});
        },
      },
    );
  };
  const team = () => {
    const which = select(teams.map(t => [t.id, t.name])),
      body = h("div", {class: "stack"});
    let picks = [];
    const fill = () => {
      const now = careful.teams[which.value] || {};
      picks = kinds.map(k => [
        k.id,
        select([["", "As for everyone"], ...careful.actions.slice(1).map(a => [a, DOES[a]])], now[k.id] || "", {
          "aria-label": k.name,
        }),
      ]);
      body.replaceChildren(...picks.map(([id, s]) => field(kinds.find(k => k.id === id).name, s)));
    };
    which.addEventListener("change", fill);
    fill();
    dialog(
      "Stricter rules for one team",
      [field("Team", which), body, h("p", {class: "muted small"}, "The stricter rule counts, for every model.")],
      {
        submit: async () => {
          await send({
            teams: {
              ...careful.teams,
              [which.value]: Object.fromEntries(picks.filter(([, s]) => s.value).map(([id, s]) => [id, s.value])),
            },
          });
        },
      },
    );
  };
  return h(
    "div",
    {class: "stack"},
    h("h2", {}, "Sensitive data"),
    h(
      "p",
      {class: "muted"},
      "AstraForge looks at every text before it goes to a model or to a team. It works on its own, without a request to anyone. It cannot read pictures, and it finds only what has a clear form.",
    ),
    table(
      ["What", "What happens", "For models that may see up to"],
      rows.map(([k, does, upto]) => {
        does.setAttribute("aria-label", `${k.name}: what happens`);
        upto.setAttribute("aria-label", `${k.name}: for models up to`);
        return h("tr", {}, h("td", {}, k.name), h("td", {}, does), h("td", {}, upto));
      }),
    ),
    Object.keys(careful.teams).length
      ? h(
          "p",
          {class: "muted small"},
          `Stricter rules exist for ${Object.keys(careful.teams)
            .map(id => teams.find(t => t.id === id)?.name || "a team")
            .join(", ")}.`,
        )
      : null,
    h(
      "div",
      {class: "btn-row"},
      button(
        "Save",
        () =>
          send({
            rules: Object.fromEntries(rows.map(([k, does, upto]) => [k.id, {action: does.value, upto: upto.value}])),
          }),
        {kind: "primary"},
      ),
      button("Own patterns", own),
      teams.length ? button("Stricter for one team", team) : null,
    ),
  );
}
function rulesView() {
  const own = h("input", {type: "checkbox", checked: policy.own_models}),
    unknown = select(LEVELS, policy.unknown_as),
    level = select(
      FREEDOM.map(([id, name]) => [id, name]),
      policy.level,
    );
  const stop = () =>
    policy.stopped
      ? post("/ai/stop", {on: false}).then(() => {
          toast("The AI works again");
          return open("rules");
        })
      : confirmDialog(
          "Stop all AI work?",
          "From the next moment nobody can ask a model, the chat changes nothing, and goals stand still. Everything else goes on as usual.",
          "Stop all AI work",
          async () => {
            await post("/ai/stop", {on: true});
            await open("rules");
          },
        );
  return scroll(
    "Rules",
    h(
      "div",
      {class: "page-narrow stack"},
      h("h2", {}, "Stop switch"),
      policy.stopped
        ? h("p", {class: "note note-danger"}, icon("info", true), h("span", {}, "All AI work is stopped."))
        : h("p", {class: "muted"}, "For an emergency. It counts for everyone and works at once."),
      h(
        "div",
        {class: "btn-row"},
        button(policy.stopped ? "Let the AI work again" : "Stop all AI work", stop, {
          kind: policy.stopped ? "primary" : "danger",
        }),
      ),
      h("h2", {}, "Rules for AI"),
      h(
        "label",
        {class: "check-row"},
        own,
        h("span", {}, "Teams may add their own models. When this is off, only models for every team work."),
      ),
      field(
        "The most that anyone may let the AI do by itself",
        level,
        "Each person chooses a level up to this one in Settings, Your day. In each level the AI has only the rights of the person who asks.",
      ),
      h(
        "ul",
        {class: "small muted"},
        FREEDOM.map(([, name, text]) => h("li", {}, h("strong", {}, `${name}: `), text)),
      ),
      field(
        "Data without a set sensitivity counts as",
        unknown,
        "Set the sensitivity of each application in Applications.",
      ),
      h(
        "div",
        {class: "btn-row"},
        button(
          "Save rules",
          async () => {
            await put("/ai/policy", {own_models: own.checked, unknown_as: unknown.value, level: level.value});
            toast("Rules saved");
          },
          {kind: "primary"},
        ),
      ),
      sensitive(),
    ),
  );
}
function render() {
  const names = [
    ["models", "Models"],
    ...(seesUse() ? [["usage", "Usage"]] : []),
    ...(may("app.ai") ? [["rules", "Rules"]] : []),
  ];
  if (tab !== "models")
    return layout({
      main: [
        head("Models", "", [], {plain: true}),
        tabs("Models", names, tab, id => {
          location.hash = "models/" + id;
        }),
        tab === "usage" ? usageView() : rulesView(),
      ],
    });
  layout({
    side: selected && modelPanel(),
    main: [
      head("Models", "", [may("model.manage") && button("Add model", addModel, {kind: "primary", symbol: "plus"})], {
        side: !!selected,
        plain: names.length > 1,
      }),
      names.length > 1
        ? tabs("Models", names, tab, id => {
            location.hash = "models/" + id;
          })
        : null,
      scroll(
        "Models",
        models.length
          ? table(
              ["Name", "Provider", "Model", "Runs", "Context"],
              models.map(m =>
                h(
                  "tr",
                  {"aria-selected": m.id === selected?.id ? "true" : null},
                  h(
                    "td",
                    {},
                    h(
                      "button",
                      {
                        type: "button",
                        class: "link",
                        onclick: () => {
                          selected = m;
                          render();
                          setSide(modelPanel(), true);
                        },
                      },
                      m.name,
                    ),
                  ),
                  h(
                    "td",
                    {},
                    h("span", {class: "row"}, logo(providerOf(m).logo, providerOf(m).name), providerOf(m).name),
                  ),
                  h("td", {class: "mono"}, h("span", {class: "truncate"}, m.model)),
                  h("td", {}, isLocal(m) ? `On ${place()}` : "Online"),
                  h("td", {class: "num"}, m.context.toLocaleString()),
                ),
              ),
            )
          : empty(
              "Add your first AI model",
              "Connect the strongest one you can, with an API key or your ChatGPT plan. Choose a model on your own machine when your data may not leave it.",
              may("model.manage") && button("Add model", addModel, {kind: "primary"}),
            ),
      ),
    ],
  });
}
async function loadCatalog() {
  let status;
  [models, providers, status] = await Promise.all([get("/models"), get("/providers"), get("/status")]);
  signedIn = status.chatgpt;
  everywhere = false;
  teams = [];
  if (status.edition === "server") {
    const me = await get("/me");
    everywhere = me.everywhere.includes("model.manage");
    if (me.everywhere.length) teams = (await get("/organization")).teams;
  }
}
export async function openSetup(id, done) {
  if (!may("model.manage")) throw new Error("Ask someone who manages models.");
  await loadCatalog();
  const p = provider(id);
  if (!p) throw new Error("This provider is not available.");
  if (p.kind === "chatgpt" && !signedIn) await signIn(done);
  else setUp(p, done);
}
const seesUse = () => may("report.read") || may("app.ai"); // whoever sets the limits must see what they are for
export async function open(view) {
  tab = ["usage", "rules"].includes(view) ? view : "models";
  await loadCatalog();
  if (tab === "usage" && seesUse()) usage = await get("/ai/usage");
  else if (tab === "rules" && may("app.ai"))
    [policy, careful] = await Promise.all([get("/ai/policy"), get("/careful")]);
  else tab = "models";
  selected = models.find(m => m.id === selected?.id) || null;
  render();
}
