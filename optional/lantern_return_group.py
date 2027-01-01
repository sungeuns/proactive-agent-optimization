"""Check actual HTTP totals and private one-shot handoffs on a simultaneous wake."""

import argparse

from . import lantern_return as v
from . import lantern_return_group_run as exp
from .lantern_return_run import d, e, lab, require

NAME = "results/measured/lantern-return-group.json"
PIN = "a46f1f6a968dc4903410ec7effba0785e7ef970262acb5baaf93fce9fb7ae835"


def load():
    file = lab.ROOT / NAME
    require(e.sha(file) == PIN, "Unexpected evidence")
    data = lab.read(file)
    require(lab.h.lab.canonical(data) == file.read_bytes(), "Noncanonical evidence")
    return data


def stats(arm):
    reads = arm["reads"]
    wire = sum(r["wire"] for r in reads)
    return {
        "elapsed": arm["finish"] - arm["start"],
        "public_us": sum(r["us"] for r in reads),
        "public_cpu": sum(r["cpu"] for r in reads),
        "public_wire": wire,
        "wire": wire + sum(c["wire"] for c in arm["carts"]),
        "requests": len(reads) + 2 * len(arm["carts"]),
    }


def check_arm(arm, page, subjects, offer, current, group, last):
    start, finish, closed = (arm[key] for key in ("start", "finish", "closed"))
    require(
        all(type(t) is int for t in (start, finish, closed))
        and last <= start < finish <= closed <= subjects[-1].until,
        "Expired wake",
    )
    require(not group or finish - start <= 5000, "Group deadline")
    reads = arm["reads"]
    require(len(reads) == (1 if group else len(subjects)), "Unexpected reads")
    last = start
    for read in reads:
        last = v.page_read(read, page, current, last, current=True)
    (bill,) = arm["carts"]
    last = v.invoice(bill, True, last, offer["end"] * 1000)
    require(
        last <= finish
        and finish + 600 <= subjects[-1].until
        and arm["repeat"] == [["spent", None]],
        "Unverified reuse",
    )
    record = {
        "coupon": offer["code"],
        "sku": lab.SKU,
        "krw": lab.TARGET,
        "until": min(subjects[-1].until, offer["end"] * 1000),
    }
    require(
        arm["outcomes"]
        == [["existing", None]] * (len(subjects) - 1) + [["ready", record]],
        "Incorrect outcome",
    )
    return closed, stats(arm)


def check(doc):
    v.c.base.versions(doc)
    require(
        doc["writer"] == "return-group"
        and doc["sources"] == exp.sources()
        and doc["versions"]["timezone"] == "Asia/Seoul",
        "Lab drift",
    )
    setup = doc["setup"]
    ids = setup["ids"]
    require(
        ids == sorted(set(ids)) and len(ids) == 442 and ids[220] == setup["pid"],
        "Catalog drift",
    )
    last = v.ordered(doc["install"], setup["finish"])
    page = d.b.Page(**doc["install"]["pages"][0])
    require(
        page.page > ids[-1]
        and page
        == d.b.Page(
            "local",
            page.page,
            "ow-return",
            f"http://offerwatch.invalid/?page_id={page.page}",
        ),
        "Page identity",
    )
    seen = set()
    bg = doc["background"]
    last = v.coupons(bg, e.allocation(ids, e.sizes()), last, seen)
    offer = bg["rows"][0]
    last = v.approval(doc["approved"], 150, page, last)
    before = e.body(ids, bg, None, 1)
    totals = []
    count = 2
    for row, (n, first) in zip(doc["rows"], exp.CASES, strict=True):
        require(row["n"] == n and row["first"] is first, "Wrong order")
        last = v.coupons(row["reset"], [[ids[0]]], last, seen, offer)
        item = row["item"]
        v.request(item)
        v.c.same(item["data"], item["data"])
        require(
            item["data"]["id"] == ids[220]
            and item["n"] == 1
            and item["path"] == e.shop.s.path([ids[220]]),
            "Watch identity",
        )
        last = v.ordered(item, last)
        subjects = exp.watches(ids, item, n)
        last = v.page_read(row["baseline"], page, before, last, current=True)
        count += 2
        last = v.coupons(row["current"], [[ids[0], ids[220]]], last, seen, offer)
        current = e.body(ids, {"rows": bg["rows"][1:]}, row["current"], 1)
        for watch in subjects:
            changed = d.change(
                watch, before, current, last, marked=True, permitted=True
            )
            target = watch.item == ids[220]
            require(
                changed
                == ({"code": offer["code"], "end": offer["end"]} if target else None),
                "Crossed watches",
            )
            if not target:
                require(
                    sum(
                        (watch.item, watch.sku) in t.items
                        for t in d.parse(before).offers
                    )
                    == 1,
                    "Missing baseline",
                )
        scores = {}
        require(set(row["arms"]) == {"group", "each"}, "Missing arm")
        for name in ("group", "each") if first else ("each", "group"):
            last, scores[name] = check_arm(
                row["arms"][name], page, subjects, offer, current, name == "group", last
            )
            count += scores[name]["requests"]
        totals.append(scores)
    require(
        count == doc["requests"]
        and len(seen) == 150
        and last < doc["approved"]["until"] * 1000
        and all(row["end"] * 1000 > last for row in bg["rows"]),
        "Changed totals or expiry",
    )
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", action="store_true")
    doc = exp.measure() if parser.parse_args().rerun else load()
    for row, scores in zip(doc["rows"], check(doc), strict=True):
        print(row["n"], scores)
    print(doc["requests"], "requests", doc["orders"], "orders")


if __name__ == "__main__":
    main()
