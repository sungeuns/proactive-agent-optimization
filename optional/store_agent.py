"""Check the saved fixed-limit watch with stratified historical price examples."""

import argparse
import json
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from optional.store_prices import (
    EVENTS,
    MANIFEST,
    MARKETS,
    REGIONS,
    ROOT,
    scan,
    validate_files,
)
from pao.core import Agent
from pao.demo import offer
from pao.savings import ceiling, propose_drop

REPORT = ROOT / "results/store-agent.json"


def require_equal(actual, expected):
    if actual != expected:
        raise RuntimeError("Unexpected local decision")


def select(base, first, second, badges):
    """Check every comparable predicate. Select deterministic stress examples separately."""
    cells = defaultdict(list)
    tally = Counter()
    for key in sorted(base.keys() & first.keys()):
        before, current = base[key], first[key]
        cut = (before * 4) // 5
        if cut < 1:
            tally["below_unit"] += 1
            continue
        require_equal(ceiling(before, 20), cut)
        tally["compared"] += 1
        qualifies = 5 * current <= 4 * before
        tag = badges[key] >= 20
        case = (
            ("true" if qualifies else "false")
            if tag
            else ("miss" if qualifies else "quiet")
        )
        if case == "false" and current < before:
            case = "insufficient"
        if second.get(key) != current and qualifies:
            case = "changed_after_hit"
        group = cells[case]
        if len(group) < 32:
            group.append(key)
    return cells, dict(tally)


def check(store, base, first, second, cells):
    """Times and authority are fixtures. No caller-provided URL or live notification."""
    ticker = [100]

    def clock():
        return ticker[0]

    agent = Agent(store, clock)
    pending = []
    for name, keys in cells.items():
        for key in keys:
            region = MARKETS[key % 8]
            sku = f"{key // 8}-{region}"
            currency = REGIONS[region]
            # Preserve the archive's integer units on both sides of a comparison.
            example = offer(1, base[key], sku=sku, currency=currency, until=110)
            sid = propose_drop(
                agent, example, "local", approved=True, percent=20, expires=180
            )
            require_equal(
                agent.decide(sid, example, 1, "setup", activate=True), "duplicate"
            )
            pending.append((sid, name, key, sku, currency))
    ticker[0] = 120
    resumed = Agent(store, clock)
    counts = defaultdict(Counter)
    expected = {}
    for sid, name, key, sku, currency in pending:
        current = offer(2, first[key], sku=sku, currency=currency, until=130)
        expected_total = base[key] * 4 // 5
        require_equal(resumed.watch(sid)["ceiling"], expected_total)
        outcome = resumed.decide(sid, current, 2, "first")
        good = first[key] <= expected_total
        require_equal(outcome, "recorded" if good else "ineligible")
        record = counts[name]
        record["watches"] += 1
        record["first_receipts"] += int(good)
        if good:
            expected[sid] = first[key]
        require_equal(
            resumed.decide(sid, current, 2, "repeated"),
            "inactive" if good else "duplicate",
        )
    ticker[0] = 140
    for sid, name, key, sku, currency in pending:
        if key not in second:
            counts[name]["unknown_second"] += 1
            continue
        latest = offer(3, second[key], sku=sku, currency=currency, until=150)
        result = resumed.decide(sid, latest, 3, "later")
        if sid in expected:
            require_equal(result, "inactive")
            if second[key] != expected[sid]:
                counts[name]["changed_after_receipt"] += 1
        elif 5 * second[key] <= 4 * base[key]:
            require_equal(result, "recorded")
            counts[name]["later_receipts"] += 1
            expected[sid] = second[key]
        else:
            require_equal(result, "ineligible")
    receipts = resumed.receipts()
    require_equal({r["sub"]: r["total"] for r in receipts}, expected)
    require_equal(len(receipts), len(expected))
    return {"watches": len(pending), "receipts": len(receipts), "groups": dict(counts)}


def run(folder):
    files = validate_files(json.loads(MANIFEST.read_bytes()))
    results = {}
    for i, name in enumerate(EVENTS):
        tags = {}
        base = scan(folder, files[i * 9 + 3])[0]
        first = scan(folder, files[i * 9 + 4], tags)[0]
        second = scan(folder, files[i * 9 + 5])[0]
        cells, tally = select(base, first, second, tags)
        with tempfile.TemporaryDirectory() as tmp:
            report = check(
                Path(tmp) / "observations.sqlite", base, first, second, cells
            )
        results[name] = {**report, **tally}
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(run(args.folder), sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif args.check:
        if REPORT.read_text(encoding="utf8") != output:
            raise SystemExit("Reproduction differs")
    else:
        print(output, end="")
