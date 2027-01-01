# SPDX-License-Identifier: AGPL-3.0-only
"""The command line as a client of an AstraForge server: astraforge login, astraforge api, astraforge logout."""

from __future__ import annotations

import json
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import net
from .db import default_folder
from .errors import AppError
from .vault import PersonalProtector


def _file(folder: Path | None) -> Path:
    return (folder or default_folder()) / "server-login"


def login(address: str, folder: Path | None = None, browser: bool = True, wait=time.sleep) -> int:
    """Shows a code that the person confirms in their browser, so no password is typed here."""
    address = address.rstrip("/")
    parts = urlsplit(address)
    if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost"):
        raise AppError("Use the https:// address of your AstraForge server.")
    started = net.request_json(
        address + "/oauth/device", form=urlencode({"client_name": "AstraForge command line"}), allow_private=True
    )
    print(f"Open {started['verification_uri']}\nand enter this code: {started['user_code']}", flush=True)
    if browser and started["verification_uri"].startswith(address + "/"):
        webbrowser.open(started["verification_uri"])
    pause, end = started["interval"], time.time() + started["expires_in"]
    while time.time() < end:
        wait(pause)
        reply = _poll(address, started["device_code"])
        if "access_token" in reply:
            path = _file(folder)
            path.parent.mkdir(parents=True, exist_ok=True)
            blob = PersonalProtector().seal(
                "server-login", json.dumps({"address": address, "token": reply["access_token"]}).encode()
            )
            path.touch(mode=0o600)
            path.write_bytes(blob)
            print("Signed in.")
            return 0
        if reply.get("error") == "slow_down":
            pause += 5
        elif reply.get("error") != "authorization_pending":
            break
    print("The code was not confirmed. Try again.")
    return 1


def _poll(address: str, code: str) -> dict:
    form = urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:device_code", "device_code": code}).encode()
    with net.open_url(
        address + "/oauth/token",
        method="POST",
        body=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        allow_private=True,
    ) as reply:
        return json.loads(net.read_limited(reply, 100_000))


def call(
    method: str, path: str, body: str | None = None, team: str | None = None, folder: Path | None = None
) -> tuple[int, object]:
    """The status and the answer of the server where the person has signed in. The status is 0 without a sign-in."""
    try:
        saved = json.loads(PersonalProtector().open("server-login", _file(folder).read_bytes()))
    except OSError:
        return 0, "Sign in first: astraforge login https://your-server"
    headers = {
        "Authorization": "Bearer " + saved["token"],
        "Content-Type": "application/json",
        **({"AstraForge-Team": team} if team else {}),
    }
    text = sys.stdin.read() if body == "-" else body
    with net.open_url(
        saved["address"] + "/api/v1/" + path.lstrip("/"),
        method=method.upper(),
        headers=headers,
        body=(text or "{}").encode() if method.upper() != "GET" else None,
        allow_private=True,
        timeout=60,
    ) as reply:
        return reply.status, json.loads(net.read_limited(reply))


def api(method: str, path: str, body: str | None, team: str | None, folder: Path | None = None) -> int:
    """Prints the answer as JSON. The exit code is 1 when the server refuses."""
    status, value = call(method, path, body, team, folder)
    if not status:
        print(value, file=sys.stderr)
        return 1
    print(json.dumps(value, indent=2, ensure_ascii=False), file=sys.stdout if status == 200 else sys.stderr)
    return 0 if status == 200 else 1


def logout(folder: Path | None = None) -> int:
    _file(folder).unlink(missing_ok=True)
    print("Signed out here. Revoke the token under Settings, Tokens, to end it on the server too.")
    return 0
