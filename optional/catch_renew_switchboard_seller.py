"""Reconstruct expected Bulletin rows and audit Switchboard measurements offline."""

import json
from hashlib import sha256

from . import catch_renew_switchboard_seller_live as live
from .catch_renew_bulletin_native_live import ROOT, base, need

OUT = ROOT / "results/catch-renew-switchboard-seller.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "1e9ca876bd577d6d4f860611d40bad4c1304e7eccae9f4c6700ce231933c8b6c"


def same(a, b):
    need(
        json.dumps(a, sort_keys=True, allow_nan=False)
        == json.dumps(b, sort_keys=True, allow_nan=False)
    )


def expected(t, ids):
    # Expected public state is independent of filesystem and hook counters.
    def row(i=0, price=94000, fee=5500, available=True, start=-600, end=3700):
        return [
            ids[i],
            f"CL-{i + 1:02d}",
            120000,
            price,
            fee,
            available,
            price,
            t + start,
            t + end,
        ]

    current = [row()]
    sale = [row(i, 96000, start=-300, end=3600) for i in range(64)]
    return [
        ("read", 0, []),
        ("outside", 64, []),
        ("metadata", 0, []),
        ("title", 64, []),
        ("noop", 64, []),
        ("schedule", 1, []),
        ("launch", 1, [row(price=95000, fee=5000, end=3600)]),
        ("extend", 1, [row(price=95000, fee=5000)]),
        ("reprice", 1, [row(fee=5000)]),
        ("direct", 1, [row(fee=5000, available=False)]),
        ("restock", 1, [row(fee=5000)]),
        ("quantity", 1, [row(fee=5000)]),
        ("repeat", 1, [row(fee=5000)]),
        ("shipping", 0, current),
        ("virtual", 1, [row(fee=0)]),
        ("physical", 1, current),
        ("private", 1, []),
        ("publish", 1, current),
        ("password", 0, []),
        ("unlock", 0, current),
        ("hide", 1, []),
        ("show", 1, current),
        ("cancel", 1, []),
        ("bulk", 64, sale),
        ("read", 0, sale),
        ("delete", 0, sale[1:]),
        ("clear", 63, []),
        ("recovery", 1, []),
    ]


def derive(data):
    same(
        sorted(data),
        sorted(("inputs", "packages", "versions", "ids", "t", "events", "guards")),
    )
    same(data["inputs"], live.pins())
    same(data["packages"], base.runtime.PACKAGES)
    same(
        data["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    t, ids = data["t"], data["ids"]
    need(type(t) is int and 0 < t < 4102444800 - 3700)
    need(
        len(ids) == 64
        and all(type(pid) is int and 0 < pid <= 2147483647 for pid in ids)
        and sorted(set(ids)) == ids
    )
    guards = [
        "open",
        "foreign",
        "symlink",
        "hardlink",
        "mode",
        "duplicate",
        "public",
        "alias",
        "missing",
    ]
    same(data["guards"], [[name, 1, 0, 93000 + i] for i, name in enumerate(guards)])
    previous = ([], None)
    signals = saves = changes = requests = 0
    skipped = []
    save_only_extra = []
    missed = []
    extra = []
    batches = []
    for (name, count, rows), event in zip(
        expected(t, ids), data["events"], strict=True
    ):
        when = t + 1800 if name == "schedule" else None
        # The final guard saved a live offer immediately before recovery.
        change = name == "recovery" or previous != (rows, when)
        previous = rows, when
        signal = change or name == "quantity"
        signals += event["moves"]
        saves += event["saves"]
        requests += int(event["saves"] > 0)
        changes += int(change)
        if change and not event["saves"]:
            skipped.append(name)
        if event["saves"] and not change:
            save_only_extra.append(name)
        if event["changed"] and not change:
            extra.append(name)
        if not event["changed"] and change:
            missed.append(name)
        if event["changed"] and count > 1:
            batches.append([name, count, event["moves"]])
        same(
            event,
            {
                "name": name,
                "saves": count,
                "moves": int(signal),
                "changed": signal,
                "bytes": 33 if signals else 0,
                "status": 200,
                "private": 0,
                "rows": len(rows),
                "first": rows[0] if rows else None,
                "next": when,
                "digest": sha256(
                    json.dumps(rows, separators=(",", ":")).encode()
                ).hexdigest(),
            },
        )
    return {
        "versions": data["versions"],
        "products": len(ids),
        "operations": len(data["events"]),
        "bulletinChanges": changes,
        "wooSaves": saves,
        "wooSaveRequests": requests,
        "extraBySaveOnly": save_only_extra,
        "missedBySaveOnly": skipped,
        "ticks": signals,
        "missedBySwitchboard": missed,
        "extraTicks": extra,
        "batches": batches,
        "refusedDestinationsOrConfig": guards,
    }


def repeat(traces):
    first, second = traces
    report = derive(first)
    same(report, derive(second))
    need(first["t"] < second["t"])
    return {"runs": 2, "perRun": report}


def check():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    report = {"source": PIN, **repeat(json.loads(raw))}
    same(report, json.loads(OUT.read_bytes()))
    return report


if __name__ == "__main__":
    result = check()["perRun"]
    print(
        f"Switchboard ×2 | each {result['products']} products | {result['wooSaves']} Woo saves | "
        f"{result['ticks']} ticks | {result['bulletinChanges']} bulletin changes | "
        f"{len(result['refusedDestinationsOrConfig'])} refused configurations"
    )
