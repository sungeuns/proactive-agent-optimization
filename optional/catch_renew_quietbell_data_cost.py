"""Compare replay costs in one user-selected integer unit. No device measurements."""

import argparse
import json

from . import catch_renew_quietbell_data as replay


def above_factor(resident, down, entry, factor):
    """Smallest integer wake cost for local drop cost > factor times entry cost."""
    margin = down - factor * entry
    return (factor - 1) * resident // margin + 1 if margin > 0 else None


def calculate(group, width, ratio, *, wake, decode, ping, compare):
    """Conservative alternative gives the publisher free per-interest decline filtering."""
    replay.check(all(type(v) is int and v >= 0 for v in (wake, decode, ping, compare)))
    replay.check(
        type(width) is int
        and type(ratio) is int
        and width in replay.WIDTHS
        and ratio in replay.RATIOS
    )
    cell = group["devices"][str(width)]
    work = cell["work"]
    filtered = cell[str(ratio)]
    calls = filtered["counts"]["calls"]
    saved = work["down"] - calls
    frames = work["accounts"] + work["public"]
    resident = frames * decode + work["pings"] * ping + work["scans"] * compare
    costs = {
        "entry": resident + calls * wake,
        "localDrop": resident + work["down"] * wake,
        "localInterest": resident + work["interest"] * wake,
        "localAll": resident + work["public"] * wake,
        "freeSellerDrop": work["down"] * wake,
        "freePeriodic": calls * wake,
    }
    return {
        "accounts": work["accounts"],
        "reviewCalls": calls,
        "fewerThanDrop": saved,
        "publicFramesOnDevices": frames,
        "devicePings": work["pings"],
        "budgetChecks": work["scans"],
        "resident": resident,
        "cost": costs,
        "strictMinimumWakeVsFreeSellerDrop": resident // saved + 1 if saved else None,
        "strictMinimumWakeForLocalDropRatio": {
            str(factor): above_factor(resident, work["down"], calls, factor)
            for factor in (10, 100)
        },
        "beatsFreeSellerDrop": costs["entry"] < costs["freeSellerDrop"],
        "entryHitsAtOneSecond": group["delays"][str(ratio)]["1000"]["valid"],
        "periodicExpectedWithinHour": filtered["period"]["3600000"]["clock"]
        / replay.UNIT,
        "periodicExpectedDuringEpisode": filtered["period"]["0"]["clock"] / replay.UNIT,
    }


def cost(value):
    if not value.isascii() or not value.isdecimal() or len(value) > 18:
        raise argparse.ArgumentTypeError(
            "use a nonnegative integer in one consistent unit"
        )
    return int(value)


def main():
    doc = replay.read()
    groups = {
        key: group
        for market in doc["markets"].values()
        for key, group in market["groups"].items()
    }
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--market", choices=sorted(groups), required=True)
    p.add_argument("--width", choices=replay.WIDTHS, type=int, required=True)
    p.add_argument(
        "--ratio",
        choices=replay.RATIOS,
        type=int,
        default=99,
        help="percent of enrollment price",
    )
    names = ("wake", "decode", "ping", "compare")
    for name, action in zip(
        names,
        (
            "reviewer wake",
            "full or updated frame",
            "keepalive",
            "individual interest comparison",
        ),
    ):
        p.add_argument("--" + name, type=cost, required=True, help="cost per " + action)
    args = p.parse_args()
    inputs = {k: getattr(args, k) for k in names}
    result = calculate(groups[args.market], args.width, args.ratio, **inputs)
    print(
        json.dumps(
            {
                "market": args.market,
                "width": args.width,
                "ratio": args.ratio,
                "assumedUnitCosts": inputs,
                "result": result,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
