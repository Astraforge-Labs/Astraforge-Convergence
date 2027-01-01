// SPDX-License-Identifier: AGPL-3.0-only
"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const {address, branch, Client, marks, origin, repository, signIn, verdict} = require("../lib.js");
const reply = (value, status = 200) => ({ok: status < 400, status, json: async () => value});

test("a token goes only to an https address or to this computer", () => {
  assert.equal(address("https://a.example.com/x/"), "https://a.example.com");
  assert.equal(address("http://localhost:8080"), "http://localhost:8080");
  for (const bad of [
    "",
    "a.example.com",
    "http://a.example.com",
    "ftp://a",
    "https://u:p@a.example.com",
    "javascript:alert(1)",
    "http://localhost.evil.example",
  ])
    assert.throws(() => address(bad), bad);
});
test("the repository name from a Git remote", () => {
  for (const [remote, name] of [
    ["https://github.com/o/r.git", "o/r"],
    ["git@github.com:o/r.git", "o/r"],
    ["ssh://git@git.example.com:22/g/s/r.git", "g/s/r"],
    ["https://gitlab.com/g/s/r", "g/s/r"],
    ["https://acme@dev.azure.com/acme/My%20Shop/_git/web", "My Shop/web"],
    ["git@ssh.dev.azure.com:v3/acme/My%20Shop/web", "My Shop/web"],
    ["", ""],
    ["/local/path", ""],
  ])
    assert.equal(repository(remote), name, remote);
  assert.equal(
    origin(
      '[core]\n\tbare = false\n[remote "upstream"]\n\turl = https://x/a/b\n[remote "origin"]\n\turl = https://github.com/o/r.git\n[branch "main"]\n',
    ),
    "https://github.com/o/r.git",
  );
  assert.equal(branch("ref: refs/heads/fix/PAY-1\n"), "fix/PAY-1");
  assert.equal(branch("a".repeat(40)), "");
});
test("marks never leave the folder", () => {
  const found = marks([
    {id: "1", path: "src/a.py", line: 3, title: "SQL", due: "2027-01-01", severity: 4},
    {path: "../../etc/passwd", line: 1},
    {path: "/etc/passwd"},
    {path: "C:\\x"},
    {path: "a\\..\\..\\b"},
    {path: "bom", line: 0, title: "CVE"},
  ]);
  assert.deepEqual(Object.keys(found), ["src/a.py", "bom"]);
  assert.deepEqual(
    [found["src/a.py"][0].line, found["src/a.py"][0].text, found.bom[0].line],
    [2, "SQL (fix by 2027-01-01)", 0],
  );
});
test("a fix counts only after a complete comparison", () => {
  const [a, b] = [{branch: "main"}, {branch: "fix"}];
  assert.deepEqual(
    [
      verdict({complete: true, totals: {fixed: 1, open: 2, new: 0}}, a, b).good,
      verdict({complete: false, reasons: ["No."], totals: {fixed: 1}}, a, b).good,
      verdict({complete: true, totals: {fixed: 1, new: 1}}, a, b).good,
      verdict({complete: true, totals: {fixed: 1, suppressed: 1}}, a, b).good,
    ],
    [true, false, false, false],
  );
});
test("the fix check compares scans of the same checks", async () => {
  const sent = [],
    scans = [
      {id: "3", repo: "O/R", branch: "fix", checks: "1"},
      {id: "2", repo: "o/r", branch: "main", checks: "2"},
      {id: "1", repo: "o/r", branch: "main", checks: "1"},
      {id: "0", repo: "x/y", branch: "main", checks: "1"},
    ];
  const client = new Client("https://a.example.com", "t", async (url, options) => {
    sent.push([url, options]);
    return reply(url.endsWith("/scans") ? scans : {complete: true, totals: {fixed: 1}});
  });
  assert.equal((await client.checkFix("o/r", "fix")).good, true);
  assert.deepEqual(JSON.parse(sent[1][1].body), {before: "1", after: "3"});
  assert.equal(sent[1][1].headers.Authorization, "Bearer t");
  assert.equal(sent[1][1].redirect, "error");
  assert.match((await client.checkFix("o/r", "other")).text, /no scan of other/);
});
test("device sign-in", async () => {
  const answers = [{error: "authorization_pending"}, {error: "slow_down"}, {access_token: "secret"}],
    waits = [],
    shown = [];
  const send = async (url, options) =>
    reply(
      url.endsWith("/device")
        ? {
            device_code: "d",
            user_code: "ABCD-EFGH",
            verification_uri: "https://a.example.com/#settings/device",
            interval: 5,
            expires_in: 600,
          }
        : (assert.match(options.body, /device_code=d/), answers.shift()),
    );
  assert.equal(
    await signIn("https://a.example.com", async (...x) => shown.push(x), {send, wait: async ms => waits.push(ms)}),
    "secret",
  );
  assert.deepEqual([waits, shown[0][0]], [[5000, 5000, 10000], "ABCD-EFGH"]);
  await assert.rejects(
    signIn("https://a.example.com", async () => {}, {
      send: async url =>
        reply(
          url.endsWith("/device") ? {device_code: "d", verification_uri: "https://evil.example/x", expires_in: 1} : {},
        ),
    }),
    /did not start/,
  );
  await assert.rejects(
    signIn("https://a.example.com", async () => {}, {
      send: async url =>
        reply(
          url.endsWith("/device")
            ? {device_code: "d", verification_uri: "https://a.example.com/", expires_in: 600}
            : {error: "expired_token"},
        ),
      wait: async () => {},
    }),
    /not confirmed/,
  );
});
