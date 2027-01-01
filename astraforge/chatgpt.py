# SPDX-License-Identifier: AGPL-3.0-only
"""Sign in with ChatGPT for open source apps that run on the user's own PC.

Follows OpenAI's published flow: https://developers.openai.com/siwc/token-sharing-open-source/sign-in
The person signs in on OpenAI's page. This app never sees their password.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from urllib.parse import urlencode

from . import net
from .db import Database
from .errors import AppError
from .history import log
from .vault import Vault

ISSUER = "https://auth.openai.com"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
DISCOVERY = ISSUER + "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
REF = "chatgpt"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def verify_rs256(token: str, keys: list[dict]) -> dict:
    """Checks an RS256 signature (RFC 8017, PKCS #1 v1.5) and returns the claims."""
    try:
        head, body, signature = token.split(".")
        header, claims, signed = json.loads(_unb64(head)), json.loads(_unb64(body)), _unb64(signature)
    except (ValueError, TypeError):
        raise AppError("The sign-in reply could not be read.") from None
    key = next((k for k in keys if k.get("kid") == header.get("kid") and k.get("kty") == "RSA"), None)
    if header.get("alg") != "RS256" or not key:
        raise AppError("The sign-in reply could not be verified.")
    n, e = int.from_bytes(_unb64(key["n"]), "big"), int.from_bytes(_unb64(key["e"]), "big")
    size = (n.bit_length() + 7) // 8
    prefix = bytes.fromhex("3031300d060960864801650304020105000420")
    digest = prefix + hashlib.sha256(f"{head}.{body}".encode()).digest()
    expected = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    actual = pow(int.from_bytes(signed, "big"), e, n).to_bytes(size, "big") if len(signed) == size else b""
    if n.bit_length() < 2048 or not hmac.compare_digest(expected, actual):
        raise AppError("The sign-in reply could not be verified.")
    return claims


class ChatGPTSignIn:
    def __init__(self, db: Database, vault: Vault):
        self.db, self.vault = db, vault
        self.pending: dict[str, dict] = {}
        self.lock = threading.Lock()

    def start(self, port: int) -> str:
        host = self.db.setting("chatgpt_host")
        if not host:
            host = f"urn:uuid:{uuid.uuid4()}"
            self.db.set_setting("chatgpt_host", host)
        saved = self.vault.get(REF)
        verifier, state, nonce = secrets.token_urlsafe(64), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        redirect = f"http://127.0.0.1:{port}/auth/callback"
        client = saved.get("client_id") or "dynamic_agent_client"
        with self.lock:
            now = time.time()
            self.pending = {k: v for k, v in self.pending.items() if v["expires"] > now}
            self.pending[state] = {
                "verifier": verifier,
                "nonce": nonce,
                "redirect": redirect,
                "client": client,
                "expires": now + 600,
            }
        query = {
            "client_id": client,
            "ext_agent_host_id": host,
            "response_type": "code",
            "redirect_uri": redirect,
            "scope": SCOPES,
            "resource": RESOURCE,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        }
        if client == "dynamic_agent_client":
            query["agent_name_hint"] = "AstraForge"
        return AUTHORIZE + "?" + urlencode(query)

    def finish(self, query: dict[str, str]) -> None:
        with self.lock:
            attempt = self.pending.pop(query.get("state", ""), None)
        if not attempt or attempt["expires"] < time.time():
            raise AppError("This sign-in has expired. Start again from Models.")
        if query.get("error"):
            raise AppError("Sign-in was cancelled. Nothing was connected.")
        client = query.get("client_id") or attempt["client"]
        if client == "dynamic_agent_client" or attempt["client"] not in ("dynamic_agent_client", client):
            raise AppError("OpenAI did not return a valid registration. Start again.")
        tokens = net.request_json(
            TOKEN,
            form=urlencode(
                {
                    "grant_type": "authorization_code",
                    "client_id": client,
                    "code": query.get("code", ""),
                    "code_verifier": attempt["verifier"],
                    "redirect_uri": attempt["redirect"],
                    "resource": RESOURCE,
                }
            ),
        )
        config = net.request_json(DISCOVERY)
        claims = verify_rs256(tokens.get("id_token", ""), net.request_json(config["jwks_uri"]).get("keys", []))
        audience = claims.get("aud")
        if (
            claims.get("iss") != ISSUER
            or client not in ([audience] if isinstance(audience, str) else audience or [])
            or claims.get("exp", 0) < time.time()
            or not hmac.compare_digest(str(claims.get("nonce")), attempt["nonce"])
        ):
            raise AppError("The sign-in reply did not match this request. Start again.")
        if PLAN_SCOPE not in str(tokens.get("scope", "")).split():
            raise AppError("You signed in, but did not allow AstraForge to use your ChatGPT plan.")
        self._save(tokens, client)
        with self.db.write() as db:
            log(db, "chatgpt.signed_in", "ChatGPT plan")

    def _save(self, tokens: dict, client: str) -> None:
        old = self.vault.get(REF)
        self.vault.put(
            {
                "client_id": client,
                "access": tokens["access_token"],
                "refresh": tokens.get("refresh_token") or old.get("refresh", ""),
                "expires": time.time() + int(tokens.get("expires_in", 3600)),
            },
            REF,
        )

    def connected(self) -> bool:
        return bool(self.vault.get(REF).get("access"))

    def token(self) -> str:
        with self.lock:  # one refresh at a time, because refresh tokens change on each use
            saved = self.vault.get(REF)
            if not saved.get("access"):
                raise AppError("Sign in with ChatGPT in Models first.")
            if saved["expires"] - 120 < time.time():
                tokens = net.request_json(
                    TOKEN,
                    form=urlencode(
                        {
                            "grant_type": "refresh_token",
                            "client_id": saved["client_id"],
                            "refresh_token": saved["refresh"],
                            "resource": RESOURCE,
                        }
                    ),
                )
                self._save(tokens, saved["client_id"])
                saved = self.vault.get(REF)
            return saved["access"]

    def sign_out(self) -> None:
        saved = self.vault.get(REF)
        if saved.get("refresh"):
            endpoint = net.request_json(DISCOVERY).get("revocation_endpoint")
            if endpoint:
                net.request_json(
                    endpoint,
                    form=urlencode(
                        {"token": saved["refresh"], "token_type_hint": "refresh_token", "client_id": saved["client_id"]}
                    ),
                )
        self.vault.put({"client_id": saved.get("client_id", "")}, REF)
        with self.db.write() as db:
            log(db, "chatgpt.signed_out", "ChatGPT plan")
