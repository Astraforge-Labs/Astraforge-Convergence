// SPDX-License-Identifier: AGPL-3.0-only
// The only page that works before sign-in. Secrets in a link stay after the #, so they never reach a server log.
import {$, button, field, h, input, recall, say} from "./ui.js";

async function send(path, body) {
  let response;
  try {
    response = await fetch("/auth/" + path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("The server cannot be reached. Try again in a moment.");
  }
  const data = await response.json().catch(() => ({error: "The reply could not be read."}));
  if (!response.ok) throw new Error(data.error);
  return data;
}
function form(title, intro, fields, label, work) {
  const error = h("p", {class: "error-text", role: "alert"}),
    go = h("button", {class: "btn btn-primary btn-wide"}, label);
  $("#main").replaceChildren(
    h(
      "form",
      {
        class: "stack",
        onsubmit: async event => {
          event.preventDefault();
          error.textContent = "";
          go.disabled = true;
          go.textContent = "One moment";
          try {
            await work();
          } catch (failure) {
            error.textContent = failure.message;
          }
          go.disabled = false;
          go.textContent = label;
        },
      },
      h("h1", {}, title),
      typeof intro === "string" ? h("p", {class: "muted"}, intro) : intro,
      fields,
      error,
      go,
    ),
  );
  $("#main input")?.focus();
}
let providers = [];
const code = () => input({inputmode: "numeric", autocomplete: "one-time-code", maxlength: 20, required: true});

function signIn() {
  const email = input({type: "email", autocomplete: "username", required: true}),
    password = input({type: "password", autocomplete: "current-password", required: true}),
    second = code();
  const ways = companies();
  form(
    "Sign in",
    ways.length
      ? h("span", {class: "stack"}, ways, h("span", {class: "signin-or"}, "or with an AstraForge account"))
      : null,
    [
      field("Email address", email),
      field("Password", password),
      field(
        "Authenticator code",
        second,
        "The 6 digits that your authenticator app or password manager shows for AstraForge. Lost it? Type a recovery code.",
      ),
    ],
    "Sign in",
    async () => {
      try {
        await send("sign-in", {email: email.value, password: password.value, code: second.value});
      } catch (error) {
        second.value = "";
        throw error;
      }
      location.replace("/");
    },
  );
}
/** One button for each way of the company. An invitation goes along, so that the person gets the role that waits for them. */
const companies = (more = {}) =>
  providers.map(p =>
    h(
      "button",
      {
        type: "button",
        class: "btn btn-wide",
        onclick: async event => {
          event.target.disabled = true;
          try {
            location.assign((await send("sso/start", {provider: p.id, ...more})).url);
          } catch (failure) {
            event.target.disabled = false;
            $(".error-text").textContent = failure.message;
          }
        },
      },
      `Login with ${p.name}`,
    ),
  );
function begin(kind, secret) {
  const texts = {
    setup: ["Set up AstraForge", "You become the first administrator."],
    join: ["Accept your invitation", "Choose how you will sign in."],
    reset: ["Reset your sign-in", "Choose a new password. Then connect your authenticator app again."],
  }[kind];
  const setup = input({autocomplete: "off", required: true}),
    name = input({autocomplete: "name", required: true, maxlength: 80}),
    email = input({type: "email", autocomplete: "username", required: true});
  const password = input({type: "password", autocomplete: "new-password", required: true, minlength: 12}),
    again = input({type: "password", autocomplete: "new-password", required: true});
  const ways = kind === "join" ? companies({invitation: secret}) : [];
  form(
    texts[0],
    ways.length
      ? h(
          "span",
          {class: "stack"},
          "Use your company account, and you need no password here.",
          ways,
          h("span", {class: "signin-or"}, "or choose a password"),
        )
      : texts[1],
    [
      kind === "setup" && [
        field("Setup code", setup, "The server shows it when it starts."),
        field("Your name", name),
        field("Email address", email),
      ],
      field("New password", password, "At least 12 characters. A few unrelated words work well."),
      field("Same password again", again),
    ],
    "Continue",
    async () => {
      if (password.value !== again.value) throw new Error("The two passwords are not the same.");
      connect(
        await send(kind, {
          secret: kind === "setup" ? setup.value.trim() : secret,
          name: name.value,
          email: email.value,
          password: password.value,
        }),
      );
    },
  );
}
function connect(step) {
  const first = code(),
    key = step.key.match(/.{1,4}/g).join(" ");
  form(
    "Connect an authenticator app",
    "Use Microsoft Authenticator, Google Authenticator or a similar app. Add an account and choose to enter a key by hand.",
    [
      h(
        "div",
        {class: "signin-key"},
        h("small", {}, "Account"),
        h("span", {}, step.email),
        h("small", {}, "Key"),
        h("code", {id: "key"}, key),
      ),
      h(
        "div",
        {class: "btn-row"},
        button("Copy key", async () => {
          await navigator.clipboard.writeText(step.key);
          say("Key copied");
        }),
        h("a", {class: "btn", href: step.link}, "Open the app on this device"),
      ),
      field("Code from the app", first),
    ],
    "Finish",
    async () => recovery((await send("finish", {ticket: step.ticket, code: first.value})).codes),
  );
}
function recovery(codes) {
  history.replaceState(null, "", "/");
  form(
    "Save your recovery codes",
    "Each code works once, in place of the authenticator code. They are not shown again.",
    [
      h(
        "ol",
        {class: "signin-codes"},
        codes.map(c => h("li", {}, h("code", {}, c))),
      ),
      button("Copy all codes", async () => {
        await navigator.clipboard.writeText(codes.join("\n"));
        say("Codes copied");
      }),
    ],
    "I have saved them",
    async () => location.replace("/"),
  );
}

fetch("/auth/look")
  .then(r => r.json())
  .catch(() => ({}))
  .then(look => {
    const {mode} = {mode: "dark", ...recall("look", {})};
    AstraTheme.apply(
      look.brand || "#ff9a3c",
      mode === "system" ? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : mode,
    );
    if (look.providers?.length) {
      providers = look.providers;
      if (!/^#(setup|reset=)/.test(location.hash)) route(); // a link to a page inside, such as #home, shows the sign-in too
    }
    if (look.name) {
      $("#brandName").textContent = look.name;
      document.title = `Sign in to ${look.name}`;
    }
  });
function route() {
  const [kind, secret] = location.hash.slice(1).split("=");
  if (kind === "setup" || ((kind === "join" || kind === "reset") && secret)) begin(kind, secret);
  else signIn();
}
addEventListener("hashchange", route);
route();
