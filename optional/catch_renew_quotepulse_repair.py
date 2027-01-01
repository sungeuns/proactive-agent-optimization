"""Synthetic seller-save losses. No live observations, cart reads or user actions."""

import ast
import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-quotepulse-repair.json"
PLAN = ROOT / "research/catch-renew-quotepulse-repair-plan.ko.md"
SETTINGS = Path(__file__).with_name("catch_renew_quotepulse_plugin.py")
CAP = 280000
PERIODS = (2, 3, 4, 7)


def check(ok):
    if not ok:
        raise ValueError("unexpected synthetic schedule")


def synthetic():
    # Read only the literal plan. No dependency on the extension or its results.
    tree = ast.parse(SETTINGS.read_text())
    (plan,) = [
        ast.literal_eval(row.value)
        for row in tree.body
        if isinstance(row, ast.Assign)
        and isinstance(row.targets[0], ast.Name)
        and row.targets[0].id == "PLAN"
    ]
    prices = []
    sends = []
    for i, params in enumerate(plan, 1):
        if params is None:
            prices.append(prices[-1])
            continue
        enabled, quantity, discount = params
        pct = discount if enabled and quantity == 2 else 0
        prices.append(97000 + 2 * 96000 * (100 - pct) // 100)
        if i > 1:
            sends.append(i)
    check(len(prices) == 16 and len(sends) == 12)
    return plan, prices, sends


def schedule(size, signals, mode, period=0, phase=0):
    check(mode in ("events", "fixed", "combined", "watchdog", "every"))
    ticks = {1}
    last = 1
    for i in range(2, size + 1):
        triggered = mode in ("events", "combined", "watchdog") and i in signals
        due = mode in ("fixed", "combined") and (i - 1) % period == phase
        idle = mode == "watchdog" and i - last >= period
        if triggered or due or idle or mode == "every":
            ticks.add(i)
            last = i
    return ticks


def entries(prices, cap):
    out = {}
    active = None
    for i, total in enumerate(prices, 1):
        if total > cap:
            active = None
        elif i > 1 and prices[i - 2] > cap:
            active = i
            out[i] = []
        if active is not None:
            out[active].append(i)
    return out


def marks(prices, reads, cap, cancel=None):
    """A cancellation takes precedence at commit even with a read in progress."""
    result = set()
    previous = None
    for i in sorted(reads):
        if cancel is not None and i >= cancel:
            break
        value = prices[i - 1]
        if previous is not None and previous > cap >= value:
            result.add(i)
        previous = value
    return result


def score(prices, reads, cap=CAP):
    found = marks(prices, reads, cap)
    spells = entries(prices, cap)
    counts = Counter(reads=len(reads), same=0, late=0, noVisit=0, noHigh=0)
    for first, days in spells.items():
        hits = found.intersection(days)
        check(len(hits) <= 1)
        if hits:
            key = "same" if first in hits else "late"
        elif reads.intersection(days):
            key = "noHigh"
        else:
            key = "noVisit"
        counts[key] += 1
    check(counts["same"] + counts["late"] == len(found))
    return counts


def variants():
    yield "events", 0
    yield "every", 0
    for p in PERIODS:
        for method in ("fixed", "combined", "watchdog"):
            yield method, p


def trial(prices, sends, missing, delayed):
    out = {}
    for mode, p in variants():
        totals = Counter()
        hits = []
        phases = range(p) if mode in ("fixed", "combined") else (0,)
        for absent in combinations(sends, missing):
            arriving = set(sends).difference(absent)
            if delayed:
                arriving.update(i + 1 for i in absent if i < len(prices))
            for phase in phases:
                ticks = schedule(len(prices), arriving, mode, p, phase)
                result = score(prices, ticks)
                totals.update(result)
                hits.append(result["same"] + result["late"])
        n = len(hits)
        key = mode + str(p) if p else mode
        check(
            sum(hits) + totals["noVisit"] + totals["noHigh"]
            == n * len(entries(prices, CAP))
        )
        out[key] = {**totals, "trials": n, "caught": sum(hits), "worst": min(hits)}
    return out


def tradeoff(base, miss):
    """Expected additional reads per extra catch, with exactly one loss or none."""
    ratios = {}
    for variant in miss:
        if variant in ("events", "fixed2", "fixed3", "fixed4", "fixed7"):
            continue

        def change(data, key, name=variant):
            a, b = data[name], data["events"]
            return a[key] / a["trials"] - b[key] / b["trials"]

        gain = change(miss, "caught")
        ratios[variant] = {}
        for pct in (1, 10, 100):
            extra = change(base, "reads") * (100 - pct) + change(miss, "reads") * pct
            ratios[variant][str(pct)] = (
                round(extra / (gain * pct), 3) if gain > 0 else None
            )
    return ratios


def report():
    source, prices, sends = synthetic()
    scenarios = {"intact": trial(prices, sends, 0, False)}
    for tag, delay in (("lost", False), ("late", True)):
        for i in (1, 2):
            scenarios[tag + str(i)] = trial(prices, sends, i, delay)
    quiet = [prices[0]] * 16 + prices
    shifted = [i + 16 for i in sends]
    stable = trial(quiet, shifted, 0, False)
    dropped = trial(quiet, shifted, 1, False)
    checks = schedule(len(prices), sends, "events")
    for i in checks:
        check(
            marks(prices, checks, CAP, cancel=i)
            == {s for s in entries(prices, CAP) if s < i}
        )
    return {
        "kind": "synthetic 16-step schedule, not plugin or device measurements",
        "planSha256": sha256(PLAN.read_bytes()).hexdigest(),
        "modelSha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "rulePlan": source,
        "basketMinor": prices,
        "saveSteps": sends,
        "cap": CAP,
        "entries": list(entries(prices, CAP)),
        "results": scenarios,
        "cancelledDuringQueryCases": len(checks),
        "extra16QuietTicksBeforeFirstChange": {
            "noLoss": stable,
            "oneLost": dropped,
            "extraReadsPerRecoveryAtPercentOfCyclesWithOneLoss": tradeoff(
                stable, dropped
            ),
        },
        "extraReadsPerRecoveryAtPercentOfCyclesWithOneLoss": tradeoff(
            scenarios["intact"], scenarios["lost1"]
        ),
    }


def encode():
    return (json.dumps(report(), indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--emit"]:
        sys.stdout.buffer.write(encode())
    else:
        check(len(sys.argv) == 1 and encode() == OUT.read_bytes())
        print("QuotePulse repair OK")
