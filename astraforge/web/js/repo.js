// SPDX-License-Identifier: AGPL-3.0-only
// The repository chosen in Workbench, Cops and Deploy is shared.
import {get, h, input, may, post, recall, remember, select} from "./ui.js";

const LIST = {github: "repos", gitlab: "projects", "azure-devops": "all_repos"}; // how each service lists its repositories
export let chosen = recall("repo", {connection: "", repo: "", branch: ""});
export function choose(next) {
  chosen = {...chosen, ...next};
  remember("repo", chosen);
}
export const ready = () => !!(chosen.connection && chosen.repo && chosen.branch);
export const where = () => ({connection: chosen.connection, repo: chosen.repo, branch: chosen.branch});

let known = {};
/** Returns the form for the left column, or null when there is no connection with code. */
export async function repoForm(changed) {
  const connections = !may("connection.read") ? [] : (await get("/connections")).filter(c => LIST[c.connector]);
  if (!connections.length) return null;
  if (!connections.some(c => c.id === chosen.connection)) choose({connection: connections[0].id, repo: "", branch: ""});
  if (!known[chosen.connection])
    known[chosen.connection] = !may("connection.use")
      ? []
      : await post(`/connections/${chosen.connection}/read`, {
          operation: LIST[connections.find(c => c.id === chosen.connection).connector],
        })
          .then(rows => rows.map(r => r.title))
          .catch(() => []);
  const account = select(
    connections.map(c => [c.id, c.name]),
    chosen.connection,
    {
      "aria-label": "Code connection",
      onchange: e => {
        choose({connection: e.target.value, repo: "", branch: ""});
        changed();
      },
    },
  );
  const repo = input({
    value: chosen.repo,
    placeholder: "owner/repository",
    list: "repos",
    "aria-label": "Repository",
    onchange: async e => {
      const name = e.target.value.trim();
      if (!name) return;
      try {
        const info = await post("/code/branches", {connection: chosen.connection, repo: name});
        choose({repo: name, branch: info.default});
        changed();
      } catch (error) {
        const {toast} = await import("./ui.js");
        toast(error.message);
      }
    },
  });
  return h(
    "div",
    {class: "list-form"},
    connections.length > 1 ? account : null,
    repo,
    h(
      "datalist",
      {id: "repos"},
      known[chosen.connection].map(r => h("option", {value: r})),
    ),
  );
}
export async function branchSelect(changed, value = chosen.branch, label = "Branch") {
  const info = await post("/code/branches", {connection: chosen.connection, repo: chosen.repo});
  if (value === chosen.branch && !info.branches.includes(value)) {
    choose({branch: info.default});
    value = info.default;
  }
  return {
    info,
    node: h(
      "select",
      {class: "pick", "aria-label": label, onchange: e => changed(e.target.value)},
      info.branches.map(b => h("option", {value: b, selected: b === value}, b)),
    ),
  };
}
