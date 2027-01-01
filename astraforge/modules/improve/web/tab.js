// SPDX-License-Identifier: AGPL-3.0-only
// The optional way from feedback to a reviewed change. Every step waits for a person.
import {
  area,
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
  post,
  put,
  select,
  table,
  toast,
} from "/js/ui.js";

const STATE = {
  draft: ["Draft", "tag"],
  approved: ["Approved, not built", "tag tag-warning"],
  built: ["Built, not reviewed", "tag tag-warning"],
  ready: ["Accepted by two people", "tag tag-success"],
  stopped: ["Declined", "tag tag-danger"],
};
const save = (name, text) => {
  const link = h("a", {href: URL.createObjectURL(new Blob([text])), download: name});
  link.click();
  URL.revokeObjectURL(link.href);
};
const diff = text =>
  h(
    "pre",
    {class: "patch", tabindex: "0", "aria-label": "Change"},
    text
      .split("\n")
      .map(line =>
        h(
          "span",
          {
            class:
              line.startsWith("+") && !line.startsWith("+++")
                ? "patch-add"
                : line.startsWith("-") && !line.startsWith("---")
                  ? "patch-del"
                  : "",
          },
          line + "\n",
        ),
      ),
  );
function limit(page, again) {
  const tokens = input({type: "number", min: "0", value: String(page.limit)});
  dialog("Limit for a month", [field("Tokens", tokens, "Sorting, drafts and changes stop at this number.")], {
    submit: async () => {
      await put("/improve/limit", {tokens: tokens.value});
      await again();
    },
  });
}
function schedule(page, models, again) {
  const now = page.schedule,
    on = s => !!now.steps?.includes(s),
    box = s => h("input", {type: "checkbox", checked: on(s)}),
    sort = box("sort"),
    draft = box("draft"),
    ideas = box("ideas"),
    model = select(
      models.map(m => [m.id, m.name]),
      now.model || models[0]?.id,
    );
  const row = (b, title, text) =>
    h("label", {class: "check-row"}, b, h("span", {}, title, h("small", {class: "muted"}, " " + text)));
  dialog(
    "On a schedule",
    models.length
      ? [
          field("Model", model),
          row(sort, "Sort new feedback.", "Every day."),
          row(draft, "Draft one specification.", "Every day, for the wish with the most votes, from three votes on."),
          row(
            ideas,
            "Collect attack ideas for the security lab.",
            "Every week. The model sees only the list of routes.",
          ),
          h(
            "p",
            {class: "note"},
            icon("info", true),
            h(
              "span",
              {},
              "The schedule uses your right to this model and the monthly limit. It cannot approve, build or review anything.",
            ),
          ),
        ]
      : h("p", {}, "Add a model first."),
    models.length
      ? {
          submit: async () => {
            await put("/improve/schedule", {
              model: model.value,
              sort: sort.checked,
              draft: draft.checked,
              ideas: ideas.checked,
            });
            toast(sort.checked || draft.checked || ideas.checked ? "The schedule is on" : "The schedule is off");
            await again();
          },
        }
      : {},
  );
}
function edit(item, again) {
  const title = input({value: item.title, maxlength: 200}),
    spec = area({rows: 14, value: item.spec, maxlength: 10000});
  dialog(
    "Specification",
    [
      item.written === "model"
        ? h(
            "p",
            {class: "note note-warning"},
            icon("info", true),
            h(
              "span",
              {},
              "An AI model wrote this from feedback that anyone can send. Look for sentences that do not belong to a specification.",
            ),
          )
        : null,
      field("Title", title),
      field("What should change, and how to test it", spec, "A new text takes back the approval."),
    ],
    {
      wide: true,
      submit: async () => {
        await put("/improve/" + item.id, {title: title.value, spec: spec.value});
        await again();
      },
    },
  );
}
function approve(item, files, again) {
  const picks = files.map(f => [f, h("input", {type: "checkbox", checked: item.files.includes(f)})]),
    find = input({type: "search", placeholder: "Find a file", "aria-label": "Find a file"});
  const rows = picks.map(([f, box]) => h("label", {class: "check-row"}, box, h("span", {class: "mono"}, f)));
  find.addEventListener("input", () =>
    rows.forEach((row, i) => {
      row.hidden = !files[i].includes(find.value.trim());
    }),
  );
  dialog(
    "Approve this specification",
    [
      h("pre", {class: "patch", tabindex: "0", "aria-label": "Specification"}, item.spec),
      h(
        "p",
        {},
        "A model will see exactly this text and the files that you choose. Files that hold security checks are not on the list.",
      ),
      find,
      h("fieldset", {class: "check-list file-picks"}, h("legend", {}, "Files that may change"), rows),
    ],
    {
      wide: true,
      label: "Approve",
      submit: async () => {
        await post(`/improve/${item.id}/approve`, {
          seen: item.seen,
          files: picks.filter(p => p[1].checked).map(p => p[0]),
        });
        await again();
      },
    },
  );
}
async function build(item, again) {
  const models = await get("/models"),
    model = select(models.map(m => [m.id, m.name]));
  dialog(
    "Build the change",
    models.length
      ? [
          field("Model", model),
          h(
            "p",
            {class: "muted small"},
            `${item.files.length} ${item.files.length === 1 ? "file goes" : "files go"} to this model, one after the other.`,
          ),
        ]
      : h("p", {}, "Add a model first."),
    models.length
      ? {
          label: "Build",
          busy: "Building",
          submit: async () => {
            await post(`/improve/${item.id}/build`, {model: model.value});
            await again();
          },
        }
      : {},
  );
}
function tested(item, again) {
  const file = h("input", {type: "file", class: "input", accept: ".json"});
  dialog(
    "Add the test result",
    [
      h("p", {}, "On a Linux computer that holds no keys and no other work, run this in the source folder:"),
      h("code", {class: "block"}, "python -m astraforge improve change.json result.json"),
      field("result.json", file),
    ],
    {
      label: "Add",
      submit: async () => {
        if (!file.files[0]) throw new Error("Choose the result file.");
        await post(`/improve/${item.id}/tested`, {text: await file.files[0].text()});
        await again();
      },
    },
  );
}
function review(item, again) {
  const vote = yes => async () => {
    const {state} = await post(`/improve/${item.id}/review`, {seen: item.change, yes});
    box.close();
    toast(
      state === "ready" ? "Two people accepted it" : yes ? "Accepted. One more person has to look at it" : "Declined",
    );
    await again();
  };
  const box = dialog(
    "Review the change",
    [
      diff(item.diff),
      item.result
        ? h("p", {}, item.result.passed ? `${item.result.tests} tests passed.` : "The tests failed.")
        : h("p", {}, "It was not tested yet."),
      item.result?.passed
        ? h(
            "div",
            {class: "btn-row"},
            button("Accept", vote(true), {kind: "primary"}),
            button("Decline", vote(false), {kind: "danger"}),
          )
        : null,
    ],
    {wide: true},
  );
}
export async function tab({again}) {
  const page = await get("/improve"),
    models = await get("/models"),
    chosen = new Map(page.feedback.map(f => [f.id, h("input", {type: "checkbox", "aria-label": f.title})]));
  const model = select([["", "Write it myself"], ...models.map(m => [m.id, "Draft with " + m.name])], "", {
    "aria-label": "How to start",
  });
  const sort = () => {
    const pick = select(models.map(m => [m.id, m.name]));
    dialog(
      "Sort new feedback",
      models.length
        ? [
            field("Model", pick),
            h(
              "p",
              {class: "muted small"},
              "The model may only choose an area, a size and an entry with the same wish.",
            ),
          ]
        : h("p", {}, "Add a model first."),
      models.length
        ? {
            label: "Sort",
            submit: async () => {
              const {sorted} = await post("/improve/sort", {model: pick.value});
              toast(`${sorted} sorted`);
              await again();
            },
          }
        : {},
    );
  };
  return h(
    "div",
    {class: "stack"},
    h(
      "div",
      {class: "filter-bar"},
      h(
        "p",
        {class: "muted grow"},
        `${page.spent.toLocaleString()} of ${page.limit.toLocaleString()} tokens used this month. Nothing here can publish a change.${page.schedule.steps ? ` The schedule belongs to ${page.schedule.owner_name}.` : ""}${page.last ? ` Last run ${page.last}.` : ""}`,
      ),
      button("Change the limit", () => limit(page, again)),
      button("On a schedule", () => schedule(page, models, again)),
      page.ideas
        ? button("Get the lab ideas", async () =>
            save("ideas.json", JSON.stringify((await get("/lab-ideas")).ideas, null, 1)),
          )
        : null,
      button("Sort feedback", sort),
    ),
    page.items.length
      ? table(
          ["Improvement", "State", "Reviews", "Next"],
          page.items.map(i =>
            h(
              "tr",
              {},
              h("td", {class: "wrap"}, i.title),
              h(
                "td",
                {},
                h("span", {class: STATE[i.state][1]}, STATE[i.state][0]),
                i.result && !i.result.passed ? h("span", {class: "tag tag-danger"}, "Tests failed") : null,
              ),
              h("td", {}, i.reviews.map(r => `${r.name}: ${r.yes ? "yes" : "no"}`).join(", ") || "None"),
              h(
                "td",
                {},
                h(
                  "div",
                  {class: "btn-row"},
                  i.state === "draft"
                    ? [
                        button("Read and change", () => edit(i, again)),
                        i.spec ? button("Approve", () => approve(i, page.files, again)) : null,
                      ]
                    : null,
                  i.state === "approved" ? button("Build", () => build(i, again)) : null,
                  i.diff && i.state !== "ready"
                    ? [
                        button("Get the test file", async () =>
                          save("change.json", JSON.stringify(await get(`/improve/${i.id}/package`))),
                        ),
                        button("Add the result", () => tested(i, again)),
                      ]
                    : null,
                  i.diff ? button("Review", () => review(i, again)) : null,
                  i.state === "ready"
                    ? button(
                        "Get the patch",
                        async () => {
                          const p = await get(`/improve/${i.id}/patch`);
                          save(p.name, p.text);
                        },
                        {kind: "primary"},
                      )
                    : null,
                  i.state !== "draft" ? button("Change the text", () => edit(i, again)) : null,
                  button("Remove", () =>
                    confirmDialog("Remove this improvement?", "The feedback stays.", "Remove", async () => {
                      await del("/improve/" + i.id);
                      await again();
                    }),
                  ),
                ),
              ),
            ),
          ),
        )
      : null,
    h(
      "section",
      {},
      h("h2", {class: "pad"}, "New feedback"),
      page.feedback.length
        ? [
            table(
              ["Choose", "Title", "Votes", "Area", "Size"],
              page.feedback.map(f =>
                h(
                  "tr",
                  {},
                  h("td", {}, chosen.get(f.id)),
                  h(
                    "td",
                    {class: "wrap"},
                    f.title,
                    f.same_as
                      ? h(
                          "div",
                          {class: "muted small"},
                          "Same wish as " + (page.feedback.find(x => x.id === f.same_as)?.title || "an older entry"),
                        )
                      : null,
                  ),
                  h("td", {class: "num"}, f.votes),
                  h("td", {}, f.area || "Not sorted"),
                  h("td", {}, f.size),
                ),
              ),
            ),
            h(
              "div",
              {class: "btn-row pad"},
              model,
              button(
                "Start a specification",
                async () => {
                  await post("/improve", {
                    feedback: [...chosen].filter(([, b]) => b.checked).map(([id]) => id),
                    model: model.value,
                  });
                  await again();
                },
                {kind: "primary"},
              ),
            ),
          ]
        : empty("No new feedback", "New entries from Settings, Feedback, show up here."),
    ),
  );
}
