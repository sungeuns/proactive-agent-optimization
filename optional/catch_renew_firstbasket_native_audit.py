"""Replay ordered reads against an independent post-edit product and cart check."""

import json
from collections import Counter
from hashlib import sha256
from statistics import median

from . import catch_renew_firstbasket_native_timing as timing

need = timing.need
RAW = timing.ROOT / "results/measured/catch-renew-firstbasket-native-timing.json"
PIN = "32fd1c1a68d387f293d5cb712bcf06138a6ffb0f9cfef8db11d7320b1016c51b"


def verify_read(event, code, kind, checker, witness=False):
    actual, start, end, sizes, trace = event
    need(actual == code and start <= end)
    checker.numbers([start, end, *sizes])
    prices = [36001, 36999, 37000] if kind == "swap" else timing.PRICES
    active = kind != "stock"
    if code == "P":
        t, u, codes, n, total, pages, rows = trace
        checker.strict([codes, n, total, pages], [[200], sizes[0], 3, 1])
        need(sizes[1] < sizes[0] and len(sizes) == 2)
        checker.strict(rows, [[i, p, active or i != 0] for i, p in enumerate(prices)])
        matches = rows == [[i, p, True] for i, p in enumerate(timing.PRICES)]
    else:
        threshold = 110000 + int(kind == "threshold")
        total, _ = checker.basket(
            [*trace, sizes],
            int(witness),
            [0, 1, 2],
            prices,
            threshold=threshold,
            stock=active,
        )
        t, u = trace[1:3]
        matches = (
            total == 110000
            and not trace[6][4]
            and [x[2] for x in trace[5]] == timing.PRICES
        )
    need(start // 1000 <= t <= u <= end // 1000)
    return matches


def validate_trial(checker, event, expected, prior):
    order, kind, gap = expected
    need((event["order"], event["kind"], event["gap"]) == expected)
    reset = event["reset"]
    need(prior // 1000 <= reset["at"] and 599 <= reset["until"] - reset["at"] <= 600)
    before = max(prior, reset["at"] * 1000)
    matches = []
    split = 0
    reads = event["reads"]
    if not gap:
        need("change" not in event)
    for i, (code, row) in enumerate(zip(order, reads, strict=True), 1):
        need(before <= row[1])
        matches.append(
            verify_read(row, code, kind if gap and i > gap else "unchanged", checker)
        )
        before = row[2]
        if gap == i:
            start, stop, edition = event["change"]
            need(before <= start <= stop)
            if kind == "threshold":
                checker.strict(edition, [5000, 110001])
            else:
                need(start // 1000 <= edition["at"] <= stop // 1000)
                need(599 <= edition["until"] - edition["at"] <= 600)
            before = stop
            split = int(row[2] // 1000 == stop // 1000)
    final = event["decision"]
    need(before <= final < reset["until"] * 1000)
    before = final
    compare = []
    for code, check in zip("PC", event["witness"], strict=True):
        need(before <= check[1])
        compare.append(verify_read(check, code, kind, checker, True))
        before = check[2]
    need(all(compare) == (gap == 0) and before < reset["until"] * 1000)
    return before, matches, split


def summarize(data, checker):
    checker.strict(data["sources"], timing.sources())
    summary = {"edits": 0, "sameSecond": 0, "controls": 0}
    paired = {}
    extra = {}
    rows = {}
    lag = {}
    for shop, zone in zip(data["stores"], ("UTC", "Asia/Seoul"), strict=True):
        version = shop["version"]
        need(
            version["timezone"] == zone
            and version["woocommerce"] == "11.4.1"
            and version["wordpress"] == "7.2"
        )
        checker.strict(shop["orders"], [0])
        checker.numbers(shop["ids"])
        need(len(shop["ids"]) == len(set(shop["ids"])) == 3)
        prior = shop["initial"]["at"] * 1000
        for key, entry in zip((0, 1), shop["setup"], strict=True):
            checker.basket(entry, key, [0, 1, 2], timing.PRICES, prime=True)
            need(prior // 1000 <= entry[1])
            prior = entry[2] * 1000
        choices = [("unchanged", 0)] + [(k, i) for k in timing.KINDS for i in (1, 2, 3)]
        sequence = [(order, k, i) for order in timing.ORDERS for k, i in choices]
        for expected, test in zip(
            sequence if zone == "UTC" else sequence[::-1], shop["trials"], strict=True
        ):
            order, kind, gap = expected
            prior, matches, split = validate_trial(checker, test, expected, prior)
            summary["edits"] += int(bool(gap))
            summary["controls"] += int(not gap)
            summary["sameSecond"] += split
            for end in (2, 3):
                if gap > end:
                    continue
                label = order[:end]
                window = rows.setdefault(label, Counter())
                reads = test["reads"][:end]
                point = reads[-1][2] if end == 2 and gap != 2 else test["decision"]
                if end == 2 and gap == 2:
                    point = test["change"][1]
                age = point - reads[0][2]
                need(0 <= age)
                latest = matches[end - 2 : end]
                allow = all(latest) and age < 2500
                window.update(
                    cases=1,
                    control=int(not gap),
                    controlsAllowed=int(not gap and allow),
                    expired=int(age >= 2500),
                )
                if gap <= 2:
                    paired.setdefault(label, Counter()).update(
                        runs=1,
                        get=end,
                        wrong=int(allow and gap != 0),
                        control=int(not gap),
                        body=sum(r[3][0] for r in reads),
                        gzip=sum(r[3][1] for r in reads),
                    )
                    if end == 3:
                        extra.setdefault(order, []).append(reads[-1][2] - reads[-1][1])
                if gap:
                    window.update(
                        wrong=int(allow),
                        over=int(allow and kind == "threshold"),
                        out=int(allow and kind == "stock"),
                        price=int(allow and kind == "swap"),
                        **{f"editsAfter{gap}": 1, f"wrongAfter{gap}": int(allow)},
                    )
                window.update(
                    body=sum(r[3][0] for r in reads), gzip=sum(r[3][1] for r in reads)
                )
                lag.setdefault(label, []).append((sum(r[2] - r[1] for r in reads), age))
    for key, values in lag.items():
        rows[key].update(
            medianGETms=median(v[0] for v in values), maxAgeMs=max(v[1] for v in values)
        )
    return {
        **summary,
        "sequences": rows,
        "paired": paired,
        "extraRequestMedianMs": {k: median(v) for k, v in extra.items()},
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)
