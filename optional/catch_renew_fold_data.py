"""Offline replay of earlier guidance across gaps between retail issues."""

import argparse
import itertools
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context

from . import catch_renew_correct_data as paired

source = paired.source
data = paired.data
OUT = data.ROOT / "results/catch-renew-fold-data.json"
PLAN = data.ROOT / "research/catch-renew-fold-data-plan.ko.md"
PLAN_PIN = "0602d57b6bec94714f49a263ae8c9b2bf7d187e482c30d63dc7915af5c43a6cc"
PIN = "f69887a604504fb629c227d503ee1c62fe2f03d29b99f24cd93c872ede5a048b"
LAGS = {
    "one": 1,
    "two": 2,
    "four": 4,
    "seven": 7,
    "two_daily": 2,
    "two_inclusive": 2,
    "four_inclusive": 4,
    "seven_inclusive": 7,
}
UNKNOWN = ("missing_shop", "absent", "ambiguous")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent promotion history across issues")


def shape():
    keys = [
        "windows",
        "calendar_days",
        "issued",
        "expired",
        "resolved",
        "supported",
        "revised",
        "hidden",
        "price_only",
        "shorter_only",
        "both",
        "identical",
        "same_promo",
        "same_end",
        "windows_with_hidden",
        "lapsed",
        "every_issue",
        "adjacent_updates",
        "folded_updates",
    ]
    keys.extend(
        f"{where}_{why}"
        for where in ("end", "gap_supported", "gap_revised")
        for why in UNKNOWN
    )
    return Counter(dict.fromkeys(keys, 0))


def within(day, end, inclusive):
    return day < end or (inclusive and day == end)


def index(entry, inclusive):
    day, stores, products = entry
    rows = {}
    for key, offers in products.items():
        for offer in offers:
            if within(day, offer[3], inclusive):
                rows[key] = offer if key not in rows else None
    return day, stores, rows


def unknown(board, key):
    if key[:2] not in board[1]:
        return "missing_shop"
    return "ambiguous" if key in board[2] else "absent"


def window(boards, inclusive=False):
    """Compare each revision to fixed guidance and, separately, the previous issue."""
    days = [date.fromisoformat(b[0]) for b in boards]
    need(len(days) > 1 and all(a < b for a, b in itertools.pairwise(days)))
    row = shape()
    row["windows"] = 1
    row["calendar_days"] = (days[-1] - days[0]).days
    now, _, last = boards[-1]
    middle = boards[1:-1]
    for key, first in boards[0][2].items():
        if first is None:
            continue
        row["issued"] += 1
        if not within(now, first[3], inclusive):
            row["expired"] += 1
            continue
        final = last.get(key)
        if final is None:
            row["end_" + unknown(boards[-1], key)] += 1
            continue
        revised = final[0] != first[0] or final[3] < first[3]
        verdict = "revised" if revised else "supported"
        price = shorter = lapsed = False
        adjacent = 0
        prev = first
        for board in middle:
            offer = board[2].get(key)
            if offer is None:
                row["gap_" + verdict + "_" + unknown(board, key)] += 1
                break
            if offer[0] != first[0]:
                price = True
            elif offer[3] < first[3]:
                shorter = True
                lapsed |= not within(now, offer[3], inclusive)
            adjacent += offer[0] != prev[0] or offer[3] < prev[3]
            prev = offer
        else:
            row["resolved"] += 1
            row[verdict] += 1
            row["every_issue"] += len(boards) - 1
            row["adjacent_updates"] += adjacent + (
                final[0] != prev[0] or final[3] < prev[3]
            )
            row["folded_updates"] += int(revised or price or shorter)
            if not revised and (price or shorter):
                row["hidden"] += 1
                kind = (
                    "both"
                    if price and shorter
                    else "price_only"
                    if price
                    else "shorter_only"
                )
                row[kind] += 1
                row["identical"] += int(final == first)
                row["same_promo"] += int(final[1] == first[1])
                row["same_end"] += int(final[3] == first[3])
                row["windows_with_hidden"] = 1
                row["lapsed"] += int(lapsed)
    return row


def score(series):
    result = {mode: shape() for mode in LAGS}
    for inclusive in (False, True):
        boards = [index(entry, inclusive) for entry in series]
        for mode, lag in LAGS.items():
            if mode == "two_daily" or inclusive != mode.endswith("_inclusive"):
                continue
            for i in range(len(boards) - lag):
                counts = window(boards[i : i + lag + 1], inclusive)
                result[mode].update(counts)
                if mode == "two" and counts["calendar_days"] == 2:
                    result["two_daily"].update(counts)
    return result


def study(job):
    key, entries = job
    return key, score(source.load(entries))


def compute():
    tasks = [job for jobs in source.feeds().values() for job in jobs]
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        periods = dict(pool.map(study, tasks))
    return {
        "credit": {
            "source": data.SOURCE,
            "license": data.LICENSE,
            "author": "erlichsefi / Open Israeli Supermarkets",
            "changes": "Aggregated multi-issue revisions of displayed promotions. Noncommercial research only.",
        },
        "reference": data.REFERENCE,
        "plan": PLAN_PIN,
        "periods": periods,
        "totals": data.roll(periods.values()),
    }


def check(row, lag):
    need(set(row) == set(shape()))
    need(all(type(v) is int and v >= 0 for v in row.values()))
    need(row["calendar_days"] >= lag * row["windows"])
    unresolved = sum(v for k, v in row.items() if k.startswith(("end_", "gap_")))
    need(row["issued"] == row["expired"] + row["resolved"] + unresolved)
    need(row["resolved"] == row["supported"] + row["revised"])
    need(row["hidden"] == row["price_only"] + row["shorter_only"] + row["both"])
    need(row["identical"] <= row["hidden"] <= row["supported"])
    need(row["identical"] <= row["same_promo"] <= row["hidden"])
    need(row["identical"] <= row["same_end"] <= row["hidden"])
    need(row["windows_with_hidden"] <= min(row["windows"], row["hidden"]))
    need(bool(row["windows_with_hidden"]) == bool(row["hidden"]))
    need(row["lapsed"] <= row["shorter_only"] + row["both"])
    need(row["every_issue"] == lag * row["resolved"])
    need(row["folded_updates"] == row["revised"] + row["hidden"])
    need(row["folded_updates"] <= row["adjacent_updates"] <= row["every_issue"])
    if lag < 3:
        need(row["both"] == 0)
    if lag == 1:
        need(row["hidden"] == 0 and row["adjacent_updates"] == row["revised"])
        need(not any(v for k, v in row.items() if k.startswith("gap_")))


def validate(obj):
    need(data.prior.digest(PLAN) == obj["plan"] == PLAN_PIN)
    need(obj["reference"] == data.REFERENCE)
    need(
        obj["credit"]["source"] == data.SOURCE
        and obj["credit"]["license"] == data.LICENSE
    )
    prior = paired.read()["periods"]
    meta = data.metadata()
    need(set(obj["periods"]) == set(prior) == set(meta))
    for name, block in obj["periods"].items():
        need(set(block) == set(LAGS))
        days = [date.fromisoformat(entry[1]) for entry in meta[name]["days"]]
        for mode, lag in LAGS.items():
            row = block[mode]
            check(row, lag)
            spans = [(b - a).days for a, b in zip(days, days[lag:])]
            if mode == "two_daily":
                spans = [span for span in spans if span == 2]
                need(all(n <= block["two"][k] for k, n in row.items()))
            need(row["windows"] == len(spans) and row["calendar_days"] == sum(spans))
        old = prior[name]["standard"]
        one = block["one"]
        need(all(one[k] == old[k] for k in ("issued", "expired")))
        need(all(one["end_" + k] == old[k] for k in UNKNOWN))
        need(one["revised"] == paired.compare_rules(old)["through"]["revision"])
        for mode, variant in (("two", "standard"), ("two_inclusive", "inclusive")):
            for kind in ("absent", "ambiguous"):
                need(
                    block[mode]["gap_supported_" + kind]
                    == prior[name][variant][kind + "_return"]
                )
    need(obj["totals"] == data.roll(obj["periods"].values()))
    for mode, row in obj["totals"].items():
        check(row, LAGS[mode])
    return obj


def read():
    need(data.prior.digest(OUT) == PIN)
    return validate(json.loads(OUT.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Recompute using 102 local retail issues"
    )
    args = parser.parse_args()
    obj = read()
    if args.replay:
        need(validate(compute()) == obj)
    for mode, row in obj["totals"].items():
        print(mode, "hidden", row["hidden"], "of", row["resolved"], "resolved")


if __name__ == "__main__":
    main()
