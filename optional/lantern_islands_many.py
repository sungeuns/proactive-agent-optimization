"""Replay matched individual, grouped, refreshed static and grouped bulk checks."""

import argparse

from . import lantern_islands as v
from . import lantern_islands_many_run as exp
from . import lantern_return_group as g
from .lantern_islands_run import d, e, lab, require
from .lantern_return import approval, c, coupons, invoice, ordered, request

NAME = "results/measured/lantern-islands-many.json"
PIN = "cfe373198741064500f5012577989c829d2f29778218e211a053d464930787f7"


def load():
    path = lab.ROOT / NAME
    require(e.sha(path) == PIN, "Unexpected evidence")
    doc = lab.read(path)
    require(lab.h.lab.canonical(doc) == path.read_bytes(), "Noncanonical evidence")
    return doc


def arm(log, name, subjects, page, offer, html, last):
    start, finish, closed = (log[k] for k in ("start", "finish", "closed"))
    require(
        all(type(i) is int for i in (start, finish, closed))
        and last <= start < finish <= closed <= subjects[-1].until,
        "Unordered wake",
    )
    each = name == "each"
    reads = log["reads"]
    require(
        len(reads) == (len(subjects) if each else 1)
        and (each or finish - start <= 5000),
        "Unexpected wake budget",
    )
    last = start
    for entry in reads:
        last = v.public(entry, page, html, last, dynamic=name != "static")
    (bill,) = log["carts"]
    last = invoice(bill, True, last, offer["end"] * 1000)
    until = min(offer["end"] * 1000, subjects[-1].until)
    require(
        last <= finish and finish + 600 <= until and log["repeat"] == [["spent", None]],
        "Late or repeated handoff",
    )
    info = {"sku": lab.SKU, "coupon": offer["code"], "krw": lab.TARGET, "until": until}
    require(
        all(type(log["outcomes"][-1][1][field]) is int for field in ("krw", "until"))
        and log["outcomes"]
        == [["existing", None]] * (len(subjects) - 1) + [["ready", info]],
        "Wrong candidate",
    )
    return closed, g.stats(log)


def trial(row, case, ids, paths, bg, seen, last):
    n, modes = case
    static, old, _new = paths
    require(
        type(row["n"]) is int
        and row["n"] == n
        and row["order"] == list(modes)
        and set(row["arms"]) == set(modes),
        "Comparison mismatch",
    )
    item = row["initial"]
    request(item)
    c.same(item["data"], item["data"])
    require(
        item["data"]["id"] == ids[220]
        and item["n"] == 1
        and item["path"] == e.shop.s.path([ids[220]]),
        "Wrong product",
    )
    last = ordered(item, last)
    subjects = exp.g.watches(ids, item, n)
    require(row["stage"]["page"] == static.page, "Page mismatch")
    last = v.action(row["stage"], "static", last)
    baseline = e.body(ids, bg, None, 1)
    for name, page in zip(("static", "old", "bulk"), paths, strict=True):
        last = v.public(
            row["enroll"][name],
            page,
            baseline + ("\n" if name == "static" else ""),
            last,
            dynamic=name != "static",
        )
    offer = bg["rows"][30]
    last = coupons(row["current"], [[ids[30], ids[220]]], last, seen, offer)
    changed = exp.changed(bg, row["current"])
    if "partial" in modes:
        require(
            row["saved"] is None and row["fault"]["case"] == "email",
            "Missing unrelated restriction",
        )
        last = ordered(row["fault"], last)
        last = v.public(row["stop"], old, exp.r.MARKER, last)
        visible = {"rows": changed["rows"][7:149]}
        expected = exp.agent.WARNING + e.body(ids, visible, None, 1)
    else:
        require(
            all(row[k] is None for k in ("fault", "stop", "repair"))
            and row["saved"]["page"] == static.page,
            "Unexpected fault",
        )
        last = v.action(row["saved"], "static", last)
        expected = e.body(ids, changed, None, 1)
    prior = d.parse(baseline).offers
    fresh = d.parse(expected.removeprefix(exp.agent.WARNING)).offers
    for w in subjects:
        previous = [t.code for t in prior if (w.item, w.sku) in t.items]
        current = [t.code for t in fresh if (w.item, w.sku) in t.items]
        require(
            len(current) == 1
            and (
                previous == [] and current == [offer["code"]]
                if w.item == ids[220]
                else previous == current
            ),
            "Watch population changed",
        )
    scores = {}
    for name in modes:
        html = expected + ("\n" if name == "static" else "")
        last, scores[name] = arm(
            row["arms"][name],
            name,
            subjects,
            exp.page_for(paths, name),
            offer,
            html,
            last,
        )
    if "partial" in modes:
        require(row["repair"]["case"] == "clear-email", "Unrepaired")
        last = ordered(row["repair"], last)
    last = coupons(row["reset"], [[ids[30]]], last, seen, offer)
    return (
        last,
        scores,
        4 + int("partial" in modes) + sum(s["requests"] for s in scores.values()),
    )


def check(doc):
    return series(doc, "islands-many", exp.sources(), exp.CASES)


def series(doc, writer, sources, cases):
    c.base.versions(doc)
    require(
        doc["writer"] == writer
        and doc["versions"]["timezone"] == "Asia/Seoul"
        and doc["sources"] == sources,
        "Lab drift",
    )
    ids = doc["setup"]["ids"]
    paths = [d.b.Page(**p) for p in doc["pages"]]
    require(
        len(ids) == 442
        and ids == sorted(set(ids))
        and ids[220] == doc["setup"]["pid"]
        and ids[-1] < paths[0].page < paths[1].page < paths[2].page,
        "Binding",
    )
    for page, slug in zip(paths, ("ow-public", "ow-return", "ow-copy"), strict=True):
        require(
            page
            == d.b.Page(
                "local",
                page.page,
                slug,
                f"http://offerwatch.invalid/?page_id={page.page}",
            ),
            "Wrong shop",
        )
    bg = doc["background"]
    seen = set()
    last = coupons(bg, e.allocation(ids, e.sizes()), doc["setup"]["finish"], seen)
    last = approval(doc["approved"], 150, paths[1], last)
    last = v.action(doc["build"], "build", last, n=150)
    runs = []
    count = 2
    for row, case in zip(doc["rows"], cases, strict=True):
        last, scores, n = trial(row, case, ids, paths, bg, seen, last)
        runs.append(scores)
        count += n
    require(
        type(doc["requests"]) is int
        and doc["requests"] == count
        and len(seen) == 150
        and last < doc["approved"]["until"] * 1000
        and all(t["end"] * 1000 > last for t in bg["rows"]),
        "Trace mismatch",
    )
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", action="store_true")
    doc = exp.measure() if parser.parse_args().rerun else load()
    for case, scores in zip(exp.CASES, check(doc), strict=True):
        print(case[0], scores)
    print(doc["requests"], "requests", doc["orders"], "orders")


if __name__ == "__main__":
    main()
