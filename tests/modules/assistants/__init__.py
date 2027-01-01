# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts

facts = Facts(
    routes={"POST /api/mcp": "app.use", "GET /api/assistants": "app.use", "PUT /api/assistants": "app.ai"},
    no_event={"POST /api/mcp"},
    changes=lambda do: do("PUT /api/assistants", {"level": "public"}),
)
