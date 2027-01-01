"""Audit the whole-second boundary for synthetic WooCommerce simple products."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-rollover.json"
PLAN = ROOT / "research/catch-renew-rollover-plan.ko.md"
PIN = "af8a5e1818e5decaa3630399e62f5aaa53008af266b4dee353ae47a82fdab455"
RESULT = "1443015bf1406854f5a8359dfe2505ee2f3d426d662ae15cd7f78ffb26cda484"
VERSIONS = {
    "wordpress": "7.2",
    "woocommerce": "11.4.1",
    "php": "8.5.4",
    "database": "11.8.6",
    "timezone": "Asia/Seoul",
    "db_schema": "11.4.1",
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check(ok):
    if not ok:
        raise ValueError("Inconsistent local rollover evidence")


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def exact(actual, expected):
    check(encode(actual) == encode(expected))


def sources():
    paths = (
        "catch_renew_rollover_live.py",
        "catch_renew_rollover.php",
        "catch_renew_rollover_run.sh",
        "catch_renew_wake.php",
        "catch_renew_wake_live.py",
        "catch_renew_relabel.py",
        "catch_renew_native.php",
        "catch_renew_native_wire.py",
        "catch_renew_cart_wire.py",
        "catch_renew_quote_wire.py",
        "woo/bootstrap.php",
        "woo/fixture.php",
        "woo/runtime.py",
    )
    return {name: sha((ROOT / "optional" / name).read_bytes()) for name in paths}


def measure():
    check(sha(PLAN.read_bytes()) == PIN)
    raw = subprocess.check_output(
        ["sh", "optional/catch_renew_rollover_run.sh"], cwd=ROOT, timeout=160
    )
    return {"plan": PIN, "sources": sources(), "runs": json.loads(raw)}


def check_interval(interval, start, end):
    a, b = interval
    check(type(a) is type(b) is int and start <= a <= b < end)


def check_carts(run):
    cutoff = run["end"]
    stamps = (
        ("pre", cutoff - 14000, cutoff),
        ("at", cutoff, cutoff + 1000),
        ("post", cutoff + 1000, cutoff + 9000),
    )
    for phase, left, right in stamps:
        samples = run["carts"][phase]
        check(len(samples) == 2)
        for slot, values in enumerate(samples):
            began, quoted, received, price, fee, total = values
            check_interval((began, received), left, right)
            check(type(quoted) is int and began <= quoted <= received)
            unit = 120000 if phase == "post" else 95000 - 400 * slot
            shipping = 0 if phase == "post" else 4000
            exact([price, fee, total], [unit, shipping, unit + shipping])
    exact(run["codes"], [[200, 200, 201]] * 6)
    exact([run["sessions"], run["before"], run["after"]], [0, 0, 0])


def evidence(end_ms, begin_ms, finish_ms, known_end, active, display, cart, regular):
    """A same-SKU lab decision; expiry alone never proves a newly observed regular price."""
    fields = (end_ms, begin_ms, finish_ms, known_end, display, cart, regular)
    if any(type(v) is not int or v <= 0 for v in fields):
        return "hold"
    if (
        type(active) is not bool
        or end_ms % 1000
        or end_ms != known_end
        or display != cart
        or begin_ms > finish_ms
    ):
        return "hold"
    if finish_ms < end_ms and active and display < regular:
        return "sale"
    if begin_ms >= end_ms + 1000 and not active and display == regular:
        return "regular"
    return "hold"


def check_run(run, index):
    exact(run["versions"], VERSIONS)
    exact(run["round"], index)
    stamp = run["end"]
    later = run["renewal"]
    check(
        type(stamp) is type(later) is int
        and stamp > 0
        and stamp % 1000 == later % 1000 == 0
    )
    check(stamp + 1000 < later)
    check_carts(run)
    phases = (
        ("pre", stamp - 14000, stamp),
        ("at", stamp, stamp + 1000),
        ("post", stamp + 1000, later),
        ("batch", stamp + 1000, later),
        ("stale", stamp + 1000, later),
    )
    previous = stamp - 14000
    for phase, left, right in phases:
        sample = run[phase]
        check_interval((sample["start"], sample["finish"]), max(left, previous), right)
        previous = sample["finish"]
        check(len(sample["rows"]) == 8)
        for i, row in enumerate(sample["rows"]):
            fired = i // 4 == index
            sale = 95000 - 100 * i
            normal = phase in ("post", "batch")
            stored = (
                120000
                if (phase == "batch" or (fired and phase in ("at", "post")))
                else sale
            )
            display = 120000 if normal else sale
            deadline = later if phase == "stale" else stamp
            pending = phase == "post" and not fired
            exact(row, [stored, display, not normal, deadline, stored, pending])
        if phase in run["carts"]:
            for slot, quote in enumerate(run["carts"][phase]):
                check(previous <= quote[0])
                previous = quote[2]
                _, price, active, known_end, *_ = sample["rows"][4 * slot]
                state = evidence(
                    stamp,
                    sample["start"],
                    quote[2],
                    known_end,
                    active,
                    price,
                    quote[3],
                    120000,
                )
                check(state == {"pre": "sale", "at": "hold", "post": "regular"}[phase])
    scan = run["scan"]
    check_interval(
        (scan["start"], scan["finish"]), run["at"]["finish"], run["post"]["start"] + 1
    )
    check(type(scan["discarded"]) is int and scan["discarded"] >= 0)
    check(len(scan["steps"]) == 2)
    for step, key, low, high in (
        (scan["steps"][0], "at", scan["start"], stamp + 1000),
        (scan["steps"][1], "post", stamp + 1000, scan["finish"] + 1),
    ):
        check_interval((step["first"], step["last"]), low, high)
        check(type(step["count"]) is int and step["count"] >= 2)
        exact(step["values"], [run[key]["rows"][i][:4] for i in (0, 4)])


def validate(document):
    check(set(document) == {"plan", "sources", "runs"})
    check(document["plan"] == PIN == sha(PLAN.read_bytes()))
    exact(document["sources"], sources())
    check(len(document["runs"]) == 2)
    for index, run in enumerate(document["runs"]):
        check_run(run, index)
    check(document["runs"][0]["stale"]["finish"] < document["runs"][1]["pre"]["start"])
    return document


def summary(document):
    return [
        {
            "round": run["round"],
            "last_sale_ms": run["scan"]["steps"][0]["last"] - run["end"],
            "first_regular_ms": run["scan"]["steps"][1]["first"] - run["end"],
            "sale_at_cutoff": sum(r[2] for r in run["at"]["rows"]),
            "regular_after": sum(
                not r[2] and r[1] == 120000 for r in run["post"]["rows"]
            ),
            "pending_writes": sum(r[-1] for r in run["post"]["rows"]),
            "orders": run["after"],
        }
        for run in document["runs"]
    ]


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    verified = verify()
    if args.live:
        verified = validate(measure())
    print(json.dumps(summary(verified), sort_keys=True))
