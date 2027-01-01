"""Pair synthetic Merchant API inputs with Woo administrator REST records from the same shop."""

import argparse
import json

from tools.sale_times import require

from .launch import REPORT, shop

PAIR = REPORT.with_name("launch-woo-pair.json")
ADMIN = REPORT.with_name("launch-woo-admin.json")
AT = "2032-01-01T01:02:17Z"


def measure():
    with shop() as ask:
        ids = ask("launch", op="seed")["ids"]
        require(ask("launch", op="pretty") == {"ok": True})
        result = ask("launch", op="admin", ids=ids)
    audit = result.pop("audit")
    print(audit, result.get("error"))
    require(
        audit["status"] == 200
        and audit["guest"] in (401, 403)
        and audit["permitted"] is True
    )
    require(len(result["products"]) == len(result["admin"]) == 5)
    for item in result["admin"]:
        require(set(item) == set(audit["query"]["_fields"].split(",")))
    return result | {"at": AT}, audit


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", required=True, action="store_true")
    cli.parse_args()
    data, audit = measure()
    PAIR.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    ADMIN.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n")
