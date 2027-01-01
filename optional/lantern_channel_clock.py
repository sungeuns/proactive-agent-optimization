"""Contrast public native product queries on three fresh WordPress time zones."""

import sys
import tempfile
import time

from . import lantern_channel_shop as s
from .lantern_discovery import sha

ZONES = ("Asia/Seoul", "UTC", "America/New_York")
SAMPLE = (0, 6, 12, 18, 25, 33)


def sources():
    names = (
        "research/lantern-channel-plan.ko.md",
        s.PHP,
        s.lab.PHP,
        s.lab.PUBLISHER,
        s.lab.BASE,
        s.lab.EXTRA,
        "optional/lantern_channel_shop.py",
        "optional/lantern_channel_clock.py",
        "optional/lantern_bulletin_shop.py",
        "optional/lantern_cart_http.py",
        "optional/lantern_cart.php",
        "optional/woo/turns_batch.php",
        "optional/woo/quote_http.py",
        "optional/woo/turns_batch.py",
        "optional/woo/runtime.py",
        "optional/woo/bootstrap.php",
        "optional/woo/fixture.php",
    )
    return {name: sha(name) for name in names}


def routes(ids, cut):
    return {
        "list": s.path(ids),
        "sale": s.path(ids, sale=True),
        "local": s.path((), cut),
        "gmt": s.path((), cut, "modified_gmt"),
        "overlap": s.path((), cut - 1),
        "gmtOverlap": s.path((), cut - 1, "modified_gmt"),
        "namedOverlap": s.path(ids, cut - 1),
    }


def measure(zone):
    from datetime import datetime, timezone

    s.require(zone in ZONES, "Unsupported zone")
    hashes = sources()
    catalog = s.lab.corpus()
    rows = []
    with s.shop(zone, 99) as (ask, versions, client, ids):
        base, warm = s.fetch(client, s.path(ids))
        s.require(
            [r["id"] for r in base] == ids
            and base[0]["sku"] == s.lab.SKU
            and base[0]["short_description"] == "",
            "Catalog",
        )
        time.sleep(2.1)
        for j, i in enumerate(SAMPLE):
            case = catalog[i]
            issued = s.publish(ask, client, case)
            cut = int(
                datetime.fromisoformat(issued["utc"])
                .replace(tzinfo=timezone.utc)
                .timestamp()
            )
            logs = {}
            probes = list(routes(ids, cut).items())
            for key, url in probes[::-1] if j % 2 else probes:
                items, bill = s.fetch(client, url)
                hits = [r for r in items if r["id"] == client.pid]
                s.require(
                    len(hits) <= 1
                    and all(
                        r == base[ids.index(r["id"])]
                        for r in items
                        if r["id"] in ids[1:]
                    ),
                    "Unrelated changes",
                )
                logs[key] = {
                    **bill,
                    "ids": [r["id"] for r in items],
                    "product": hits[0] if hits else None,
                }
            rows.append(
                {"case": case["id"], "seller": issued, "cut": cut, "reads": logs}
            )
            print(zone, case["id"], {k: v["n"] for k, v in logs.items()}, flush=True)
        s.require(hashes == sources(), "Source drift")
        return {
            "sources": hashes,
            "versions": versions,
            "ids": ids,
            "initial": base[0],
            "warm": warm,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "rows": rows,
        }


def keep(data):
    with tempfile.NamedTemporaryFile(
        prefix="ow-channel-", suffix=".json", delete=False
    ) as f:
        f.write(s.lab.h.lab.canonical(data))
        print(f.name, flush=True)


if __name__ == "__main__":
    for zone in sys.argv[1:]:
        keep(measure(zone))
