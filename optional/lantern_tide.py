"""Offline replay of Tide's one-cart decisions and recorded screen intervals.

No WordPress installation, guest tokens, raw frames or network are required.
Token uniqueness, the calibration foils and the 100 ms sampling-gap check ran
in the pinned recorder. We check the saved intervals against dispatch, expiry,
independent guest totals and the final shipping rules.
"""

import json

from . import lantern_flock as base
from . import lantern_tide_run as exp
from .lantern_flock import e, fields, lab, number, ordered, require
from .lantern_flock_choice import save

NAME = "results/measured/lantern-tide.json"
PIN = "6efbe994e1c24eac4a2e36dc70adb6b7c50080c8b4864d2d40e74d1725c5afde"
MODES = ("price", "html", "json")
PRIMARY = 16
PRICES = {1: 104200, 51: 104200, 52: 110000, 53: 109999, 54: 99999}


def load():
    path = lab.ROOT / NAME
    require(e.sha(path) == PIN, "Unexpected Tide evidence")
    data = lab.read(path)
    require(lab.h.lab.canonical(data) == path.read_bytes(), "Noncanonical evidence")
    return data


def audit(log, items, last, offer=None, basis=None):
    fields(
        log,
        "op items start finish" + (" code discount members end zones" if offer else ""),
    )
    finish = ordered(log, last)
    require(
        log["items"] == items
        and log["op"] == ("audit" if offer else "base")
        and all(type(i) is int and type(price) is int for i, _, price in log["items"]),
        "Product, SKU or price drift",
    )
    if offer:
        require(
            {k: log[k] for k in offer} == offer
            and number(log["end"]) * 1000 > finish
            and all(type(v) is int for v in log["members"])
            and number(log["discount"]) == 10000,
            "Coupon audit drift",
        )
        fields(log["zones"], "KR JP")
        for country, rule in log["zones"].items():
            fields(rule, "minimum fee before_coupon")
            require(
                number(rule["minimum"]) == 100000
                and number(rule["fee"]) == 15000
                and rule["before_coupon"] is basis[country],
                "Wrong shipping terms",
            )
    return finish


def setup(doc):
    fields(
        doc,
        "writer versions setup sources page prices catalog requests guests orders rows",
    )
    base.c.base.versions(doc)
    require(
        doc["writer"] == "tide"
        and doc["sources"] == exp.sources()
        and number(doc["orders"]) == 0
        and doc["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
        "Unexpected source or shop",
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
        "Unbound page or catalog",
    )
    items = [[ids[i - 1], f"TEA-{i}", p] for i, p in PRICES.items()]
    last = audit(doc["prices"], items, last)
    log = doc["catalog"]
    fields(log, "start finish n wire us cpu pairs")
    base.request(log)
    last = ordered(log, last)
    require(
        log["n"] == 4
        and log["pairs"] == [item[:2] for item in items[1:]]
        and all(type(pid) is int for pid, _ in log["pairs"])
        and log["us"] < (last - log["start"] + 1) * 1000,
        "Wrong product projection",
    )
    return page, items, last


def published(source, mode):
    """Independently reconstruct the complete public WordPress post."""
    code, end, off = source["code"], source["end"], source["discount"]
    items = [
        [pid, sku, price, pid in source["members"]]
        for pid, sku, price in source["items"]
    ]
    zones = {}
    for country in ("KR", "JP"):
        zone = source["zones"][country]
        zones[country] = [zone["minimum"], zone["fee"]]
        if mode != "price":
            zones[country].append(zone["before_coupon"])
    public = {
        "code": code,
        "end": end,
        "discount": off,
        "profile": "single-fixed-krw-v1",
        "items": items,
        "zones": zones,
    }
    lines = ["<h2>공개 쿠폰 안내</h2>"]
    if mode == "json":
        lines.append(
            "<pre>"
            + json.dumps(public, sort_keys=True, separators=(",", ":"))
            + "</pre>"
        )
    else:
        lines.extend(
            [f"<p>코드 {code} · 정액 할인 {off}원 · 종료 {end}초 (Unix)</p>", "<ul>"]
        )
        for pid, sku, price, member in items:
            lines.append(
                f"<li>{pid} {sku} {price}원 {'대상' if member else '제외'}</li>"
            )
        lines.append("</ul>")
        for c, (minimum, fee, *basis) in zones.items():
            tail = (
                ""
                if not basis
                else (" · 쿠폰 적용 전" if basis[0] else " · 쿠폰 적용 후")
            )
            lines.append(f"<p>{c} {minimum}원 이상 무료배송 · 미달 {fee}원{tail}</p>")
    return "\n".join(lines) + "\n", public


def read(log, page, source, mode, last):
    fields(log, "cache cpu data finish n path start us wire")
    fields(log["data"], "id slug link status content")
    fields(log["data"]["content"], "protected rendered")
    html, public = published(source, mode)
    finish = base.public(log, page, html, last, dynamic=False)
    require(
        log["cache"] is None
        and log["us"] < (finish - log["start"] + 1) * 1000
        and exp.t.parse(log["data"]["content"]["rendered"][:-1], mode) == public,
        "Wrong static read or parser result",
    )
    return finish


def prices(item, early):
    price = item[2]
    old_fee = 0 if price >= 100000 else 15000
    new_fee = 0 if (price if early else price - 10000) >= 100000 else 15000
    return [price, 0, old_fee, price + old_fee], [
        price,
        10000,
        new_fee,
        price - 10000 + new_fee,
    ]


def guest(bill, item, source, country, last):
    fields(bill, "start finish item sku code http amounts before wire")
    finish = ordered(bill, last)
    included = item[0] in source["members"]
    before, after = prices(item, source["zones"][country]["before_coupon"])
    require(
        [number(bill["item"]), bill["sku"]] == item[:2]
        and bill["code"] == source["code"]
        and bill["start"] < finish < source["end"] * 1000
        and number(bill["wire"]) > 0
        and bill["http"] == [200, 201, 200 if included else 400]
        and all(type(n) is int for n in bill["http"])
        and bill["before"] == before
        and all(type(n) is int for n in bill["before"])
        and bill["amounts"] == (after if included else None)
        and (not included or all(type(n) is int for n in bill["amounts"])),
        "Wrong guest, item, timing, discount or delivered amount",
    )
    return finish


def qualifies(row, before, after):
    return (
        after is not None
        and after[-1] <= row["limit"]
        and (row["intent"] == "coupon" or after[-1] < before[-1])
    )


def winner(row, bills):
    if row["kind"] in ("withdraw", "during"):
        return None
    return next(
        (
            bill
            for bill in bills
            if bill["item"] not in row["before"]["members"]
            and qualifies(row, bill["before"], bill["amounts"])
        ),
        None,
    )


def decision(row, mode, rank):
    """Infer the cart a reader can open from the public information alone."""
    kind = row["kind"]
    if kind == "withdraw":
        return None, "revoked"
    choices = (True, False) if mode == "price" else (row["basis"],)
    for item in rank:
        if (
            item[0] in row["before"]["members"]
            or item[0] not in row["after"]["members"]
        ):
            continue
        if not any(qualifies(row, *prices(item, b)) for b in choices):
            continue
        if kind == "during":
            return item, "revoked"
        if not qualifies(row, *prices(item, row["basis"])):
            return item, "rejected"
        if kind == "race" and mode != "price":
            return item, "changed"
        return item, "ready"
    return None, "no_candidate"


def phase(row, page, mode, last, *, returning, rank=None, target=None):
    race = returning and row["kind"] == "race"
    source = row["after" if returning else "before"]
    log = row["arms" if returning else "baseline"][mode]
    fields(
        log,
        "saves reads carts start finish"
        + (" status candidate repeat" if returning else "")
        + (" change" if race else ""),
    )
    saves, reads, carts = log["saves"], log["reads"], log["carts"]
    item, status = decision(row, mode, rank) if returning else (None, "enroll")
    first_read = not (returning and row["kind"] == "withdraw")
    verify = status in ("ready", "changed")
    require(
        all(type(v) is list for v in (saves, reads, carts))
        and len(saves) == 1 + race
        and len(reads) == first_read + verify
        and len(carts) == int(item is not None),
        "Unexpected publication, guest or verification count",
    )
    last = save(saves[0], page, mode, last)
    finish = ordered(log, last)
    last = log["start"]
    if first_read:
        last = read(reads[0], page, source, mode, last)
    if item:
        last = guest(carts[0], item, source, row["country"], last)
    if race:
        changed = log["change"]
        basis = {c: v["before_coupon"] for c, v in source["zones"].items()}
        basis[row["country"]] = False
        last = audit(changed, source["items"], last, row["current"]["rows"][0], basis)
        last = save(saves[1], page, mode, last)
        source = changed
    if verify:
        last = read(reads[-1], page, source, mode, last)
    end = source["end"] * 1000
    require(
        last <= finish < end and last + 600 <= end and finish - log["start"] <= 5000,
        "Clock drift or late check",
    )
    if not returning:
        return finish, None
    ready = status == "ready"
    closed = "spent" if ready else "revoked" if status == "revoked" else "closed"
    require(
        log["status"] == status and log["repeat"] == [closed, None],
        "Wrong decision or repeated return",
    )
    handoff = log["candidate"]
    if ready:
        require(
            target
            and target["item"] == item[0]
            and handoff
            == {
                "sku": target["sku"],
                "coupon": source["code"],
                "until": end,
                "krw": target["amounts"][-1],
                "without": target["before"][-1],
            }
            and all(type(handoff[k]) is int for k in ("krw", "without", "until")),
            "Wrong rank or unverified candidate",
        )
    else:
        require(handoff is None, "Unapproved candidate")
    return finish, {
        "status": status,
        "ready": ready,
        "sku": handoff["sku"] if ready else None,
        "without": handoff["without"] if ready else None,
        "krw": handoff["krw"] if ready else None,
        "carts": len(carts),
        "requests": len(reads) + 2 * len(carts),
        "wire": sum(r["wire"] for r in [*reads, *carts]),
        "elapsed": finish - log["start"],
    }


def displays(row, scores, last, current):
    # A stale display may match the original calibration for 500 ms or more.
    # Score it against the final independently verified carts.
    closed = number(row["closed"])
    end = row["after"]["end"] * 1000
    require(last <= closed, "Trial order")
    for mode in MODES:
        lane = row["lanes"][mode]
        fields(lane, "first ms different send")
        base.c.screen(lane, end)
        score = scores[mode]
        require(
            (lane["send"] is not None) == score["ready"],
            "Missing or unsolicited display",
        )
        if score["ready"]:
            require(
                last <= number(lane["send"]) <= end - 600, "Unverified or late dispatch"
            )
            last = lane["send"]
        correct = bool(
            current
            and score["sku"] == current["sku"]
            and score["krw"] == current["amounts"][-1]
            and score["without"] == current["before"][-1]
        )
        score.update(
            ms=lane["ms"],
            different=lane["different"],
            stale=lane["ms"] > 0 and not correct,
            success=lane["ms"] >= 500 and correct,
            increased=lane["ms"] > 0 and score["krw"] > score["without"],
        )
    for lane in row["lanes"].values():
        if lane["first"] is not None:
            first = number(lane["first"])
            require(
                last <= first
                and 0 < lane["ms"] <= 690
                and first + lane["ms"] <= closed,
                "Unobserved interval",
            )
    return closed


def trial(row, pos, case, items, page, last, seen, zones):
    fields(
        row,
        "kind country prefs limit intent basis order initial before start baseline reference current after truth arms final lanes closed",
    )
    kind, country, prefs, limit, intent, basis = case
    order = MODES[pos % 3 :] + MODES[: pos % 3]
    if pos % 2:
        order = order[::-1]
    require(
        row["kind"] == kind
        and row["country"] == country
        and row["prefs"] == list(prefs)
        and all(type(i) is int for i in row["prefs"])
        and number(row["limit"]) == limit
        and row["intent"] == intent
        and row["basis"] is basis
        and row["order"] == list(order),
        "Wrong trial, grant or presentation order",
    )
    for key in ("baseline", "arms", "lanes"):
        fields(row[key], "price html json")
    catalog = dict(zip(PRICES, items, strict=True))
    rank = [catalog[i] for i in prefs]
    watched = sorted(item[0] for item in rank)
    old = watched if kind == "same" else [catalog[53][0]] if kind == "prior" else []
    new = [] if kind == "none" else watched
    last = base.coupon_edit(row["initial"], [[items[0][0], *old]], last, seen)
    offer = row["initial"]["rows"][0]
    zones[country] = not basis
    last = audit(row["before"], items, last, offer, zones)
    start = number(row["start"])
    require(last <= start < offer["end"] * 1000 < start + 60000, "Enrollment timing")
    last = start
    for mode in order:
        last, _ = phase(row, page, mode, last, returning=False)
    last = guest(row["reference"], rank[0], row["before"], country, last)
    if kind == "rise":
        catalog[51] = [*catalog[51][:2], 110001]
        rank = [catalog[i] for i in prefs]
    last = base.coupon_edit(row["current"], [[items[0][0], *new]], last, seen, offer)
    zones[country] = basis
    last = audit(
        row["after"], list(catalog.values()), last, row["current"]["rows"][0], zones
    )
    for item, bill in zip(rank, row["truth"], strict=True):
        last = guest(bill, item, row["after"], country, last)
    target = winner(row, row["truth"])
    require(bool(target) == (pos < PRIMARY or kind == "race"), "Opportunity drift")
    scores = {}
    for mode in order:
        last, scores[mode] = phase(
            row, page, mode, last, returning=True, rank=rank, target=target
        )
    current = target
    if kind == "race":
        zones[country] = False
        changed = row["arms"][order[-1]]["change"]
        for item, bill in zip(rank, row["final"], strict=True):
            last = guest(bill, item, changed, country, last)
        current = winner(row, row["final"])
        require(
            current and current["item"] != target["item"],
            "Missing changed-rule control",
        )
    else:
        require(row["final"] == [], "Unplanned guest cart")
    last = displays(row, scores, last, current)
    controls = 1 + len(rank) + len(row["final"])
    return last, {
        "kind": kind,
        "country": country,
        "prefs": list(prefs),
        "limit": limit,
        "basis": basis,
        "intent": intent,
        "expected": target["sku"] if target else None,
        "final": current["sku"] if current else None,
        "modes": scores,
        "guests": controls + sum(s["carts"] for s in scores.values()),
        "requests": 3 + 2 * controls + sum(s["requests"] for s in scores.values()),
    }


def check(doc):
    """Return the 16 paired trials then six controls. Mode costs cover return only."""
    try:
        page, items, last = setup(doc)
        seen = set()
        zones = {"KR": True, "JP": False}
        results = []
        for pos, (row, case) in enumerate(zip(doc["rows"], exp.CASES, strict=True)):
            last, score = trial(row, pos, case, items, page, last, seen, zones)
            results.append(score)
        # Two initial warm-up requests and a public catalog read.
        require(
            len(seen) == len(results) == 22
            and number(doc["guests"]) == sum(r["guests"] for r in results)
            and number(doc["requests"]) == 3 + sum(r["requests"] for r in results),
            "Wrong trial, guest or HTTP count",
        )
        return results
    except (
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed Tide evidence") from exc


def main():
    doc = load()
    results = check(doc)
    for row in results:
        print(
            row["kind"],
            row["country"],
            "before" if row["basis"] else "after",
            row["final"],
            {
                k: (s["status"], s["sku"], s["ms"], s["stale"])
                for k, s in row["modes"].items()
            },
        )
    for k in MODES:
        primary = [r["modes"][k] for r in results[:PRIMARY]]
        controls = [r["modes"][k] for r in results[PRIMARY:]]
        print(
            k,
            "main successes",
            sum(s["success"] for s in primary),
            "/",
            PRIMARY,
            "main return carts",
            sum(s["carts"] for s in primary),
            "main return HTTP",
            sum(s["requests"] for s in primary),
            "main displays above the no-coupon total",
            sum(s["increased"] for s in primary),
            "control stale displays",
            sum(s["stale"] for s in controls),
            "lanes with other pixel samples",
            sum(s["different"] for s in primary + controls),
        )
    print(
        doc["guests"],
        "distinct guests",
        doc["requests"],
        "HTTP",
        doc["orders"],
        "orders",
    )


if __name__ == "__main__":
    main()
