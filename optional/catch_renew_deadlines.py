"""Offline checks for the boundary between selection, reservation and one-shot permission.

Run with python3 -B -m optional.catch_renew_deadlines from the repository root.
The test fixture uses temporary SQLite files, simulated time and fabricated carts.
There is no notification transport and no observed user outcome.
"""

import json
from collections import Counter
from contextlib import contextmanager
from itertools import product

from tests.test_catch_renew_delivery import PrivateWatch, cart, packet

SKUS = "ABC"
DEADLINES_S = (24, 25, 26, 35)
CLAIM_MS = (20520, 20979, 20999, 21000, 21001, 21480)
ARM_MS = (20999, 21000, 21001, 21300, 21500)


@contextmanager
def fixture():
    case = PrivateWatch()
    try:
        case.setUp()
        yield case
    finally:
        case.doCleanups()


def reject(action, *args, **kwargs):
    try:
        action(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f"unexpected authorization by {action.__name__}")


def mixed(counts, ends, claim_ms, arm_ms, limit):
    # Independent oracle for these equal-price watches. A full four-second
    # window must remain, including at the later authorization check.
    def eligible(at):
        return sorted(
            (name for name in SKUS if at + 4000 < ends[name] * 1000),
            key=lambda name: (ends[name], name),
        )

    with fixture() as case:
        case.watches["C"] = case.watches["A"].copy()
        for row in case.products:
            row["extensions"]["offerwatch_notice"]["end"] = ends[row["sku"]]
        case.first = case.fetch(at=20500)
        case.data = packet(case.first)
        case.latest = case.fetch(at=arm_ms - 20)
        case.more = packet(case.latest)
        case.start(watches=case.watches)
        case.stamp = claim_ms
        claim = case.claim(limit=limit)
        selected = eligible(claim_ms)[:limit]
        assert claim["check"] == selected, claim
        assert claim["deferred"] == eligible(claim_ms)[limit:], claim
        counts["claims"] += 1
        ticket = claim["ticket"]
        if not selected:
            assert ticket is None
            counts["empty"] += 1
            return

        earlier = eligible(case.first.observed_ms)[:limit]
        if set(selected) - set(earlier):
            counts["newly_selected_claims"] += 1
        case.stamp = arm_ms
        bills = {name: cart(name) for name in SKUS}
        for entry in bills.values():
            entry["bill"]["checked_ms"] = claim_ms
        for name in sorted(set(SKUS) - set(selected)):
            reject(case.arm, ticket, entries={name: bills[name]})
            counts["denied_arm"] += 1
        out = case.arm(ticket, entries={name: bills[name] for name in selected})
        assert set(out) == set(selected)
        counts["armed_tickets"] += 1
        for name in SKUS:
            if name in selected:
                status = "matched" if name in eligible(arm_ms) else "hold"
                assert out[name]["status"] == status, (name, out, status)
                counts[status] += 1
            if name not in selected or name not in eligible(arm_ms):
                reject(case.once, ticket, name)
                counts["denied_once"] += 1
                continue
            expected = min(claim_ms + 1001, ends[name] * 1000 - 4000)
            assert out[name]["start_before_ms"] == expected
            assert case.once(ticket, name)
            reject(case.once, ticket, name)
            counts["denied_repeat"] += 1
        case.finish(ticket, receipts={})


def boundary(counts, mode, offset):
    with fixture() as case:
        if mode == "sale":
            case.products[0]["extensions"]["offerwatch_notice"]["end"] = 25
            case.first = case.fetch()
            case.data = packet(case.first)
            case.latest = case.fetch(at=20300)
            case.more = packet(case.latest)
        case.start(until_ms=25000 if mode == "watch" else 34000)
        case.stamp = 20025
        ticket = case.claim()["ticket"]
        case.stamp = 20325
        entry = cart("A")
        if mode in ("guard", "verified"):
            entry[mode]["until_ms"] = 25000
        if mode == "announced":
            entry["verified"]["announced_end_ms"] = 25000
        # The fixture cart was checked at 20100 ms. At 21100 it is still fresh.
        cutoff = 21101 if mode == "cart" else 21000
        result = case.arm(ticket, entries={"A": entry})["A"]
        assert result["status"] == "matched", (mode, result)
        assert result["start_before_ms"] == cutoff, (mode, result)
        case.stamp = cutoff + offset
        if offset < 0:
            assert case.once(ticket)
            counts["accepted_before"] += 1
            reject(case.once, ticket)
        else:
            reject(case.once, ticket)
            counts["denied_at_or_after"] += 1


def identity(counts, selected, billed, verified):
    with fixture() as case:
        case.start(watches={selected: case.watches["A"]})
        case.stamp = 20025
        ticket = case.claim()["ticket"]
        entry = cart(billed)
        entry["verified"] = cart(verified)["verified"]
        case.stamp = 20325
        if selected == billed == verified:
            out = case.arm(ticket, entries={selected: entry})
            assert out[selected]["status"] == "matched"
            assert case.once(ticket, selected)
            counts["valid"] += 1
        else:
            reject(case.arm, ticket, entries={selected: entry})
            reject(case.once, ticket, selected)
            counts["rejected"] += 1


def run():
    if not __debug__:
        raise RuntimeError("Run without -O so every assertion is checked")
    claims, cutoffs, ids = Counter(), Counter(), Counter()
    for deadlines in product(DEADLINES_S, repeat=3):
        ends = dict(zip(SKUS, deadlines, strict=True))
        for claim, arm, limit in product(CLAIM_MS, ARM_MS, range(4)):
            if claim + 20 <= arm:
                mixed(claims, ends, claim, arm, limit)
    modes = ("sale", "watch", "guard", "verified", "announced", "cart")
    for mode, offset in product(modes, (-1, 0, 1)):
        boundary(cutoffs, mode, offset)
    for selected, billed, verified in product(SKUS, repeat=3):
        identity(ids, selected, billed, verified)
    assert claims["claims"] == 4352 and claims["newly_selected_claims"] == 240
    assert cutoffs == {"accepted_before": 6, "denied_at_or_after": 12}
    assert ids == {"valid": 3, "rejected": 24}
    return {"mixed": claims, "boundary": cutoffs, "identity": ids}


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True, indent=2))
