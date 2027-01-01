"""Offline verification of FirstFleet's public snapshots and native cart observations."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstfleet_seller_gap_trial as gap
from .catch_renew_firstfleet_seller_cases import (
    BAD,
    RETURN,
    ROOT,
    ROUNDS,
    N,
    inputs,
    sources,
)

OUT = ROOT / "results/catch-renew-firstfleet-seller.json"
RAW = OUT.parent / "measured" / OUT.name
SHA = "65359b241e2b2dd9e901ff214f50173b8bde6bc4daee1a547b7d186c86a99d64"
LIMIT = 100_000
LONG_RAW = RAW.with_name("catch-renew-firstfleet-seller-gap.json")
LONG_SHA = "a447affa412f2312b237ded1d7cdac6a283a08c98113f59eea046b9c9f75ced2"


def need(condition):
    if not condition:
        raise ValueError("Inconsistent FirstFleet seller observation")


def encode(doc):
    return json.dumps(
        doc, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def same(doc, expected):
    # Wire values matter. Python equality alone conflates True, 1 and 1.0.
    need(encode(doc) == encode(expected))


def raw():
    content = RAW.read_bytes()
    need(sha256(content).hexdigest() == SHA)
    return json.loads(content)


def total(row):
    return row[2] + row[3]


def public(slot, rows):
    # Scan each full suffix independently. Include its newest maximum.
    winners = {max((total(r), r[0]) for r in rows[k:]) for k in range(len(rows))}
    points = sorted([seq, amount] for amount, seq in winners)
    hidden = points[:-16]
    return {
        "sku": f"INBOX-{slot}",
        "currency": "KRW",
        "now": rows[-1],
        "recent": points[-16:],
        "ends": hidden if len(hidden) <= 2 else [hidden[0], hidden[-1]],
    }


def extension(slot, row):
    return {
        "sku": f"INBOX-{slot}",
        "currency": "KRW",
        "now": row,
        "after": 0,
        "peak": [],
    }


def cart(obs, op, slot, row, *, blocked=False, late=False):
    index, begin, end, codes, size, lines, evidence = obs
    need(all(type(n) is int and n > 0 for n in (begin, end, size)))
    need(row[1] <= begin <= end)
    need(begin >= row[4] if late else end < row[4])
    discount = 3000 if slot >= 10 else 0
    expected = (
        [200] if op == "return" else [200, 200, 201, *([200] if discount else []), 200]
    )
    same(index, slot)
    same(codes, expected)
    same(lines, [[row[2], discount, row[3], total(row) - discount, []]])
    same(evidence, [] if blocked else extension(slot, row))


def confirm(rows, previous, indices, prices, fee, sale_end, ttl=900):
    seq = len(previous[0]) + 1
    at, until = rows[0][1], rows[0][4]
    need(all(type(n) is int for n in (at, until)) and 0 < at < until <= sale_end)
    need(until - at <= ttl and (seq == 1 or previous[0][-1][1] <= at))
    same(rows, [[seq, at, prices[i], fee, until] for i in indices])
    for log, row in zip(previous, rows, strict=True):
        log.append(row)


def replay(counts, log, hint):
    """Secondary replay at a common 100,000-won budget over every observation gap."""
    current = log[-1]
    affordable = total(current) <= LIMIT
    points = hint["ends"] + hint["recent"]
    for k, prior in enumerate(log[:-1]):
        observed = log[k:]
        truth = affordable and max(map(total, observed)) > LIMIT
        certified = affordable and (
            total(prior) > LIMIT
            or any(seq > prior[0] and high > LIMIT for seq, high in points)
        )
        need(not certified or truth)
        high_price = max(row[2] for row in observed)
        item_only = current[2] <= LIMIT < high_price
        counts["pairs"] += 1
        counts["eligible"] += int(truth)
        for arm, signal in (
            ("joint", certified),
            ("lastObserved", affordable and total(prior) > LIMIT),
            ("priceAlone", item_only),
            ("priceThenCart", affordable and item_only),
            (
                "latestFeeAppliedToHistory",
                affordable and high_price + current[3] > LIMIT,
            ),
        ):
            counts[arm + "Hit"] += int(signal and truth)
            counts[arm + "False"] += int(signal and not truth)
            counts[arm + "Miss"] += int(not signal and truth)


def verify_environment(data, n, rounds, zone):
    v = data["version"]
    need((v["wordpress"], v["woocommerce"], v["timezone"]) == ("7.2", "11.4.1", zone))
    ids = data["seed"]["ids"]
    need(all(type(key) is int and key > 0 for key in ids))
    need(len(set(ids)) == len(ids) == n)
    need(type(data["seed"]["end"]) is int and len(data["steps"]) == rounds)
    same(data["orders"], [0])


def verify_store(data, indices):
    n = len(indices)
    verify_environment(data, n, ROUNDS, "Asia/Seoul")
    same(data["indices"], indices)
    same(data["empty"], [])
    logs = [[] for _ in indices]
    counts = Counter()
    checks = Counter()
    for t, step in enumerate(data["steps"]):
        prices, fee = inputs(t)
        confirm(step["commit"], logs, indices, prices, fee, data["seed"]["end"])
        report = [public(i, log) for i, log in enumerate(logs)]
        same(step["export"], report)
        checks["publicBytes"] += len(encode(report))
        checks["suffixes"] += n * (t + 1)
        checks["publicReads"] += 1
        checks["commits"] += 1
        checks["products"] += n
        checks["bothEnds"] += sum(len(doc["ends"]) == 2 for doc in report)
        actions = []
        if not t:
            actions.append("prime")
        if n == N and t in RETURN:
            actions.append("return")
        if t == ROUNDS - 1:
            actions.extend(("return", "fresh"))
        need(set(step) == {"export", "commit", *actions})
        for op in actions:
            need(len(step[op]) == n)
            for slot, observation in enumerate(step[op]):
                cart(observation, op, slot, logs[slot][-1])
                checks[op + "Cart"] += 1
        for log, doc in zip(logs, report, strict=True):
            replay(counts, log, doc)
    return logs, checks, counts


def controls(data, logs):
    d = data["controls"]
    prices, fee = inputs(ROUNDS - 1)
    original = logs[BAD][-1]

    def other():
        return [public(i, log) for i, log in enumerate(logs) if i != BAD]

    def next_row(name, ttl=900):
        confirm(d[name], logs, range(N), prices, fee, data["seed"]["end"], ttl)

    cart(d["coupon"], "prime", BAD + 10, original, blocked=True)
    cart(d["cursor"], "return", BAD, original, blocked=True)
    same(d["private"], [[], []])
    same(d["price"], [original[2] - 500])
    same(d["price_public"], other())
    cheaper = original[:2] + [original[2] - 500] + original[3:]
    cart(d["price_cart"], "fresh", BAD, cheaper, blocked=True)
    same(d["fee"], [])
    same(d["fee_public"], [])
    changed = cheaper[:3] + [fee + 500, original[4]]
    need(total(changed) == total(original))
    cart(d["fee_cart"], "fresh", BAD, changed, blocked=True)
    next_row("reconfirm")
    same(d["profile"], [[], []])
    cart(d["profile_cart"], "fresh", BAD, logs[BAD][-1], blocked=True)
    next_row("repaired")
    same(d["stock"], [[], other()])
    same(d["stock_public"], other())
    codes, remaining, location, errors, evidence = d["stock_cart"]
    same([codes, location, evidence], [[200], True, []])
    same(remaining, [f"INBOX-{BAD}"])
    same(errors, ["woocommerce_rest_product_out_of_stock"])
    cart(d["unaffected"], "return", 0, logs[0][-1])
    same(d["restore"], [True])
    next_row("restocked")
    same(d["restocked_public"], [public(i, log) for i, log in enumerate(logs)])
    cart(d["available"], "fresh", BAD, logs[BAD][-1])
    same(d["zone"], [[200, 200], ["INBOX-3"], False, [], []])
    mixed = d["mixed"]
    same(
        [mixed[0], sorted(mixed[1]), *mixed[2:]],
        [[201, 200], ["INBOX-0", "INBOX-4"], True, [], []],
    )
    same(d["expired_commit"], [])
    next_row("short", 2)
    cart(d["late"], "return", 0, logs[0][-1], blocked=True, late=True)
    same(d["late_public"], [])
    return {
        "blockedCommits": 4,
        "blockedCarts": 9,
        "confirmedCarts": 2,
        "stock": {
            "retainedProducts": len(d["stock_public"]),
            "cartLines": len(remaining),
            "cartErrors": errors,
            "afterRestock": len(d["restocked_public"]),
        },
        "equalTotalChangeHeld": total(changed),
        "finalSequence": logs[0][-1][0],
    }


def gap_raw():
    body = LONG_RAW.read_bytes()
    need(sha256(body).hexdigest() == LONG_SHA)
    return json.loads(body)


def band_decision(prior, latest, last_above, budget):
    """Classify only what a public set of thresholds proves about a private budget."""
    if total(latest) > budget:
        return False
    if total(prior) > budget:
        return True
    for threshold, pos in zip(gap.BANDS, last_above, strict=True):
        if threshold >= budget and pos > prior[0]:
            return True
        if threshold <= budget and pos <= prior[0]:
            return False
    return None


def gap_check(data):
    same(data["sources"], gap.sources())
    verify_environment(data, N, gap.LAST, "UTC")
    logs = [[] for _ in range(N)]
    cart_count = 0
    hidden_sequences = []
    last_above = [[0] * len(gap.BANDS) for _ in logs]
    for seq, step in enumerate(data["steps"], 1):
        prices = gap.inputs(seq)
        confirm(step["commit"], logs, range(N), prices, gap.FEE, data["seed"]["end"])
        views = [public(i, log) for i, log in enumerate(logs)]
        same(step["export"], views)
        need(("carts" in step) == (seq in (2, gap.LAST)))
        if "carts" in step:
            for slot, obs in zip(range(N), step["carts"], strict=True):
                cart(obs, "prime" if seq == 2 else "return", slot, logs[slot][-1])
                cart_count += 1
        if seq >= 3:
            hidden = 0
            for i in range(0, N, 2):
                left, right = views[i : i + 2]
                hidden += int(encode(left | {"sku": right["sku"]}) == encode(right))
            need(hidden in (0, N // 2))
            if hidden:
                hidden_sequences.append(seq)
        for i, log in enumerate(logs):
            for k, threshold in enumerate(gap.BANDS):
                if total(log[-1]) > threshold:
                    last_above[i][k] = seq
    need(
        hidden_sequences
        and hidden_sequences == list(range(hidden_sequences[0], gap.LAST + 1))
    )
    final = data["steps"][-1]["export"]
    outcomes = Counter()
    for i, log in enumerate(logs):
        prior, current = log[1], log[-1]
        # The public tables have no per-reader value. A buyer knows only their
        # previous confirmation and the current product with its public facts.
        same(
            last_above[i],
            [
                max((r[0] for r in log if total(r) > band), default=0)
                for band in gap.BANDS
            ],
        )
        for delta in (0, -1, 1):
            budget = gap.BANDS[i // 2] + delta
            truth = total(current) <= budget < max(map(total, log[1:]))
            decision = band_decision(prior, current, last_above[i], budget)
            need(decision is None or decision == truth)
            if delta == 0:
                need(truth == (i % 2 == 0) and decision == truth)
                outcomes["onGridEligible"] += int(truth)
                outcomes["onGridDecided"] += 1
                replay_at_limit = total(prior) > budget or any(
                    s > prior[0] and high > budget
                    for s, high in final[i]["ends"] + final[i]["recent"]
                )
                need(not replay_at_limit and total(current) <= budget)
                outcomes["onGridVisibleHits"] += int(replay_at_limit)
                outcomes["onGridWithBandsHits"] += int(decision)
            else:
                outcomes["offGridEligible"] += int(truth)
                outcomes["offGridHeld"] += int(decision is None)
                outcomes["offGridDecided"] += int(decision is not None)
                outcomes["offGridHits"] += int(decision is True)
    page = {"items": final}
    proposal = page | {
        "thresholds": gap.BANDS,
        "lastAbove": {item["sku"]: last_above[i] for i, item in enumerate(final)},
    }
    full = {
        "items": [
            {"sku": f"INBOX-{i}", "currency": "KRW", "rows": log}
            for i, log in enumerate(logs)
        ]
    }
    return {
        "sha256": LONG_SHA,
        "rounds": gap.LAST,
        "products": N,
        "cartChecks": cart_count,
        "firstIndistinguishableSeq": hidden_sequences[0],
        "indistinguishablePairsAtEnd": N // 2,
        "publicBytes": len(encode(page)),
        "extraBytes": len(encode(proposal)) - len(encode(page)),
        "allHistoryBytes": len(encode(full)),
        "bandsKRW": list(gap.BANDS),
        **outcomes,
        "orders": 0,
    }


def summarize(data):
    same(data["sources"], sources())
    joint = data["joint"]
    logs, batch, decision = verify_store(joint, list(range(N)))
    separate = Counter()
    baseline = Counter()
    need(len(data["separate"]) == N)
    for i, store in enumerate(data["separate"]):
        _, stats, count = verify_store(store, [i])
        separate.update(stats)
        baseline.update(count)
        # Both sides were checked against their full histories above. Now compare
        # actual outputs directly, normalizing only local identifiers and clocks.
        for group, alone in zip(joint["steps"], store["steps"], strict=True):
            doc = group["export"][i]
            single = alone["export"][0]
            same(
                doc["now"][0:1] + doc["now"][2:4],
                single["now"][0:1] + single["now"][2:4],
            )
            same(doc, single | {"sku": doc["sku"], "now": doc["now"]})
    same(decision, baseline)
    need(decision["pairs"] == N * ROUNDS * (ROUNDS - 1) // 2)
    return {
        "sha256": SHA,
        "woocommerce": joint["version"]["woocommerce"],
        "products": N,
        "stores": 1 + N,
        "joint": dict(batch),
        "separate": dict(separate),
        "matchedPublicProducts": batch["products"],
        "allProductsReadRatio": separate["publicReads"] / batch["publicReads"],
        "meanSingleProductBytePenalty": round(
            batch["publicBytes"] * N / separate["publicBytes"], 3
        ),
        "replay": {"budgetKRW": LIMIT, **decision},
        "controls": controls(joint, logs),
        "longGap": gap_check(gap_raw()),
        "orders": 0,
    }


def check():
    result = summarize(raw())
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
