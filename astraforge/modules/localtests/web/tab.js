// SPDX-License-Identifier: AGPL-3.0-only
// Runs the tests of this project from a folder on this computer.
import {button, dialog, empty, field, get, h, icon, input, post, put, scroll, table, toast, when} from "/js/ui.js";

const WORD = {
    new: ["Not started", "tag"],
    running: ["Running", "tag tag-warning"],
    passed: ["Passed", "tag tag-success"],
    failed: ["Failed", "tag tag-danger"],
    stopped: ["Did not run", "tag tag-warning"],
  },
  TONE = {passed: "tag tag-success", failed: "tag tag-danger", skipped: "tag"};
let clock;

export async function tab({project, again}) {
  clearTimeout(clock);
  const {set, able, note} = await get(`/local-tests/${project.id}`);
  const choose = () => {
    const folder = input({value: set?.folder || "", placeholder: "C:\\work\\my-project"}),
      command = input({value: set?.command || "", placeholder: "Leave empty and AstraForge chooses one"}),
      image = input({value: set?.image || "", placeholder: "python:3.12"});
    dialog(
      "Tests on this computer",
      [
        field(
          "Folder of the project",
          folder,
          "The whole path. The tests run on a copy, so your files stay as they are. Files that usually hold keys, such as .env, are left out.",
        ),
        field("Command", command, "Words only. Signs such as & and > have no meaning here."),
        able === "linux"
          ? null
          : field("Container image", image, "It has to be on this computer already: docker pull python:3.12"),
      ],
      {
        label: "Save",
        submit: async () => {
          await put(`/local-tests/${project.id}`, {
            folder: folder.value,
            command: command.value === set?.command && folder.value !== set?.folder ? "" : command.value,
            image: image.value,
          });
          toast("Saved");
          await again();
        },
      },
    );
  };
  const run = async () => {
    await post(`/local-tests/${project.id}/run`);
    await again();
  };
  if (!set)
    return scroll(
      "Local tests",
      empty(
        "Run your tests here",
        able
          ? "They run on a copy of your folder, without a network and without your keys. The results stand here and beside the tickets that they name."
          : note,
        button("Choose the folder", choose, {kind: "primary"}),
      ),
    );
  const [word, tone] = WORD[set.state],
    cases = set.run_id ? (await get("/tests/" + set.run_id)).cases : [];
  if (set.state === "running") {
    const page = location.hash;
    clock = setTimeout(() => {
      if (location.hash === page) again();
    }, 2000);
  }
  return h(
    "div",
    {class: "view"},
    h(
      "div",
      {class: "toolbar"},
      h("span", {class: tone, role: "status"}, word),
      h("span", {class: "muted small truncate grow"}, `${set.command} in ${set.folder}`),
      button("Change", choose),
      button(set.state === "running" ? "Running" : "Run the tests", run, {
        kind: "primary",
        symbol: "play",
        disabled: set.state === "running" || !able,
      }),
    ),
    scroll(
      "Local tests",
      h(
        "div",
        {class: "stack"},
        able ? null : h("p", {class: "note"}, icon("info", true), h("span", {}, note)),
        cases.length
          ? table(
              ["Test", "Result", "Message"],
              cases.map(c =>
                h(
                  "tr",
                  {},
                  h("td", {class: "wrap"}, c.name, h("div", {class: "muted small"}, c.suite)),
                  h("td", {}, h("span", {class: TONE[c.result]}, c.result[0].toUpperCase() + c.result.slice(1))),
                  h("td", {class: "wrap small"}, c.message),
                ),
              ),
            )
          : null,
        set.text
          ? h(
              "section",
              {class: "pad"},
              h("h2", {}, "What the command said"),
              h("pre", {class: "file-text", tabindex: 0}, set.text),
            )
          : null,
        h(
          "p",
          {class: "muted small pad"},
          `${when(set.updated)}. These results say nothing about a commit, so a release never counts them.`,
        ),
      ),
    ),
  );
}
