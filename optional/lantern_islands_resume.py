"""Verify the one-policy experiment from guest responses and reopened SQLite traces.

Only the presence of a baseline, its last check time and the state are recorded.
The complete pages and independent guest quotes establish what was eligible.
The trace ends at a verified handoff, without claiming an on-device display.
"""

import argparse
from collections import defaultdict

from . import lantern_islands_resume_run as exp
from .lantern_islands import action, c, coupons, d, ordered, public, r, v
from .lantern_islands_resume_run import agent, e, lab, require

NAME = "results/measured/lantern-islands-resume.json"
PIN = "ce333c3d7c527bc9a3e53987553fed84c07382b5d4c66669288dc609563365e1"


def load():
    file = lab.ROOT / NAME
    require(e.sha(file) == PIN, "Unexpected resume evidence")
    doc = lab.read(file)
    require(
        lab.h.lab.canonical(doc) == file.read_bytes(), "Noncanonical resume evidence"
    )
    return doc


def visible(ids, bg, idx, changed):
    """Walk the coupon to product graph independently of the PHP and test oracle."""
    rows = bg["rows"].copy()
    (rows[idx],) = changed["rows"]
    index = defaultdict(set)
    for n, offer in enumerate(rows):
        for product in offer["members"]:
            index[product].add(n)
    require(index[ids[220]] == {idx}, "Ambiguous changed product")
    blocked = set()
    queue = [0]
    while queue:
        i = queue.pop()
        if i not in blocked:
            blocked.add(i)
            for product in rows[i]["members"]:
                queue.extend(index[product] - blocked)
    require(
        len(blocked) == 8 and (idx in blocked) == (idx == 1), "Unexpected dependencies"
    )
    subset = [offer for i, offer in enumerate(rows) if i not in blocked]
    full = e.body(ids, {"rows": rows}, None, 1)
    partial = agent.WARNING + e.body(ids, {"rows": subset}, None, 1)
    return full, partial, idx in blocked


def shift(log, planned, delta, last):
    require(
        type(log["delta"]) is int
        and log["delta"] == delta
        and type(log["end"]) is int
        and log["end"] == planned + delta,
        "Unapproved expiry change",
    )
    return ordered(log, last)


def invoice(log, applied, last, until):
    require(
        all(type(k) is int for k in log["http"])
        and (log["total"] is None or type(log["total"]) is int),
        "Unexpected invoice",
    )
    return v.invoice(log, applied, last, until)


def step(log, page, expected, status, baseline, record, last, *, spent=None):
    """Check both the callback sequence and the state sampled after reopening."""
    require(
        set(log) == {"start", "finish", "status", "reads", "carts", "info", "stored"},
        "Unexpected watch fields",
    )
    finish = ordered(log, last)
    start = log["start"]
    require(
        log["status"] == status
        and start <= finish <= min(record["until"] - 600, start + 5000),
        "Unexpected watch step",
    )
    require(type(log["reads"]) is list and type(log["carts"]) is list, "Bad read logs")
    ready = status == "ready"
    require(len(log["carts"]) == int(ready), "Unexpected verification cart")
    if ready:
        require(
            log["info"] == record
            and type(log["info"]["until"]) is int
            and type(log["info"]["krw"]) is int,
            "Unbound handoff",
        )
    else:
        require(log["info"] is None, "Unexpected handoff")
    stored = log["stored"]
    if status == "spent":
        require(
            expected is None
            and not log["reads"]
            and spent is not None
            and stored == spent
            and type(stored[0]) is int
            and type(stored[1]) is int,
            "Repeated guest activity",
        )
        return finish, 0
    require(len(log["reads"]) == 1, "Lost or repeated public read")
    last = public(log["reads"][0], page, expected, start)
    if ready:
        last = invoice(log["carts"][0], True, last, record["until"])
    require(last <= finish, "Outcome before response")
    if status == "refused":
        require(stored is None, "Persisted partial registration")
    else:
        state = "spent" if ready else "watching"
        require(
            type(stored) is list
            and len(stored) == 3
            and type(stored[0]) is int
            and stored[0] == baseline
            and type(stored[1]) is int
            and last <= stored[1] <= finish
            and stored[2] == state,
            "Reopened state drift",
        )
    return finish, 1 + 2 * int(ready)


def trial(row, idx, ids, bg, page, last):
    require(
        set(row)
        == {
            "idx",
            "item",
            "first",
            "reference",
            "change",
            "truth",
            "existing",
            "clear",
            "lost",
            "build",
            "delay",
            "during",
            "repair",
            "after",
            "reset",
        },
        "Unexpected trial operations",
    )
    require(type(row["idx"]) is int and row["idx"] == idx, "Wrong comparison")
    item = row["item"]
    v.request(item)
    c.same(item["data"], item["data"])
    require(
        item["n"] == 1
        and item["path"] == e.shop.s.path([ids[220]])
        and d.b.valid_id(item["data"]["id"])
        and item["data"]["id"] == ids[220]
        and item["data"]["short_description"] == "",
        "Interest drift",
    )
    last = ordered(item, last)
    watch = e.base.watch_for(item["data"], item["start"], {"kind": "add"})
    require(
        watch.until == item["start"] + 60000 and watch.ceiling == 94200, "Grant drift"
    )
    offer = bg["rows"][idx]
    require(offer["members"] == [ids[idx]], "Changed original coupon")
    record = {
        "sku": lab.SKU,
        "coupon": offer["code"],
        "krw": lab.TARGET,
        "until": min(watch.until, 1000 * offer["end"]),
    }
    count = 1

    def observe(log, body, status, baseline=0, spent=None):
        nonlocal last, count
        last, paid = step(log, page, body, status, baseline, record, last, spent=spent)
        count += paid

    initial = e.body(ids, bg, None, 1)
    observe(row["first"], initial, "enrolled")
    last = invoice(row["reference"], False, last, record["until"])
    for edit in (row["change"], row["reset"]):
        (entry,) = edit["rows"]
        require(
            type(entry["end"]) is int
            and all(d.b.valid_id(i) for i in entry["members"]),
            "Noninteger coupon field",
        )
    seen = {entry["code"] for entry in bg["rows"]}
    last = coupons(row["change"], [[ids[idx], ids[220]]], last, seen, offer)
    full, partial, connected = visible(ids, bg, idx, row["change"])
    last = invoice(row["truth"], True, last, record["until"])
    count += 4
    observe(row["existing"], full, "enrolled", 1)
    last = action(row["clear"], "clear", last)
    observe(row["lost"], r.MARKER, "retry")
    last = action(row["build"], "build", last, n=150)
    planned = bg["rows"][0]["end"]
    last = shift(row["delay"], planned, 60, last)
    rejected, first, known = row["during"]
    observe(rejected, partial, "refused")
    observe(first, partial, "no_candidate" if connected else "ready")
    observe(known, partial, "no_candidate" if connected else "existing", 1)
    last = shift(row["repair"], planned, 0, last)
    recovered, existing, repeat = row["after"]
    if connected:
        observe(recovered, full, "ready")
        spent = recovered["stored"]
    else:
        spent = first["stored"]
        observe(recovered, None, "spent", spent=spent)
    observe(existing, full, "existing", 1)
    observe(repeat, None, "spent", spent=spent)
    last = coupons(row["reset"], [[ids[idx]]], last, seen, offer)
    require(last < watch.until, "Expired watch")
    return last, count


def check(doc):
    require(
        set(doc)
        == {
            "writer",
            "sources",
            "versions",
            "setup",
            "page",
            "background",
            "approved",
            "build",
            "rows",
            "requests",
            "orders",
        },
        "Unexpected session fields",
    )
    c.base.versions(doc)
    require(
        doc["writer"] == "islands-resume"
        and doc["sources"] == exp.sources()
        and doc["versions"]["timezone"] == "Asia/Seoul"
        and type(doc["orders"]) is int,
        "Source or environment drift",
    )
    setup = doc["setup"]
    ordered(setup, 0)
    ids = setup["ids"]
    require(
        len(ids) == 442
        and ids == sorted(set(ids))
        and all(d.b.valid_id(k) for k in ids)
        and d.b.valid_id(setup["pid"])
        and ids[220] == setup["pid"]
        and ids[-1] < 462,
        "Catalog changed",
    )
    # The synthetic server uses the same private approval with only page and slug replaced.
    source = d.b.Page(
        "local", 462, "ow-return", "http://offerwatch.invalid/?page_id=462"
    )
    page = d.b.Page("local", 463, "ow-copy", "http://offerwatch.invalid/?page_id=463")
    require(
        d.b.Page(**doc["page"]) == page and type(doc["page"]["page"]) is int,
        "Page mismatch",
    )
    bg = doc["background"]
    seen = set()
    last = coupons(bg, e.allocation(ids, e.sizes()), setup["finish"], seen)
    require(
        len(seen) == 150
        and all(
            type(t["end"]) is int and all(d.b.valid_id(pid) for pid in t["members"])
            for t in bg["rows"]
        ),
        "Background mismatch",
    )
    last = v.approval(doc["approved"], 150, source, last)
    last = action(doc["build"], "build", last, n=150)
    # Two warm-up guest calls are made by the shared store fixture.
    count = 2
    totals = []
    for row, idx in zip(doc["rows"], exp.CASES, strict=True):
        last, cost = trial(row, idx, ids, bg, page, last)
        totals.append(cost)
        count += cost
    require(
        type(doc["requests"]) is int
        and doc["requests"] == count
        and totals == [15, 14],
        "Unexpected HTTP total",
    )
    require(
        last < doc["approved"]["until"] * 1000
        and all(last < 1000 * t["end"] for t in bg["rows"]),
        "Expired approval",
    )
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", action="store_true")
    doc = exp.measure() if parser.parse_args().rerun else load()
    totals = check(doc)
    for row, amount in zip(doc["rows"], totals, strict=True):
        print(
            "index",
            row["idx"],
            amount,
            "HTTP",
            [item["status"] for item in row["during"] + row["after"]],
        )
    print(doc["requests"], "HTTP", doc["orders"], "orders")


if __name__ == "__main__":
    main()
