"""Limit pre-checks and inject ordered, variable-lag notices on held-back periods."""

import argparse
import json
from collections import Counter
from pathlib import Path

from . import catch_renew_chain_delay as first

bank = first.bank
need = first.need
PLAN = bank.ROOT / "research/catch-renew-chain-delay-spend-plan.ko.md"
PLAN_HASH = "672312cf46c0e833c990ae247b9b0a997c901592f41c688c5c7eccf46022feb7"
RESULT = bank.ROOT / "results/measured/catch-renew-chain-delay-spend.json"
PIN = "ca152bdd6bf41982bf2f7f983e94c067de8a8670e7f13ee9da3767503d8f11dd"
PERIODS = ((2024, 3), (2025, 3), (2026, 3), (2024, 4), (2025, 4))
ARMS = (
    "two",
    "repair",
    "registered",
    "first",
    "twice",
    "thrice",
    "four",
    "origin",
    "either",
    "try",
)
FREQUENCY = (1, 3, 4)
LIMITS = {"first": 1, "twice": 2, "thrice": 3, "four": 4}


def methods(a, changes, cap, phase, days):
    # The simple comparison receives just drops. The extended signal includes rises.
    inbox = {}
    drops = []
    for d, p, v, m in changes:
        when = d + int((phase + d) % 4 < days)
        inbox[when] = (d, p, v, m)
        if p > cap >= v:
            drops.append((when, d))
    for name in ARMS[:2]:
        yield (
            name,
            bank.visits(
                len(a), drops, 2, True, "repair" if name == "repair" else "quiet"
            ),
        )
    for name in ARMS[2:]:
        selection = name if name in ("origin", "either", "try") else "seen"
        yield (
            name,
            first.observe(
                a,
                inbox,
                cap,
                "registered",
                max_leads=LIMITS.get(name, 100),
                weekdays=selection,
            )
            if inbox
            else [],
        )


def collect(cache, y, q):
    panel, dates, meta, _ = bank.read(cache, y, q)
    totals = {
        str(s): {
            k: Counter(
                dict.fromkeys(
                    (
                        "hits",
                        "checks",
                        "missing",
                        "same",
                        "gain",
                        "lost",
                        "first",
                        "peak",
                        "early",
                    ),
                    0,
                )
            )
            for k in ARMS
        }
        for s in FREQUENCY
    }
    loads = {s: {k: [0] * len(dates) for k in ARMS} for s in FREQUENCY}
    for key, v in panel.items():
        start = next((i for i, p in enumerate(v) if p > 0), None)
        if start is None:
            continue
        cap = v[start] * 95 // 100
        mark = next((i for i in range(start + 7, len(v), 7) if 0 < v[i] <= cap), None)
        if mark is None or mark + 8 > len(v):
            continue
        offset = mark + 1
        raw = v[offset:]
        truth, _, _ = bank.trace(raw, v[mark], cap)
        changes = list(first.records(v, offset))
        low = {t for t, p, price, m in changes if p > cap >= price}
        for n in FREQUENCY:
            all_visits = dict(
                methods(raw, changes, cap, key[0] * 131 + key[1] + offset, n)
            )
            fallback = bank.evaluate(raw, truth, all_visits["repair"])[0]
            for k, paid in all_visits.items():
                if not paid and not fallback:
                    continue
                hit, _, _, same, _, peak, _ = bank.evaluate(raw, truth, paid)
                need(peak <= 2 and len(paid) <= len(raw) // 7)
                row = totals[str(n)][k]
                row["hits"] += hit.bit_count()
                row["checks"] += len(paid)
                row["same"] += same.bit_count()
                row["gain"] += (hit & ~fallback).bit_count()
                row["lost"] += (fallback & ~hit).bit_count()
                for d, origin in paid:
                    row["missing"] += raw[d] <= 0
                    row["first"] += d in low
                    row["early"] += origin is None
                    loads[n][k][offset + d] += 1
    for n in FREQUENCY:
        for k, row in totals[str(n)].items():
            row["peak"] = max(loads[n][k])
    return {"meta": meta, "results": totals}


def verify(doc):
    need(bank.digest(PLAN) == doc["plan"] == PLAN_HASH)
    need(set(doc["data"]) == {f"{y}Q{q}" for y, q in PERIODS})
    need(bank.digest(first.RESULT) == first.PIN)
    original = json.loads(first.RESULT.read_text())
    first.verify(original)
    base = bank.verified()["data"]
    for period, part in doc["data"].items():
        ref = base[period]
        need(part["meta"] == ref["meta"])
        need(set(part["results"]) == {str(n) for n in FREQUENCY})
        for n, rows in part["results"].items():
            need(set(rows) == set(ARMS))
            for name, row in rows.items():
                need(all(type(v) is int and v >= 0 for v in row.values()))
                need(row["hits"] == rows["repair"]["hits"] + row["gain"] - row["lost"])
                need(row["first"] <= row["hits"] <= ref["counts"]["episodes"])
                need(
                    row["same"]
                    <= row["hits"]
                    <= row["checks"] - row["missing"]
                    <= row["checks"]
                    <= ref["counts"]["grants"]
                )
                need(row["peak"] <= row["checks"] and row["early"] <= row["checks"])
                if n == "4":
                    if name in ARMS[:2]:
                        prev = ref["results"]["late"][name]
                        need(
                            (row["hits"], row["checks"])
                            == (prev["hit"], prev["checks"])
                        )
                    if name == "registered" and period.endswith("Q3"):
                        m = original["data"][period[:4]]["results"]["late"][
                            "registered"
                        ]
                        need(
                            all(
                                row[k] == m[k]
                                for k in (
                                    "hits",
                                    "checks",
                                    "missing",
                                    "same",
                                    "first",
                                    "gain",
                                    "lost",
                                )
                            )
                        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=bank.CACHE)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    need(bank.digest(RESULT) == PIN)
    doc = json.loads(RESULT.read_bytes())
    verify(doc)
    for y, q in PERIODS:
        key = f"{y}Q{q}"
        period = doc["data"][key]
        if args.replay:
            need(collect(args.cache, y, q) == period)
        print(
            key,
            {k: (r["hits"], r["checks"]) for k, r in period["results"]["4"].items()},
        )


if __name__ == "__main__":
    main()
