"""Verify two isolated WooCommerce series, including six distinct retained-cart groups."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from . import catch_renew_firstplan_store_policy as rules

ROOT = Path(__file__).resolve().parents[1]
NAME = "catch-renew-firstplan-store"
RAW = ROOT / f"results/measured/{NAME}.json"
OUT = ROOT / f"results/{NAME}.json"
ADAPTIVE = ROOT / f"results/measured/{NAME}-adaptive.json"
PINS = {
    "optional/catch_renew_firstplan_store.php": "c9601b5453d6802291962e0802c252980104da073e63c578ada868f314d024a8",
    "optional/catch_renew_firstplan_store_adaptive_live.py": "d6c24ed8634e6013233c94d85b4b29d6debd379304e84d50b0a8b1da091622c0",
    "optional/catch_renew_firstplan_store_adaptive_run.sh": "79a3aafb3610f293ecfcc8d531d5b0ec3de695cc92245eec4d3287ed55f46c3f",
    "optional/catch_renew_firstplan_store_live.py": "80329842b0959d3536463648bdde600490136b46e8613a971a4614c1f72bb097",
    "optional/catch_renew_firstplan_store_policy.py": "070f6f4248e3a97b0c7f79e1b234a1e57c0cf3d23495deef043554ca27aec78b",
    "optional/catch_renew_firstplan_store_run.sh": "3c4127cab2538f310cc0b52175c517b798d188866c9dab77264fc5b9ce5bcd29",
    "research/catch-renew-firstplan-store-adaptive-plan.ko.md": "0ec5115f36065a4328348c257386041c29a3fe27007dece8ffc96620b629aa13",
    "research/catch-renew-firstplan-store-extension.ko.md": "1c3ef585c57872ca01f04b6260d2f2d3ed83d7a21b30b3caa86d55a82a14d014",
    "research/catch-renew-firstplan-store-plan.ko.md": "078b21b1cd25dd669bff4520ef4a60ca719483b59f8d32808aada6e033fc7836",
    "results/measured/catch-renew-firstplan-store-adaptive.json": "b30442a944c4498bc352752680154b50850a9b6955343d3b121ac817e8a700b9",
    "results/measured/catch-renew-firstplan-store.json": "44de5d37c9f7506e601872e30e4954e8f41a1bcafa5a9e3459c287140ec09432",
}
need = rules.need
ERROR = "woocommerce_rest_cart_coupon_error"


def encode(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


def expected(slot, i):
    price = rules.PRICES[slot % 12]
    threshold, rate = rules.SHIPPING[i]
    saved = 2300 if slot >= 12 and i < 7 else 0
    fee = 0 if price - saved >= threshold else rate
    return [price, saved, fee, price - saved + fee, []]


def check_board(board, i, shop):
    first = shop["frames"][0]["public"]
    coupon = shop["frames"][6]["public"]["terms"][-1] if i >= 6 else first["terms"][-1]
    need(
        first["terms"][-1]
        > shop["seed"]["end"]
        > shop["frames"][6]["public"]["terms"][-1]
    )
    for field in ("prices", "sha256", "modified", "bytes", "end"):
        need(board[field] == first[field])
    need(board["prices"] == rules.PRICES)
    need(board["bytes"] > 0 and re.fullmatch("[a-f0-9]{64}", board["sha256"]))
    need(board["modified"] and board["end"] == shop["seed"]["end"] > board["at"])
    need(board["terms"] == [*rules.SHIPPING[i], 2300, coupon])
    need(board["announced"] == rules.announcement(i))
    active = board["at"] <= coupon
    need(active == (i < 7))
    samples = [
        board["terms"],
        [*board["terms"], active],
        list(rules.SHIPPING[i]),
        [2300, coupon, active],
    ]
    need(
        board["markers"]
        == [hashlib.sha256(encode(part)).hexdigest()[:32] for part in samples]
    )
    need(type(board["sql"]) is int and board["sql"] >= 0)


def check_cart(row, slot, i, op, remaining, earliest, latest):
    number, start, finish, codes, size, replies = row
    need(
        type(number) is int and number == slot and earliest <= start <= finish <= latest
    )
    need(type(size) is int and size > 0 and 1 <= len(replies) <= 2)
    if op == "return":
        need(codes == [200] * len(replies) and len(codes) <= remaining)
        if replies[0][-1]:
            need(i >= 7 and slot >= 12 and replies[0][-1] == [ERROR])
            need(len(replies) == min(2, remaining))
        else:
            need(len(replies) == 1)
    else:
        wanted = [200, 200, 201]
        if slot >= 12:
            wanted.extend([200] if i < 7 else [400, 200])
        need(codes == wanted and len(replies) == 1)
    for subtotal, saved, fee, total, errors in replies:
        need(all(type(n) is int for n in (subtotal, saved, fee, total)))
        need(subtotal == rules.PRICES[slot % 12] and saved in (0, 2300))
        need(fee in {0, *(cost for _, cost in rules.SHIPPING)})
        need(subtotal - saved + fee == total and type(errors) is list)
    if not replies[-1][-1]:
        need(replies[-1] == expected(slot, i))
    else:
        need(op == "return" and remaining == 1 and len(codes) == 1)
    return finish


def verify_store(shop, zone):
    need(shop["versions"]["timezone"] == zone)
    need(
        shop["versions"]["wordpress"] == "7.2"
        and shop["versions"]["woocommerce"] == "11.4.1"
    )
    need(shop["orders"] == 0 and len(shop["frames"]) == len(rules.PHASES))
    ids = shop["seed"]["ids"]
    need(len(ids) == 12 and ids == sorted(set(ids)))
    states = {m: rules.empty(zone) for m in (*rules.TRIAL, "all")}
    previous = 0
    for i, frame in enumerate(shop["frames"]):
        public, after = frame["public"], frame["after"]
        check_board(public, i, shop)
        check_board(after, i, shop)
        current = public["at"]
        last = after["at"]
        need(previous <= current <= last)
        need(set(frame["trials"]) == set(states))
        for method in states if i else ("all", *rules.TRIAL):
            state = states[method]
            if not i or method == "all":
                order = list(state)
                remaining = None
            else:
                old = shop["frames"][i - 1]["public"]
                order = rules.rank(method, state, old, public["at"])
                remaining = rules.CAP - rules.charge(method)
            actual = frame["trials"][method]
            for j, row in enumerate(actual):
                need(j < len(order) and (remaining is None or remaining > 0))
                current = check_cart(
                    row,
                    order[j],
                    i,
                    "return" if i else "prime",
                    remaining if remaining is not None else 6,
                    current,
                    last,
                )
                rules.remember(state, row, i)
                if remaining is not None:
                    remaining -= len(row[3])
            need(len(actual) == len(order) or remaining == 0)
        if i:
            for slot, row in zip(states["all"], frame["fresh"], strict=True):
                current = check_cart(row, slot, i, "fresh", 6, current, last)
        else:
            need("fresh" not in frame)
        previous = last


def truth(shop, i):
    frame = shop["frames"][i]
    rows = (
        frame["fresh"]
        if i
        else frame["trials"]["all" if "all" in frame["trials"] else "adaptive"]
    )
    return {row[0]: row[-1][0][3] for row in rows}


def transitions(shop, i):
    old = truth(shop, i - 1)
    return {
        slot
        for slot, total in truth(shop, i).items()
        if old[slot] > rules.LIMITS[slot] >= total
    }


def replay_single(shop, i, m, limit):
    """Reopen once having checked all carts previously. Limit includes public reads."""
    prior = shop["frames"][i - 1]
    frame = shop["frames"][i]
    state = rules.empty(shop["versions"]["timezone"])
    for row in prior["fresh"] if i > 1 else prior["trials"]["all"]:
        rules.remember(state, row, i - 1)
    sequence = rules.rank(
        m,
        state,
        prior["public"],
        frame["public"]["at"],
        frame["public"] if m == "live" else None,
    )
    hits = transitions(shop, i)
    valid = truth(shop, i)
    rows = {row[0]: row for row in frame["trials"]["all"]}
    count = Counter(
        opportunities=len(hits),
        calls=rules.charge(m),
        matched=0,
        retries=0,
        wrong=0,
        unresolved=0,
    )
    for slot in sequence:
        if count["calls"] >= limit:
            break
        row = rows[slot]
        n = min(len(row[3]), limit - count["calls"])
        count["calls"] += n
        count["retries"] += n - 1
        reply = row[-1][n - 1]
        if reply[-1]:
            count["unresolved"] += 1
            continue
        if reply[3] <= rules.LIMITS[slot]:
            if slot in hits and valid[slot] == reply[3]:
                count["matched"] += 1
            else:
                count["wrong"] += 1
    need(count["calls"] <= limit)
    return count


def next_cart(state, seen):
    """Infer common fee and threshold bounds only from carts already opened."""
    free = min((v[0] - v[1] for v in seen.values() if not v[2]), default=10**12)
    paid = max((v[0] - v[1] for v in seen.values() if v[2]), default=0)
    fee = next((v[2] for v in seen.values() if v[2]), None)
    saved = next((v[1] for j, v in seen.items() if j >= 12), None)
    candidates = [
        j for j in state if j not in seen and state[j][1][3] > rules.LIMITS[j]
    ]

    def priority(j):
        price, discount, _, _ = state[j][1]
        use = saved if j >= 12 and saved is not None else discount
        net = price - use
        feasible = net <= rules.LIMITS[j]
        predicted = feasible and (
            net >= free or (fee is not None and net + fee <= rules.LIMITS[j])
        )
        return not predicted, not feasible, net <= paid, -net

    return min(candidates, key=priority, default=None)


def adaptive(shop, i, limit):
    prior = shop["frames"][i - 1]
    frame = shop["frames"][i]
    state = rules.empty(shop["versions"]["timezone"])
    for row in prior["fresh"] if i > 1 else prior["trials"]["all"]:
        rules.remember(state, row, i - 1)
    hits = transitions(shop, i)
    valid = truth(shop, i)
    rows = {row[0]: row for row in frame["trials"]["all"]}
    count = Counter(
        opportunities=len(hits), calls=0, matched=0, retries=0, wrong=0, unresolved=0
    )
    seen = {}
    while count["calls"] < limit:
        slot = next_cart(state, seen)
        if slot is None:
            break
        row = rows[slot]
        n = min(len(row[3]), limit - count["calls"])
        count["calls"] += n
        count["retries"] += n - 1
        reply = row[-1][n - 1]
        if reply[-1]:
            count["unresolved"] += 1
            break
        seen[slot] = reply
        if reply[3] <= rules.LIMITS[slot]:
            count[
                "matched" if valid[slot] == reply[3] and slot in hits else "wrong"
            ] += 1
    return count


def chained(shop, m):
    """Count actual confirmed matches. A second metric requires a prior observed high."""
    open_since = {}
    seen = set()
    phases = {}
    summary = Counter(
        immediate=0,
        late=0,
        proved_immediate=0,
        proved_late=0,
        wrong=0,
        public=0,
        cart=0,
        retries=0,
        unresolved=0,
        calls=0,
        prime=0,
        opportunities=0,
    )
    state = rules.empty(shop["versions"]["timezone"])
    for row in shop["frames"][0]["trials"][m]:
        rules.remember(state, row, 0)
        summary["prime"] += len(row[3])
    for i, frame in enumerate(shop["frames"][1:], 1):
        target = truth(shop, i)
        hits = transitions(shop, i)
        summary["opportunities"] += len(hits)
        for slot, amount in target.items():
            if amount > rules.LIMITS[slot]:
                open_since.pop(slot, None)
                seen.discard(slot)
            if slot in hits:
                open_since[slot] = i
        signal = 0 if m in ("all", "adaptive") else rules.charge(m)
        summary["public"] += signal
        details = Counter(
            new=len(hits), immediate=0, late=0, cart=0, retries=0, unresolved=0, over=0
        )
        rows = frame["trials"][m]
        for row in rows:
            slot = row[0]
            details["cart"] += len(row[3])
            details["retries"] += len(row[3]) - 1
            reply = row[-1][-1]
            if reply[-1]:
                details["unresolved"] += 1
                continue
            known_high = state[slot][1][3] > rules.LIMITS[slot]
            rules.remember(state, row, i)
            if reply[3] > rules.LIMITS[slot]:
                details["over"] += 1
                continue
            if reply[3] != target[slot]:
                summary["wrong"] += 1
                continue
            if slot in open_since and slot not in seen:
                when = "immediate" if open_since[slot] == i else "late"
                details[when] += 1
                if known_high:
                    summary["proved_" + when] += 1
                seen.add(slot)
        need(m == "all" or details["cart"] + signal <= rules.CAP)
        phases[rules.PHASES[i]] = dict(details)
        summary.update(details)
    summary["calls"] = summary["public"] + summary["cart"]
    need(
        summary["opportunities"]
        == summary.pop("new")
        >= summary["immediate"] + summary["late"]
    )
    return summary, phases


def summarize(stores):
    need(len(stores) == 2)
    for shop, zone in zip(stores, rules.ZONES, strict=True):
        verify_store(shop, zone)
    measured = {}
    for m in (*rules.TRIAL, "all"):
        combined = Counter()
        by_phase = {name: Counter() for name in rules.PHASES[1:]}
        by_zone = {}
        for shop in stores:
            count, phases = chained(shop, m)
            combined.update(count)
            by_zone[shop["versions"]["timezone"]] = dict(count)
            for name, row in phases.items():
                by_phase[name].update(row)
        measured[m] = {"sum": dict(combined), "by_zone": by_zone, "phase": by_phase}
    sweep = {}
    for cap in range(1, 37):
        summary = {}
        for method in (*rules.TRIAL, *rules.CONTROLS):
            tally = Counter()
            for shop in stores:
                for i in range(1, len(rules.PHASES)):
                    tally.update(replay_single(shop, i, method, cap))
            summary[method] = dict(tally)
        extra = Counter()
        ceiling = 0
        for shop in stores:
            for i in range(1, len(rules.PHASES)):
                extra.update(adaptive(shop, i, cap))
                ceiling += min(cap, len(transitions(shop, i)))
        summary["adaptive"] = dict(extra)
        need(
            all(
                row["matched"] <= ceiling and not row["wrong"]
                for row in summary.values()
            )
        )
        summary["ceiling"] = ceiling
        sweep[str(cap)] = summary
    counters = Counter()
    for shop in stores:
        for frame in shop["frames"]:
            counters["public"] += 2
            for group in frame["trials"].values():
                for row in group:
                    counters["retained"] += len(row[3])
            for row in frame.get("fresh", []):
                counters["control"] += len(row[3])
                counters["pairs"] += 1
            if frame is not shop["frames"][-1]:
                counters["announcementBytes"] += len(
                    encode(frame["public"]["announced"])
                )
    return {"observations": dict(counters), "actual": measured, "independent": sweep}


def verify_adaptive(shop, zone):
    need(shop["versions"]["timezone"] == zone)
    need(
        shop["versions"]["wordpress"] == "7.2"
        and shop["versions"]["woocommerce"] == "11.4.1"
    )
    ids = shop["seed"]["ids"]
    need(len(ids) == 12 and ids == sorted(set(ids)))
    need(shop["orders"] == 0 and len(shop["frames"]) == len(rules.PHASES))
    state = rules.empty(zone)
    end = 0
    for i, frame in enumerate(shop["frames"]):
        check_board(frame["public"], i, shop)
        check_board(frame["after"], i, shop)
        begin = frame["public"]["at"]
        need(end <= begin <= frame["after"]["at"])
        end = frame["after"]["at"]
        need(set(frame["trials"]) == {"adaptive"})
        rows = frame["trials"]["adaptive"]
        if not i:
            for slot, row in zip(state, rows, strict=True):
                begin = check_cart(row, slot, i, "prime", rules.CAP, begin, end)
                rules.remember(state, row, i)
            continue
        budget = rules.CAP
        seen = {}
        for row in rows:
            slot = next_cart(state, seen)
            need(slot is not None and budget > 0)
            begin = check_cart(row, slot, i, "return", budget, begin, end)
            rules.remember(state, row, i)
            budget -= len(row[3])
            if not row[-1][-1][-1]:
                seen[slot] = row[-1][-1]
        need(not budget or next_cart(state, seen) is None)
        for slot, row in zip(state, frame["fresh"], strict=True):
            begin = check_cart(row, slot, i, "fresh", rules.CAP, begin, end)


def sequential(stores):
    need(len(stores) == 2)
    total = Counter()
    grouped = {}
    for zone, shop in zip(rules.ZONES, stores, strict=True):
        verify_adaptive(shop, zone)
        counters, phases = chained(shop, "adaptive")
        grouped[zone] = {"sum": dict(counters), "phase": phases}
        total.update(counters)
    return {"sum": dict(total), "by_zone": grouped}


def replay():
    for path, pin in PINS.items():
        need(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == pin)
    return {
        "pins": PINS,
        **summarize(json.loads(RAW.read_bytes())),
        "followup": sequential(json.loads(ADAPTIVE.read_bytes())),
    }


def frozen():
    report = replay()
    need(report == json.loads(OUT.read_bytes()))
    return report


if __name__ == "__main__":
    summary = frozen()
    print(
        json.dumps(
            {
                **{k: v["sum"] for k, v in summary["actual"].items()},
                "adaptive": summary["followup"]["sum"],
            },
            indent=2,
        )
    )
