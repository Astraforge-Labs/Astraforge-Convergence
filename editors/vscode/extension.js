// SPDX-License-Identifier: AGPL-3.0-only
"use strict";
const vscode = require("vscode");
const {address, branch, Client, marks, origin, repository, signIn} = require("./lib.js");

const TOKEN = "astraforge.token",
  LEVEL = ["", "Low", "Medium", "High", "Critical"];

class List {
  constructor(line) {
    this.line = line;
    this.rows = [];
    this.event = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.event.event;
  }
  set(rows) {
    this.rows = rows;
    this.event.fire();
  }
  getChildren(item) {
    return item ? [] : this.rows;
  }
  getTreeItem(row) {
    return this.line(row);
  }
}
function item(text, note, tip, command) {
  const made = new vscode.TreeItem(text);
  made.description = note;
  made.tooltip = tip;
  made.command = command;
  return made;
}

function activate(context) {
  const seen = vscode.languages.createDiagnosticCollection("astraforge"),
    bar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 10);
  const server = () => vscode.workspace.getConfiguration("astraforge").get("server");
  const page = place => ({command: "astraforge.open", title: "Open", arguments: [place]});
  const tickets = new List(r => item(r.text, r.due || r.note, r.note, page(r.to))),
    issues = new List(r =>
      item(
        r.title,
        `${LEVEL[r.severity]}, ${r.path}${r.line ? ":" + r.line : ""}`,
        r.advice,
        page(`cops/issues/${r.id}`),
      ),
    );
  bar.command = "astraforge.checkFix";
  const say = error => vscode.window.showErrorMessage(`AstraForge: ${error.message}`);

  async function client() {
    const token = await context.secrets.get(TOKEN);
    return token && server() ? new Client(server(), token) : null;
  }
  async function text(folder, name) {
    try {
      return Buffer.from(await vscode.workspace.fs.readFile(vscode.Uri.joinPath(folder.uri, ".git", name))).toString(
        "utf8",
      );
    } catch {
      return "";
    }
  }
  async function where() {
    for (const folder of vscode.workspace.workspaceFolders || []) {
      const repo = repository(origin(await text(folder, "config")));
      if (repo) return {folder, repo, branch: branch(await text(folder, "HEAD"))};
    }
    return null;
  }
  async function refresh(quiet) {
    const api = await client(),
      at = await where();
    vscode.commands.executeCommand("setContext", "astraforge.signedIn", !!api);
    seen.clear();
    if (!api) {
      tickets.set([]);
      issues.set([]);
      bar.hide();
      return;
    }
    try {
      const [mine, found] = await Promise.all([api.tickets(), at ? api.issues(at.repo) : []]);
      tickets.set(mine);
      issues.set(found);
      for (const [path, list] of Object.entries(marks(found))) {
        seen.set(
          vscode.Uri.joinPath(at.folder.uri, ...path.split("/")),
          list.map(m => {
            const d = new vscode.Diagnostic(
              new vscode.Range(m.line, 0, m.line, 1000),
              `${m.text}\n${m.advice}`,
              m.severity >= 3 ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning,
            );
            d.source = "AstraForge";
            d.code = {value: m.rule, target: vscode.Uri.parse(`${address(server())}/#cops/issues/${m.id}`)};
            return d;
          }),
        );
      }
      bar.text = `$(shield) ${found.length}`;
      bar.tooltip = `AstraForge: ${found.length} open issues in ${at?.repo || "this folder"}. Select to check your fix.`;
      bar.show();
    } catch (error) {
      if (error.status === 401) {
        await context.secrets.delete(TOKEN);
        vscode.commands.executeCommand("setContext", "astraforge.signedIn", false);
      }
      if (!quiet) say(error);
    }
  }
  const command = (name, work) =>
    context.subscriptions.push(
      vscode.commands.registerCommand(`astraforge.${name}`, (...args) => work(...args).catch(say)),
    );

  command("signIn", async () => {
    const given = await vscode.window.showInputBox({
      title: "AstraForge",
      prompt: "The address of your AstraForge server",
      value: server() || "https://",
      ignoreFocusOut: true,
    });
    if (!given) return;
    const base = address(given);
    await vscode.workspace.getConfiguration("astraforge").update("server", base, vscode.ConfigurationTarget.Global);
    await vscode.window.withProgress(
      {
        location: vscode.ProgressLocation.Notification,
        title: "Waiting for your confirmation in the browser",
        cancellable: true,
      },
      async (progress, stop) => {
        const token = await signIn(
          base,
          async (code, uri) => {
            progress.report({message: `Code: ${code}`});
            await vscode.env.clipboard.writeText(code);
            if (
              await vscode.window.showInformationMessage(
                `Your code is ${code}. It is copied. Enter it in AstraForge.`,
                "Open AstraForge",
              )
            )
              await vscode.env.openExternal(vscode.Uri.parse(uri));
          },
          {cancelled: () => stop.isCancellationRequested},
        );
        await context.secrets.store(TOKEN, token);
      },
    );
    await refresh();
  });
  command("signOut", async () => {
    await context.secrets.delete(TOKEN);
    await refresh(true);
    vscode.window.showInformationMessage(
      "Signed out here. Revoke the token in AstraForge under Settings, Tokens, to end it on the server too.",
    );
  });
  command("refresh", async () => refresh());
  command("open", async place => {
    await vscode.env.openExternal(vscode.Uri.parse(`${address(server())}/#${place || "home"}`));
  });
  command("checkFix", async () => {
    const api = await client(),
      at = await where();
    if (!api) throw new Error("Sign in first.");
    if (!at?.branch) throw new Error("Open a folder with a Git repository and a branch.");
    const result = await api.checkFix(at.repo, at.branch);
    (result.good ? vscode.window.showInformationMessage : vscode.window.showWarningMessage)(result.text);
  });
  const timer = setInterval(() => refresh(true), 5 * 60 * 1000);
  context.subscriptions.push(
    seen,
    bar,
    {dispose: () => clearInterval(timer)},
    vscode.window.registerTreeDataProvider("astraforge.tickets", tickets),
    vscode.window.registerTreeDataProvider("astraforge.issues", issues),
  );
  return refresh(true);
}
module.exports = {activate, deactivate() {}};
