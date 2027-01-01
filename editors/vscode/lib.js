// SPDX-License-Identifier: AGPL-3.0-only
// Everything that does not need VS Code, so that it can be tested alone.
"use strict";

const SCOPES = "app.use work.read scan.read";

/** Only an https address, or this computer. A token never goes anywhere else. */
function address(text) {
  let url;
  try {
    url = new URL(String(text || "").trim());
  } catch {
    throw new Error("Enter the address of your AstraForge server first.");
  }
  const own = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (url.username || url.password || !(url.protocol === "https:" || (own && url.protocol === "http:")))
    throw new Error("Use the https:// address of your AstraForge server.");
  return url.origin;
}

/** owner/name from the address of a Git remote, as AstraForge writes it. */
function repository(remote) {
  const text = String(remote || "")
    .trim()
    .replace(/\.git$/, "")
    .replace(/\/$/, "");
  const azure =
    text.match(/^https:\/\/(?:[^@/]+@)?dev\.azure\.com\/[^/]+\/([^/]+)\/_git\/([^/]+)$/) ||
    text.match(/^git@ssh\.dev\.azure\.com:v3\/[^/]+\/([^/]+)\/([^/]+)$/);
  if (azure) return `${decodeURIComponent(azure[1])}/${decodeURIComponent(azure[2])}`;
  const other =
    text.match(/^(?:https?|ssh):\/\/(?:[^@/]+@)?[^/]+\/(.+\/.+)$/) || text.match(/^[^@/]+@[^:/]+:(.+\/.+)$/);
  return other ? other[1] : "";
}
/** The address of `origin` in a .git/config file. */
function origin(config) {
  const part = String(config)
    .split(/^\s*\[/m)
    .find(s => s.startsWith('remote "origin"]'));
  return part?.match(/^\s*url\s*=\s*(.+)$/m)?.[1].trim() || "";
}
const branch = head =>
  String(head)
    .match(/^ref: refs\/heads\/(.+)$/m)?.[1]
    .trim() || "";

class Client {
  constructor(server, token, send = fetch) {
    this.server = address(server);
    this.token = token;
    this.send = send;
  }

  async call(method, path, body) {
    const reply = await this.send(`${this.server}/api/v1/${path}`, {
      method,
      redirect: "error",
      headers: {Authorization: `Bearer ${this.token}`, "Content-Type": "application/json"},
      body: body && JSON.stringify(body),
    });
    const value = await reply.json().catch(() => ({}));
    if (!reply.ok)
      throw Object.assign(new Error(value.error || `The server answered ${reply.status}.`), {status: reply.status});
    return value;
  }
  issues(repo) {
    return this.call("GET", `issues?repo=${encodeURIComponent(repo)}`).then(r => r.issues);
  }
  async tickets() {
    return (await this.call("GET", "home")).cards.find(c => c.id === "mine")?.items || [];
  }

  /** Compares the newest scan of the main branch with the newest scan of this branch, made with the same checks. */
  async checkFix(repo, mine) {
    const scans = (await this.call("GET", "scans")).filter(s => s.repo.toLowerCase() === repo.toLowerCase()),
      after = scans.find(s => s.branch === mine);
    if (!after)
      return {text: `There is no scan of ${mine} yet. Scan it in AstraForge or in your pipeline.`, good: false};
    const before =
      scans.find(s => ["main", "master", "trunk"].includes(s.branch) && s.checks === after.checks) ||
      scans.find(s => s.branch !== mine && s.checks === after.checks);
    if (!before || before.id === after.id)
      return {text: "There is no scan of another branch with the same checks.", good: false};
    return verdict(await this.call("POST", "scans/compare", {before: before.id, after: after.id}), before, after);
  }
}

/** What a comparison says, in one sentence. Without a complete comparison nothing counts as fixed. */
function verdict(result, before, after) {
  const t = result.totals || {},
    where = `${after.branch} compared with ${before.branch}`;
  if (!result.complete)
    return {
      text: `Not certain: ${(result.reasons || []).slice(0, 2).join(" ") || "the scans cannot be compared."}`,
      good: false,
      where,
    };
  const parts = [`${t.fixed || 0} fixed`, `${t.open || 0} still open`, `${t.new || 0} new`];
  if (t.suppressed) parts.push(`${t.suppressed} only hidden`);
  return {text: `${where}: ${parts.join(", ")}.`, good: t.fixed > 0 && !t.new && !t.suppressed, where};
}

/** Device sign-in: the person confirms a code in the browser, so no password is typed into the editor. */
async function signIn(
  server,
  show,
  {send = fetch, wait = ms => new Promise(r => setTimeout(r, ms)), cancelled = () => false, now = Date.now} = {},
) {
  const base = address(server),
    form = values => ({
      method: "POST",
      redirect: "error",
      headers: {"Content-Type": "application/x-www-form-urlencoded"},
      body: new URLSearchParams(values).toString(),
    });
  const started = await (
    await send(`${base}/oauth/device`, form({client_name: "Visual Studio Code", scope: SCOPES}))
  ).json();
  if (!started.device_code || !String(started.verification_uri).startsWith(base + "/"))
    throw new Error("This server did not start the sign-in.");
  await show(started.user_code, started.verification_uri);
  let pause = started.interval || 5;
  const end = now() + started.expires_in * 1000;
  while (now() < end && !cancelled()) {
    await wait(pause * 1000);
    const reply = await (
      await send(
        `${base}/oauth/token`,
        form({grant_type: "urn:ietf:params:oauth:grant-type:device_code", device_code: started.device_code}),
      )
    ).json();
    if (reply.access_token) return reply.access_token;
    if (reply.error === "slow_down") pause += 5;
    else if (reply.error !== "authorization_pending") break;
  }
  throw new Error("The code was not confirmed. Try again.");
}

/** Marks for the editor: {path: [{line, text, severity}]}. Paths that leave the folder are dropped. */
function marks(issues) {
  const found = {};
  for (const i of issues) {
    const path = String(i.path || "").replaceAll("\\", "/");
    if (!path || path.startsWith("/") || /^[a-z]:/i.test(path) || path.split("/").includes("..")) continue;
    (found[path] ||= []).push({
      id: i.id,
      line: Math.max(0, (i.line || 1) - 1),
      text: `${i.title}${i.due ? ` (fix by ${i.due})` : ""}`,
      advice: i.advice || "",
      rule: i.rule,
      severity: i.severity,
    });
  }
  return found;
}

module.exports = {address, branch, Client, marks, origin, repository, signIn, verdict, SCOPES};
