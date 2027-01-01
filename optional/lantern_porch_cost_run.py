"""Compare like-for-like encoded bodies for preflight checks in an isolated shop."""

import gzip
from dataclasses import asdict
from http.client import HTTPResponse
from unittest.mock import patch

from .lantern_porch_run import (
    CASES,
    b,
    d,
    desk,
    e,
    guard,
    millis,
    p,
    require,
    s,
    scale,
    shop,
    t,
    x,
)

PLAN = "research/lantern-porch-cost-plan.ko.md"
LEVELS = (1, 6, 9)


def sources():
    from .lantern_porch_run import sources as parent

    return parent() | {
        name: e.sha(name)
        for name in (
            PLAN,
            "optional/lantern_porch_cost_run.py",
            "optional/lantern_cart_http.py",
        )
    }


def lengths(raw):
    return [len(raw)] + [
        len(gzip.compress(raw, compresslevel=n, mtime=0)) for n in LEVELS
    ]


def read_cart(box):
    original = HTTPResponse.read
    sizes = []

    def observe(resp, *args, **kwargs):
        raw = original(resp, *args, **kwargs)
        require(
            resp.status == 200 and resp.getheader("Content-Encoding") == "gzip",
            "Expected gzip",
        )
        sizes.append(lengths(gzip.decompress(raw)))
        return raw

    records = []
    with patch.object(HTTPResponse, "read", observe):
        data = desk.read(box, records, "cart")
    address = data["shipping_address"]
    require(
        address["country"] == "KR" and address["postcode"] == "04524",
        "Lost destination",
    )
    require(len(sizes) == len(records) == 1, "Extra response")
    return {"sizes": sizes[0], "response": records[0], "destination": True}


def read_page(box):
    html, audit = box.page("same")
    return {"sizes": lengths(html), "response": audit}


def trial(ask, client, ids, page, seen, i, kind):
    stock = t.control(ask, client, "base")
    source = s.control(ask, client, "create", limit=0, members=s.CATALOG, seconds=30)
    code = source["code"]
    watches = s.watches(ids, millis(), s.DESC, guard.PRICE)
    lines = s.lines(ids, 51, 52)
    owner = b.Grant(d.agent.Plan(page, watches, True, 1), "json", "first", 1)
    pairs = []
    for n in range(4):
        order = ("cart", "page") if (i + n) % 2 == 0 else ("page", "cart")
        boxes = {}
        first = {}
        for key in order:
            box = boxes[key] = p.Basket(client, owner, lines, source)
            _, first[key], receipt = box.initial(seen, None)
            require(
                receipt is None and box.headers["Cart-Token"] in seen, "Guest binding"
            )
        pairs.append((order, boxes, first))
    cap = (
        s.control(ask, client, "edit", limit=2, code=code, members=s.CATALOG)
        if kind == "cap"
        else None
    )
    changed = t.control(
        ask, client, kind if kind in ("rise", "fall", "one", "none") else "read"
    )
    observations = []
    for order, boxes, first in pairs:
        out = {
            key: (read_cart if key == "cart" else read_page)(boxes[key])
            for key in order
        }
        observations.append({"first": first, "order": list(order), "opened": out})
    check = t.control(ask, client, "read")
    reset = t.control(ask, client, "base")
    drop = s.control(ask, client, "drop")
    require(drop["finish"] < source["end"] * 1000, "Late observation")
    print(
        kind,
        [
            (o["opened"]["cart"]["sizes"][2], o["opened"]["page"]["sizes"][2])
            for o in observations
        ],
        flush=True,
    )
    return {
        "kind": kind,
        "stock": stock,
        "source": source,
        "cap": cap,
        "changed": changed,
        "check": check,
        "reset": reset,
        "drop": drop,
        "pairs": observations,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", p.router),
        shop.shop() as (ask, versions, client, setup),
    ):
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        catalog = scale.catalog(client, setup["ids"])
        ask("versions", porch="prepare")
        seen = set()
        rows = [
            trial(ask, client, setup["ids"], pages[2], seen, i, k)
            for i, k in enumerate(CASES[:-1])
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "porch-cost",
            "sources": hashes,
            "versions": versions,
            "setup": setup,
            "pages": [asdict(page) for page in pages],
            "vary": vary,
            "catalog": catalog,
            "rows": rows,
            "guests": len(seen),
            "requests": client.count + sum(len(row["pairs"]) for row in rows),
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
