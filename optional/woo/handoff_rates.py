"""Separate Sprint experiment. A second untouched session tracks shared invalidation."""

import argparse
import hashlib
import json
import secrets
from unittest.mock import patch

from tools.sale_times import require

from . import handoff as h

lab = h.lab
REPORT = h.REPORT.with_name("handoff-rates.json")
PLUGIN = REPORT.parents[1] / "woocommerce/offerwatch-sprint/offerwatch-sprint.php"
CASES = ("same", "shipping", "flush", "class", "up", "down", "regular", "empty")


def measure():
    rows = []
    sessions = set()
    challenges = set()
    start = lab.ms()
    with (
        patch.object(lab, "ROLE", lab.ROLE + h.ROLE),
        patch.object(
            lab, "ENTRY", lab.ENTRY + lab.ENTRY.replace("scarcity", "handoff")
        ),
        lab.shop() as ask,
    ):
        versions = ask("versions")

        def cart(key=None, guard=False):
            nonce = secrets.token_hex(16) if guard else None
            if guard:
                require(key and nonce not in challenges)
                challenges.add(nonce)
            calls = []
            paths = (
                ("cart",) if key else ("cart", "cart/update-customer", "cart/add-item")
            )
            for path in paths:
                left = lab.ms() - start
                r = ask(
                    "handoff",
                    op="rest",
                    path=path,
                    key=key,
                    other=False,
                    sprint=True,
                    nonce=nonce,
                )
                calls.append(
                    [
                        path,
                        left,
                        lab.ms() - start,
                        r["status"],
                        r["request"],
                        len(r["raw"].encode()),
                    ]
                )
                body = json.loads(r["raw"])
                key = r["key"]
                require(not r["shared_changed"])
                if path != "cart/add-item" and len(paths) > 1:
                    require(key and not body["items"] and not body["errors"])
                    if path == "cart":
                        require(key not in sessions)
                        sessions.add(key)
            row = {
                "calls": calls,
                "rates": r["rates"],
                "echo": bool(r["echo"]) and nonce == r["echo"],
                "private": r["policy"] == "private, no-store",
                "seen": lab.observe(body, r["status"]),
            }
            if body.get("items"):
                item = body["items"][0]
                row["prices"] = [
                    item["prices"].get(k)
                    for k in ("price", "regular_price", "sale_price")
                ]
                row["sale"] = item.get("on_sale")
            return row, key

        for change in CASES:
            ask("handoff", op="edit", change="reset", hidden=False)
            row = {"change": change}
            row["first"], key = cart()
            row["sibling"], sibling = cart()
            row["edit"] = ask("handoff", op="edit", change=change)
            for name, tag in (("old", False), ("tag", True), ("after", False)):
                require(key)
                row[name], key = cart(key, tag)
            row["sentinel"], _ = cart(sibling)
            row["new"], _ = cart()
            rows.append(row)
            print(change, row["tag"]["echo"], row["tag"]["seen"]["total"], flush=True)
    return {
        "versions": versions,
        "plugin": hashlib.sha256(PLUGIN.read_bytes()).hexdigest(),
        "rows": rows,
        "opened": len(sessions),
        "challenges": len(challenges),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--measure", action="store_true", required=True)
    cli.parse_args()
    REPORT.write_bytes(lab.sprint.c.compact(measure()) + b"\n")
