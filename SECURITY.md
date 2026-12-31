# Security

## Report a problem

Please do not open a public issue. On GitHub, open this repository's **Security** tab and choose **Report a vulnerability**. Include the version, the steps and the effect. Leave out real keys and private data.

Only the latest version receives fixes.

## What AstraForge protects against

- Other websites and other people on your network using the personal edition: it listens on this PC only, checks where each request came from, and needs the key from its own launch.
- Changes you did not approve: each one is shown first, works once and expires after 10 minutes.
- Keys leaking into lists, logs, errors or backups in readable form (Windows).
- Connections being sent to private or cloud-internal addresses.
- Text from AI, code or services running as part of the page.

## What it does not protect against

- Other programs running under your own Windows account.
- Mistakes in AI answers. Review each change before you publish it.
- Vulnerabilities its rules do not know. An empty scan is not proof of safety.
- A second person has not reviewed the server edition yet, and there was no penetration test. Do both before you use it for important work.

[The threat model](docs/security/THREAT_MODEL.md) says who could attack and what stops them. [The review](docs/security/ASVS.md) lists 253 points of OWASP ASVS 5.0 with the proof or the gap.

## Vulnerabilities in packages we use

The checks look for them with every change and once a week. A fix for a critical or high one is released within 14 days, for others within 90 days. Until then, `SECURITY.md` names a way around it.
