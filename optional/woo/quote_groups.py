"""Run new, independent guest checks after reading a public two-zone offer."""

import argparse
import gzip
import json
from contextlib import nullcontext
from unittest.mock import patch

from tools.quote_scope import decide
from tools.zone_offer import block, render
from tools.zone_quote import plan

from .quote_audit import check_event
from .quote_http import quote_router
from .quote_wire import OUT, Guest, lab, require, totals

RESULT = OUT.with_name("quote-groups.json")
SECOND = RESULT.with_name("quote-groups-compact.json")
CASES = (("narrow", 2), ("half", 16), ("all", 2), ("changed", 2))
ARMS = ("batch_all", "batch_scope", "quote_all", "quote_scope")


def audience(kr):
    return [
        (
            "KR" if i < kr else "JP",
            99000 + 1000 * (i % 6) if i < 32 else 89999 if i < 36 else 100000,
            i < 36,
        )
        for i in range(40)
    ]


def shortlist(seats, public, current):
    # Only this exercise guarantees a single fixed, mandatory coupon and no extras.
    return [
        i
        for i, (zone, cap, grant) in enumerate(seats)
        if grant
        and cap >= 90000
        and (not current or plan(public, zone, "required", 10000, cap)["confirm_first"])
    ]


def publish(public):
    html = render(public, typed=False)
    typed = render(public)
    require(
        block(typed) == public and typed.startswith(html.split("</body>")[0]),
        "Public copy",
    )
    return [
        [len(p.encode()), len(gzip.compress(p.encode(), compresslevel=6, mtime=0))]
        for p in (html, typed)
    ]


def message(snapshot, current):
    # Simulated seller publishes one revision per distinct shipping document.
    fields = {"sku": "UTC", "coupon": "save10", "from": 100, "until": 180}
    notice = fields | {"state": "live", "rev": 1 + int(current != snapshot)}
    terms = fields | {
        "complete": True,
        "rev": 1,
        "minimum_krw": {
            z: plan(snapshot, z, "required", 10000, 200000)["estimated_krw"]["coupon"]
            for z in ("KR", "JP")
        },
    }
    return notice, terms


def shortlist_revision(seats, notice, terms):
    result = []
    for i, (zone, cap, grant) in enumerate(seats):
        w = {
            "sku": "UTC",
            "coupon": "save10",
            "from": 80,
            "until": 190,
            "cap": cap,
            "zone": zone,
            "permit": grant,
        }
        if decide(w, notice, terms, 140) == "check" and cap >= 90000:
            result.append(i)
    return result


def indexed_router(dest, source):
    router = quote_router(dest, source)
    raw = router.read_text()
    require(raw.count("[a-z_,.]") == 1, "Changed path constraint")
    router.write_text(raw.replace("[a-z_,.]", "[a-z0-9_,.]"))
    return router


class Indexed(Guest):
    def path(self, route):
        url = super().path(route)
        if route in lab.PATHS[1:]:
            return url.replace(
                "items,items_count",
                "items.0.id,items.0.sku,items.0.quantity,items_count",
            )
        return url


def measure(second=False):
    require(not (SECOND if second else RESULT).exists(), "Existing group report")
    count = [0]
    rows = []
    override = (
        patch("optional.woo.quote_http.quote_router", indexed_router)
        if second
        else nullcontext()
    )
    with override, lab.fixture(quote_lab=True) as (ask, pid, port, key, metrics):
        for n, (label, kr) in enumerate(CASES):
            seats = audience(kr)
            ask("zones", op="set", country="KR", before_coupon=True)
            ask("zones", op="set", country="JP", before_coupon=label == "all")
            snapshot = ask("zones", op="read", id=pid)
            if label == "changed":
                ask("zones", op="set", country="JP", before_coupon=True)
            current = ask("zones", op="read", id=pid)
            plans = {
                arm: shortlist(
                    seats, snapshot, arm.endswith("_scope") and label != "changed"
                )
                for arm in ARMS
            }
            if second:
                notice, terms = message(snapshot, current)
                plans = {
                    arm: shortlist_revision(
                        seats, notice, terms if arm.endswith("_scope") else None
                    )
                    for arm in ARMS
                }
            if label == "changed":
                plans["quote_stale"] = shortlist(seats, snapshot, True)
            groups = {}
            for arm, ids in (
                reversed(plans.items()) if n % 2 != second else plans.items()
            ):
                batch = arm.startswith("batch")
                samples = []
                for i in ids:
                    zone, cap, _ = seats[i]
                    g = (Indexed if second else Guest)(
                        port, key, pid, metrics, count, batch, batch and second
                    )
                    if batch:
                        g.begin()
                        cart = g.writes(zone, "save10", "batch")["quote"]
                    else:
                        cart = g.preview("quote", zone, "save10")
                    lab.check(cart, 100000, current["zones"][zone], "save10")
                    samples.append(
                        {
                            "i": i,
                            "due": cart["total"],
                            "hit": cart["total"] <= cap,
                            "calls": g.trace,
                        }
                    )
                groups[arm] = samples
                print(label, arm, len(ids), totals(samples)["wire"], flush=True)
            require(current == ask("zones", op="read", id=pid), "Changes during test")
            rows.append(
                {
                    **({"notice": notice, "terms": terms} if second else {}),
                    "label": label,
                    "snapshot": snapshot,
                    "current": current,
                    "html": publish(snapshot),
                    "arms": groups,
                }
            )
        return {"cases": rows, "requests": count[0], "orders": ask("orders")["count"]}


def verify(data, second=False):
    require(data["orders"] == 0 and len(data["cases"]) == len(CASES), "Groups changed")
    summary = []
    calls = 0
    for row, (name, kr) in zip(data["cases"], CASES, strict=True):
        public = row["snapshot"]
        seats = audience(kr)
        require(
            row["label"] == name and row["html"] == publish(public),
            "Wrong public record",
        )
        for label, flag in (
            ("snapshot", name == "all"),
            ("current", name in ("changed", "all")),
        ):
            require(
                row[label]
                == {
                    "price": 100000,
                    "sku": "UTC",
                    "stock": True,
                    "zones": {
                        z: {
                            "minimum": 100000,
                            "fee": 15000,
                            "before_coupon": z == "KR" or flag,
                        }
                        for z in ("KR", "JP")
                    },
                },
                "Unexpected zone",
            )
        if second:
            require(
                (row["notice"], row["terms"]) == message(public, row["current"]),
                "Unexpected seller terms",
            )
        truth = list(range(kr if name in ("narrow", "half") else 32))
        arms = row["arms"]
        require(
            set(arms) == set(ARMS) | ({"quote_stale"} if name == "changed" else set()),
            "Missing arm",
        )
        for arm, entries in arms.items():
            batch = arm.startswith("batch")
            selected = shortlist(
                seats,
                public,
                arm.endswith("_scope") and name != "changed" or arm == "quote_stale",
            )
            require([r["i"] for r in entries] == selected, "Different selection")
            if second and arm != "quote_stale":
                require(
                    selected
                    == shortlist_revision(
                        seats,
                        row["notice"],
                        row["terms"] if arm.endswith("_scope") else None,
                    ),
                    "Revision fallback",
                )
            hits = []
            for item in entries:
                i = item["i"]
                require(
                    item["due"] == (90000 if i in truth else 105000)
                    and item["hit"] is (i in truth),
                    "False decision",
                )
                if item["hit"]:
                    hits.append(i)
                for event, (route, status, callbacks) in zip(
                    item["calls"],
                    (
                        [("cart", 200, 1), ("batch", 207, 4)]
                        if batch
                        else [("lab-quote", 200, 5)]
                    ),
                    strict=True,
                ):
                    check_event(event, route, status, callbacks, batch)
            require(
                hits == (list(range(kr)) if arm == "quote_stale" else truth),
                "Missed qualification",
            )
            m = totals(entries)
            calls += m["http"]
            summary.append(
                [
                    name,
                    arm,
                    len(entries),
                    len(hits),
                    len(truth),
                    m["http"],
                    m["wire"],
                    m["callbacks"],
                    m["sql"],
                    m["cpu_us"],
                ]
            )
    require(calls == data["requests"], "HTTP count")
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    p.add_argument("--compact", action="store_true")
    args = p.parse_args()
    target = SECOND if args.compact else RESULT
    fresh = args.measure
    data = measure(args.compact) if fresh else json.loads(target.read_bytes())
    for line in verify(data, args.compact):
        print(*line)
    if fresh:
        with target.open("xb") as f:
            f.write(lab.canonical(data))
