"""Local-only single-SKU cart freshness experiment, without orders or alerts."""

import argparse
import json
from unittest.mock import patch

from tools.sale_times import require

from . import scarcity as lab

REPORT = lab.REPORT.with_name("handoff-woo.json")
CHANGES = ("same", "shipping", "flush", "class", "up", "down", "regular", "empty")
ROLE = "if ($role==='handoff') {require __DIR__.'/handoff.php'; exit(1);}\n"


def measure():
    sessions = set()
    rows = []
    start = lab.ms()
    with (
        patch.object(lab, "ROLE", lab.ROLE + ROLE),
        patch.object(
            lab, "ENTRY", lab.ENTRY + lab.ENTRY.replace("scarcity", "handoff")
        ),
        lab.shop() as ask,
    ):
        versions = ask("versions")

        def now():
            return lab.ms() - start

        def edit(name, hidden):
            left = now()
            state = ask("handoff", op="edit", change=name, hidden=hidden)
            return {"begin": left, "done": now(), "state": state}

        def get(path, key=None, other=False):
            left = now()
            raw = ask("handoff", op="rest", path=path, key=key, other=other)
            right = now()
            body = json.loads(raw["raw"])
            log = [
                path,
                left,
                right,
                raw["status"],
                raw["request"],
                len(raw["raw"].encode()),
            ]
            return body, raw["key"], log, raw["rates"]

        def product():
            items, _, log, _ = get("products")
            require(log[3] == 200 and len(items) == 1)
            return {"call": log, "product": items[0]}

        def cart(key=None, other=False):
            calls = []
            rates = []
            paths = (
                ("cart",) if key else ("cart", "cart/update-customer", "cart/add-item")
            )
            for path in paths:
                body, key, log, recalculated = get(path, key, other)
                calls.append(log)
                rates.append(recalculated)
                if len(paths) > 1 and path != "cart/add-item":
                    require(
                        log[3] == 200
                        and key
                        and not body["items"]
                        and not body["errors"]
                    )
                    if path == "cart":
                        require(key not in sessions)
                        sessions.add(key)
            seen = lab.observe(body, log[3])
            if log[3] in (200, 201):
                addr = body["shipping_address"]
                require(addr["country"] == ("JP" if other else "KR"))
                require(
                    addr["postcode"].replace("-", "")
                    == ("1000001" if other else "04524")
                )
                seen["selected"] = [
                    r["price"]
                    for p in body["shipping_rates"]
                    for r in p["shipping_rates"]
                    if r["selected"]
                ]
                seen["calculated"] = body["has_calculated_shipping"]
            return {"calls": calls, "rates": rates, "seen": seen}, key

        for hidden in (False, True):
            for change in CHANGES:
                row = {
                    "hidden": hidden,
                    "change": change,
                    "reset": edit("reset", hidden),
                    "before": product(),
                }
                row["confirmed"], key = cart()
                require(key and row["confirmed"]["seen"]["valid"])
                row["edit"] = edit(change, hidden)
                row["after"] = product()
                for who in ("fresh", "old") if hidden else ("old", "fresh"):
                    row[who], _ = cart(key if who == "old" else None)
                row["control"], _ = cart()
                if change in ("same", "shipping"):
                    row["other"], _ = cart(other=True)
                rows.append(row)
                print(
                    change,
                    hidden,
                    row["old"]["seen"].get("total"),
                    row["fresh"]["seen"].get("total"),
                    flush=True,
                )
    return {"versions": versions, "rows": rows, "opened": len(sessions)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true", required=True)
    parser.parse_args()
    result = measure()
    REPORT.write_bytes(lab.sprint.c.compact(result) + b"\n")
