"""Compare public recovery requests with and without irrelevant earlier revisions."""

import argparse
import json
import runpy
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_tracegap as gaps
else:
    sibling = Path(__file__).with_name(
        "gaps.py"
        if Path(__file__).name == "order.py"
        else "offerwatch_renew_tracegap.py"
    )
    gaps = SimpleNamespace(**runpy.run_path(str(sibling)))


def question(history, skipped=()):
    """Only an earlier peak above every later quoted total could still matter."""
    if not gaps.public_gap(history):
        return None
    if None in history[-1]:
        return gaps.question(history, skipped)
    possible = [0]
    for price, stock in history[:-1]:
        possible.append(0 if stock == 0 else max(possible[-1], price or gaps.MAX))
    floor = history[-1][0]
    missing_price = None
    for i in range(len(history) - 1, 0, -1):
        if possible[i] <= floor:
            break
        price, stock = history[i - 1]
        if i not in skipped:
            if stock is None:
                return i
            if price is None and missing_price is None:
                missing_price = i
        # Even if availability is unknown, this quote either supersedes
        # earlier smaller prices or interrupts them by being unavailable.
        floor = max(floor, price or 0)
    return missing_price


def plan(groups, skipped=None):
    blocked = skipped or {}
    return [
        (k, i)
        for k, h in sorted(groups.items())
        if (i := question(h, blocked.get(k, ()))) is not None
    ]


def recover(data, source):
    # Validate both exports, including every unrequested observation.
    result, rounds = gaps.recover(data, source, 0)
    skipped = {}
    for _ in range(64):
        requests = plan(result, skipped)
        if not requests:
            break
        rounds.append(requests)
        for k, i in requests:
            result[k][i - 1] = gaps.merge(result[k][i - 1], source[k][i - 1])
            skipped.setdefault(k, set()).add(i)
    return result, rounds


def signature(history):
    """All positive cap verdicts are determined by the current row and two cutoffs."""
    amount, stock = history[-1]
    if stock != 1 or amount is None:
        return history[-1]
    low, high = gaps.bounds(history)
    return history[-1], max(amount, low), max(amount, high)


def stats(result, rounds):
    return {
        "rows": sum(map(len, rounds)),
        "calls": len(rounds),
        "rounds": rounds,
        "unresolved": sorted(k for k, h in result.items() if gaps.public_gap(h)),
    }


def compare(data, source):
    base, before = gaps.recover(data, source)
    refined, after = recover(data, source)
    gaps.need(all(signature(base[k]) == signature(refined[k]) for k in data))
    return {
        "baseline": stats(base, before),
        "pruned": stats(refined, after),
        "sameDecisions": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("journal", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        journal, archive = gaps.read(args.journal), gaps.read(args.archive)
        report = compare(gaps.parse(journal), gaps.parse(archive))
        report.update(source=gaps.tag(journal), archive=gaps.tag(archive))
        print(json.dumps(report, separators=(",", ":")))
    except (TypeError, ValueError, OSError, OverflowError):
        parser.error(gaps.ERROR)


if __name__ == "__main__":
    main()
