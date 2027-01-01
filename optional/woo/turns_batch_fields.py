"""Check the cost of a public product lookup plus projected cart responses over HTTP."""

import argparse
import json
from itertools import product

from . import turns_batch as lab
from .prices import require

RESULT = lab.RESULT.with_name("turns-batch-fields.json")
ARMS = tuple(product(("serial", "batch"), (False, True)))


def observe():
    with lab.fixture() as (ask, pid, port, key, stats):
        ask("zones", op="set", country="JP", before_coupon=True)
        counts = [0]
        seen = set()
        out = {"versions": ask("versions"), "runs": []}
        for rep, z, coupon in product((0, 1), lab.ZONES, ("save10", "ended")):
            guests = []
            for mode, project in ARMS[::-1] if rep else ARMS:
                g = lab.Guest(port, key, pid, stats, counts)
                g.project = project
                g.lookup(100000)
                g.begin()
                handle = g.headers["Cart-Token"]
                require(handle not in seen, "Repeated guest")
                seen.add(handle)
                row = g.writes(z, coupon, mode)
                row.update(
                    zone=z,
                    coupon=coupon,
                    mode=mode,
                    project=project,
                    repeat=rep,
                    sent=list(g.sent),
                )
                guests.append((g, row))
            for g, row in guests:
                g.project = False
                row["again"] = g.resume(z, "save10" if coupon == "save10" else "")
                row["resume_call"] = g.trace[-1]
                out["runs"].append(row)
            print(rep, z, coupon, counts[0], flush=True)
        out["orders"] = ask("orders")["count"]
        out["requests"] = counts[0]
        out["independent"] = len(seen)
        return out


def verify(data):
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2",
        "Pinned versions changed",
    )
    require(
        data["requests"] == 160 and data["independent"] == 32 and data["orders"] == 0,
        "Wrong total",
    )
    plans = [
        (rep, z, coupon, mode, project)
        for rep, z, coupon in product((0, 1), lab.ZONES, ("save10", "ended"))
        for mode, project in (ARMS[::-1] if rep else ARMS)
    ]
    for row, plan in zip(data["runs"], plans, strict=True):
        require(
            tuple(row[k] for k in ("repeat", "zone", "coupon", "mode", "project"))
            == plan,
            "Changed test case",
        )
        require(
            len(row["sent"]) == len(row["calls"])
            and all(type(value) is int and value > 0 for value in row["sent"]),
            "Request counts",
        )
        terms = {"minimum": 100000, "before_coupon": row["zone"] == "JP", "fee": 15000}
        lab.validate_guest(row, row["mode"], 100000, terms, row["coupon"] == "save10")


def totals(data, coupon):
    for mode, project in ARMS:
        rows = [
            r
            for r in data["runs"]
            if (r["mode"], r["project"], r["coupon"]) == (mode, project, coupon)
        ]
        sent = sum(sum(r["sent"]) for r in rows)
        calls = [c for r in rows for c in r["calls"]]
        size = sum(c[2] for c in calls)
        yield mode, project, len(calls), sent, size, sent + size


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    if args.measure:
        require(not RESULT.exists(), "Existing measurements")
        data = observe()
        verify(data)
        with RESULT.open("xb") as f:
            f.write(lab.canonical(data))
    data = json.loads(RESULT.read_bytes())
    verify(data)
    require(RESULT.read_bytes() == lab.canonical(data), "Noncanonical report")
    for name in ("save10", "ended"):
        print(name, list(totals(data, name)))
