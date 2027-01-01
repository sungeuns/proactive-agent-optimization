"""Offline one-shot risk when a merchant uses representatives to classify totals."""

import json
from bisect import bisect_left
from collections import Counter
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require, unique

from . import gauge_screen as source

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/basis-risk.json"
PLAN = ROOT / "research/basis-risk-plan.ko.md"
PLAN_PIN = "2b72b2327f70f4be6c5c6e1960fac5e350c45bfb891e34ea51d906d3168e24ed"
FOLLOW = ROOT / "research/basis-risk-follow-plan.ko.md"
FOLLOW_PIN = "52254d350b29a8dfa22b711eecbb972658d417ec3e7beda15c70f704263ad5df"
GRID = tuple(range(9940, 10041))
CUTS = {
    "center": (9999, 10000, 10001),
    "even": tuple(GRID[(2 * i + 1) * len(GRID) // 32] for i in range(16)),
    "grid": GRID,
}
METHODS = ("first", "ends", "spread1", "spread60", "full")


def classify(units, read, cuts, mode):
    """Only the guest quotes requested via read are available to the seller."""
    require(mode in METHODS and len(units) > 1 and cuts == tuple(sorted(set(cuts))))
    seen = {}

    def fee(i):
        if i not in seen:
            seen[i] = read(i) - units[i]
        return seen[i]

    anchor = fee(0)
    fallback = False
    if mode == "ends":
        fallback = fee(len(units) - 1) != anchor
    elif mode.startswith("spread"):
        d = int(mode[6:])
        for i, unit in enumerate(units[1:], 1):
            # Within a certified spread, every possible total must select
            # the same first qualifying cutoff. Probe any ambiguous item.
            if bisect_left(cuts, unit + anchor - d) != bisect_left(
                cuts, unit + anchor + d
            ):
                fee(i)
        fallback = max(seen.values()) - min(seen.values()) > d
    if fallback or mode == "full":
        for i in range(len(units)):
            fee(i)
    labels = tuple(
        bisect_left(cuts, u + seen.get(i, anchor)) for i, u in enumerate(units)
    )
    return labels, tuple(seen), fallback


def panels():
    for shop, seller in zip(
        source.load()["shops"], source.lab.load()["shops"], strict=True
    ):
        require(shop["swap"] == seller["swap"] and len(shop["cases"]) == 12)
        for parity in (0, 1):
            units = tuple(range(9700 + parity, 9748, 2))
            items = source.lab.SKUS[parity::2]
            rounds = []
            for c in shop["cases"]:
                rows = seller["cases"][c["scene"]]["api"]["rows"][source.CODE]
                public = tuple(rows[k][2] for k in items)
                private = tuple(c["truth"][k][2] for k in items)
                require(public == private)
                rounds.append((public, private))
            yield units, rounds


def classify_result(prices, bands, budget, cuts):
    """A spent private allowance is never reused, even on a bad hint."""
    first = next((t for t, v in enumerate(prices) if v <= budget), None)
    request = next(
        (t for t, ix in enumerate(bands) if ix < len(cuts) and cuts[ix] <= budget),
        None,
    )
    if request is None:
        return "silent" if first is not None else "none"
    if prices[request] > budget:
        if first is None:
            return "over_never"
        return "over_before" if request < first else "over_after"
    if bands[request] != bisect_left(cuts, prices[request]):
        return "wrong_band"
    return "first" if first == request else "later"


def measured(data, cuts, mode):
    counts = Counter(
        seller=0,
        fallbacks=0,
        high=0,
        low=0,
        over_before=0,
        over_after=0,
        over_never=0,
        wrong_band=0,
        first=0,
        later=0,
        silent=0,
        none=0,
        registered=0,
        eligible=0,
        center_first=0,
    )
    for units, rounds in data:
        labels = []
        for public, private in rounds:
            one, paid, fallback = classify(units, public.__getitem__, cuts, mode)
            labels.append(one)
            counts["seller"] += len(paid)
            counts["fallbacks"] += int(fallback)
            for label, total in zip(one, private, strict=True):
                real = bisect_left(cuts, total)
                counts["high"] += label > real
                counts["low"] += label < real
        for i, unit in enumerate(units):
            prices = [c[1][i] for c in rounds]
            bins = [one[i] for one in labels]
            for b in GRID:
                if unit + 301 <= b:
                    continue
                counts["registered"] += 1
                counts["eligible"] += min(prices) <= b
                result = classify_result(prices, bins, b, cuts)
                counts[result] += 1
                counts["center_first"] += b in CUTS["center"] and result == "first"
    require(counts["registered"] == 8056 and counts["eligible"] == 5704)
    counts["personal"] = counts["registered"] - counts["silent"] - counts["none"]
    require(
        counts["personal"]
        == sum(
            counts[k]
            for k in (
                "first",
                "later",
                "over_before",
                "over_after",
                "over_never",
                "wrong_band",
            )
        )
    )
    return dict(counts)


def paired(counts, rounds, day, unit, i, changed, predicted, cuts):
    """Only the perturbed panel is estimated. Hold all other hints exact."""
    prices = [pair[1][i] for pair in rounds]
    prices[day] = changed
    full = [bisect_left(cuts, p) for p in prices]
    hinted = full.copy()
    hinted[day] = predicted
    for budget in GRID:
        if budget >= unit + 301:
            continue
        # The two policies share the exact personal history, including the shock.
        actual = classify_result(prices, hinted, budget, cuts)
        if actual.startswith("over_") or actual == "wrong_band":
            counts[actual] += 1
        if actual != "first" and classify_result(prices, full, budget, cuts) == "first":
            counts["lost"] += 1
            counts["lost_" + actual] += 1


def stress(data, cuts, mode):
    result = Counter(panels=0, cases=0, high=0, low=0, affected=0, seller=0, found=0)
    loss = Counter(
        over_before=0,
        over_after=0,
        over_never=0,
        wrong_band=0,
        lost=0,
        lost_later=0,
        lost_silent=0,
        lost_over_before=0,
        lost_over_after=0,
        lost_wrong_band=0,
    )
    for units, rounds in data:
        for day, (public, _) in enumerate(rounds):
            if len({v - u for u, v in zip(units, public, strict=True)}) != 1:
                continue
            result["panels"] += 1
            for j in range(len(units)):
                for delta in (-1, 1):
                    altered = list(public)
                    altered[j] += delta
                    bins, paid, _ = classify(units, altered.__getitem__, cuts, mode)
                    truth = tuple(bisect_left(cuts, t) for t in altered)
                    result["cases"] += 1
                    result["seller"] += len(paid)
                    result["found"] += j in paid
                    result["affected"] += bins != truth
                    for i, (x, y) in enumerate(zip(bins, truth, strict=True)):
                        if x != y:
                            paired(loss, rounds, day, units[i], i, altered[i], x, cuts)
                        result["low"] += x < y
                        result["high"] += x > y
    require(loss["lost"] == sum(v for k, v in loss.items() if k.startswith("lost_")))
    return {**result, "paired": dict(loss)}


def replay():
    require(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    require(sha256(FOLLOW.read_bytes()).hexdigest() == FOLLOW_PIN)
    data = tuple(panels())
    spreads = Counter()
    for units, rounds in data:
        for public, _ in rounds:
            fees = [v - u for u, v in zip(units, public, strict=True)]
            spreads[max(fees) - min(fees)] += 1
    return {
        "seller_sha256": source.lab.PIN,
        "screen_sha256": source.PIN,
        "plan_sha256": PLAN_PIN,
        "follow_sha256": FOLLOW_PIN,
        "spreads": {str(d): n for d, n in sorted(spreads.items())},
        "uniform_sample": [
            {"probes": k, "miss_numerator": 24 - k, "denominator": 24}
            for k in (1, 2, 4, 12, 23, 24)
        ],
        "measured": {
            name: {mode: measured(data, cuts, mode) for mode in METHODS}
            for name, cuts in CUTS.items()
        },
        "singleton": {
            name: {mode: stress(data, cuts, mode) for mode in METHODS}
            for name, cuts in CUTS.items()
        },
    }


def main():
    require(replay() == json.loads(OUT.read_text(), object_pairs_hook=unique))
    print("Basis one-shot and singleton risk replay verified.")


if __name__ == "__main__":
    main()
