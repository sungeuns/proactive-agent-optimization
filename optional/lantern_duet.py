"""Recompute basket eligibility, line totals and display windows from pinned evidence."""

import json
from itertools import product

from . import lantern_duet_run as exp
from . import lantern_flock as base
from .lantern_flock import e, fields, lab, number, ordered, require
from .lantern_flock_choice import save

NAME = "results/measured/lantern-duet.json"
PIN = "b9bf1060f67c6f20e47febb627d064d2360f165dc38f07f0f253273805e6ac4c"
PRICES = {1: 104200, 51: 104200, 52: 104200}
MODES = ("brief", "scope", "html", "json")


def load():
    path = lab.ROOT / NAME
    require(e.sha(path) == PIN, "Evidence changed")
    data = lab.read(path)
    require(lab.h.lab.canonical(data) == path.read_bytes(), "Noncanonical evidence")
    return data


def exact(a, b):
    require(lab.h.lab.canonical(a) == lab.h.lab.canonical(b), "Unexpected record")


def setup(doc):
    fields(
        doc,
        "writer versions setup sources page grid catalog requests guests orders rows",
    )
    base.c.base.versions(doc)
    require(
        doc["writer"] == "duet"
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
    log = doc["catalog"]
    fields(log, "start finish n wire us cpu pairs")
    base.request(log)
    last = ordered(log, last)
    require(
        log["n"] == 2
        and log["pairs"] == [item[:2] for item in items[1:]]
        and all(type(pid) is int for pid, _ in log["pairs"])
        and log["us"] < (last - log["start"] + 1) * 1000,
        "Wrong product projection",
    )
    return page, items, last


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


def published(source, mode):
    public = {
        "code": source["code"],
        "discount": 5000,
        "end": source["end"],
        "country": "KR",
        "shipping": 0,
        "minimum": 2,
        "profile": "fixed-product-krw-v1",
        "items": [[*item, item[0] in source["members"]] for item in source["items"]],
    }
    lines = [
        "<h2>공개 쿠폰 안내</h2>",
        f"<p>코드 {source['code']} · 개당 5000원 할인 · 종료 {source['end']}초 (Unix)</p>",
        "<p>최소 2개 · 한국 무료배송</p>",
    ]
    if mode != "brief":
        public["scope"] = source["scope"]
        lines.append(
            "<p>한 종류만 허용</p>"
            if source["scope"] == "same"
            else "<p>대상끼리 혼합 가능</p>"
        )
    if mode in ("html", "json"):
        public["limit"] = source["limit"]
        lines.append(
            "<p>할인 적용은 최대 2개</p>"
            if source["limit"]
            else "<p>대상 전부 할인</p>"
        )
    if mode == "json":
        lines = lines[:1] + [
            "<pre>"
            + json.dumps(public, sort_keys=True, separators=(",", ":"))
            + "</pre>"
        ]
    else:
        lines.append("<ul>")
        lines.extend(
            f"<li>{pid} {sku} 104200원 {'대상' if active else '제외'}</li>"
            for pid, sku, _, active in public["items"]
        )
        lines.append("</ul>")
    return "\n".join(lines) + "\n", public


def audit(record, items, last, op, scope, limit, expanded, *, original=None, seen=None):
    fields(record, "op start finish scope limit items code discount end members")
    finish = ordered(record, last)
    exact(record["items"], items)
    exact(record["members"], [v[0] for v in items[: 3 if expanded else 1]])
    code = record["code"]
    end = number(record["end"]) * 1000
    require(
        record["op"] == op
        and record["scope"] == scope
        and number(record["discount"]) == 5000
        and number(record["limit"]) == limit
        and finish < end
        and exp.run.notice.CODE.fullmatch(code),
        "Invalid seller settings",
    )
    if original is None:
        require(
            code not in seen
            and record["start"] <= end - 23000
            and end <= finish + 24000,
            "Coupon replay or lifetime",
        )
        seen.add(code)
    else:
        require(
            code == original["code"] and record["end"] == original["end"],
            "Changed code or end",
        )
    return finish


def discounted(counts, scope, limit):
    n = sum(counts)
    if n < 2 or (all(counts) and scope == "same"):
        return None
    return n * 104200 - min(limit or n, n) * 5000


def names(items, counts):
    return [
        (pid, sku, n) for (pid, sku, _), n in zip(items[1:], counts, strict=True) if n
    ]


def guest(log, source, counts, last):
    fields(log, "start finish code http wire error before after")
    finish = ordered(log, last)
    require(
        log["code"] == source["code"]
        and number(log["wire"]) > 0
        and finish < source["end"] * 1000,
        "Wrong guest",
    )
    lines = names(source["items"], counts)
    n = sum(counts)
    charge = (
        discounted(counts, source["scope"], source["limit"])
        if all(pid in source["members"] for pid, _, _ in lines)
        else None
    )
    base = n * 104200
    exact(log["http"], [200] + [201] * len(lines) + [200 if charge else 400])
    exact(
        log["before"],
        {
            "totals": [base, 0, 0, base],
            "lines": [
                [pid, sku, q, 104200, 104200 * q, 104200 * q] for pid, sku, q in lines
            ],
        },
    )
    if not charge:
        require(
            log["error"] == "woocommerce_rest_cart_coupon_error"
            and log["after"] is None,
            "Unexplained refusal",
        )
    else:
        actual = log["after"]
        fields(actual, "lines totals")
        require(log["error"] is None, "Inconsistent result")
        exact(actual["totals"], [base, base - charge, 0, charge])
        total = 0
        # In this fixed-price, ascending-add-order fixture, the first line
        # uses the available units before the second one. Check this separately
        # from the total, without generalising to other plugins or prices.
        remaining = source["limit"] or n
        for row, ref in zip(actual["lines"], log["before"]["lines"], strict=True):
            exact(row[:-1], ref[:-1])
            cut = ref[-1] - number(row[-1])
            require(
                cut == min(remaining, row[2]) * 5000,
                "Not a fixed unit discount",
            )
            remaining -= cut // 5000
            total += row[-1]
        require(total == charge, "Wrong allocation")
    return finish


def matrix(grid, items, last, seen):
    for record, (scope, limit) in zip(grid, exp.RULES, strict=True):
        fields(record, "create offer bills")
        a, b = record["create"], record["offer"]
        last = audit(a, items, last, "create", scope, limit, False, seen=seen)
        last = audit(b, items, last, "expand", scope, limit, True, original=a)
        configs = [(n, total - n) for total in range(1, 5) for n in range(total + 1)]
        for counts, bill in zip(configs, record["bills"], strict=True):
            last = guest(bill, b, counts, last)
    return last


def choose(row, mode, *, final=False):
    kind = row["kind"]
    if kind in ("none", "prior", "withdraw"):
        return None
    scope = "same" if final and kind == "race" else row["scope"]
    scopes = ("same", "pool") if mode == "brief" else (scope,)
    limits = (0, 2) if mode in ("brief", "scope") else (row["limit"],)
    for choice in exp.choices(kind):
        for s, l in product(scopes, limits):
            cost = discounted(choice.counts, s, l)
            if cost and cost <= choice.ceiling:
                return choice
    return None


def candidate(source, choice):
    lines = names(source["items"], choice.counts)
    return {
        "sku": " + ".join(f"{sku}×{n}" for _, sku, n in lines),
        "krw": discounted(choice.counts, source["scope"], source["limit"]),
        "without": sum(choice.counts) * 104200,
        "coupon": source["code"],
        "until": source["end"] * 1000,
    }


def decision(row, mode, choice):
    if row["kind"] == "withdraw":
        return "revoked"
    if not choice:
        return "no_candidate"
    if row["kind"] == "during":
        return "revoked"
    price = discounted(choice.counts, row["scope"], row["limit"])
    if price is None:
        return "unverified"
    if price > choice.ceiling:
        return "over_budget"
    if row["kind"] == "race" and mode != "brief":
        return "changed"
    return "ready"


def phase(log, row, mode, page, source, last, *, returning):
    race = returning and row["kind"] == "race"
    fields(
        log,
        "start finish saves reads carts"
        + (" status candidate repeat" if returning else "")
        + (" change" if race else ""),
    )
    saves, reads, carts = log["saves"], log["reads"], log["carts"]
    choice = choose(row, mode) if returning else None
    status = decision(row, mode, choice) if returning else None
    verify = status in ("ready", "changed")
    require(
        all(type(v) is list for v in (saves, reads, carts))
        and len(saves) == 1 + race
        and len(carts) == int(bool(choice))
        and len(reads) == int(not returning or row["kind"] != "withdraw") + verify,
        "Wrong call count",
    )
    start = save(saves[0], page, mode, last)
    finish = ordered(log, start)
    last = log["start"]
    if reads:
        last = read(reads[0], page, source, mode, last)
    if choice:
        last = guest(carts[0], source, choice.counts, last)
    if race:
        switch = log["change"]
        last = audit(
            switch, source["items"], last, "change", "same", 0, True, original=source
        )
        last = save(saves[1], page, mode, last)
        source = switch
    if verify:
        last = read(reads[-1], page, source, mode, last)
    require(
        last <= finish
        and finish + 600 <= source["end"] * 1000
        and finish - log["start"] <= 5000,
        "Clock drift",
    )
    if not returning:
        return finish, None
    terminal = {"ready": "spent", "revoked": "revoked"}.get(status, "closed")
    require(
        log["status"] == status and log["repeat"] == [terminal, None],
        "Wrong handoff or repeat",
    )
    handoff = candidate(row["after"], choice) if status == "ready" else None
    exact(log["candidate"], handoff)
    return finish, {
        "status": status,
        "carts": len(carts),
        "requests": len(reads) + 2 * len(carts),
        "wire": sum(r["wire"] for r in reads + carts),
        "candidate": handoff,
    }


def display(lane, last, end, closed, output, correct):
    fields(lane, "send first ms different" + (" samples" if output else ""))
    if output is None:
        exact(lane, {"send": None, "first": None, "ms": 0, "different": False})
        return {"ms": 0, "different": False, "success": False, "stale": False}
    sent = number(lane["send"])
    require(
        type(lane["samples"]) is list and last <= sent <= end - 600 and lane["samples"],
        "Late or empty display",
    )
    start = first = None
    prior = sent
    duration = 0
    other = False
    for sample in lane["samples"]:
        require(type(sample) is list, "Missing pixel observation")
        instant, tag = sample
        require(
            prior <= number(instant) <= closed and tag in ("ok", "other", "blank"),
            "Bad sample",
        )
        other |= tag == "other"
        if instant < end:
            if tag != "ok":
                start = None
            elif start is None or instant - prior > 100:
                start = instant
            elif instant - start > duration:
                duration = instant - start
                first = start
        prior = instant
    require(
        lane["different"] is other
        and number(lane["ms"]) == duration
        and lane["first"] == first
        and (first is None or type(lane["first"]) is int),
        "Mismatched screen duration",
    )
    return {
        "ms": duration,
        "different": other,
        "success": duration >= 500 and correct,
        "stale": duration > 0 and not correct,
    }


def trial(pos, row, last, page, items, seen):
    fields(
        row,
        "kind scope limit order create before start baseline reference after truth arms restored final lanes closed",
    )
    kind, scope, limit = exp.CASES[pos]
    require(
        (row["kind"], row["scope"], number(row["limit"])) == (kind, scope, limit),
        "Case drift",
    )
    j = (pos % 4 + pos // 4) % 4
    order = MODES[j:] + MODES[:j]
    if pos // 4 % 2:
        order = order[::-1]
    require(list(order) == row["order"], "Wrong order")
    for k in ("baseline", "arms", "lanes"):
        fields(row[k], " ".join(MODES))
    create, before, after = row["create"], row["before"], row["after"]
    last = audit(create, items, last, "create", scope, limit, False, seen=seen)
    last = audit(
        before,
        items,
        last,
        "expand" if kind == "prior" else "audit",
        scope,
        limit,
        kind == "prior",
        original=create,
    )
    require(last <= number(row["start"]) < create["end"] * 1000, "Registration timing")
    last = row["start"]
    for mode in order:
        last, _ = phase(
            row["baseline"][mode], row, mode, page, before, last, returning=False
        )
    baskets = exp.choices(kind)
    last = guest(row["reference"], before, baskets[0].counts, last)
    last = audit(
        after,
        items,
        last,
        "audit" if kind in ("none", "prior") else "expand",
        scope,
        limit,
        kind != "none",
        original=create,
    )
    for bill, choice in zip(row["truth"], baskets, strict=True):
        last = guest(bill, after, choice.counts, last)
    race = kind == "race"
    require(
        all(type(row[k]) is list for k in ("restored", "final", "truth"))
        and len(row["restored"]) == 3 * race
        and len(row["final"]) == len(baskets) * race,
        "Unexpected control",
    )
    arms = {}
    for i, mode in enumerate(order):
        source = after
        if race and i:
            source = row["restored"][i - 1]
            last = audit(
                source, items, last, "change", "pool", 0, True, original=create
            )
        last, arms[mode] = phase(
            row["arms"][mode], row, mode, page, source, last, returning=True
        )
    if race:
        source = row["arms"][order[-1]]["change"]
        for bill, choice in zip(row["final"], baskets, strict=True):
            last = guest(bill, source, choice.counts, last)
    best = choose(row, "html", final=True) if kind != "during" else None
    expected = candidate(source, best) if best else None
    closed = number(row["closed"])
    require(closed >= last, "Invalid close")
    for mode, a in arms.items():
        a.update(
            display(
                row["lanes"][mode],
                last,
                create["end"] * 1000,
                closed,
                a["candidate"],
                a["candidate"] == expected,
            )
        )
    # The desktops are polled in one round-robin loop after all sends.
    active = [row["lanes"][k] for k in MODES if row["lanes"][k]["send"] is not None]
    cursor = last
    for lane in active:
        require(lane["send"] >= cursor, "Send order")
        cursor = lane["send"]
    for observations in zip(*(lane["samples"] for lane in active), strict=True):
        for at, _ in observations:
            require(cursor <= at, "Missing or reordered sample")
            cursor = at
    control = 1 + len(baskets) + len(row["final"])
    carts = control + sum(a["carts"] for a in arms.values())
    return closed, {
        "kind": kind,
        "expected": expected,
        "arms": arms,
        "carts": carts,
        "requests": 4 + 2 * control + sum(a["requests"] for a in arms.values()),
    }


def check(doc):
    try:
        page, items, last = setup(doc)
        seen = set()
        last = matrix(doc["grid"], items, last, seen)
        require(len(doc["rows"]) == len(exp.CASES), "Missing trials")
        result = []
        for pos, row in enumerate(doc["rows"]):
            last, evidence = trial(pos, row, last, page, items, seen)
            result.append(evidence)
        require(
            number(doc["guests"]) == 56 + sum(x["carts"] for x in result)
            and number(doc["requests"]) == 115 + sum(x["requests"] for x in result),
            "Count drift",
        )
        return result
    except (
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed Duet evidence") from exc


def main():
    doc = load()
    rows = check(doc)
    for mode in MODES:
        values = [r["arms"][mode] for r in rows[:16]]
        print(
            mode,
            "main",
            {
                k: sum(a[k] for a in values)
                for k in ("success", "different", "carts", "requests", "wire")
            },
            "control stale",
            sum(r["arms"][mode]["stale"] for r in rows[16:]),
        )
    print(
        doc["guests"],
        "unique guest carts",
        doc["requests"],
        "HTTP",
        doc["orders"],
        "orders",
    )


if __name__ == "__main__":
    main()
