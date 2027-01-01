"""Replay the paired page, cart and isolated display measurements."""

import argparse
from statistics import median

from . import lantern_return_run as run
from .lantern_board_digest import c, coupons, ordered
from .lantern_return_run import d, e, lab, require

NAME = "results/measured/lantern-return.json"
PIN = "37fac0236f1e9653c1e22f4ba16dcfae4eff34a0a29891bd4774c65160802a96"


def load():
    file = lab.ROOT / NAME
    require(e.sha(file) == PIN, "Unexpected evidence")
    doc = lab.read(file)
    require(lab.h.lab.canonical(doc) == file.read_bytes(), "Noncanonical evidence")
    return doc


def request(log):
    require(
        all(type(log[k]) is int for k in ("us", "wire", "cpu", "n")), "Non-integer read"
    )
    c.request(log)


def page_read(log, page, expected, last, *, current=False):
    request(log)
    require(log["n"] == 1, "Extra public reads")
    body = page.body("local", log["path"], True, log["data"])
    require(body == expected, "Unexpected page content")
    if current:
        require(log["cache"] == "private, no-store, max-age=0", "Missing cache guard")
    if body != run.MARKER:
        require(d.parse(body).render(public=True) == body.rstrip(), "Incomplete digest")
    return ordered(log, last)


def invoice(bill, applies, last, end):
    c.base.bill(bill, lab.TARGET if applies else None, last, end)
    require(bill["finish"] < end, "Late cart")
    return ordered(bill, last)


def approval(log, count, live, last):
    require(
        all(type(log[k]) is int for k in ("approved", "page", "until"))
        and log["page"] == live.page
        and log["approved"] == count
        and log["start"] // 1000 + 1800 <= log["until"] <= log["finish"] // 1000 + 1800,
        "Grant changed",
    )
    return ordered(log, last)


def check_row(row, case, pages, ids, bg, seen, last):
    n, kind, first = case
    require(
        type(row["n"]) is int
        and row["n"] == n
        and row["kind"] == kind
        and row["live_first"] is first,
        "Unpaired trial",
    )
    static, live = pages
    subset = {"rows": bg["rows"][: n - 1]}
    pair = [ids[0], ids[220]]
    item = row["initial"]
    request(item)
    c.same(item["data"], item["data"])
    require(
        item["data"]["id"] == ids[220]
        and item["n"] == 1
        and item["data"]["short_description"] == ""
        and item["path"] == e.shop.s.path([ids[220]]),
        "Interest drift",
    )
    watch = e.base.watch_for(item["data"], item["start"], {"kind": kind})
    last = ordered(item, last)
    past = row["previous"]
    last = coupons(past, [pair if kind == "existing" else pair[:1]], last, seen)
    offer = past["rows"][0]
    end = offer["end"] * 1000
    last = approval(row["approved"], n, live, last)

    def saved(op, after):
        require(row[op]["saved"] == static.page, "Wrong publication destination")
        return ordered(row[op], after)

    last = saved("stage", last)
    before = e.body(ids, subset, past, n)
    last = page_read(row["enrolled"]["static"], static, before + "\n", last)
    last = page_read(row["enrolled"]["live"], live, before, last, current=True)
    last = invoice(row["reference"], kind == "existing", last, end)
    if kind != "existing":
        last = coupons(row["addition"], [pair], last, seen, offer)
    else:
        require(row["addition"] is None, "Change in control")
    if kind == "remove":
        last = saved("middle", last)
        last = coupons(row["removal"], [pair[:1]], last, seen, offer)
    else:
        require(
            row["middle"] is None and row["removal"] is None, "Unexpected withdrawal"
        )
    last = invoice(row["truth"], kind != "remove", last, end)
    after = e.body(ids, subset, row["removal"] or row["addition"] or past, n)
    stale = e.body(ids, subset, row["addition"], n) if kind == "remove" else before
    reads = row["observed"]
    require(set(reads) == {"fresh", "live", "stale"}, "Read arms")
    last = page_read(reads["stale"], static, stale + "\n", last)
    last = saved("publication", last)
    for name in ("live", "fresh") if first else ("fresh", "live"):
        dynamic = name == "live"
        last = page_read(
            reads[name],
            live if dynamic else static,
            after if dynamic else after + "\n",
            last,
            current=dynamic,
        )
    require(last < row["approved"]["until"] * 1000, "Expired grant")
    lanes = row["lanes"]
    require(set(lanes) == set(run.LANES), "Lost lane")
    for key in run.LANES:
        lane = lanes[key]
        at = lane["at"]
        require(type(at) is int and last <= at, "Decision order")
        last = at
        selected = kind == ("remove" if key == "stale" else "add")
        expected = (
            {"code": offer["code"], "end": offer["end"]}
            if selected and at + 600 <= min(end, watch.until)
            else None
        )
        dynamic = key in ("live", "plain")
        old = run.content(row["enrolled"]["live" if dynamic else "static"])
        new = run.content(reads["live" if dynamic else key])
        require(
            lane["choice"] == expected == run.compare(watch, old, new, at, key),
            "Selection changed",
        )
    bill = row["quote"]
    any_choice = any(l["choice"] for l in lanes.values())
    if bill is not None:
        require(
            any_choice and bill["code"] == offer["code"] and bill["start"] + 600 <= end,
            "Unexpected verification",
        )
        last = invoice(bill, kind == "add", last, end)
    else:
        require(not any_choice or last + 600 > end, "Missing verification")
    for lane in lanes.values():
        require(
            all(lane[k] is None or type(lane[k]) is int for k in ("send", "first")),
            "Fractional timestamp",
        )
        c.screen(lane, end)
        if lane["send"] is not None:
            require(
                lane["choice"]
                and bill
                and kind == "add"
                and last <= lane["send"]
                and lane["send"] + 600 <= watch.until,
                "Unsafe display",
            )
            last = max(last, lane["send"])
    times = [last]
    for lane in lanes.values():
        if lane["first"] is not None:
            require(last <= lane["first"], "Display order")
            times.append(lane["first"] + lane["ms"])
    return max(times), 10 + 2 * int(bill is not None)


def check(doc):
    c.base.versions(doc)
    require(
        doc["writer"] == "return"
        and doc["sources"] == run.sources()
        and doc["versions"]["timezone"] == "Asia/Seoul",
        "Source or environment changed",
    )
    setup = doc["setup"]
    ids = setup["ids"]
    require(
        ids == sorted(set(ids)) and len(ids) == 442 and ids[220] == setup["pid"],
        "Unknown catalog",
    )
    static, live, copy = [
        d.b.Page(**p) for p in [doc["source"], *doc["install"]["pages"]]
    ]
    require(ids[-1] < static.page < live.page < copy.page, "Page IDs")
    for page, slug in zip(
        (static, live, copy), ("ow-public", "ow-return", "ow-copy"), strict=True
    ):
        require(
            page
            == d.b.Page(
                "local",
                page.page,
                slug,
                f"http://offerwatch.invalid/?page_id={page.page}",
            ),
            "Page mismatch",
        )
    last = ordered(doc["install"], setup["finish"])
    last = page_read(doc["off"], live, run.MARKER, last)
    seen = set()
    bg = doc["background"]
    last = coupons(bg, e.allocation(ids, e.sizes()), last, seen)
    count = 3
    for row, case in zip(doc["rows"], run.cases(), strict=True):
        last, n = check_row(row, case, (static, live), ids, bg, seen, last)
        count += n
    names = ("approve", "copy", *(name for pair in run.PROBES for name in pair))
    expected = e.body(ids, bg, None, 1)
    for j, (name, entry) in enumerate(zip(names, doc["probes"], strict=True)):
        require(entry["name"] == name, "Missing control")
        op = entry["op"]
        if name == "approve":
            last = approval(op, 150, live, last)
        elif name == "copy":
            require(op is None, "Changed copied marker")
        else:
            require(op["case"] == name, "Wrong negative control")
            last = ordered(op, last)
        last = page_read(
            entry["read"],
            copy if j == 1 else live,
            expected if j == 0 or j > 1 and j % 2 else run.MARKER,
            last,
            current=j != 1 and name != "off",
        )
        count += 1
    require(
        count == doc["requests"]
        and len(seen) == 166
        and all(r["end"] * 1000 > last for r in bg["rows"]),
        "Incomplete trace",
    )
    return totals(doc["rows"])


def totals(rows):
    return {
        key: tuple(
            sum(bool(test(lane)) for lane in [r["lanes"][key] for r in rows])
            for test in (
                lambda x: x["choice"],
                lambda x: x["send"],
                lambda x: x["ms"] >= 500,
                lambda x: x["different"],
            )
        )
        for key in run.LANES
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rerun", action="store_true")
    doc = run.measure() if p.parse_args().rerun else load()
    print("choice,send,visible,unexpected", check(doc))
    print("requests", doc["requests"], "orders", doc["orders"])
    for n in (1, 10, 100, 151):
        group = [r for r in doc["rows"] if r["n"] == n]
        for key in ("fresh", "live"):
            print(
                n,
                key,
                "us/cpu/wire medians",
                *[
                    median(r["observed"][key][f] for r in group)
                    for f in ("us", "cpu", "wire")
                ],
            )
        print(
            "publication (ms)",
            [r["publication"]["finish"] - r["publication"]["start"] for r in group],
        )


if __name__ == "__main__":
    main()
