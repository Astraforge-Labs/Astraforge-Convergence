// SPDX-License-Identifier: AGPL-3.0-only
// Runs the extension with a stand-in for VS Code.
"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  Module = require("node:module");
const commands = {},
  said = [],
  stored = new Map([["astraforge.token", "t"]]),
  marksSet = [],
  lists = {},
  files = {config: '[remote "origin"]\n url = https://github.com/o/r.git\n', HEAD: "ref: refs/heads/fix\n"};
const vscode = {
  EventEmitter: class {
    event = () => {};
    fire() {}
  },
  TreeItem: class {
    constructor(label) {
      this.label = label;
    }
  },
  Diagnostic: class {
    constructor(range, message, severity) {
      Object.assign(this, {range, message, severity});
    }
  },
  Range: class {
    constructor(...a) {
      this.a = a;
    }
  },
  DiagnosticSeverity: {Error: 0, Warning: 1},
  StatusBarAlignment: {Left: 1},
  ConfigurationTarget: {Global: 1},
  ProgressLocation: {Notification: 1},
  Uri: {joinPath: (base, ...p) => [base, ...p].join("/"), parse: x => x},
  languages: {
    createDiagnosticCollection: () => ({
      clear: () => {
        marksSet.length = 0;
      },
      set: (uri, list) => marksSet.push([uri, list]),
      dispose() {},
    }),
  },
  window: {
    createStatusBarItem: () => ({show() {}, hide() {}, dispose() {}}),
    registerTreeDataProvider: (id, p) => {
      lists[id] = p;
      return {dispose() {}};
    },
    showErrorMessage: m => said.push(m),
    showInformationMessage: m => said.push(m),
    showWarningMessage: m => said.push(m),
  },
  commands: {
    registerCommand: (id, f) => {
      commands[id] = f;
      return {dispose() {}};
    },
    executeCommand() {},
  },
  workspace: {
    workspaceFolders: [{uri: "/w"}],
    getConfiguration: () => ({get: () => "https://a.example.com"}),
    fs: {readFile: async uri => Buffer.from(files[uri.split("/").pop()])},
  },
};
const load = Module._load;
Module._load = (name, ...rest) => (name === "vscode" ? vscode : load(name, ...rest));

test("issues appear in the code and tickets in the list", async () => {
  let status = 200;
  globalThis.fetch = async url => ({
    ok: status < 400,
    status,
    json: async () =>
      status >= 400
        ? {error: "Sign in again."}
        : url.includes("/issues")
          ? {issues: [{id: "i", path: "src/a.py", line: 2, title: "SQL", advice: "Use ?", severity: 4, rule: "x"}]}
          : url.endsWith("/home")
            ? {cards: [{id: "mine", items: [{text: "#1 Fix", to: "x"}]}]}
            : url.endsWith("/scans")
              ? [
                  {id: "2", repo: "o/r", branch: "fix", checks: "1"},
                  {id: "1", repo: "o/r", branch: "main", checks: "1"},
                ]
              : {complete: true, totals: {fixed: 1}},
  });
  const context = {
    subscriptions: [],
    secrets: {
      get: async k => stored.get(k),
      store: async (k, v) => stored.set(k, v),
      delete: async k => stored.delete(k),
    },
  };
  await require("../extension.js").activate(context);
  assert.equal(marksSet[0][0], "/w/src/a.py");
  assert.deepEqual([marksSet[0][1][0].range.a[0], marksSet[0][1][0].severity], [1, 0]);
  assert.equal(lists["astraforge.tickets"].getTreeItem(lists["astraforge.tickets"].getChildren()[0]).label, "#1 Fix");
  await commands["astraforge.checkFix"]();
  assert.match(said.at(-1), /1 fixed/);
  status = 401;
  await commands["astraforge.refresh"]();
  assert.equal(stored.size, 0);
  await commands["astraforge.checkFix"]();
  assert.match(said.at(-1), /Sign in first/);
  context.subscriptions.forEach(s => s.dispose());
});
