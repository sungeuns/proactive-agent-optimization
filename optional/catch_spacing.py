"""Compare seller rechecks with periodic reports on the identical price clocks."""

import argparse
import itertools
from bisect import bisect_left
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_spacing as seller

from . import catch_carry_history as h
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-spacing.json"
PLAN = "9453dae71f569adf92c0f144dc9b9105ff7211792f9c2d3ed76b4da482e46b79"
PIN = "c6ddeef744c791d5043b701ebe9d7851dc6ccb3b33a87e5e333690b0b4ee623b"
DEPTHS = (4, 8)
DAY = h.spot.DAY


def sources():
    need(digest((ROOT / "research/catch-spacing-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "parent": h.PIN,
        "seller": digest(Path(seller.__file__).read_bytes()),
        "replay": digest(code.replace(marker, b'PIN = ""')),
    }


def timeline(w, mode):
    times, prices = [], []
    for i, t in enumerate(w.times):
        cost = w.prices[i]
        times.append(t)
        prices.append(cost)
        end = w.times[i + 1] if i + 1 < len(w.times) else DAY
        for u in seller.checks(t, i > 0 and w.prices[i - 1] > cost, mode):
            if u >= end:
                break
            times.append(u)
            prices.append(cost)
    return times, prices


def blackout(t, p, cap):
    # Signal including the first low is lost for 15 minutes. No catch-up
    # fetch. After that, every new receipt is available before the review.
    scores = [0, 0]
    for i, v in enumerate(p):
        if i == 0 or v > cap or p[i - 1] <= cap:
            continue
        first = bisect_left(t, t[i] + 900, lo=i)
        if first == len(t) or first - i + 1 >= max(DEPTHS):
            continue
        j = i + 1
        while j < len(p) and p[j] <= cap:
            j += 1
        end = t[j] if j < len(p) else DAY
        cutoff = min(t[i] + 3600, t[i - 1] + h.AGE, end - 1)
        if t[first] >= cutoff:
            continue
        # One lost check at every price change strictly after the first
        # received low and up to the last reachable one-second checkout.
        mismatches = sum(
            p[k] != p[k - 1]
            for k in range(first + 1, min(j, bisect_left(t, cutoff + 1, lo=first)))
        )
        reachable = cutoff - t[first] - mismatches
        need(reachable >= 0)
        for idx, depth in enumerate(DEPTHS):
            if first - i + 1 < depth:
                scores[idx] += reachable
    return scores


def compact(row, stress):
    result = {"publications": row["publications"], "entries": row["entries"]}
    for k in DEPTHS:
        result[str(k)] = {key: row[key][str(k)]["carry"] for key in ("loss", "all")}
        result[str(k)]["outage"] = stress[DEPTHS.index(k)]
    return result


def replay(month, reference):
    with patch.dict(h.spot.MONTHS, h.MONTHS):
        meta, days = h.spot.read(month)
    exact(meta, reference["meta"])
    modes = (*seller.OFFSETS, 60, 300, 900)
    banks = {n: {m: h.Panel(3600) for m in seller.OFFSETS} for n in (1, 5)}
    stress = {n: {m: [0, 0] for m in modes} for n in banks}
    counts = {k: 0 for k in seller.OFFSETS}
    quiet = reference["watch_days"]
    for w in itertools.chain.from_iterable(days):
        quiet -= 1
        low = min(w.prices)
        limits = {n: w.prices[0] * (100 - n) // 100 for n in banks}
        for key in modes:
            if key in seller.OFFSETS:
                t, p = timeline(w, key)
                counts[key] += len(t)
            elif low <= limits[1]:
                t, p = h.regular(w, key)
            else:
                continue
            for n, cap in limits.items():
                if low > cap:
                    continue
                if key in seller.OFFSETS:
                    banks[n][key].observe(t, p, cap, DAY)
                for i, x in enumerate(blackout(t, p, cap)):
                    stress[n][key][i] += x
    need(quiet >= 0)
    for k in counts:
        counts[k] += quiet * len(range(0, DAY, seller.SILENCE))
    out = {}
    for n in banks:
        out[str(n)] = {}
        for key in modes:
            result = (
                banks[n][key].report(counts[key])
                if key in seller.OFFSETS
                else reference["panels"][str(n)][str(key)]
            )
            h.verify(result)
            out[str(n)][str(key)] = compact(result, stress[n][key])
    return out


def run():
    previous = h.read()
    return {
        "sources": sources(),
        "months": {month: replay(month, p) for month, p in previous["cloud"].items()},
    }


def check(doc):
    exact(doc["sources"], sources())
    ref = h.read()["cloud"]
    for month in h.MONTHS:
        for n in ("1", "5"):
            stats = doc["months"][month][n]
            expected = ref[month]["panels"][n]
            exact(sorted(stats), sorted([*seller.OFFSETS, "60", "300", "900"]))
            for key, item in stats.items():
                need(item["entries"] == expected["300"]["entries"])
                if key in expected:
                    exact(
                        item,
                        compact(
                            expected[key], [item[str(k)]["outage"] for k in DEPTHS]
                        ),
                    )
                for depth in ("4", "8"):
                    r = item[depth]
                    need(
                        0 <= r["outage"] <= r["all"] <= 3600 * item["entries"]
                        and 0 <= r["loss"] <= 4 * r["all"]
                    )
                need(item["4"]["outage"] <= item["8"]["outage"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = h.decode(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc)
    for month, panels in doc["months"].items():
        for discount, stats in panels.items():
            baseline = stats["300"]["publications"]
            for k, row in stats.items():
                r = row["4"]
                denom = 3600 * row["entries"]
                print(
                    month,
                    discount,
                    k,
                    row["publications"],
                    round(baseline / row["publications"], 2),
                    *(
                        round(100 * x / denom, 3)
                        for x in (
                            r["all"],
                            r["loss"] / 4,
                            r["outage"],
                            row["8"]["outage"],
                        )
                    ),
                )
