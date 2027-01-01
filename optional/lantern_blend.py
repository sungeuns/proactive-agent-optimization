"""Recompute all five display decisions without starting the store or reading private carts."""

import json
from itertools import permutations

from . import lantern_blend_run as exp
from . import lantern_blend_scale as scale
from . import lantern_duet as v
from .lantern_duet import exact, fields, lab, number, ordered, require

NAME = "results/measured/lantern-blend.json"
PIN = "d9a7aecd87cebdd54ac95347f4e3fa00af65501a07e722ca5811d2af87718a87"
MODES = ("scope", "html", "json", "live", "data")
RANKS = tuple(permutations(range(70, 50, -1), 2))


def load():
    p = lab.ROOT / NAME
    require(v.e.sha(p) == PIN, "Changed display evidence")
    doc = lab.read(p)
    require(lab.h.lab.canonical(doc) == p.read_bytes(), "Noncanonical archive")
    return doc


def setup(doc):
    fields(
        doc,
        "writer versions setup pages vary catalog sources rows guests requests orders",
    )
    require(
        doc["writer"] == "blend"
        and doc["sources"] == exp.sources()
        and number(doc["orders"]) == 0,
        "Unexpected shop",
    )
    exact(
        doc["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    state = doc["setup"]
    fields(state, "start finish ids pid tag")
    ids = state["ids"]
    require(
        len(ids) == 442
        and all(v.e.d.b.valid_id(pid) for pid in ids)
        and ids == sorted(set(ids))
        and number(state["pid"]) == ids[220]
        and number(state["tag"]) > 0,
        "Catalog identity",
    )
    pages = [v.e.d.b.Page(**p) for p in doc["pages"]]
    previous = ids[-1]
    for page, slug in zip(pages, ("ow-public", "ow-return", "ow-copy"), strict=True):
        require(
            v.e.d.b.valid_id(page.page)
            and previous < page.page
            and page
            == v.e.d.b.Page(
                "local",
                page.page,
                slug,
                f"http://offerwatch.invalid/?page_id={page.page}",
            ),
            "Page identity",
        )
        previous = page.page
    last = scale.control(doc["vary"], "vary", ordered(state, 1))
    items = [[ids[j - 1], f"TEA-{j}", 104200 + (j - 51) * 100] for j in range(51, 71)]
    log = doc["catalog"]
    fields(log, "start finish n us cpu wire pairs")
    last = ordered(log, last)
    v.base.request(log)
    require(
        number(log["n"]) == 20 and log["us"] < (last - log["start"] + 1) * 1000,
        "Invalid projection",
    )
    exact(log["pairs"], [p[:2] for p in items])
    return pages, items, last


def coupon(log, items, rule, last, *, original=None, seen=None):
    fields(log, "op start finish scope limit items code discount end members")
    members, limit = rule
    finish = ordered(log, last)
    exact(log["items"], items)
    exact(log["members"], [items[n - 51][0] for n in members])
    end = number(log["end"])
    code = log["code"]
    require(
        log["scope"] == "pool"
        and number(log["discount"]) == 5000
        and number(log["limit"]) == limit
        and finish < end * 1000
        and exp.d.run.notice.CODE.fullmatch(code),
        "Wrong terms",
    )
    if original is None:
        require(
            log["op"] == "create"
            and code not in seen
            and log["start"] // 1000 + 30 <= end <= finish // 1000 + 30,
            "Unexpected coupon",
        )
        seen.add(code)
    else:
        require(
            log["op"] == "edit" and code == original["code"] and end == original["end"],
            "Wrong change",
        )
    return finish


def read(log, page, mode, source, last):
    fields(log, "cache cpu data finish n path start us wire")
    fields(log["data"], "id slug link status content")
    fields(log["data"]["content"], "protected rendered")
    html, obj = v.published(source, mode)
    # Duet had a single price. Substitute every line from the verified catalog.
    if mode != "json":
        for i, sku, price in source["items"]:
            html = html.replace(f"<li>{i} {sku} 104200원 ", f"<li>{i} {sku} {price}원 ")
    else:
        require(
            json.dumps(obj, sort_keys=True, separators=(",", ":")) in html,
            "Invalid JSON",
        )
    static = page.slug == "ow-public"
    finish = v.base.public(log, page, html, last, dynamic=not static)
    require(
        (not static or log["cache"] is None)
        and log["us"] < (finish - log["start"] + 1) * 1000,
        "Page timing",
    )
    exact(exp.d.t.parse(log["data"]["content"]["rendered"][:-1], mode), obj)
    return finish


def amount(pair, limit):
    i, j = pair
    gross = 312600 + 100 * (2 * (i - 51) + (j - 51))
    return gross, gross - (10000 if limit == 2 else 15000)


def best(rule, budget, cap=None):
    members, limit = rule
    for pos, pair in enumerate(RANKS):
        if (
            set(pair) <= set(members)
            and amount(pair, limit if cap is None else cap)[1] <= budget
        ):
            return pos
    return None


def probe(log, source, cond, budget, last):
    rank = best(cond, budget)
    members, limit = cond
    if rank is None:
        if len(members) == 1:
            # The rejected probe adds #52 to the single enrolled product.
            pair = (members[0], 52)
            finish = ordered(log, last)
            fields(log, "start finish code http wire error before after")
            require(
                log["code"] == source["code"]
                and number(log["wire"]) > 0
                and finish < source["end"] * 1000
                and log["error"] == "woocommerce_rest_cart_coupon_error"
                and log["after"] is None,
                "Not a rejected cart",
            )
            exact(log["http"], [200, 201, 201, 400])
            gross = amount(pair, limit)[0]
            rows = []
            for n in sorted(pair):
                pid, sku, price = source["items"][n - 51]
                q = 2 if n == pair[0] else 1
                rows.append([pid, sku, q, price, q * price, q * price])
            exact(log["before"], {"totals": [gross, 0, 0, gross], "lines": rows})
            return finish
        pair = min(permutations(members, 2), key=lambda p: amount(p, limit)[1])
    else:
        pair = RANKS[rank]
    finish, total = scale.invoice(log, source, pair, last)
    require((total <= budget) == (rank is not None), "Reference budget")
    return finish


def pick(case, partial):
    kind, old, new, budget, event = case
    earliest = best(old, budget, 0 if partial else None)
    confirmed = best(old, budget, 2 if partial else None)
    current = best(new, budget, 0 if partial else None)
    if kind == "withdraw" or current is None:
        return None
    if event == "first":
        return current if earliest is None else None
    return current if confirmed is not None and current < earliest else None


def candidate(source, rank):
    pair = RANKS[rank]
    base, total = amount(pair, source["limit"])
    name = " + ".join(f"TEA-{n}×{2 if n == pair[0] else 1}" for n in sorted(pair))
    return {
        "sku": name,
        "coupon": source["code"],
        "krw": total,
        "without": base,
        "until": source["end"] * 1000,
    }


def phase(row, k, pages, case, stage, last):
    labels = ("baseline", "quiet", "arms", "repeat")
    log = row[labels[stage]][k]
    kind, _, new, budget, _ = case
    idx, mode = exp.destination(k)
    page = pages[idx]
    source = row["before"] if stage < 2 else row["after"]
    rank = pick(case, k == "scope") if stage == 2 else None
    race = kind == "revert" and rank is not None
    fields(
        log,
        "start finish saves reads carts state status candidate consent"
        + (" change" if race else ""),
    )
    saves = log["saves"]
    require(
        len(saves) == (int(stage < 3) + int(race) if not idx else 0),
        "Unexpected publication",
    )
    if saves:
        last = v.save(saves[0], page, mode, last)
    finish = ordered(log, last)
    last = log["start"]
    previous = row[labels[stage - 1]][k]["state"] if stage else None
    status, ticks = "unchanged", 4
    if stage == 0:
        status = "enrolled"
    elif stage == 3:
        status, ticks = previous[3], 0
    elif stage == 2 and kind == "withdraw":
        status, ticks = "revoked", 1
    elif rank is not None:
        if kind == "during":
            status, ticks = "revoked", 6
        elif amount(RANKS[rank], new[1])[1] > budget:
            status, ticks = "over_budget", 6
        elif race and k != "scope":
            status, ticks = "changed", 9
        else:
            status, ticks = "ready", 10
    revoked = stage == 2 and status == "revoked"
    exact(log["consent"], [True] * (ticks - int(revoked)) + [False] * int(revoked))
    require(log["status"] == status, "Unexpected decision")
    exact(log["candidate"], candidate(source, rank) if status == "ready" else None)
    first = stage < 3 and not (stage == 2 and kind == "withdraw")
    verify = status in ("ready", "changed")
    require(
        len(log["reads"]) == int(first) + verify
        and len(log["carts"]) == int(rank is not None),
        "Call budget",
    )
    if first:
        last = read(log["reads"][0], page, mode, source, last)
    floor = last
    if rank is not None:
        last, _ = scale.invoice(log["carts"][0], source, RANKS[rank], last)
    if race:
        last = coupon(log["change"], source["items"], exp.CAP, last, original=source)
        if saves:
            last = v.save(saves[1], page, mode, last)
    if verify:
        last = read(
            log["reads"][1], page, mode, log["change"] if race else source, last
        )
    require(last <= finish and finish - log["start"] <= 5000, "Invalid duration")
    if stage == 3:
        exact(log["state"], previous)
    else:
        require(finish + 600 <= source["end"] * 1000, "Late result")
        tick = number(log["state"][2])
        terminal = {"ready": "spent", "revoked": "revoked"}.get(status, "closed")
        exact(
            log["state"],
            [int(stage < 2), stage, tick, terminal if stage == 2 else "active"],
        )
        if revoked and kind == "withdraw":
            require(tick == previous[2], "Read after withdrawal")
        elif revoked:
            require(floor <= tick <= log["carts"][0]["start"], "Late consent")
        else:
            require(last <= tick <= finish, "Bad clock")
    return finish


def trial(pos, row, pages, items, seen, last):
    fields(
        row,
        "kind order before start baseline initial quiet after actual arms restored final lanes closed repeat drop",
    )
    for key in ("baseline", "quiet", "arms", "lanes", "repeat"):
        fields(row[key], " ".join(MODES))
    case = exp.CASES[pos]
    kind, old, new, budget, _ = case
    order = MODES[pos % 5 :] + MODES[: pos % 5]
    exact([row["kind"], row["order"]], [kind, list(order)])
    before, after = row["before"], row["after"]
    last = coupon(before, items, old, last, seen=seen)
    require(last <= number(row["start"]), "Before enrollment")
    last = row["start"]
    for k in order:
        last = phase(row, k, pages, case, 0, last)
    last = probe(row["initial"], before, old, budget, last)
    for k in order:
        last = phase(row, k, pages, case, 1, last)
    last = coupon(after, items, new, last, original=before)
    last = probe(row["actual"], after, new, budget, last)
    race = kind == "revert"
    restored = row["restored"]
    require(len(restored) == (4 if race else 0), "Unknown extra edit")
    for n, k in enumerate(order):
        if race and n:
            last = coupon(restored[n - 1], items, new, last, original=before)
        last = phase(row, k, pages, case, 2, last)
    if race:
        last = probe(
            row["final"], row["arms"][order[-1]]["change"], exp.CAP, budget, last
        )
    else:
        exact(row["final"], None)
    rank = pick(case, False)
    expected = (
        candidate(after, rank)
        if rank is not None and kind not in ("revert", "during")
        else None
    )
    require(bool(expected) == (pos < 12), "Different opportunity")
    closed = number(row["closed"])
    require(last <= closed, "Unexpected display timing")
    arms = {}
    active = []
    for k in MODES:
        arm = row["arms"][k]
        lane = row["lanes"][k]
        result = v.display(
            lane,
            last,
            before["end"] * 1000,
            closed,
            arm["candidate"],
            arm["candidate"] == expected,
        )
        if arm["candidate"]:
            active.append(lane)
        phases = [row[label][k] for label in ("baseline", "quiet", "arms", "repeat")]
        pages_read = [log for group in phases for log in group["reads"]]
        carts = arm["carts"]
        arms[k] = {
            **result,
            "status": arm["status"],
            "candidate": arm["candidate"],
            "carts": len(carts),
            "requests": len(pages_read) + 2 * len(carts),
            "wire": sum(log["wire"] for log in pages_read + carts),
        }
    for lane in active:
        require(last <= lane["send"], "Changed send order")
        last = lane["send"]
    for sample in zip(*(lane["samples"] for lane in active), strict=True):
        for at, _ in sample:
            require(last <= at, "Changed frame order")
            last = at
    last = closed
    for k in order:
        last = phase(row, k, pages, case, 3, last)
    last = scale.control(row["drop"], "drop", last)
    refs = 2 + race
    return last, {
        "kind": kind,
        "expected": expected,
        "arms": arms,
        "reference": refs,
        "carts": refs + sum(a["carts"] for a in arms.values()),
        "requests": refs * 2 + sum(a["requests"] for a in arms.values()),
    }


def check(doc):
    try:
        pages, items, last = setup(doc)
        seen = set()
        results = []
        require(len(doc["rows"]) == len(exp.CASES) == 19, "Missing comparison")
        for i, row in enumerate(doc["rows"]):
            last, result = trial(i, row, pages, items, seen, last)
            results.append(result)
        require(
            number(doc["guests"]) == sum(r["carts"] for r in results)
            and number(doc["requests"]) == 3 + sum(r["requests"] for r in results),
            "Count mismatch",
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
        raise RuntimeError("Malformed Blend evidence") from exc


def main():
    doc = load()
    rows = check(doc)
    for k in MODES:
        a = [r["arms"][k] for r in rows]
        print(
            k,
            "first / better / wrong",
            sum(r["success"] for r in a[:8]),
            sum(r["success"] for r in a[8:12]),
            sum(r["stale"] for r in a[12:]),
            "all",
            {
                z: sum(r[z] for r in a)
                for z in ("requests", "wire", "carts", "different")
            },
        )
    print({key: doc[key] for key in ("requests", "guests", "orders")})


if __name__ == "__main__":
    main()
