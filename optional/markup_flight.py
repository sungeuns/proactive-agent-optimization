"""Audit overlapping WooCommerce reads against private carts and display clocks."""

import argparse
import json
import re
from hashlib import sha256

from . import markup_live as live
from .markup_live import END, RUNS, exact, fields, need, parse

PLAN = live.PLAN.with_name("markup-flight-plan.ko.md")
OUT = live.OUT.with_name("markup-flight.json")
METHODS = ("solo", "join", "version", "batch")
PRIMARY = {"postage": "HL", "price": "HP", "missed": "HL", "stable": "LL"}
CONTROLS = {
    "ended": "LH",
    "clear": "HL",
    "withdraw": "HL",
    "rush": "HL",
    "late": "HL",
    "never": "HH",
}
CASES = PRIMARY | CONTROLS
N = 24
ROW = [
    "name",
    "method",
    "old",
    "probe",
    "changed",
    "oldStart",
    "oldReady",
    "updated",
    "probed",
    "release",
    "arrivals",
    "dispatch",
    "quotes",
    "ready",
    "offers",
    "received",
    "withdrawn",
    "checks",
    "cartAt",
    "carts",
    "done",
    "send",
    "receipt",
    "insert",
    "ack",
    "screens",
]


def measured(run):
    need(run in RUNS)
    return OUT.parent / "measured" / f"markup-flight-{run}.json"


def order(run):
    need(run in RUNS)
    schedule = []
    for i, name in enumerate(CASES):
        offset = i % len(METHODS)
        lanes = METHODS[offset:] + METHODS[:offset]
        schedule.extend((name, m) for m in lanes)
    return schedule if run == "first" else schedule[::-1]


def price(code):
    cart = live.offer(code)
    return {key: cart[key] for key in ("sku", "unit", "shipping")}


def public(row, name, method):
    """Decide which snapshots were available before inspecting the client evidence."""
    before, after = CASES[name]
    old, current = price(before), price(after)
    changed = old != current and name != "missed"
    joined = name != "clear" and (
        method == "join" or (method == "version" and not changed)
    )
    followers = N if method == "solo" else int(not joined)
    observed = old if joined else current
    exact(row["old"], old)
    exact(row["probe"], live.offer(after))
    need(row["changed"] is changed)
    exact(row["quotes"], [current] * followers)
    exact(row["offers"], [observed] * N)

    for key in (
        "oldStart",
        "oldReady",
        "updated",
        "probed",
        "dispatch",
        "release",
        "ready",
        "cartAt",
        "done",
    ):
        need(type(row[key]) is int)
    need(row["oldStart"] < row["oldReady"] < row["updated"] < row["probed"] < 0)
    if name == "clear":
        need(row["oldReady"] <= row["release"] < row["updated"])
    else:
        need(row["dispatch"] <= row["release"])
    need(max(row["release"], row["dispatch"]) <= row["ready"])
    if followers:
        need(row["dispatch"] < row["ready"])
    for key, low, high in (
        ("arrivals", 1, row["dispatch"]),
        ("received", row["ready"], row["cartAt"]),
    ):
        stamps = row[key]
        need(isinstance(stamps, list) and len(stamps) == N)
        need(all(type(t) is int and low <= t <= high for t in stamps))
    return observed, current, 1 + followers


def displays(row, name, confirmed):
    """Count only authorized insertions with a timely visible acknowledgement."""
    send, receipt, insert, ack = (row[k] for k in ("send", "receipt", "insert", "ack"))
    sending = bool(confirmed) and row["done"] < END
    exact(send, row["done"] if sending else None)
    if sending:
        need(type(receipt) is int and receipt >= send)
        if name == "late":
            need(receipt >= END)
    else:
        need(receipt is None)
    received = sending and receipt < END
    if received:
        need(type(insert) is int and insert >= receipt)
    else:
        need(insert is None)
    inserted = received and insert < END
    if inserted:
        need(type(ack) is int and ack >= insert)
    else:
        need(ack is None)
    expected = (
        [
            {"id": i, "text": f"{live.SKU} {row['probe']['total']}", "visible": True}
            for i in confirmed
        ]
        if inserted
        else []
    )
    exact(row["screens"], expected)
    hits = len(expected) if inserted and ack < END else 0
    return {
        "sent": len(confirmed) if sending else 0,
        "timely_receipts": len(confirmed) if received else 0,
        "insertions": len(expected),
        "expired": len(confirmed) - hits,
        "hits": hits,
    }


def trial(row, name, method):
    fields(row, ROW)
    exact([row["name"], row["method"]], [name, method])
    observed, current, queries = public(row, name, method)
    withdrawn = [0, 8, 16] if name == "withdraw" else []
    exact(row["withdrawn"], withdrawn)

    def permitted(total):
        return [
            i
            for i in range(N)
            if i not in withdrawn
            and total <= (100000 if name == "rush" or i % 8 == 0 else 99999)
        ]

    checks = permitted(observed["unit"] + observed["shipping"])
    eligible = permitted(row["probe"]["total"])
    exact(row["checks"], checks)
    exact(row["carts"], [row["probe"]] * len(checks))
    need(row["done"] >= row["cartAt"] and (not checks or row["done"] > row["cartAt"]))
    confirmed = [i for i in checks if i in eligible and observed == current]
    return {
        "watches": N,
        "withdrawn": len(withdrawn),
        "queries": queries,
        "queries_and_carts": queries + len(checks),
        "stale": N if observed != current else 0,
        "checks": len(checks),
        "rejected": len(checks) - len(confirmed),
        "eligible": len(eligible),
        **displays(row, name, confirmed),
    }


def audit(run, data):
    fields(
        data,
        (
            "run",
            "browser",
            "plan_sha256",
            "end",
            "orders",
            "cartCount",
            "quoteCount",
            "enrollments",
            "rows",
        ),
    )
    need(run in RUNS and data["run"] == run)
    need(data["plan_sha256"] == sha256(PLAN.read_bytes()).hexdigest())
    need(
        isinstance(data["browser"], str)
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", data["browser"])
    )
    rows = data["rows"]
    need(isinstance(rows, list))
    scores = {}
    for (name, method), row in zip(order(run), rows, strict=True):
        try:
            scores[name, method] = trial(row, name, method)
        except ValueError as e:
            raise ValueError(f"Invalid in-flight trial {run}/{name}/{method}") from e
    overall = live.sum_counts(scores.values())
    exact(
        [
            data["end"],
            data["orders"],
            data["enrollments"],
            data["quoteCount"],
            data["cartCount"],
        ],
        [END, 0, overall["watches"], overall["queries"], len(rows) + overall["checks"]],
    )
    return scores


def aggregate(audits, *, details=False):
    def total(names):
        return {
            m: dict(live.sum_counts(a[n, m] for a in audits for n in names))
            for m in METHODS
        }

    paired = {}
    for other in ("solo", "join", "version"):
        # Each authorized member of a cohort is tested against the same price
        # and shares a single delivery gate. The whole eligible set hits or misses.
        counts = {"both": 0, "gained": 0, "lost": 0, "neither": 0}
        for a in audits:
            for n in PRIMARY:
                batch, ref = a[n, "batch"], a[n, other]
                need(batch["eligible"] == ref["eligible"])
                counts[live.outcome(batch["hits"], ref["hits"])] += batch["eligible"]
        paired["batch_vs_" + other] = counts
    overall = live.sum_counts(total(CASES).values())
    rows = len(audits) * len(CASES) * len(METHODS)
    result = {
        "totals": total(PRIMARY),
        "paired": paired,
        "accounting": {
            # Each row has two fixture writes, one probe, and one public
            # request before the follower wave. Count the HTTP requests
            # separately from the number of PHP price lookups they trigger.
            "fixture_sets": 2 * rows,
            "probes": rows,
            "public_gets": rows + overall["watches"],
            "restarts": len(audits),
            "enrollments": overall["watches"],
            "quote_reads": overall["queries"],
            "agent_carts": overall["checks"],
            "all_carts": overall["checks"] + rows,
            "orders": 0,
        },
    }
    if details:
        result["cases"] = {n: total([n]) for n in PRIMARY}
        result["controls"] = {n: total([n]) for n in CONTROLS}
    return result


def report():
    raw = {run: measured(run).read_bytes() for run in RUNS}
    records = {run: parse(b) for run, b in raw.items()}
    audits = {run: audit(run, data) for run, data in records.items()}
    # Matched outcomes can coincide. Independent stores should not replay
    # the same 24 raw arrival timestamps for a matched trial.
    for first, repeat in zip(
        records["first"]["rows"], reversed(records["repeat"]["rows"]), strict=True
    ):
        need(first["arrivals"] != repeat["arrivals"])
    return {
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "measured_sha256": {run: sha256(b).hexdigest() for run, b in raw.items()},
        "deadline_us": END,
        "runs": {run: aggregate([trial]) for run, trial in audits.items()},
        "pooled": aggregate(list(audits.values()), details=True),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print(
        "Verified in-flight price reads, private carts and displays",
        doc["pooled"]["accounting"],
    )


if __name__ == "__main__":
    main()
