"""Replay the first checkout observations, comparing the DOM to the store's own cart."""

from statistics import median

from . import lantern_desk as desk
from . import lantern_pledge as p
from . import lantern_porch_run as exp
from .lantern_desk import inventory
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-porch.json"
PIN = "2edc5a6f9ab0ccfb47293c000f24e4fabef8082e8cea1bf618e22f16919ae114"
MODES = ("html_same", "json_same", "html_copy", "json_copy")
CASES = ("stable", "cap", "rise", "fall", "one", "none", "withdrawn")
VERSION = "151.0.7922.34"


def load():
    return p.w.evidence(NAME, PIN)


def values(kind, code, same):
    n = 1 if kind == "one" else 2
    u = desk.unit(kind)
    gross = n * u + 104300
    off = 10000 if kind in ("cap", "one") else 15000
    return {
        "items": [["TEA-51", n, u, n * u + 5000 - off], ["TEA-52", 1, 104300, 99300]],
        "count": n + 1,
        "code": code.lower(),
        "currency": "KRW",
        "prec": 0,
        "gross": gross,
        "discount": off,
        "shipping": 0,
        "tax": 0,
        "fees": 0,
        "net": gross - off,
        "destination": same,
        "free": True,
        "stockError": kind == "none",
        "clean": kind != "none",
        "ready": True,
    }


def server(page, last, kind, cart):
    fields(
        page, "start finish bytes same copy checkout calls calculations at theme items"
    )
    finish = ordered(page, last)
    require(number(page["bytes"]) > 0, "Empty document")
    same = cart["destination"]
    calculations = 2 if kind == "one" and not same else 1
    exact(page["same"], same)
    exact(page["copy"], not same)
    exact(page["theme"], "ipsum")
    exact(page["checkout"], True)
    exact(page["items"], 2)
    last = page["start"]
    for call, route in zip(page["calls"], ("cart", "checkout"), strict=True):
        stamp = number(call["at"])
        require(last <= stamp <= finish, "Hydration order")
        exact(
            call,
            {
                "route": "/wc/store/v1/" + route,
                "hook": "woocommerce_hydration_request_after_callbacks",
                "at": stamp,
                "count": calculations,
                "total": str(cart["net"]),
                "shipping": "0",
                "address": same,
                "lines": [[sku, n, str(amount)] for sku, n, _, amount in cart["items"]],
                "errors": ["woocommerce_rest_product_out_of_stock"]
                if kind == "none"
                else [],
                "order": 0 if route == "checkout" else None,
            },
        )
        last = stamp
    exact(page["calculations"], calculations)
    require(last <= number(page["at"]) <= finish, "Footer order")
    return finish


def frame(report, width, reduced, cart, page, deadline):
    fields(
        report,
        "width reduced assets placeholder blocked errors begin at end expanded verdict trace",
    )
    exact([report["width"], report["reduced"]], [width, reduced])
    exact([report[k] for k in ("placeholder", "blocked", "errors")], [0, 0, 0])
    exact(report["assets"], 126)
    begin, at, end = (number(report[k]) for k in ("begin", "at", "end"))
    require(
        page["finish"] <= begin <= at <= end < deadline
        and at <= page["start"] + 5000
        and at + 600 <= deadline,
        "Browser time",
    )
    t = report["trace"]
    fields(
        t,
        "money rows firstData ready error first details frames zeroFrames last readyPrice data endData",
    )
    require(number(t["frames"]) >= 2, "Missing observations")
    amount = cart["net"]
    first, first_data, ready, details, last = (
        number(t[k]) for k in ("first", "firstData", "ready", "details", "last")
    )
    require(
        first <= ready <= details <= last
        and first_data <= ready <= at - begin <= last + 50
        and last <= end - begin + 50,
        "Frame time",
    )
    amounts = t["money"]
    require(type(amounts) is list, "Missing price changes")
    exact(len(amounts), 2 if width == 390 else 1)
    for entry in amounts:
        require(type(entry) is list and len(entry) == 2, "Unexpected price entry")
    exact(amounts[0][0], first)
    exact(amounts[-1][1], amount)
    require(first <= number(amounts[-1][0]) <= ready, "Late total")
    zeros = number(t["zeroFrames"])
    if len(amounts) == 2:
        exact(amounts[0][1], 0)
        require(0 < zeros < t["frames"] and amounts[-1][0] > first, "Missing zero")
    else:
        exact(zeros, 0)
    if width == 390:
        require(ready <= number(report["expanded"]) <= last, "Summary not expanded")
    else:
        exact(report["expanded"], None)
    exact(t["rows"], [[51, cart["count"] - 1], [52, 1]])
    exact(t["data"], cart)
    exact(t["endData"], cart)
    exact(t["readyPrice"], amount)
    if cart["stockError"]:
        require(number(t["error"]) <= last, "No stock notice")
    else:
        exact(t["error"], None)
    verdict = (
        "stock"
        if cart["stockError"]
        else "quantity"
        if cart["count"] != 3
        else "address"
        if not cart["destination"]
        else "within"
        if amount <= 297700
        else "over"
    )
    exact(report["verdict"], verdict)
    return {
        "width": width,
        "reduced": reduced,
        "first": first,
        "raw": amounts[0][1],
        "amount": amount,
        "zero": bool(zeros),
        "data": first_data,
        "ready": ready,
        "checked": at - begin,
        "details": details,
        "verdict": verdict,
        "delay": amounts[-1][0] - first,
    }


def trial(row, index, pages, items, last, seen):
    fields(
        row,
        "kind stock before permit start earlier baseline after arms lanes closed restore changed opened control check reset revoke drop",
    )
    kind = CASES[index]
    exact(row["kind"], kind)
    shift = index % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    last = inventory(row["stock"], items, last, "base", "base")
    before, after = row["before"], row["after"]
    code = before["code"]
    last = base.coupon(before, items, (p.w.CATALOG, 2), last, seen=seen)
    last = p.approval(row["permit"], code, True, last)
    require(last <= number(row["start"]), "Not registered")
    last, old = scale.invoice(row["earlier"], before, p.w.PAIR, row["start"])
    require(old == 302700, "Prior total")
    for key in ("baseline", "arms", "opened", "lanes"):
        fields(row[key], " ".join(MODES))
    for key, source in (("baseline", before), ("arms", after)):
        if key == "arms":
            last = base.coupon(after, items, (p.w.CATALOG, 0), last, original=before)
        for mode in order:
            last = p.phase(
                row[key][mode],
                mode.split("_")[0],
                pages,
                source,
                last,
                key == "baseline",
                MODES.index(mode),
                separate=True,
            )
    closed = number(row["closed"])
    end = before["end"] * 1000
    cutoff = end
    for mode in MODES:
        state = row["arms"][mode]
        lane = row["lanes"][mode]
        panel = v.display(lane, last, cutoff, closed, state["candidate"], True)
        exact(panel["different"], False)
        require(
            panel["success"] and panel["ms"] >= 500 and closed < cutoff,
            "Alert missing",
        )
        last = lane["send"]
    last = closed
    if kind == "cap":
        last = base.coupon(
            row["restore"], items, (p.w.CATALOG, 2), last, original=before
        )
    else:
        exact(row["restore"], None)
    last = inventory(
        row["changed"],
        items,
        last,
        kind if kind in ("rise", "fall", "one", "none") else "read",
        kind,
    )
    result = {}
    for mode in order:
        entry = row["opened"][mode]
        if kind == "withdrawn":
            fields(entry, "withdrawn")
            require(number(entry["withdrawn"]) >= last, "Read after withdrawal")
            last = entry["withdrawn"]
            result[mode] = []
            continue
        fields(entry, "page reports browser")
        exact(entry["browser"], VERSION)
        cart = values(kind, code, mode.endswith("_same"))
        page = entry["page"]
        last = server(page, last, kind, cart)
        dimensions = [(1200, False), (390, False)]
        if kind == "stable":
            dimensions.extend([(1200, True), (390, True)])
        result[mode] = [
            frame(report, width, reduced, cart, page, end)
            for report, (width, reduced) in zip(
                entry["reports"], dimensions, strict=True
            )
        ]
        last = max(r["end"] for r in entry["reports"])
    for mode, rec in zip(
        order if kind != "withdrawn" else (), row["control"], strict=True
    ):
        last = desk.snapshot(rec, items, last, code, kind, "cart", cached=kind == "one")
        for sample in result[mode]:
            exact(sample["amount"], rec["totals"][-1])
    last = inventory(row["check"], items, last, "read", kind)
    last = inventory(row["reset"], items, last, "base", "base")
    last = p.approval(row["revoke"], code, False, last)
    last = scale.control(row["drop"], "drop", last)
    require(last < end, "Late trial")
    return last, result


def check(doc):
    try:
        pages, items, last = p.w.setup(doc, "porch", exp.sources())
        require(exp.CASES == CASES and exp.MODES == MODES, "Case list")
        seen, rows = set(), {}
        count = 3
        for i, (kind, row) in enumerate(zip(CASES, doc["rows"], strict=True)):
            last, rows[kind] = trial(row, i, pages, items, last, seen)
            count += 22 + (8 if kind != "withdrawn" else 0)
        exact(doc["requests"], count)
        exact(doc["guests"], len(rows) * 5)
        return rows
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed checkout evidence") from exc


def summarize(rows):
    results = {}
    for width in (1200, 390):
        data = [
            r
            for row in rows.values()
            for group in row.values()
            for r in group
            if r["width"] == width and not r["reduced"]
        ]
        delays = [r["delay"] for r in data if r["zero"]]
        at_one = [r for r in data if r["checked"] <= 1000]
        results[width] = {
            "n": len(data),
            "zeros": len(delays),
            "zero_to_total": median(delays) if delays else None,
            "wrong_first_total": sum(r["raw"] != r["amount"] for r in data),
            "first": median(r["first"] for r in data),
            "ready": median(r["ready"] for r in data),
            "data": median(r["data"] for r in data),
            "details": median(r["details"] for r in data),
            "checked": median(r["checked"] for r in data),
            "head_start": median(r["details"] - r["checked"] for r in data),
            "checked_by_1s": len(at_one),
            "within_by_1s": sum(r["verdict"] == "within" for r in at_one),
            "details_by_1s": sum(r["details"] <= 1000 for r in data),
            "first_positive_in_budget": sum(r["amount"] <= 297700 for r in data),
            "unsupported_by_price_only": sum(
                r["amount"] <= 297700 and r["verdict"] != "within" for r in data
            ),
        }
    return results


if __name__ == "__main__":
    doc = load()
    print(summarize(check(doc)))
    print({k: doc[k] for k in ("guests", "requests", "orders")})
