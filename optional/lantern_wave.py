"""Replay wire, time, guest totals and private screen traces for the 100-reader study."""

from email.utils import formatdate

from . import lantern_blend as base
from . import lantern_wave_run as exp
from .lantern_blend import exact, fields, lab, number, ordered, require, scale, v

NAME = "results/measured/lantern-wave.json"
PIN = "d2604c952c71943340f65601b14233674fd4e11237cbe956afd43fcd8f8ee575"
CATALOG = tuple(range(51, 71))
PAIR = (51, 52)


def evidence(name, pin):
    p = lab.ROOT / name
    require(v.e.sha(p) == pin, "Changed Wave evidence")
    doc = lab.read(p)
    require(lab.h.lab.canonical(doc) == p.read_bytes(), "Noncanonical evidence")
    return doc


def load():
    return evidence(NAME, PIN)


def setup(doc, writer, hashes):
    require(doc["writer"] == writer and doc["sources"] == hashes, "Wrong sources")
    return base.setup(dict(doc, writer="blend", sources=base.exp.sources()))


def created(offer, items, last, seen):
    fields(offer, "op start finish code scope members limit items end discount")
    finish = ordered(offer, last)
    exact(offer["items"], items)
    exact(offer["members"], [item[0] for item in items])
    require(
        offer["scope"] == "pool"
        and offer["op"] == "create"
        and number(offer["limit"]) == 2
        and number(offer["discount"]) == 5000
        and exp.d.run.notice.CODE.fullmatch(offer["code"])
        and offer["code"] not in seen
        and offer["start"] // 1000 + 120
        <= number(offer["end"])
        <= finish // 1000 + 120,
        "Unexpected source",
    )
    seen.add(offer["code"])
    return finish


def permission(event, page, allow, last):
    fields(event, "page start finish allowed")
    require(
        number(event["page"]) == page.page and event["allowed"] is allow,
        "Unexpected publication",
    )
    return ordered(event, last)


def read(log, page, offer, last, *, private=False):
    headers = log["headers"]
    data = {k: item for k, item in log.items() if k != "headers"}
    finish = (
        base.read(data, page, "json" if page.slug == "ow-copy" else "html", offer, last)
        if private
        else public_read(data, page, offer, last)
    )
    cache = (
        "private, no-store, max-age=0"
        if private
        else "public, max-age=5, must-revalidate"
    )
    midpoint = number(log["start"]) // 1000
    require(
        headers[0]
        in [
            ["date", formatdate(stamp, usegmt=True)]
            for stamp in range(midpoint, finish // 1000 + 1)
        ],
        "Origin date",
    )
    expected = [["cache-control", cache]]
    if not private:
        expected.append(["x-offerwatch-public", "wave-v1"])
    exact(headers[1:], expected + [["vary", "Origin"], ["vary", "Accept-Encoding"]])
    require(finish < offer["end"] * 1000, "Expired publication")
    return finish


def public_read(data, page, offer, last):
    fields(data, "cache cpu data finish n path start us wire")
    fields(data["data"], "id slug link status content")
    fields(data["data"]["content"], "protected rendered")
    html, _ = v.published(offer, "json")
    finish = v.base.public(data, page, html, last, dynamic=False)
    require(
        data["cache"] == "public, max-age=5, must-revalidate"
        and data["us"] < (finish - data["start"] + 1) * 1000,
        "Public observation drift",
    )
    return finish


def outcome(offer):
    return {
        "sku": "TEA-51×2 + TEA-52×1",
        "coupon": offer["code"],
        "until": offer["end"] * 1000,
        "without": 312700,
        "krw": 297700,
    }


def display(lanes, count, last, closed, source):
    expected = [str(i) for i in range(max(1, count))]
    fields(lanes, " ".join(expected))
    deadline = source["end"] * 1000
    require(last <= closed < deadline, "Display clock")
    results = []
    for i, k in enumerate(expected):
        trace = lanes[k]
        report = v.display(
            trace, last, deadline, closed, outcome(source) if count else None, True
        )
        if count:
            last = trace["send"]
        results.append(report)
    if count:
        for group in zip(*(lanes[k]["samples"] for k in expected), strict=True):
            for time, _ in group:
                require(last <= time, "Reversed sample order")
                last = time
    return results


def block(phase, offer, page, capacity, k, last, registering):
    fields(
        phase,
        "start finish body reads groups carts people winners repeat"
        + ("" if registering else " lanes closed"),
    )
    end = ordered(phase, last)
    clients = phase["people"]
    reads = phase["reads"]
    bills = phase["carts"]
    targets = [] if registering else [i for i in range(100) if (37 * i + 17) % 100 < k]
    exact(phase["winners"], targets)
    exact(sorted(number(i) for i, _ in bills), targets)
    require(
        len(clients) == 100 and len(phase["groups"]) == 100 // capacity,
        "Wrong group shape",
    )
    exact(
        phase["repeat"],
        []
        if registering
        else ["spent" if i in targets else "closed" for i in range(100)],
    )
    cursor = 0
    invoices = dict(bills)
    prior = phase["start"]
    for j, bounds in enumerate(phase["groups"]):
        members = range(j * capacity, (j + 1) * capacity)
        winners = [i for i in members if i in targets]
        exact(bounds, [cursor, cursor + 1 + len(winners)])
        first = reads[cursor]
        last_first = read(dict(first, data=phase["body"]), page, offer, prior)
        cursor += 1
        final_reads = []
        for _ in winners:
            log = reads[cursor]
            read(
                dict(log, data=phase["body"]), page, offer, reads[cursor - 1]["finish"]
            )
            final_reads.append(log)
            cursor += 1
        pending = []
        for i in members:
            person = clients[i]
            fields(person, "start finish observations checks status candidate state")
            finish = ordered(person, prior)
            winner = i in winners
            require(
                finish <= end
                and finish - person["start"] <= 5000
                and finish + 600 <= offer["end"] * 1000,
                "Late individual",
            )
            exact(person["checks"], 10 if winner else 4)
            exact(
                person["status"],
                "enrolled" if registering else "ready" if winner else "unchanged",
            )
            exact(person["candidate"], outcome(offer) if winner else None)
            observations = person["observations"]
            require(len(observations) == 1 + winner, "Unexpected observation")
            a, b = map(number, observations[0])
            require(
                person["start"] <= a <= first["start"] <= last_first <= b <= finish
                and b < first["start"] // 1000 * 1000 + 5000,
                "Window violation",
            )
            if winner:
                bill = invoices[i]
                quote_end, net = scale.invoice(bill, offer, PAIR, b)
                require(net == 297700, "Over ceiling")
                begin, b = map(number, observations[1])
                require(quote_end <= begin <= b <= finish, "Last observation")
                pending.append((begin, b))
            tick = number(person["state"][2])
            exact(
                person["state"],
                [
                    int(registering),
                    int(not registering),
                    tick,
                    "active" if registering else "spent" if winner else "closed",
                ],
            )
            require(b <= tick <= finish, "Unbound completion")
        # Each terminal public read must have been issued after that person's
        # private quote, even if separate waiting threads acquired the lock out of order.
        for check in final_reads:
            available = [
                interval
                for interval in pending
                if interval[0] <= check["start"] and check["finish"] <= interval[1]
            ]
            require(available, "No matching final request")
            pending.remove(min(available, key=lambda v: v[1]))
        prior = max(clients[i]["finish"] for i in members)
    require(cursor == len(reads), "Unknown read")
    all_io = sorted([*reads, *(b for _, b in bills)], key=lambda v: v["start"])
    point = phase["start"]
    for item in all_io:
        point = ordered(item, point)
    require(point <= end, "Pending I/O")
    results = []
    if not registering:
        closed = number(phase["closed"])
        results = display(phase["lanes"], k, end, closed, offer)
    return (end if registering else closed), {
        "pages": len(reads),
        "carts": len(bills),
        "http": len(reads) + 2 * len(bills),
        "wire": sum(q["wire"] for q in all_io),
        "ms": end - phase["start"],
        "timely": sum(r["success"] and not r["different"] for r in results),
        "wrong": sum(r["stale"] or r["different"] for r in results),
    }


def trial(row, i, pages, items, last, seen):
    fields(
        row,
        "k before private grant primary when initial order baseline after actual arms revoke closed drop",
    )
    k = (0, 1, 6, 7)[i]
    exact(row["k"], k)
    page = pages[2]
    before, after = row["before"], row["after"]
    last = created(before, items, last, seen)
    last = read(row["private"], page, before, last, private=True)
    last = permission(row["grant"], page, True, last)
    last = read(row["primary"], pages[1], before, last, private=True)
    require(last <= number(row["when"]), "Before registration")
    last, total = scale.invoice(row["initial"], before, PAIR, row["when"])
    require(total == 302700, "Initial invoice")
    sizes = [1, 10, 100]
    order = sizes[i % 3 :] + sizes[: i % 3]
    exact(row["order"], order)
    a = {}
    for key in ("baseline", "arms"):
        fields(row[key], "1 10 100")
    for size in order:
        last, a[size] = block(
            row["baseline"][str(size)], before, page, size, k, last, True
        )
    last = base.coupon(after, items, (CATALOG, 0), last, original=before)
    last, total = scale.invoice(row["actual"], after, PAIR, last)
    require(total == 297700, "After invoice")
    for size in reversed(order):
        last, cost = block(row["arms"][str(size)], after, page, size, k, last, False)
        a[size] = {key: cost[key] + a[size][key] for key in cost}
        require(a[size]["http"] == 200 // size + 3 * k, "Call accounting")
    last = permission(row["revoke"], page, False, last)
    last = read(row["closed"], page, after, last, private=True)
    last = scale.control(row["drop"], "drop", last)
    require(last < before["end"] * 1000, "Expired trial")
    return last, a


def check(doc):
    try:
        pages, items, last = setup(doc, "wave", exp.sources())
        seen = set()
        tables = []
        require(len(doc["rows"]) == 4, "Missing condition")
        for i, row in enumerate(doc["rows"]):
            last, totals = trial(row, i, pages, items, last, seen)
            tables.append(totals)
        arms = [v for table in tables for v in table.values()]
        # Three bootstrap requests, plus two control carts and three
        # non-shareable response checks for each of the four conditions.
        require(
            number(doc["requests"]) == 3 + 4 * 7 + sum(a["http"] for a in arms)
            and number(doc["guests"]) == 8 + sum(a["carts"] for a in arms),
            "Totals",
        )
        return tables
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed Wave study") from exc


def main():
    doc = load()
    for table in check(doc):
        for size in sorted(table):
            print("group size", size, table[size])
    print({k: doc[k] for k in ("requests", "guests", "orders")})


if __name__ == "__main__":
    main()
