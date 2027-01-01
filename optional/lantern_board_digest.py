"""Verify the complete paired WordPress snapshots and observed membership changes."""

import argparse
from statistics import median

from . import lantern_board_digest_run as exp
from . import lantern_channel as c
from .lantern_board_digest_run import d, lab, require, sha

NAME = "results/measured/lantern-board-digest.json"
PIN = "f84731621b37a8eee249d359c899b4bac260ca72e159ed0d4ec5b031b6c1a036"


def load():
    file = lab.ROOT / NAME
    require(sha(file) == PIN, "Unexpected evidence")
    data = lab.read(file)
    require(lab.h.lab.canonical(data) == file.read_bytes(), "Non-canonical evidence")
    return data


def ordered(log, minimum):
    require(
        type(log["start"]) is int
        and type(log["finish"]) is int
        and minimum <= log["start"] <= log["finish"],
        "Clock drift",
    )
    return log["finish"]


def public(log, source, expected, minimum):
    c.request(log)
    require(log["n"] == 1, "Expected one page")
    html = source.body("local", log["path"], True, log["data"])
    require(html == expected + "\n", "Page drift")
    return html, ordered(log, minimum)


def coupons(log, lists, start, seen, prior=None):
    last = ordered(log, start)
    for entry, ids in zip(log["rows"], lists, strict=True):
        code = entry["code"]
        require(d.b.CODE.fullmatch(code) and entry["members"] == ids, "Coupon scope")
        if prior:
            require(
                prior["code"] == code and prior["end"] == entry["end"] and code in seen,
                "Changed code or end",
            )
        else:
            life = 3600 if len(lists) > 1 else 12
            require(
                code not in seen
                and log["start"] // 1000 + life <= entry["end"] <= last // 1000 + life,
                "Unexpected expiry",
            )
            seen.add(code)
        require(entry["end"] * 1000 > last, "Late publication")
    return last


def check_row(row, case, ids, background, source, last, seen):
    kind, pos = case
    require((row["kind"], row["pos"]) == case, "Changed assignment")
    initial = row["initial"]
    item = initial["data"]
    c.request(initial)
    c.same(item, item)
    require(
        item["id"] == ids[220]
        and item["short_description"] == ""
        and initial["n"] == 1
        and initial["path"] == exp.shop.s.path([item["id"]]),
        "Interest binding",
    )
    watch = exp.base.watch_for(item, initial["start"], {"kind": kind})
    last = ordered(initial, last)
    prior = row["previous"]
    count = 5  # item, enrollment, two reference requests for final cart, final page
    past = None
    if kind == "new":
        require(prior is None and row["reference"] is None, "Unexpected prior code")
    else:
        last = coupons(prior, [exp.members(ids, kind, False)], last, seen)
        past = prior["rows"][0]
    for log in [row["stage"], row["publication"]]:
        require(log["saved"] == source.page, "Write to wrong page")
    last = ordered(row["stage"], last)
    before, last = public(
        row["enrollment"], source, exp.body(ids, background, prior, pos), last
    )
    if prior:
        reference = row["reference"]
        c.base.bill(
            reference,
            lab.TARGET if kind == "existing" else None,
            last,
            past["end"] * 1000,
        )
        last = ordered(reference, last)
        count += 2
    current = row["current"]
    last = coupons(current, [exp.members(ids, kind, True)], last, seen, past)
    published = current["rows"][0]
    end = published["end"] * 1000
    last = ordered(row["publication"], last)
    total = None if kind in ("denied", "absent") else lab.TARGET
    c.base.bill(row["truth"], total, last, end)
    last = ordered(row["truth"], last)
    after, last = public(
        row["observed"], source, exp.body(ids, background, current, pos), last
    )
    require(
        len(d.parse(after).offers) == 151 and d.parse(after).validate() == 450,
        "Lost links",
    )
    require(
        all(t["end"] * 1000 > last for t in background["rows"]), "Expired background"
    )
    lanes = row["lanes"]
    require(set(lanes) == set(exp.POLICIES), "Missing lane")
    for name, limit in exp.POLICIES.items():
        lane = lanes[name]
        at = lane["at"]
        require(last <= at and type(at) is int, "Decision clock")
        last = at
        new = kind not in ("existing", "absent") and (name != "new" or kind == "new")
        should = new and pos <= limit and at + 600 <= min(end, watch.until)
        expected = (
            {"code": published["code"], "end": published["end"]} if should else None
        )
        require(
            lane["choice"] == expected == exp.choose(watch, before, after, name, at),
            "Membership decision",
        )
    quote = row["quote"]
    if quote is not None:
        require(
            any(l["choice"] for l in lanes.values())
            and quote["code"] == published["code"]
            and quote["start"] + 600 <= end,
            "Unbound quote",
        )
        c.base.bill(quote, total, last, end)
        last = ordered(quote, last)
        count += 2
    else:
        require(
            not any(l["choice"] for l in lanes.values()) or last + 600 > end,
            "Missing cart",
        )
    for name in exp.POLICIES:
        lane = lanes[name]
        c.screen(lane, end)
        if lane["send"] is not None:
            require(
                lane["choice"]
                and total == lab.TARGET
                and quote
                and last <= lane["send"],
                "Unexpected display",
            )
            last = lane["send"]
    for lane in lanes.values():
        if lane["first"] is not None:
            require(last <= lane["first"], "Unobserved screen")
    return max(
        [last] + [l["first"] + l["ms"] for l in lanes.values() if l["first"]]
    ), count


def check(doc):
    c.base.versions(doc)
    require(
        doc["sources"] == exp.sources()
        and doc["writer"] == "digest"
        and doc["versions"]["timezone"] == "Asia/Seoul",
        "Unexpected lab",
    )
    setup = doc["setup"]
    ids = setup["ids"]
    require(
        ids == sorted(set(ids)) and len(ids) == 442 and setup["pid"] == ids[220],
        "Products changed",
    )
    page = d.b.Page(**doc["source"])
    require(
        page.page > ids[-1]
        and page
        == d.b.Page(
            "local",
            page.page,
            "ow-public",
            f"http://offerwatch.invalid/?page_id={page.page}",
        ),
        "Page identity",
    )
    seen = set()
    background = doc["background"]
    last = coupons(background, exp.allocation(ids, exp.sizes()), setup["finish"], seen)
    count = 2
    for row, case in zip(doc["rows"], exp.cases(), strict=True):
        last, n = check_row(row, case, ids, background, page, last, seen)
        count += n
    require(count == doc["requests"] and len(seen) == 165, "HTTP or coupon mismatch")
    return totals(doc["rows"])


def totals(rows):
    return {
        k: {
            "choices": sum(bool(r["lanes"][k]["choice"]) for r in rows),
            "success": sum(r["lanes"][k]["ms"] >= 500 for r in rows),
            "unknown": sum(r["lanes"][k]["different"] for r in rows),
        }
        for k in exp.POLICIES
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rerun", action="store_true")
    doc = exp.measure() if p.parse_args().rerun else load()
    check(doc)
    rows = doc["rows"]
    for k in ("new", "added", "existing", "denied", "absent"):
        print(k, totals([r for r in rows if r["kind"] == k]))
    print(
        doc["requests"],
        "HTTP,",
        doc["orders"],
        "orders, median public bytes",
        median(r["observed"]["wire"] for r in rows),
    )


if __name__ == "__main__":
    main()
