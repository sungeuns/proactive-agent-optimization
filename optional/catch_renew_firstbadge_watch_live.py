"""Verify the portable Watch.py against actual guest responses, retaining only public test fields."""

import json
import socket
from collections import Counter
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstbadge_watch as watch

from . import catch_renew_firstbadge_batch_live as lab

need = lab.need
ROOT = lab.runtime.ROOT
OUT = ROOT / "results/measured/catch-renew-firstbadge-watch.json"
SLUG = lab.auto.NAME


def sources():
    paths = [
        Path(p.__file__)
        for p in (watch, watch.badge, lab, lab.auto, lab.auto.manual, lab.runtime)
    ]
    paths += [
        lab.auto.PLUGIN,
        Path(__file__).resolve(),
        ROOT / "optional/woo/bootstrap.php",
    ]
    paths += [
        lab.auto.HERE / f"catch_renew_firstbadge_{k}.php"
        for k in ("manual", "auto", "batch")
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}


def minimal(p):
    return {k: p[k] for k in ("id", "sku", "is_in_stock", "is_purchasable")} | {
        "prices": {
            k: p["prices"][k] for k in ("price", "currency_code", "currency_minor_unit")
        },
        "extensions": {SLUG: p["extensions"].get(SLUG, [])},
    }


def match(initial, listing):
    answer = []
    for row in initial:
        data = row["extensions"][SLUG]
        prior = {
            "store": data["store"],
            "sku": row["sku"],
            "id": row["id"],
            "price": int(row["prices"]["price"]),
            "cursor": data["last"],
            "cap": lab.CAP,
            "enabled": True,
        }
        answer.append(
            watch.evaluate(json.dumps({"watch": prior, "products": listing}).encode())
        )
    return answer


def run(ask):
    def change(action, paths):
        need(ask("badge", op="batch", action=action, paths=paths)["saved"])

    def read():
        return json.loads(
            ask(
                "badge", op="batch", action="read", one=0, thin=True, size=lab.N, page=1
            )["body"]
        )

    ask("badge", op="seed")
    ask("badge", op="batch", action="catalog")
    need(ask("badge", op="auto", action="activate")["active"])
    change("record", [[r[0]] for r in lab.PATHS])
    initial = read()
    change("record", lab.PATHS)
    changed = read()
    change("mixed", lab.PATHS)
    stopped = read()
    return {
        "sources": sources(),
        "initial": list(map(minimal, initial)),
        "changed": list(map(minimal, changed)),
        "stopped": list(map(minimal, stopped)),
        "actual": [match(initial, items) for items in (initial, changed, stopped)],
    }


def validate(doc):
    need(doc["sources"] == sources())
    rows = doc["initial"]
    need(
        len(rows) == 24
        and len({r["id"] for r in rows})
        == len({r["extensions"][SLUG]["store"] for r in rows})
        == 24
    )
    actions = ["check" if i % 2 else "quiet" for i in range(24)]
    for k, name in enumerate(("initial", "changed", "stopped")):
        listing = doc[name]
        for i, (base, item) in enumerate(zip(rows, listing, strict=True)):
            need(
                item == minimal(item)
                and base["id"] == item["id"]
                and base["sku"] == item["sku"] == "OW-D" + (str(i) if i else "")
            )
            seq = lab.PATHS[i][:1] if not k else lab.PATHS[i]
            if k == 2 and i < 2:
                need(not item["extensions"][SLUG] and item["is_in_stock"] is (i == 0))
            else:
                need(
                    item["extensions"][SLUG]
                    == lab.fmt.record(
                        base["extensions"][SLUG]["store"], item["sku"], 1, seq
                    )
                )
            need(
                item["prices"]
                == {
                    "price": str(seq[-1]),
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                }
            )
        expected = [["quiet"] * 24, actions, ["unknown", "unknown", *actions[2:]]][k]
        need(match(rows, listing) == doc["actual"][k] == expected)
        need(match(rows, listing[::-1]) == expected)
    return [dict(Counter(row)) for row in doc["actual"]]


if __name__ == "__main__":
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with patch.object(lab, "run", run):
        result = lab.capture()
        validate(result)
        print(json.dumps(result, indent=2))
