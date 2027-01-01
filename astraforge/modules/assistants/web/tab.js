// SPDX-License-Identifier: AGPL-3.0-only
import {get, h, icon, may, place, put, select, toast} from "/js/ui.js";

const LEVELS = [
  ["off", "Nothing, this is off"],
  ["public", "Public data"],
  ["internal", "Internal data and below"],
  ["confidential", "Confidential data and below"],
  ["restricted", "Everything"],
];
export async function tab({again}) {
  const s = await get("/assistants"),
    code = text => h("pre", {class: "patch", tabindex: "0"}, text);
  const level = select(LEVELS, s.level, {
    class: "select select-auto",
    "aria-label": "What they may see",
    disabled: !may("app.ai"),
    onchange: async e => {
      try {
        await put("/assistants", {level: e.target.value});
        toast("Saved");
      } catch (error) {
        toast(error.message);
        again();
      }
    },
  });
  return h(
    "div",
    {class: "page-narrow"},
    h(
      "section",
      {class: "setting-group"},
      h("h2", {}, "Other AI assistants"),
      h(
        "p",
        {},
        "An assistant such as Claude, ChatGPT or the one in your editor can look things up here and prepare changes. It uses the Model Context Protocol.",
      ),
      h(
        "p",
        {class: "note"},
        icon("info", true),
        h(
          "span",
          {},
          "It sees only what you may see. It can never say yes: what it prepares waits for you on the first page.",
        ),
      ),
      h(
        "div",
        {class: "setting"},
        h(
          "div",
          {},
          h("h3", {}, "What they may see"),
          h(
            "p",
            {},
            "By the sensitivity of the application that the work belongs to. AstraForge does not know where such an assistant sends the data.",
          ),
        ),
        level,
      ),
    ),
    h(
      "section",
      {class: "setting-group"},
      h("h2", {}, "Connect one"),
      s.address
        ? [
            h(
              "p",
              {},
              "Give the assistant this address, and a token from Settings, Tokens. Choose only the rights that it needs.",
            ),
            code(`${s.address}\nAuthorization: Bearer YOUR-TOKEN`),
          ]
        : [
            h(
              "p",
              {},
              `On ${place()}, the assistant starts this command. Add it to the list of MCP servers of your assistant.`,
            ),
            code("python -m astraforge mcp"),
          ],
    ),
  );
}
