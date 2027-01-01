# SPDX-License-Identifier: AGPL-3.0-only
"""Describes the API from the list of routes, so that the description cannot fall behind."""

from __future__ import annotations

import re

from . import __version__, access

SESSION_ONLY = {
    "/api/account/password",
    "/api/account/sign-out-everywhere",
    "/api/tokens",
    "/api/tokens/<id>",
    "/api/device",
    "/api/device/look",
    "/api/approvals/<id>/confirm",
}
HIDDEN = ("/api/identity", "/api/clients", "/api/chatgpt", *SESSION_ONLY)


def describe(routes) -> dict:
    paths: dict = {}
    for r in routes:
        if r.path.startswith(HIDDEN) or access.ORGANIZATION & set(r.permissions):
            continue
        path = re.sub(r"<(\w+)>", r"{\1}", r.path.replace("/api/", "/api/v1/", 1))
        words = r.function.__name__.replace("_", " ").strip()
        note = " ".join((r.function.__doc__ or "").split())
        item: dict = {
            "operationId": f"{r.method.lower()}_{re.sub(r'[^a-z0-9]+', '_', path.lower()).strip('_')}",
            "tags": [r.path.split("/")[2]],
            "summary": words[0].upper() + words[1:],
            "description": (note + " " if note else "") + "Permissions: " + ", ".join(r.permissions),
            "x-permissions": list(r.permissions),
            "responses": {
                "200": {"description": "Done", "content": {"application/json": {"schema": {}}}},
                "default": {"$ref": "#/components/responses/Problem"},
            },
        }
        owner = re.match(r"astraforge\.modules\.(\w+)", r.function.__module__)
        if owner:
            item["x-module"] = owner[1]  # missing when that module was left out
        named = re.findall(r"<(\w+)>", r.path)
        item["parameters"] = [
            {"name": n, "in": "path", "required": True, "schema": {"type": "string"}} for n in named
        ] + [{"$ref": "#/components/parameters/Team"}]
        if r.method != "GET":
            item["requestBody"] = {"content": {"application/json": {"schema": {"type": "object"}}}}
        paths.setdefault(path, {})[r.method.lower()] = item
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "AstraForge Convergence",
            "version": "1",
            "summary": f"Written by version {__version__}",
            "license": {"name": "AGPL-3.0-only", "identifier": "AGPL-3.0-only"},
        },
        "servers": [{"url": "/"}],
        "security": [{"token": []}],
        "paths": dict(sorted(paths.items())),
        "components": {
            "securitySchemes": {
                "token": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "A personal token, a device token, or one from /oauth/token",
                }
            },
            "parameters": {
                "Team": {
                    "name": "AstraForge-Team",
                    "in": "header",
                    "required": False,
                    "description": "Limits the request to one team. New records go to it.",
                    "schema": {"type": "string"},
                }
            },
            "responses": {
                "Problem": {
                    "description": "The request was refused or failed",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {"error": {"type": "string"}},
                                "required": ["error"],
                            }
                        }
                    },
                }
            },
        },
    }
