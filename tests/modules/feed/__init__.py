# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts


def changes(do):
    do("PUT /api/feed", {"on": False, "kind": "https", "address": "https://logs.example.com/x", "secret": "SECRET"})


facts = Facts(
    routes={"GET /api/feed": "app.system", "PUT /api/feed": "app.system", "POST /api/feed/test": "app.system"},
    no_event={"POST /api/feed/test"},
    changes=changes,
)
