# SPDX-License-Identifier: AGPL-3.0-only
from tests.modules import Facts

ID = "83ef208a-0396-4893-9d4f-d36efbffc8bd"


def changes(do):
    do("PUT /api/purview", {"on": False, "tenant": ID, "client": ID, "secret": "SECRET", "away": "stop"})


facts = Facts(
    routes={"GET /api/purview": "app.ai", "PUT /api/purview": "app.ai", "POST /api/purview/test": "app.ai"},
    no_event={"POST /api/purview/test"},
    changes=changes,
)
