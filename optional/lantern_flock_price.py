"""Reconcile recorded WooCommerce prices, independent carts and screen intervals.

The budget sweep is a calculation on the control carts, never another display
measurement. Guest token and pixel checks happened in the pinned runner.
"""

from copy import deepcopy

from . import lantern_flock as base
from . import lantern_flock_choice as choice
from . import lantern_flock_price_run as exp
from .lantern_flock import e, fields, lab, number, ordered, require

NAME = "results/measured/lantern-flock-price.json"
PIN = "1ae35bd19443defeb2dc6d004f1c594728b99fca04b477547fa445e1b8754023"
LIMIT = 94200
MODES = ("list", "plain", "marked")


def load():
    path = lab.ROOT / NAME
    require(e.sha(path) == PIN, "Unexpected price evidence")
    doc = lab.read(path)
    require(lab.h.lab.canonical(doc) == path.read_bytes(), "Noncanonical evidence")
    return doc


def audit(log, items, last, offer=None):
    fields(
        log, "op start finish items" + (" code discount members end" if offer else "")
    )
    finish = ordered(log, last)
    require(
        log["op"] == ("audit" if offer else "vary")
        and log["items"] == items
        and all(
            type(pid) is int and type(price) is int for pid, _, price in log["items"]
        ),
        "Invalid price source",
    )
    if offer:
        require(
            number(log["discount"]) == 10000
            and number(log["end"]) * 1000 > finish
            and all(type(v) is int for v in log["members"])
            and {k: log[k] for k in offer} == offer,
            "Coupon audit drift",
        )
    return finish


def guest(log, item, offer, last):
    fields(log, "start finish item sku code http amounts wire")
    finish = ordered(log, last)
    pid, sku, price = item
    require(
        number(log["item"]) == pid
        and log["sku"] == sku
        and log["code"] == offer["code"]
        and log["start"] < finish < offer["end"] * 1000
        and number(log["wire"]) > 0
        and log["http"] == [200, 201, 200]
        and all(type(v) is int for v in log["http"])
        and log["amounts"] == [price, 10000, 0, price - 10000]
        and all(type(v) is int for v in log["amounts"]),
        "Wrong cart identity, timing or delivered price",
    )
    return finish


def setup(doc):
    fields(
        doc,
        "writer versions setup page catalog sources prices background audit truth requests guests orders rows",
    )
    base.c.base.versions(doc)
    require(
        doc["writer"] == "flock-price"
        and doc["sources"] == exp.sources()
        and doc["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
        and number(doc["orders"]) == 0,
        "Unexpected shop or source drift",
    )
    state = doc["setup"]
    fields(state, "ids pid tag start finish")
    last = ordered(state, 1)
    ids = state["ids"]
    page = e.d.b.Page(**doc["page"])
    require(
        len(ids) == 442
        and all(e.d.b.valid_id(i) for i in ids)
        and ids == sorted(set(ids))
        and number(state["pid"]) == ids[220]
        and number(state["tag"]) > 0
        and e.d.b.valid_id(page.page)
        and page.page > ids[-1]
        and page
        == e.d.b.Page(
            "local",
            page.page,
            "ow-public",
            f"http://offerwatch.invalid/?page_id={page.page}",
        ),
        "Wrong page or product scope",
    )
    items = [[ids[0], "TEA-1", 104200]] + [
        [ids[i + 50], f"TEA-{i + 51}", 104200 + i] for i in range(100)
    ]
    last = audit(doc["prices"], items, last)
    catalog = doc["catalog"]
    fields(catalog, "start finish n wire us cpu pairs")
    base.request(catalog)
    last = ordered(catalog, last)
    require(
        catalog["pairs"] == [item[:2] for item in items[1:]]
        and all(type(pid) is int for pid, _ in catalog["pairs"])
        and catalog["n"] == 100
        and catalog["us"] < (last - catalog["start"] + 1) * 1000,
        "Catalog drift",
    )
    seen = set()
    scopes = [[i[0] for i in items]] + [[pid] for pid in ids[250:399]]
    last = base.coupon_edit(doc["background"], scopes, last, seen)
    offer = doc["background"]["rows"][0]
    last = audit(doc["audit"], items, last, offer)
    for bill, item in zip(doc["truth"], items[1:], strict=True):
        last = guest(bill, item, offer, last)
    return page, items, seen, last


def read(log, plan, mode, source, last):
    fields(log, "cache cpu data finish n path start us wire")
    fields(log["data"], "id slug link status content")
    fields(log["data"]["content"], "protected rendered")
    # Rebuild the expected page from the audited WooCommerce records, without
    # using the experiment's publisher or making any new HTTP requests.
    marked = mode == "marked"
    members = set(source["members"])
    eligible = tuple((pid, sku) for pid, sku, _ in source["items"] if pid in members)
    offer = e.d.b.Board(source["code"], source["end"], eligible, marked)
    html = e.d.Digest((offer,)).render(public=True)
    expected = tuple(
        (pid, sku, price - source["discount"]) for pid, sku, price in source["items"]
    )
    if mode != "list":
        html += "\n" + exp.floor.appendix(expected, marked=marked)
    finish = base.public(log, plan.page, html + "\n", last, dynamic=False)
    require(
        log["cache"] is None and log["us"] < (finish - log["start"] + 1) * 1000,
        "Invalid static read",
    )
    data = deepcopy(log["data"])
    data["content"]["rendered"] = data["content"]["rendered"][:-1]
    reply = (plan.page.merchant, log["path"], True, data)
    floors = None
    if mode != "list":
        reply, (code, end, prices) = exp.floor.split(plan, reply)
        require(
            (code, end) == (source["code"], source["end"]) and prices == expected,
            "Wrong parsed price guarantee",
        )
        floors = [price for _, _, price in prices[1:]]
    hits = exp.agent._choices(plan, reply)
    for watch, offers in zip(plan.watches, hits, strict=True):
        require(
            offers == ([offer] if watch.item in members else []),
            "Unbound product eligibility",
        )
    return finish, floors


def invoke(log, mode, plan, source, last, *, returning):
    fields(
        log,
        "save reads start finish closed"
        + (" carts candidate status repeat" if returning else ""),
    )
    last = choice.save(log["save"], plan.page, mode, last)
    finish = ordered(log, last)
    (public,) = log["reads"]
    last, floors = read(public, plan, mode, source, log["start"])
    end = source["end"] * 1000
    score = None
    if returning:
        table = {pid: (sku, price) for pid, sku, price in source["items"]}
        minimum = dict(zip(list(table)[1:], floors, strict=True)) if floors else {}
        chosen = next(w for w in plan.watches if minimum.get(w.item, 0) <= w.ceiling)
        (bill,) = log["carts"]
        sku, price = table[chosen.item]
        last = guest(bill, [chosen.item, sku, price], source, last)
        amount = bill["amounts"][-1]
        ready = amount <= chosen.ceiling
        status = "ready" if ready else "exhausted"
        candidate = log["candidate"]
        if ready:
            require(
                candidate
                == {"sku": sku, "coupon": source["code"], "krw": amount, "until": end}
                and type(candidate["krw"]) is int
                and type(candidate["until"]) is int,
                "Unverified notification",
            )
        else:
            require(candidate is None, "Over-budget notification")
        require(
            log["status"] == status
            and log["repeat"] == ["spent" if ready else "exhausted", None],
            "Unexpected grant outcome or reopened cart",
        )
        score = {
            "status": status,
            "ready": ready,
            "wire": public["wire"] + bill["wire"],
            "elapsed": finish - log["start"],
            "carts": 1,
            "requests": 3,
        }
    closed = number(log["closed"])
    require(
        last <= finish <= closed < end
        and last + 600 <= end
        and finish - log["start"] <= 5000,
        "Late or unordered phase",
    )
    return closed, floors, score


def displays(row, scores, end, last):
    closed = number(row["closed"])
    require(last <= closed, "Trial clock drift")
    for mode in MODES:
        lane = row["lanes"][mode]
        fields(lane, "send first ms different")
        base.c.screen(lane, end)
        score = scores[mode]
        require(
            (lane["send"] is not None) == score["ready"],
            "Missing or unsolicited display",
        )
        if score["ready"]:
            require(last <= number(lane["send"]) <= end - 600, "Early or late dispatch")
            last = lane["send"]
        score.update(
            success=lane["ms"] >= 500, ms=lane["ms"], different=lane["different"]
        )
    for lane in row["lanes"].values():
        if lane["first"] is not None:
            first = number(lane["first"])
            require(
                last <= first
                and first + lane["ms"] <= closed
                and 0 < lane["ms"] <= 690,
                "Display order",
            )
    return closed


def trial(row, slot, page, items, seen, last, tables):
    fields(
        row,
        "slot order initial before start baseline reference current after truth arms lanes closed",
    )
    order = exp.order_for(slot)
    require(number(row["slot"]) == slot and row["order"] == list(order), "Wrong order")
    for key in ("baseline", "arms", "lanes"):
        fields(row[key], "list plain marked")
    last = base.coupon_edit(row["initial"], [[items[0][0]]], last, seen)
    offer = row["initial"]["rows"][0]
    last = audit(row["before"], items, last, offer)
    start = number(row["start"])
    end = offer["end"] * 1000
    require(last <= start < end < start + 60000, "Unexpected enrollment time")
    pairs = [item[:2] for item in items[1:]]
    options = exp.ranking(pairs, start, slot)
    rank = pairs[1:]
    rank.insert(slot - 1, pairs[0])
    require(
        [[w.item, w.sku] for w in options] == rank
        and all(
            w.ceiling == LIMIT
            and w.start == start
            and w.until == start + 60000
            and (w.merchant, w.country, w.region, w.postcode)
            == (page.merchant, "KR", "", "04524")
            for w in options
        ),
        "Grant, location or ranking changed",
    )
    plans = {k: exp.agent.Plan(page, options, k == "marked", 1) for k in MODES}
    last = start
    for k in order:
        plans[k].validate()
        last, prices, _ = invoke(
            row["baseline"][k],
            k,
            plans[k],
            row["before"],
            last,
            returning=False,
        )
        require(tables.setdefault(k, prices) == prices, "Changed enrollment terms")
    last = base.guest(row["reference"], pairs[0], offer, last, excluded=True)
    last = base.coupon_edit(
        row["current"], [[item[0] for item in items]], last, seen, offer
    )
    last = audit(row["after"], items, last, row["current"]["rows"][0])
    last = guest(row["truth"], items[1], offer, last)
    scores = {}
    for k in order:
        last, prices, scores[k] = invoke(
            row["arms"][k],
            k,
            plans[k],
            row["after"],
            last,
            returning=True,
        )
        require(prices == tables[k], "Changed return terms")
    last = displays(row, scores, end, last)
    return last, {
        "slot": slot,
        "modes": scores,
        "guests": 2 + sum(s["carts"] for s in scores.values()),
        "requests": 3 + 4 + sum(s["requests"] for s in scores.values()),
    }


def reconcile(doc):
    try:
        page, items, seen, last = setup(doc)
        known = [
            price - doc["audit"]["discount"]
            for _, _, price in doc["audit"]["items"][1:]
        ]
        totals = [bill["amounts"][-1] for bill in doc["truth"]]
        tables = {"known": known}
        runs = []
        for row, slot in zip(doc["rows"], exp.POSITIONS, strict=True):
            last, score = trial(row, slot, page, items, seen, last, tables)
            runs.append(score)
        require(
            tables["plain"] == tables["marked"] == known == totals
            and [i for i, v in enumerate(totals) if v <= LIMIT] == [0],
            "Cart, source or parsed minimum mismatch",
        )
        # Three initial HTTP requests (two warmups and the product list).
        # The 100 separate reference guests made two requests apiece.
        require(
            len(seen) == 150 + len(runs)
            and number(doc["guests"]) == len(totals) + sum(r["guests"] for r in runs)
            and number(doc["requests"])
            == 3 + 2 * len(totals) + sum(r["requests"] for r in runs),
            "Unexpected guest or HTTP count",
        )
        return runs, tables, totals
    except (
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        KeyError,
        OverflowError,
        StopIteration,
    ) as exc:
        raise RuntimeError("Malformed price evidence") from exc


def check(doc):
    """Eight matched trials. Per-mode costs include return reads and guest calls."""
    return reconcile(doc)[0]


def sweep(doc):
    """Modeled cart use and eligible matches. No timing or display inference."""
    _, tables, totals = reconcile(doc)
    size = len(totals)
    results = {b: {} for b in range(1, size + 1)}
    for mode, floors in tables.items():
        costs = []
        for slot in range(size):
            order = list(range(1, size))
            order.insert(slot, 0)
            used = 0
            for i in order:
                if floors is not None and floors[i] > LIMIT:
                    continue
                used += 1
                if totals[i] <= LIMIT:
                    costs.append(used)
                    break
            else:
                raise RuntimeError("Lost eligible alternative")
        for budget, entries in results.items():
            entries[mode] = {
                "hits": sum(n <= budget for n in costs),
                "carts": sum(min(n, budget) for n in costs),
            }
    return results


def main():
    doc = load()
    runs = check(doc)
    for row in runs:
        print(
            "measured rank",
            row["slot"],
            {
                k: (s["status"], s["ms"], s["different"])
                for k, s in row["modes"].items()
            },
        )
    for k in MODES:
        scores = [row["modes"][k] for row in runs]
        print(
            k,
            "success",
            sum(s["success"] for s in scores),
            "/",
            len(runs),
            "lanes with other pixel samples",
            sum(s["different"] for s in scores),
            "return bytes",
            sum(s["wire"] for s in scores),
            "return ms",
            sum(s["elapsed"] for s in scores),
        )
    print(
        doc["guests"],
        "distinct guests",
        doc["requests"],
        "HTTP",
        doc["orders"],
        "orders",
    )
    results = sweep(doc)
    print("Calculated matches and cart counts over 100 positions, without timing")
    for budget in sorted(exp.POSITIONS):
        print("modeled budget", budget, results[budget])


if __name__ == "__main__":
    main()
