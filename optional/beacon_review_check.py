"""Check the follow-up's public condition reads, version comparisons and timing."""

import argparse
import json

from tools.sale_times import require, unique

from . import beacon_check as base
from . import beacon_follow as run

live = run.live
RESULT = base.RESULT.with_name("beacon-follow.json")


def record(name):
    return json.loads(run.path(name).read_bytes(), object_pairs_hook=unique)


def public(row, change, after):
    active = not (after and change == "reset")
    return {
        "unit": row.get("unit", 97500) if after else 97500,
        "shipping": 4000 if after and change == "shipping" else 2500,
        "stock": not (after and change == "stock"),
        "sale": active,
        "start": row["start"] if active else None,
        "end": row["start"] + 20 if active else None,
    }


def verify_path(name, r, m, *, frozen=False):
    lane = r["lanes"][m]
    if m not in run.PROBES:
        require("probes" not in lane)
        return base.validate_polls(name, r | {"after": r["base"]} if frozen else r, m)
    _, change, signal, outage = live.CASES[name]
    z = r["zero"]
    logs = iter(lane["polls"])
    probes = iter(lane.get("probes", []))
    direct = m == "direct"
    cut = "limit"
    deadline = z + live.WINDOW
    earliest = None
    ack = r["base"]
    if not direct:
        slot, start, end, code, n, v = next(logs, [None] * 6)
        require(slot == -1 and r["start"] * 1000 <= start <= end <= r["cart"]["at"])
        require(code == 200 and v == ack and n == len(live.render("both", v)))
    for slot in live.SLOTS:
        at = z + slot
        if at >= r["changed"] and (change == "stop" or (signal and m == "combined")):
            cut, deadline = ("stop" if change == "stop" else "notice"), r["changed"]
            break
        after = at >= r["changed"]
        when = at
        changed = False
        if not direct:
            i, t, when, code, n, v = next(logs, [None] * 6)
            require(i == slot and at <= t <= when < at + 350)
            if outage and after:
                require(v is None and n == 0 and code == 503)
                direct = True
            else:
                require(
                    code == 200
                    and v == (r["after"] if after and not frozen else r["base"])
                )
                require(n == len(live.render("both", v)))
                changed = ack != v
                ack = v
        if (
            direct
            or changed
            or (frozen and m == "combined" and slot in (0, 1500, 3000))
        ):
            i, t, u, code, n, terms = next(probes, [None] * 6)
            require(i == slot and when <= t <= u < at + 450 and code == 200)
            require(n == len(live.c.compact(terms)))
            require(live.c.compact(terms) == live.c.compact(public(r, change, after)))
            when = u
            if terms != public(r, change, False):
                cut, deadline = "terms", when
                break
        if slot == 0:
            earliest = when
    require(next(probes, None) is None and next(logs, None) is None)
    require(lane["reason"] == cut)
    require(("sent" in lane) == (earliest is not None) == ("closed" in lane))
    if earliest is not None:
        require(earliest <= lane["sent"] < z + 450)
        require(deadline <= lane["closed"] < deadline + 150)


def verify(name, r, *, frozen=False):
    if frozen:
        from . import beacon_frozen

        require(name in beacon_frozen.CASES and r["frozen"] == r["base"])
        require(r["review"] == beacon_frozen.digest())
    else:
        require("frozen" not in r and r["review"] == run.digest())

    def audit(n, row, mode):
        verify_path(n, row, mode, frozen=frozen)

    data = base.verify(name, r, modes=run.MODES, audit=audit)
    for m, item in data["methods"].items():
        probes = r["lanes"][m].get("probes", [])
        item["probes"] = len(probes)
        item["http"] += len(probes)
        item["bytes"] += sum(v[4] for v in probes)
    return data


def report():
    live.swift_faults.archive()
    cases = {}
    last = base.record("stock")["finish"]
    for name in live.CASES:
        row = record(name)
        require(row["cart"]["at"] > last)
        last = row["finish"]
        cases[name] = verify(name, row)
    return summarize(cases)


def summarize(cases):
    totals = {
        m: {
            k: sum(v["methods"][m][k] for v in cases.values())
            for k in ("hit", "stale_seen", "stale_ms", "http", "bytes", "probes")
        }
        for m in run.MODES
    }
    return {
        "cases": cases,
        "totals": totals,
        "eligible": sum(v["valid"] for v in cases.values()),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = report()
    if cli.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(json.loads(RESULT.read_bytes(), object_pairs_hook=unique) == data)
    print(data["totals"])
