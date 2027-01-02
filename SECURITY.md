# Security policy

## Report a vulnerability

Please do not open a public issue. Open the **Security** tab of this repository and choose **Report a vulnerability**. Include the version, the steps to reproduce it and the impact. Leave out real credentials and private data.

Only the latest version receives security fixes.

## Status

AstraForge Convergence 1.0 is a release candidate. It has had **no independent security review and no penetration test**. Arrange both before you use it for important work. [The OWASP ASVS 5.0 self-assessment](docs/security/ASVS.md) lists 253 requirements with the evidence or the gap for each.

## What it is designed to prevent

| Threat | Protection |
| --- | --- |
| Other websites or devices using the personal edition | It listens on the local computer only, checks the origin of each request and requires the key from its own start |
| Changes that you did not want | See [How the AI is authorized](#how-the-ai-is-authorized) |
| Access across teams | Role-based permissions in the application, enforced a second time by PostgreSQL row-level security |
| People approving their own work | Separation of duties: the author of a change cannot approve it, and privileged permissions need a second administrator |
| Leaked credentials | Saved keys are encrypted and never appear in lists, logs or errors |
| Requests to internal systems (SSRF) | Connections to private and cloud-internal addresses are refused unless an administrator allows them |
| Script injection | Text from the AI, from code and from services is never run as part of a page. The content security policy allows only the application's own files |
| Changed history | The audit trail is linked by hashes, and `astraforge history check` finds changed or removed entries |

## How the AI is authorized

The AI has exactly the permissions of the person who asks, and no more. Fixed rules in the application, not the model, decide what happens:

- **Runs at once, with an Undo:** reversible changes inside AstraForge that the person asked for, in the default level *Normal*.
- **Waits for confirmation:** messages to other people, changes in connected systems, deletions that were not clearly named, large changes and anything irreversible. A confirmation counts once, only for the changes that were shown, and expires after 15 minutes. For changes prepared on a page for an outside service it is 10 minutes.
- **Never done by the AI:** approving a release, an exception or a change, changing permissions, or showing a saved key.

Each person can choose a stricter level, such as *Ask first* or *Look only*. Administrators set the upper limit.

## What it does not protect against

- Other programs that run under your own user account.
- Mistakes in AI answers. Review important changes before you publish them.
- Vulnerabilities that its built-in rules do not know. An empty scan is not proof of security.
- On macOS and Linux, the personal edition protects saved keys by file permissions only.

[The threat model](docs/security/THREAT_MODEL.md) describes the attackers and the controls in detail.

## Vulnerabilities in dependencies

The checks look for them with every change and once a week. The goal is to fix critical and high ones within 14 days and others within 90 days. Until then, this file names a workaround.
