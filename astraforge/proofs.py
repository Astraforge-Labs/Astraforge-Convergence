# SPDX-License-Identifier: AGPL-3.0-only
"""Proof that a fix worked: the result of a comparison, kept with its signature."""

from __future__ import annotations

import datetime
import json
import time

from . import access
from .db import Database, new_id
from .history import log
from .signing import Signer, plain


class Proofs:
    def __init__(self, db: Database, signer: Signer):
        self.db, self.signer = db, signer

    def keep(self, result: dict) -> dict:
        """Keeps the result of a comparison with its signature."""
        kept = {
            k: result[k] for k in ("repo", "before", "after", "complete", "reasons", "totals", "checks", "checks_after")
        }
        kept |= {
            "items": [
                {
                    "result": i["result"],
                    **{
                        k: (i["before"] or i["after"])[k]
                        for k in ("rule", "title", "path", "line", "severity", "fingerprint")
                    },
                }
                for i in result["items"]
            ],
            "time": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "by": access.current().name,
        }
        with (
            self.db.read() as db
        ):  # everyone in the team reads a proof later, also those who may not know of a confidential issue
            closed = {
                r["fingerprint"]
                for r in db.execute(
                    "SELECT fingerprint FROM findings WHERE scan_id IN (?,?) AND closed<>''",
                    (result["before"]["id"], result["after"]["id"]),
                ).fetchall()
            }
        if left_out := [i for i in kept["items"] if i["fingerprint"] in closed]:
            kept["items"] = [i for i in kept["items"] if i["fingerprint"] not in closed]
            kept["left_out"] = len(left_out)
        proof, data = new_id(), plain(kept)
        signature = self.signer.sign(data)
        with self.db.write() as db:
            db.execute(
                "INSERT INTO proofs VALUES(?,?,?,?,?,?)",
                (proof, result["team"], result["repo"], data.decode(), signature, time.time()),
            )
            log(
                db,
                "proof.kept",
                f"{result['repo']} {result['before']['branch']} and {result['after']['branch']}",
                f"{result['totals'].get('fixed', 0)} fixed" if result["complete"] else "not complete",
                result["team"],
                proof,
            )
        return {"id": proof}

    def read(self, proof: str) -> dict:
        row = self.db.one("SELECT * FROM proofs WHERE id=?", proof)
        access.reach(row and row["team_id"], "scan.read", ("scan",), "That result does not exist any more.")
        return {
            **json.loads(row["content"]),
            "id": proof,
            "signature": row["signature"],
            "valid": self.signer.valid(row["content"].encode(), row["signature"]),
        }
