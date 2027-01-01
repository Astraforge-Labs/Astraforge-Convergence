# SPDX-License-Identifier: AGPL-3.0-only
"""Built-in checks. All rules are written for this project, so they ship under its licence.

A pattern looks at one line at a time. It finds common mistakes. It does not prove code is safe.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

RULES_VERSION = "1"
LOW, MEDIUM, HIGH, CRITICAL = 1, 2, 3, 4


@dataclass(frozen=True)
class Rule:
    id: str
    type: str
    severity: int
    title: str
    advice: str
    files: str
    pattern: re.Pattern
    unless: re.Pattern | None = None


def _rule(id, type, severity, title, advice, files, pattern, unless=None, flags=0):
    return Rule(
        id,
        type,
        severity,
        title,
        advice,
        files,
        re.compile(pattern, flags),
        re.compile(unless, re.I) if unless else None,
    )


PY, JS, CS, TF, FLOW = r"\.py$", r"\.(js|jsx|ts|tsx|mjs|cjs)$", r"\.cs$", r"\.tf$", r"^\.github/workflows/[^/]+\.ya?ml$"
SQL = r"(SELECT\s.+\sFROM|INSERT\s+INTO|UPDATE\s.+\sSET|DELETE\s+FROM)\s"
PLACEHOLDER = r"['\"]\s*\{[\w.]+\}\s*['\"]|example|placeholder|changeme|your[_-]|xxxx|<[a-z_ -]+>|\$\{|\{\{|os\.environ|getenv|process\.env"

RULES = [
    _rule(
        "secret-private-key",
        "Secret",
        CRITICAL,
        "Private key stored in the repository",
        "Replace the key now. Deleting the line does not remove it from history.",
        r"",
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----",
    ),
    _rule(
        "secret-aws-key",
        "Secret",
        CRITICAL,
        "AWS access key stored in the repository",
        "Deactivate the key in AWS, then use a role or a secrets manager.",
        r"",
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
        r"example",
    ),
    _rule(
        "secret-github-token",
        "Secret",
        CRITICAL,
        "GitHub token stored in the repository",
        "Revoke the token in GitHub, then store the new one as a secret.",
        r"",
        r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b",
    ),
    _rule(
        "secret-slack-token",
        "Secret",
        CRITICAL,
        "Slack token stored in the repository",
        "Revoke the token in Slack, then store the new one as a secret.",
        r"",
        r"\bxox[abprs]-[A-Za-z0-9-]{20,}",
    ),
    _rule(
        "secret-google-key",
        "Secret",
        HIGH,
        "Google API key stored in the repository",
        "Restrict or replace the key in Google Cloud.",
        r"",
        r"\bAIza[0-9A-Za-z_-]{35}\b",
    ),
    _rule(
        "secret-password",
        "Secret",
        HIGH,
        "Password written in a file",
        "Change the password first, then read it from the environment or a secrets manager.",
        r"\.(py|js|ts|cs|java|go|rb|php|ya?ml|json|toml|ini|cfg|conf|env|properties|tf|ps1|sh)$|(^|/)\.env",
        r"""(?i)(?:password|passwd|secret|api_?key|access_?token)["']?\s*[:=]\s*["'][^"'\s]{8,}["']""",
        PLACEHOLDER,
    ),
    _rule(
        "python-sql-text",
        "Code",
        CRITICAL,
        "SQL built from text",
        "Pass values as query parameters instead of joining them into the SQL.",
        PY,
        rf"""(?i)(?:\bf["']{{1,3}}{SQL}.*\{{|["']{SQL}.*["']\s*(?:%\s*[\w(]|\+|\.format\())""",
    ),
    _rule(
        "python-eval",
        "Code",
        HIGH,
        "Text is run as code",
        "Parse the value with ast.literal_eval or a lookup table.",
        PY,
        r"(?<![\w.])(?:eval|exec)\s*\(",
        r"literal_eval",
    ),
    _rule(
        "python-shell",
        "Code",
        HIGH,
        "Command runs through a shell",
        "Pass a list of arguments and remove shell=True.",  # astraforge-ignore: python-shell this is the rule text
        PY,
        r"\bshell\s*=\s*True\b",
    ),
    _rule(
        "python-yaml",
        "Code",
        HIGH,
        "Unsafe YAML loader",
        "Use yaml.safe_load.",
        PY,
        r"\byaml\.load\s*\(",
        r"SafeLoader",
    ),
    _rule(
        "python-pickle",
        "Code",
        MEDIUM,
        "Pickle can run code when it loads data",
        "Use JSON for data that did not come from this program.",
        PY,
        r"\bpickle\.loads?\s*\(",
    ),
    _rule(
        "python-tls",
        "Code",
        HIGH,
        "Certificate checks are turned off",
        "Remove verify=False. Add your company certificate instead.",  # astraforge-ignore: python-tls this is the rule text
        PY,
        r"\bverify\s*=\s*False\b",
    ),
    _rule(
        "python-weak-hash",
        "Code",
        MEDIUM,
        "Weak hash function",
        "Use SHA-256, or Argon2 or scrypt for passwords.",
        PY,
        r"\bhashlib\.(?:md5|sha1)\s*\(",
        r"usedforsecurity\s*=\s*False",
    ),
    _rule(
        "python-debug",
        "Code",
        MEDIUM,
        "Debug mode is on",
        "Turn debug off outside your own PC.",
        PY,
        r"\.run\(.*\bdebug\s*=\s*True",
    ),
    _rule(
        "js-inner-html",
        "Code",
        MEDIUM,
        "Text is written into the page as HTML",
        "Use textContent, or clean the HTML first.",
        JS,
        r"\.(?:innerHTML|outerHTML)\s*\+?=(?!=)|\bdangerouslySetInnerHTML\b|\bdocument\.write\s*\(",
    ),
    _rule(
        "js-eval",
        "Code",
        HIGH,
        "Text is run as code",
        "Parse the value with JSON.parse or a lookup table.",
        JS,
        r"(?<![\w.])eval\s*\(|\bnew Function\s*\(",
    ),
    _rule(
        "js-sql-text",
        "Code",
        CRITICAL,
        "SQL built from text",
        "Use query parameters instead of joining values into the SQL.",
        JS,
        rf"(?i)`{SQL}.*\$\{{|[\"']{SQL}.*[\"']\s*\+",
    ),
    _rule(
        "js-shell",
        "Code",
        HIGH,
        "Command built from text",
        "Use execFile or spawn with a list of arguments.",
        JS,
        r"\bexec(?:Sync)?\s*\(\s*`[^`]*\$\{",
    ),
    _rule(
        "js-tls",
        "Code",
        HIGH,
        "Certificate checks are turned off",
        "Remove this setting. Add your company certificate instead.",
        JS,
        r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED",
    ),
    _rule(
        "csharp-sql-text",
        "Code",
        CRITICAL,
        "SQL built from text",
        "Use SqlParameter or an ORM query.",
        CS,
        rf"(?i)\$@?\"{SQL}.*\{{|\"{SQL}.*\"\s*\+",
    ),
    _rule(
        "terraform-public",
        "Infrastructure",
        HIGH,
        "Resource allows public access",
        "Turn public access off and use a private endpoint.",
        TF,
        r"^\s*(?:public_network_access_enabled|publicly_accessible|allow_nested_items_to_be_public|allow_blob_public_access)\s*=\s*true",
    ),
    _rule(
        "terraform-open-network",
        "Infrastructure",
        HIGH,
        "Network rule is open to the internet",
        "Limit the rule to known addresses.",
        TF,
        r"^\s*(?:cidr_blocks|source_address_prefix|source_ranges)\s*=\s*\[?\s*\"(?:0\.0\.0\.0/0|\*|Internet)\"",
    ),
    _rule(
        "terraform-public-bucket",
        "Infrastructure",
        HIGH,
        "Storage bucket is public",
        "Use a private ACL.",
        TF,
        r"^\s*acl\s*=\s*\"public-read",
    ),
    _rule(
        "terraform-unencrypted",
        "Infrastructure",
        MEDIUM,
        "Encryption is turned off",
        "Turn encryption on.",
        TF,
        r"^\s*(?:storage_)?encrypt(?:ed|ion_enabled)\s*=\s*false",
    ),
    _rule(
        "terraform-old-tls",
        "Infrastructure",
        MEDIUM,
        "Old TLS version is allowed",
        "Require TLS 1.2 or later.",
        TF,
        r"min(?:imum)?_tls_version\s*=\s*\"(?:TLS)?1[._][01]",
    ),
    _rule(
        "workflow-unpinned",
        "Pipeline",
        MEDIUM,
        "Action is not pinned to a commit",
        "Use the full commit hash, with the version in a comment.",
        FLOW,
        r"^\s*-?\s*uses:\s*(?!\./|docker://)[^@\s]+@(?![0-9a-f]{40}\b)\S+",
    ),
    _rule(
        "workflow-write-all",
        "Pipeline",
        HIGH,
        "Workflow token can change everything",
        "List only the permissions this job needs.",
        FLOW,
        r"^\s*permissions:\s*write-all",
    ),
    _rule(
        "workflow-injection",
        "Pipeline",
        HIGH,
        "Untrusted text is used in a command",
        "Pass the value through an environment variable.",
        FLOW,
        r"^\s*(?:-\s*)?(?:run:\s*.*|(?!\w[\w-]*:).*)\$\{\{\s*github\.(?:event\.(?:issue|pull_request|comment|review)\.(?:title|body|head\.ref)|head_ref)",
    ),
    _rule(
        "workflow-pr-target",
        "Pipeline",
        MEDIUM,
        "Workflow runs with secrets for outside pull requests",
        "Use pull_request unless you never check out the outside code.",
        FLOW,
        r"^\s*(?:-\s*)?pull_request_target\b",
    ),
]
IGNORE = re.compile(r"astraforge-ignore:\s*([a-z-]+)\s+\S+")
