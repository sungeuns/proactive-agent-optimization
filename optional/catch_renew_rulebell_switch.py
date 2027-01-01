"""Paired policy switches. Same order, stock, holds and URLs within each triple."""

import gzip
import json
import sys
from collections import Counter
from itertools import product

from . import catch_renew_rulebell_capture as lab
from . import catch_renew_twinbell as base
from .catch_renew_readycast import exact, need, old, stamps

FILE = lab.ROOT / "results/measured/catch-renew-rulebell-switch.json.gz"
FILES = (
    "optional/catch_renew_rulebell_switch.py",
    "research/catch-renew-rulebell-switch-plan.ko.md",
)


def sources():
    return lab.sources() | {
        f: old.lab.digest((lab.ROOT / f).read_bytes()) for f in FILES
    }


def triples():
    for n in (4, 7):
        for pool in lab.POOLS:
            for i, j in product(range(n + 1), repeat=2):
                if pool == "shared" and i + j > n:
                    continue
                rules = (
                    ("two", "sum3", "two")
                    if (i + j + n) % 2
                    else ("sum3", "two", "sum3")
                )
                yield [
                    lab.scenario(pool, n, (rule, i, j), 96000, ((2, 2),))
                    for rule in rules
                ]


def measure():
    snapshot = sources()
    rows = []
    with lab.launch(lab.store.command(False), {"PATH": "/usr/bin:/bin"}) as shop:
        setup = lab.trial.read(shop)
        need(setup["ready"] and not setup["reverse"])
        for i, group in enumerate(triples(), 1):
            for request in group:
                shop.stdin.write((json.dumps(request) + "\n").encode())
                shop.stdin.flush()
                rows.append({"request": request, "store": lab.trial.read(shop)})
            if i % 50 == 0:
                print("switch", i, flush=True)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = lab.trial.read(shop)
    exact(snapshot, sources())
    return {"setup": setup, "rows": rows, "close": close, "sources": snapshot}


def inspect(doc):
    exact(doc["sources"], sources())
    setup = doc["setup"]
    exact(
        [setup["ready"], setup["reverse"], setup["version"]["woocommerce"]],
        [True, False, "11.4.1"],
    )
    rows = iter(doc["rows"])
    stats = Counter()
    previous = 0
    for group in triples():
        observed = []
        for req in group:
            row = next(rows)
            exact(row["request"], req)
            r = row["store"]
            n = req["stock"]
            h = req["hold"]
            pool = req["pool"]
            held = [sum(h), sum(h)] if pool == "shared" else h
            free = [n - v for v in held]
            exact([r["stock"], r["held"], r["free"]], [[n, n], held, free])
            stamps(previous, r["before"], r["after"])
            (cart,) = r["carts"]
            for key in ("html", "api", "seller"):
                stamps(
                    r["after"],
                    r[key + "Start"],
                    r[key + "End"],
                    cart["cartStart"],
                    cart["cartEnd"],
                )
            previous = cart["cartEnd"]
            possible = base.validate_cart(cart, [2, 2], 96000, False)
            stock = free[0] >= 4 if pool == "shared" else min(free) >= 2
            exact(possible, stock and req["rule"] == "two")
            menu = lab.choices.rules.parse(r["seller"].encode())
            exact(menu["units"], [96000, 96000])
            result = lab.choices.choose(menu, list(lab.SKUS), 2, 2, 4000, 388000)
            exact(result["enough"], possible)
            signature = base.signature(r)
            observed.append((possible, signature, r["html"], menu))
        first, second, third = observed
        exact([first[0], first[3]], [third[0], third[3]])
        changed = first[0] != second[0]
        same = first[1] == second[1] == third[1]
        whole = same and first[2] == second[2] == third[2]
        exact(first[3] != second[3], changed)
        stats["triples"] += 1
        stats["samePublic"] += same
        stats["sameWhole"] += whole
        stats["changes"] += changed
        stats["changesSamePublic"] += same and changed
        stats["changesSameWhole"] += whole and changed
        stats["opened"] += changed and second[0]
        stats["closed"] += changed and first[0]
        stats[pool] += changed
    need(next(rows, None) is None)
    exact(
        doc["close"],
        {"closed": True, "counts": [0, 0, 0], "ticks": 3 * stats["triples"]},
    )
    return dict(stats)


if __name__ == "__main__":
    need(sys.argv[1:] == ["--capture"] and not FILE.exists())
    doc = measure()
    buf = gzip.compress(old.lab.canonical(doc), mtime=0)
    with FILE.open("xb") as f:
        f.write(buf)
    print("switch", old.lab.digest(buf), flush=True)
    print(inspect(doc))
