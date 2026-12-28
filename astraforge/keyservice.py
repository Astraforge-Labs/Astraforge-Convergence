# SPDX-License-Identifier: AGPL-3.0-only
"""Master keys that stay inside Azure Key Vault or HashiCorp Vault.

Only the small data keys go there to be wrapped and unwrapped. An unwrapped data key is kept in memory for a short
time, so that a short outage of the service does not stop AstraForge.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import net
from .errors import AppError, ServiceError
from .keys import KeyProblem

CACHE, NAMES_FOR, KEPT = 300, 300, 2000
DOWN = "The key service did not answer, so saved keys cannot be used right now. It is tried again with the next request."


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _raw(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class AzureIdentity:
    """A token for Key Vault: managed identity, workload identity, or an application with a secret."""

    RESOURCE = "https://vault.azure.net"

    def __init__(self, env=os.environ):
        self.env, self.token, self.ends, self.lock = env, "", 0.0, threading.Lock()

    def header(self) -> dict:
        with self.lock:
            if self.ends < time.time() + 300:
                reply = self._ask()
                self.token, self.ends = reply["access_token"], time.time() + float(reply.get("expires_in") or 3600)
        return {"Authorization": "Bearer " + self.token}

    def _ask(self) -> dict:
        env = self.env
        tenant, client = env.get("AZURE_TENANT_ID"), env.get("AZURE_CLIENT_ID", "")
        if tenant and (env.get("AZURE_CLIENT_SECRET") or env.get("AZURE_FEDERATED_TOKEN_FILE")):
            form = {"grant_type": "client_credentials", "client_id": client, "scope": self.RESOURCE + "/.default"}
            if env.get("AZURE_FEDERATED_TOKEN_FILE"):
                form |= {"client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer", "client_assertion": Path(env["AZURE_FEDERATED_TOKEN_FILE"]).read_text(encoding="utf-8").strip()}
            else:
                form["client_secret"] = env["AZURE_CLIENT_SECRET"]
            return net.request_json(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token", form=urlencode(form), timeout=10)
        query = {"resource": self.RESOURCE, **({"client_id": client} if client else {})}
        if env.get("IDENTITY_ENDPOINT"):  # Container Apps and App Service
            parts = urlsplit(env["IDENTITY_ENDPOINT"])
            return self._local(parts.hostname, parts.port or 80, parts.path, {**query, "api-version": "2019-08-01"}, {"X-IDENTITY-HEADER": env.get("IDENTITY_HEADER", "")})
        return self._local("169.254.169.254", 80, "/metadata/identity/oauth2/token", {**query, "api-version": "2018-02-01"}, {"Metadata": "true"})  # a virtual machine

    @staticmethod
    def _local(host: str, port: int, path: str, query: dict, headers: dict) -> dict:
        """The identity service on this machine. `net` refuses such addresses for everything else."""
        link = http.client.HTTPConnection(host, port, timeout=5)
        try:
            link.request("GET", path + "?" + urlencode(query), headers=headers)
            reply = link.getresponse()
            body = reply.read(100_000)
            if reply.status != 200:
                raise ServiceError("This server has no managed identity that may use the key vault.")
            return json.loads(body)
        except (OSError, http.client.HTTPException, ValueError):
            raise ServiceError("The managed identity of this server did not answer.") from None
        finally:
            link.close()


class AzureKeyVault:
    """An RSA key in Azure Key Vault or Managed HSM. The identity needs the role Key Vault Crypto Service Encryption User."""

    prefix, VERSION = "azure-", "7.4"

    def __init__(self, address: str, identity: AzureIdentity | None = None):
        self.key, self.identity = address.rstrip("/"), identity or AzureIdentity()
        parts = urlsplit(self.key)
        if parts.scheme != "https" or not parts.path.startswith("/keys/") or parts.path.count("/") != 2:
            raise KeyProblem("Name the key like this: azure:https://NAME.vault.azure.net/keys/KEY")

    def _ask(self, path: str = "", data: dict | None = None) -> dict:
        try:
            return net.request_json(f"{self.key}{path}?api-version={self.VERSION}", data=data, headers=self.identity.header(), timeout=10, allow_private=True, **({"method": "POST"} if data is not None else {}))
        except ServiceError as exc:
            if exc.upstream_status in (401, 403):
                self.identity.ends = 0  # so the next try gets a new token
            raise

    def newest(self) -> str:
        return self._ask()["key"]["kid"].rstrip("/").rsplit("/", 1)[-1]

    def wrap(self, version: str, data: bytes, bound: bytes) -> bytes:
        # RSA-OAEP cannot carry the place of the secret, so its hash goes in front of the key.
        return _raw(self._ask(f"/{version}/wrapkey", {"alg": "RSA-OAEP-256", "value": _b64(hashlib.sha256(bound).digest() + data)})["value"])

    def unwrap(self, version: str, data: bytes, bound: bytes) -> bytes:
        plain = _raw(self._ask(f"/{version}/unwrapkey", {"alg": "RSA-OAEP-256", "value": _b64(data)})["value"])
        if not hmac.compare_digest(plain[:32], hashlib.sha256(bound).digest()):
            raise KeyProblem("A saved key was moved from another place.")
        return plain[32:]

    def rotate(self) -> None:
        self._ask("/rotate", {})


class HashiCorpVault:
    """A key of the transit engine. Signs in with a token, an AppRole, or the service account of Kubernetes."""

    prefix = "transit-"

    def __init__(self, address: str, env=os.environ):
        parts = urlsplit(address)
        steps = parts.path.strip("/").split("/")
        if parts.scheme != "https" or len(steps) < 2:
            raise KeyProblem("Name the key like this: hashicorp:https://vault.example.com:8200/transit/KEY")
        self.base, self.mount, self.name = f"{parts.scheme}://{parts.netloc}/v1", "/".join(steps[:-1]), steps[-1]
        self.env, self.token, self.ends, self.lock = env, "", 0.0, threading.Lock()

    def _header(self) -> dict:
        env = self.env
        with self.lock:
            if self.ends < time.time() + 60:
                if env.get("VAULT_TOKEN"):
                    self.token, self.ends = env["VAULT_TOKEN"], time.time() + 3600
                else:
                    if env.get("VAULT_ROLE_ID"):
                        path, body = "approle", {"role_id": env["VAULT_ROLE_ID"], "secret_id": env.get("VAULT_SECRET_ID", "")}
                    elif env.get("VAULT_KUBERNETES_ROLE"):
                        path, body = "kubernetes", {"role": env["VAULT_KUBERNETES_ROLE"], "jwt": Path("/var/run/secrets/kubernetes.io/serviceaccount/token").read_text(encoding="utf-8")}
                    else:
                        raise KeyProblem("Set VAULT_ROLE_ID and VAULT_SECRET_ID, VAULT_KUBERNETES_ROLE, or VAULT_TOKEN.")
                    found = net.request_json(f"{self.base}/auth/{path}/login", data=body, timeout=10, allow_private=True)["auth"]
                    self.token, self.ends = found["client_token"], time.time() + max(120, found.get("lease_duration") or 0)
        space = env.get("VAULT_NAMESPACE")
        return {"X-Vault-Token": self.token, **({"X-Vault-Namespace": space} if space else {})}

    def _ask(self, path: str, data: dict | None = None) -> dict:
        try:
            return net.request_json(f"{self.base}/{self.mount}/{path}", data=data, headers=self._header(), timeout=10, allow_private=True).get("data", {})
        except ServiceError as exc:
            if exc.upstream_status in (401, 403):
                self.ends = 0  # the token may have ended early, so the next try signs in again
            raise

    def newest(self) -> str:
        return str(self._ask("keys/" + self.name)["latest_version"])

    def wrap(self, version: str, data: bytes, bound: bytes) -> bytes:
        found = self._ask("encrypt/" + self.name, {"plaintext": base64.b64encode(data).decode(), "associated_data": base64.b64encode(bound).decode(), "key_version": int(version)})
        return found["ciphertext"].encode()

    def unwrap(self, version: str, data: bytes, bound: bytes) -> bytes:
        return base64.b64decode(self._ask("decrypt/" + self.name, {"ciphertext": data.decode(), "associated_data": base64.b64encode(bound).decode()})["plaintext"])

    def rotate(self) -> None:
        self._ask(f"keys/{self.name}/rotate", {})


class RemoteKeys:
    """Adds the short memory, and still opens what an older key file has sealed."""

    def __init__(self, service, older=None):
        self.service, self.older, self.lock = service, older, threading.Lock()
        self.name, self.asked = "", 0.0
        self.kept: OrderedDict[bytes, tuple[float, bytes]] = OrderedDict()
        self.problem: tuple[float, str] | None = None  # when the service last failed, for the administrator's page

    def _call(self, work, *values):
        for attempt in (0, 1):
            try:
                result = work(*values)
                self.problem = None
                return result
            except (KeyProblem, KeyError, ValueError, TypeError) as exc:
                raise exc if isinstance(exc, KeyProblem) else KeyProblem("The key service sent an answer that makes no sense.") from None
            except AppError as exc:
                if attempt:
                    self.problem = (time.time(), str(exc))
                    raise KeyProblem(DOWN) from None
                time.sleep(0.2)

    def active(self) -> str:
        if self.asked < time.time() - NAMES_FOR:
            try:
                self.name = self.service.prefix + self._call(self.service.newest)
            except KeyProblem:
                if not self.name:  # keep working with the version that is known
                    raise
            self.asked = time.time()
        return self.name

    def wrap(self, name: str, data: bytes, bound: bytes) -> bytes:
        wrapped = self._call(self.service.wrap, name.removeprefix(self.service.prefix), data, bound)
        self._keep(wrapped, bound, data)
        return wrapped

    def unwrap(self, name: str, data: bytes, bound: bytes) -> bytes:
        if not name.startswith(self.service.prefix):
            if not self.older:
                raise KeyProblem("This key was saved with a key file. Set ASTRAFORGE_KEY_FILE until everything is sealed again.")
            return self.older.unwrap(name, data, bound)
        with self.lock:
            found = self.kept.get(self._place(data, bound))
        if found and found[0] > time.time():
            return found[1]
        plain = self._call(self.service.unwrap, name.removeprefix(self.service.prefix), data, bound)
        self._keep(data, bound, plain)
        return plain

    @staticmethod
    def _place(wrapped: bytes, bound: bytes) -> bytes:
        return hashlib.sha256(len(bound).to_bytes(4, "big") + bound + wrapped).digest()

    def _keep(self, wrapped: bytes, bound: bytes, plain: bytes) -> None:
        with self.lock:
            self.kept[self._place(wrapped, bound)] = (time.time() + CACHE, plain)
            while len(self.kept) > KEPT:
                self.kept.popitem(last=False)

    def add(self) -> str:
        self._call(self.service.rotate)
        self.asked = 0
        return self.active()

    def forget(self, used: set[str]) -> list[str]:
        """Old versions stay in the service. Remove them there, after the backups that need them are gone."""
        return []


def open_service(address: str, older=None) -> RemoteKeys:
    """`azure:https://…` or `hashicorp:https://…`"""
    kind, _, rest = address.partition(":")
    if kind not in ("azure", "hashicorp"):
        raise KeyProblem("ASTRAFORGE_KEY_SERVICE starts with azure: or hashicorp:")
    return RemoteKeys(AzureKeyVault(rest) if kind == "azure" else HashiCorpVault(rest), older)
