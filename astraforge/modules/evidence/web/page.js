// SPDX-License-Identifier: AGPL-3.0-only
// Evidence for auditors, and reviews of access.
import {
  button,
  dialog,
  empty,
  facts,
  get,
  h,
  head,
  icon,
  input,
  layout,
  may,
  post,
  scroll,
  table,
  tabs,
  teamHeader,
  toast,
  when,
} from "/js/ui.js";

const TABS = [
    ["releases", "Releases"],
    ["access", "Access reviews"],
    ["key", "Signing key"],
  ],
  RESULT = {
    done: "Released",
    failed: "Failed",
    asked: "Waiting",
    approved: "Approved",
    running: "Running",
    refused: "Refused",
    stopped: "Stopped",
  };
let tab = "releases";
async function download(id) {
  const reply = await fetch(`/api/evidence/${id}/export`, {
    method: "POST",
    headers: {"Content-Type": "application/json", ...teamHeader()},
    body: "{}",
  });
  if (!reply.ok) throw new Error((await reply.json()).error);
  const a = h("a", {href: URL.createObjectURL(await reply.blob()), download: "evidence.zip"});
  a.click();
  URL.revokeObjectURL(a.href);
  toast("Evidence saved");
}
async function release(id) {
  const e = await get("/evidence/" + id),
    r = e.release;
  const part = (title, rows, line) =>
    h(
      "section",
      {class: "stack stack-tight"},
      h("h2", {}, `${title} (${rows.length})`),
      rows.length
        ? h(
            "ul",
            {},
            rows.map(x => h("li", {}, line(x))),
          )
        : h("p", {class: "muted"}, "None recorded."),
    );
  layout({
    main: [
      head(
        e.about.title,
        `Commit ${r.commit.slice(0, 7)}`,
        [
          button("Back", () => {
            location.hash = "evidence";
          }),
          button("Export", () => download(id), {kind: "primary", symbol: "download"}),
        ],
        {plain: true},
      ),
      scroll(
        "Evidence",
        h(
          "div",
          {class: "page-narrow stack"},
          h("p", {class: "note"}, icon("info", true), h("span", {}, e.note)),
          table(
            ["Theme", "Evidence", "See also"],
            e.controls.map(c =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {class: "wrap"},
                  h("strong", {}, `${c.id} ${c.title}`),
                  h("div", {class: "muted small"}, c.shows),
                ),
                h(
                  "td",
                  {},
                  h(
                    "span",
                    {class: c.found ? "tag tag-success" : "tag tag-warning"},
                    icon(c.found ? "check" : "info", true),
                    c.found ? "Found" : "Missing",
                  ),
                ),
                h("td", {class: "small wrap"}, c.see.join(", ")),
              ),
            ),
          ),
          facts([
            ["Repository", r.repository],
            ["Result", RESULT[r.result]],
            ["Asked by", r.asked_by],
            ["Approved by", r.approvals.map(a => a.name).join(", ") || "Nobody"],
            ["Finished", r.finished || "Not yet"],
            ...(r.emergency
              ? [
                  ["Emergency", r.reason],
                  ["Review", r.review || "Missing"],
                ]
              : []),
          ]),
          part("Tickets", e.tickets, t => `${t.ticket} ${t.title}${t.done ? "" : " (not done)"}`),
          part("Reviews", e.reviews, x => `${x.title}: ${x.state}${x.decided_name ? " by " + x.decided_name : ""}`),
          part("Tests", e.tests, t => `${t.name}: ${t.passed} passed, ${t.failed} failed`),
          part("Scans", e.scans, s => `${s.checks}: ${s.findings} findings`),
          part("Exceptions", e.exceptions, x => `${x.title}, until ${x.until}: ${x.state}`),
          h(
            "p",
            {class: "muted"},
            `${e.history} events belong to this record. The export holds them with their seals.`,
          ),
        ),
      ),
    ],
  });
}
async function startReview() {
  const teams = (await get("/organization")).teams;
  if (!teams.length)
    return dialog("Review access", h("p", {}, "There are no teams yet. Access reviews are for the server edition."));
  dialog(
    "Review access",
    h(
      "div",
      {class: "stack stack-tight"},
      teams.map(t =>
        button(t.name, async () => {
          await post(`/teams/${t.id}/access-reviews`);
          document.querySelector("dialog[open]")?.close();
          await render();
        }),
      ),
    ),
  );
}
function decide(review) {
  const rows = review.decisions.map(d => ({
    ...d,
    keep: h(
      "select",
      {class: "select", "aria-label": `Decision about ${d.name}`},
      h("option", {value: ""}, "Decide"),
      h("option", {value: "yes"}, "Keep"),
      h("option", {value: "no"}, "Remove"),
    ),
    note: input({"aria-label": `Note about ${d.name}`}),
  }));
  dialog(
    review.name,
    table(
      ["Person", "Role", "Last active", "Decision", "Note"],
      rows.map(r =>
        h(
          "tr",
          {},
          h("td", {}, r.name),
          h("td", {}, r.role_name),
          h("td", {class: "muted"}, r.last_active ? r.last_active.slice(0, 10) : "Never"),
          h("td", {}, r.keep),
          h("td", {}, r.note),
        ),
      ),
    ),
    {
      wide: true,
      label: "Finish review",
      submit: async () => {
        const done = await post(`/access-reviews/${review.id}/finish`, {
          decisions: rows.map(r => ({
            person: r.person,
            role: r.role,
            keep: r.keep.value ? r.keep.value === "yes" : null,
            note: r.note.value,
          })),
        });
        toast(`${done.removed} removed`);
        await render();
      },
    },
  );
}
async function render() {
  const {releases, reviews, key, note} = await get("/evidence"),
    views = {
      releases: () =>
        releases.length
          ? table(
              ["Release", "Environment", "Repository", "Result", "Asked"],
              releases.map(r =>
                h(
                  "tr",
                  {},
                  h(
                    "td",
                    {},
                    h("a", {href: "#evidence/release/" + r.id}, r.version),
                    r.emergency
                      ? h("span", {class: "tag tag-danger"}, r.reviewed_name ? "Emergency" : "Emergency, not reviewed")
                      : null,
                  ),
                  h("td", {}, r.place || "Removed"),
                  h("td", {}, r.repo),
                  h("td", {}, RESULT[r.state]),
                  h("td", {class: "muted"}, when(r.created)),
                ),
              ),
            )
          : empty(
              "No releases yet",
              "When something is released, its full record appears here: tickets, reviews, tests, scans and approvals.",
            ),
      access: () =>
        h(
          "div",
          {},
          may("access.review")
            ? h(
                "div",
                {class: "toolbar"},
                h("span", {class: "grow"}),
                button("Review access", startReview, {kind: "primary"}),
              )
            : null,
          reviews.length
            ? table(
                ["Review", "Started by", "Started", "Result", "Action"],
                reviews.map(r =>
                  h(
                    "tr",
                    {},
                    h("td", {}, r.name),
                    h("td", {}, r.person),
                    h("td", {class: "muted"}, r.created.slice(0, 10)),
                    h(
                      "td",
                      {},
                      r.finished
                        ? `${r.decisions.filter(d => d.keep === false).length} of ${r.decisions.length} removed`
                        : "Not finished",
                    ),
                    h(
                      "td",
                      {},
                      r.finished
                        ? button("Show", () =>
                            dialog(
                              r.name,
                              table(
                                ["Person", "Role", "Decision", "Note"],
                                r.decisions.map(d =>
                                  h(
                                    "tr",
                                    {},
                                    h("td", {}, d.name),
                                    h("td", {}, d.role_name),
                                    h("td", {}, d.keep ? "Keep" : "Remove"),
                                    h("td", {class: "wrap"}, d.note),
                                  ),
                                ),
                              ),
                            ),
                          )
                        : may("team.manage")
                          ? button("Decide", () => decide(r), {kind: "primary"})
                          : null,
                    ),
                  ),
                ),
              )
            : empty("No access reviews yet", "Go through the members of a team, and keep or remove each role."),
        ),
      key: () =>
        h(
          "div",
          {class: "page-narrow stack"},
          h(
            "p",
            {},
            key
              ? "This server signs every evidence package. Give this public key to your auditor, so that they can check the signature without AstraForge."
              : "The personal edition has no public signing key. Its packages have a check file, which shows that the files belong together, but not who made them.",
          ),
          key ? h("pre", {class: "mono small pad", tabindex: "0"}, key) : null,
          h("p", {class: "muted small"}, note),
        ),
    };
  layout({
    main: [
      head("Evidence", "", [], {plain: true}),
      tabs("Evidence", TABS, tab, id => {
        location.hash = "evidence/" + id;
      }),
      scroll("Evidence", views[tab]()),
    ],
  });
}
export async function open(view, id) {
  if (view === "release" && id) return release(id);
  tab = TABS.some(t => t[0] === view) ? view : "releases";
  await render();
}
