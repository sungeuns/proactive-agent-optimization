"""Stronger one-call comparison. Native UCP with postal fields, no completion."""

import argparse
import json
from unittest.mock import patch

from . import quote_groups as group
from . import quote_ucp as ucp
from .quote_audit import check_event
from .quote_wire import lab, require, totals

OUT = group.RESULT.with_name("quote-groups-native.json")


def measure():
    require(not OUT.exists(), "Existing native groups")
    count = [0]
    cases = []
    with (
        patch("optional.woo.quote_http.quote_router", ucp.native_router),
        lab.fixture(quote_lab=True) as (ask, pid, port, key, metrics),
    ):
        for index, (name, kr) in enumerate(group.CASES):
            seats = group.audience(kr)
            ask("zones", op="set", country="KR", before_coupon=True)
            ask("zones", op="set", country="JP", before_coupon=name == "all")
            snapshot = ask("zones", op="read", id=pid)
            if name == "changed":
                ask("zones", op="set", country="JP", before_coupon=True)
            current = ask("zones", op="read", id=pid)
            notice, terms = group.message(snapshot, current)
            arms = {}
            for filtered in (bool(index % 2), not index % 2):
                ids = group.shortlist_revision(
                    seats, notice, terms if filtered else None
                )
                rows = []
                for i in ids:
                    g = ucp.Native(port, key, pid, metrics, count, True)
                    status, body = g.create(seats[i][0], "save10", "postal")
                    obs = ucp.evidence(status, body, pid, "save10", 100000)
                    raw = metrics.with_name("native-counts").read_text().splitlines()
                    require(len(raw) == count[0], "Missing counter")
                    before, after = json.loads(raw[-1])
                    require(
                        after[0] == g.trace[0]["sessions"]
                        and before[0] + 1 == after[0]
                        and before[1] + 1 == after[1],
                        "Wrong state delta",
                    )
                    rows.append(
                        {"i": i, "observed": obs, "calls": g.trace, "keys": after[1]}
                    )
                arms["native_scope" if filtered else "native_all"] = rows
            require(current == ask("zones", op="read", id=pid), "Store changed")
            cases.append(
                {"label": name, "snapshot": snapshot, "current": current, "arms": arms}
            )
            print(name, count, flush=True)
        return {"cases": cases, "requests": count[0], "orders": ask("orders")["count"]}


def verify(data):
    compact = json.loads(group.SECOND.read_bytes())
    group.verify(compact, True)
    require(data["requests"] == 210 and data["orders"] == 0, "Native operations")
    summary = []
    count = 0
    for n, ((name, kr), record, reference) in enumerate(
        zip(group.CASES, data["cases"], compact["cases"], strict=True)
    ):
        require(
            all(record[k] == reference[k] for k in ("label", "snapshot", "current")),
            "Changes across stores",
        )
        require(set(record["arms"]) == {"native_all", "native_scope"}, "Missing method")
        keys = ["native_all", "native_scope"]
        for arm in keys[::-1] if n % 2 else keys:
            rows = record["arms"][arm]
            expected = reference["arms"][arm.replace("native", "quote")]
            hits = 0
            for row, other in zip(rows, expected, strict=True):
                count += 1
                require(row["keys"] == count and row["i"] == other["i"], "Wrong cohort")
                (e,) = row["calls"]
                check_event(e, "create", 201, 1, True, count)
                obs = row["observed"]
                require(
                    obs
                    == {
                        "applied": True,
                        "delivery_detail": False,
                        "discount": 10000,
                        "errors": [],
                        "http": 201,
                        "missing": [
                            "$.billing_address",
                            "$.buyer.email",
                            "$.shipping_address",
                        ],
                        "shipping": None if other["due"] == 90000 else 15000,
                        "state": "incomplete",
                        "total": other["due"],
                    },
                    "Unexpected price detail",
                )
                hits += int(obs["total"] <= group.audience(kr)[row["i"]][1])
            m = totals(rows)
            summary.append(
                [
                    name,
                    arm,
                    len(rows),
                    hits,
                    len(reference["arms"]["quote_scope"]),
                    m["http"],
                    m["wire"],
                    m["callbacks"],
                    m["sql"],
                ]
            )
    require(count == data["requests"], "Native count")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    fresh = parser.parse_args().measure
    data = measure() if fresh else json.loads(OUT.read_bytes())
    for r in verify(data):
        print(*r)
    if fresh:
        with OUT.open("xb") as f:
            f.write(lab.canonical(data))
