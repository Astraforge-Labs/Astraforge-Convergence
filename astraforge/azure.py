# SPDX-License-Identifier: AGPL-3.0-only
"""How AstraForge signs in to Azure without a password: with the identity of the server itself. The key vault and the place for files use it."""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import net
from .errors import ServiceError


class AzureIdentity:
    """A token for one kind of service: managed identity, workload identity, or an application with a secret."""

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
                form |= {
                    "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                    "client_assertion": Path(env["AZURE_FEDERATED_TOKEN_FILE"]).read_text(encoding="utf-8").strip(),
                }
            else:
                form["client_secret"] = env["AZURE_CLIENT_SECRET"]
            return net.request_json(
                f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token", form=urlencode(form), timeout=10
            )
        query = {"resource": self.RESOURCE, **({"client_id": client} if client else {})}
        if env.get("IDENTITY_ENDPOINT"):  # Container Apps and App Service
            parts = urlsplit(env["IDENTITY_ENDPOINT"])
            return self._local(
                parts.hostname,
                parts.port or 80,
                parts.path,
                {**query, "api-version": "2019-08-01"},
                {"X-IDENTITY-HEADER": env.get("IDENTITY_HEADER", "")},
            )
        return self._local(
            "169.254.169.254",
            80,
            "/metadata/identity/oauth2/token",
            {**query, "api-version": "2018-02-01"},
            {"Metadata": "true"},
        )  # a virtual machine

    @staticmethod
    def _local(host: str, port: int, path: str, query: dict, headers: dict) -> dict:
        """The identity service on this machine. `net` refuses such addresses for everything else."""
        link = http.client.HTTPConnection(host, port, timeout=5)
        try:
            link.request("GET", path + "?" + urlencode(query), headers=headers)
            reply = link.getresponse()
            body = reply.read(100_000)
            if reply.status != 200:
                raise ServiceError("This server has no managed identity that may use this service.")
            return json.loads(body)
        except (OSError, http.client.HTTPException, ValueError):
            raise ServiceError("The managed identity of this server did not answer.") from None
        finally:
            link.close()
