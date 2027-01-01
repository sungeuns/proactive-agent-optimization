"""OfferWatch local history experiment. No network, display or purchases."""

import argparse
import sys
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_history as history
from . import lantern_latch_pulse_pool as pool


def examples():
    """A discount returns during a gap while the second item stays unchanged."""
    for day, total in enumerate((99000, 102000, 100000, 99900, 99000, 98000), 1):
        stamp = f"2026-01-{day:02}T09:00:00+09:00"
        yield (
            "id,price,shipping,availability,observed_at\n"
            f"BOOK,{total - 4000} KRW,KR:::4000 KRW,in_stock,{stamp}\n"
            f"TEA,98000 KRW,KR:::4000 KRW,in_stock,{stamp}\n"
        ).encode()


def demo():
    rows = list(examples())
    report = {"plan": history.plan(rows)}
    for policy in ("fixed", "shared"):
        opts = {"series": "Example", "policy": policy}
        before = history.publish(rows[:1], **opts)
        after = history.publish(rows[1:], previous=before, **opts)
        report[policy] = history.review(before, after, {"BOOK": 100000})
    return report


def load(path, limit):
    p.need(path.is_file())
    with path.open("rb") as f:
        data = f.read(limit + 1)
    p.need(len(data) <= limit)
    return data


def execute(opts):
    if opts.mode == "demo":
        return p.encode(demo())
    if opts.mode == "review":
        result = history.review(
            load(opts.first, p.LIMIT),
            load(opts.latest, p.LIMIT),
            p.parse(load(opts.budgets, 196608)),
        )
        return p.encode(result)
    rows = (load(path, p.importer.LIMIT) for path in opts.files)
    if opts.mode == "plan":
        return p.encode(history.plan(rows))
    return history.publish(
        rows,
        series=opts.series,
        slots=opts.slots,
        policy=opts.policy,
        previous=load(opts.previous, p.LIMIT) if opts.previous else None,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("demo", help="Replay two synthetic products")
    plan = commands.add_parser(
        "plan",
        allow_abbrev=False,
        help="Estimate historical slots without customer data",
    )
    export = commands.add_parser(
        "publish", allow_abbrev=False, help="Print a common local history to stdout"
    )
    for sub in (plan, export):
        sub.add_argument(
            "files", type=Path, nargs="+", help="Complete KRW files, oldest first"
        )
    export.add_argument("--series", required=True)
    export.add_argument("--slots", choices=pool.LIMITS, type=int, default=4)
    export.add_argument("--policy", choices=("fixed", "shared"), default="shared")
    export.add_argument("--previous", type=Path)
    check = commands.add_parser(
        "review",
        allow_abbrev=False,
        help="Inspect candidates privately, not a live alert",
    )
    for key in ("first", "latest", "budgets"):
        check.add_argument(key, type=Path)
    opts = parser.parse_args()
    try:
        sys.stdout.buffer.write(execute(opts) + b"\n")
    except (
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        RecursionError,
    ):
        parser.error(
            "Hold. Check full catalogs, observation order, publication ancestry and local limits."
        )


if __name__ == "__main__":
    main()
