"""First verified saving versus return-to-cap evidence across fresh daily watches."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_mirror_data as mirror
from .lantern_latch_pulse_http import ROOT, digest, need

archive = mirror.archive
DAY = mirror.DAY
POLL = 60
SAVINGS = (1, 10, 50)
DELAYS = (0, 10, 60, 300)
ARMS = ("sampled", "ordered")
SPLITS = {
    "2018-23": tuple(str(y) for y in range(2018, 2024)),
    "2024-25": ("2024", "2025"),
    "all": tuple(archive.ARCHIVES),
}
OUT = ROOT / "results/measured/catch-renew-choice-data.json"
PIN = "742d78e9c58236ae17f83617b77a89080cfc891b8c042ac678b87b6a1b46bed1"


def sources():
    raw = Path(__file__).read_bytes()
    mark = f'PIN = "{PIN}"'.encode()
    need(raw.count(mark) == 1)
    return {
        "script": digest(raw.replace(mark, b'PIN = ""')),
        "enrollment": mirror.PIN,
        "archives": archive.ARCHIVES,
        "credit": archive.sources()["credit"]
        | {
            "changes": "First-action replay for diesel price savings from the signup quote. Hypothetical polling, intent, stop and verification rules. 2018–2021 integers treated as thousandths of a euro per litre."
        },
        "pollSeconds": POLL,
        "verificationSeconds": list(DELAYS),
        "minimumSavingsMilliEuroPerLitre": list(SAVINGS),
        "freshSeconds": archive.price.WEEK,
    }


def timeline(data, day):
    """All offers at/below the signup price until the first stock break or midnight.

    Each row holds savings, slack to the next change after polling, and two
    indicators of a prior rise. Enrollment itself is not an above-cap quote.
    """
    updates, times, prices = data
    i = bisect_right(times, day)
    j = bisect_right(updates, day)
    if not i or not j or not prices[i - 1] or updates[j - 1] < day - archive.price.WEEK:
        return None
    baseline = prices[i - 1]
    cut = day + DAY
    events = []
    sampled = ordered = False
    while i < len(times) and times[i] < cut:
        price = prices[i]
        if not price:
            # Stock interruptions terminate all arms even if a poll would miss them.
            return events, True
        tick = day + ((times[i] - day) // POLL + 1) * POLL
        end = min(times[i + 1], cut) if i + 1 < len(times) else cut
        if price > baseline:
            ordered = True
            sampled |= tick <= end and tick < cut
        else:
            events.append((baseline - price, end - tick, sampled, ordered))
        i += 1
    return events, False


KEYS = ("possible", "signup", "laterQuote", "repeated") + tuple(
    arm + k
    for arm in ARMS
    for k in (
        "First",
        "Later",
        "Equal",
        "Small",
        "WrongBeforeSaving",
        "Gated",
        "GatedFirst",
    )
)


def empty():
    return {f"{m}/{d}": dict.fromkeys(KEYS, 0) for m, d in product(SAVINGS, DELAYS)}


def score(events, minimum, delay, c):
    """Compare actual first actions. Keep the gate armed until a quote verifies."""
    first = chosen = None
    for i, (saving, slack, _, _) in enumerate(events):
        if saving < minimum:
            continue
        if first is None:
            first = i
            c["possible"] += 1
        if slack <= delay:
            continue
        if chosen is None:
            chosen = i
            c["signup"] += 1
            c["laterQuote"] += int(i != first)
        else:
            c["repeated"] += 1
            break
    for col, arm in enumerate(ARMS, 2):
        for i, event in enumerate(events):
            if event[col] and event[1] > delay:
                if event[0] < minimum:
                    c[arm + ("Equal" if not event[0] else "Small")] += 1
                    if chosen is not None and i < chosen:
                        c[arm + "WrongBeforeSaving"] += 1
                else:
                    c[arm + ("First" if i == chosen else "Later")] += 1
                break
        # Stronger high-gated control intentionally ignores non-saving returns.
        for i, event in enumerate(events):
            if event[col] and event[1] > delay and event[0] >= minimum:
                c[arm + "Gated"] += 1
                c[arm + "GatedFirst"] += int(i == chosen)
                break


def replay(year):
    price = archive.price
    original = price.watches
    scores = empty()
    counts = Counter(registrations=0, stopped=0, equal=0, below=0)
    simple = {(m, d): scores[f"{m}/{d}"] for m, d in product(SAVINGS, DELAYS)}

    def observe(data, y, local):
        for day in price.calendar(y):
            result = timeline(data, day)
            if result is None:
                continue
            counts["registrations"] += 1
            events, stopped = result
            if stopped:
                counts["stopped"] += 1
            if not events:
                continue
            pair = mirror.day_pair(data, day)
            if pair:
                counts[pair[0]] += 1
            for (m, d), c in simple.items():
                score(events, m, d, c)
        yield from original(data, y, local)

    with patch.object(price, "watches", observe):
        baseline, _ = archive.tally(year)
    return {"baselineCounts": baseline, "counts": counts, "scores": scores}


def combine(years):
    result = {}
    for split, keys in SPLITS.items():
        counts = Counter()
        scores = empty()
        for y in keys:
            counts.update(years[y]["counts"])
            for field, row in years[y]["scores"].items():
                for name, n in row.items():
                    scores[field][name] += n
        result[split] = {"counts": counts, "scores": scores}
    return result


def validate(data):
    original = mirror.OUT.read_bytes()
    need(digest(original) == mirror.PIN)
    reference = json.loads(original)
    mirror.validate(reference)
    need(data["sources"] == sources() and set(data["years"]) == set(archive.ARCHIVES))
    for y, row in data["years"].items():
        prev = reference["years"][y]
        need(row["baselineCounts"] == prev["baselineCounts"])
        counts = row["counts"]
        need(counts["registrations"] == prev["registrations"])
        need(all(counts[g] == prev["groups"][g]["pairs"] for g in mirror.GROUPS))
        need(set(counts) == {"registrations", "stopped", *mirror.GROUPS})
        need(
            all(
                type(x) is int and 0 <= x <= counts["registrations"]
                for x in counts.values()
            )
        )
        scores = row["scores"]
        need(set(scores) == set(empty()))
        for k, c in scores.items():
            need(
                set(c) == set(KEYS)
                and all(type(x) is int and x >= 0 for x in c.values())
            )
            need(
                max(c["laterQuote"], c["repeated"])
                <= c["signup"]
                <= c["possible"]
                <= counts["registrations"]
            )
            for arm in ARMS:
                correct = c[arm + "First"] + c[arm + "Later"]
                wrong = c[arm + "Equal"] + c[arm + "Small"]
                need(correct <= c[arm + "Gated"] <= c["signup"])
                need(c[arm + "First"] <= c[arm + "GatedFirst"] <= c[arm + "Gated"])
                need(c[arm + "Gated"] - correct <= wrong)
                need(
                    c[arm + "GatedFirst"] - c[arm + "First"]
                    == c[arm + "WrongBeforeSaving"]
                )
                need(correct + wrong <= counts["registrations"])
                need(c[arm + "WrongBeforeSaving"] <= min(wrong, c["signup"] - correct))
                if k.startswith("1/"):
                    need(c[arm + "Small"] == 0)
            need(c["sampledGatedFirst"] <= c["orderedGatedFirst"])
            need(c["sampledGated"] <= c["orderedGated"])
        for field in ("possible", "signup", "sampledGated", "orderedGated"):
            for d in DELAYS:
                values = [scores[f"{m}/{d}"][field] for m in SAVINGS]
                need(values == sorted(values, reverse=True))
            for m in SAVINGS:
                values = [scores[f"{m}/{d}"][field] for d in DELAYS]
                need(values == sorted(values, reverse=True))
                if field == "possible":
                    need(len(set(values)) == 1)
    need(data["totals"] == combine(data["years"]))


def generate():
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        years = dict(
            zip(archive.ARCHIVES, pool.map(replay, archive.ARCHIVES), strict=True)
        )
    data = {"sources": sources(), "years": years, "totals": combine(years)}
    validate(data)
    return archive.encode(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", action="store_true", help="Replay all eight local archives"
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(digest(raw) == PIN)
    validate(json.loads(raw))
    if args.raw:
        need(generate() == raw)
    print("Choice replay", digest(raw))


if __name__ == "__main__":
    main()
