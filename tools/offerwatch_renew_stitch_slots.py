"""Reconcile exact UTC observations with operator-declared upstream identifiers."""

import argparse
import re
import sys
from collections import defaultdict
from datetime import date, time
from pathlib import Path

if __package__:
    from tools import offerwatch_renew_stitch_agreement as policy
    from tools import offerwatch_renew_stitch_calendar as merchant
else:
    from importlib.util import module_from_spec, spec_from_file_location

    def adjacent(stem):
        spec = spec_from_file_location(
            "kit_" + stem, Path(__file__).resolve().with_name(stem + ".py")
        )
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    policy = adjacent("agreement")
    merchant = adjacent("calendar")

a = policy.a
EPOCH = date(1970, 1, 1).toordinal()


def extract(sale, sources, origins, clock):
    row = a.decode(sale)
    key, day = row[:3], row[4] // a.DAY
    a.need(type(clock) is str and re.fullmatch("[0-9]{2}:[0-9]{2}:[0-9]{2}", clock))
    slot = time.fromisoformat(clock)
    a.need(slot.isoformat() == clock)
    a.need(
        type(sources) is list
        and type(origins) is list
        and len(origins) == len(sources) == 3
    )
    values = [defaultdict(set) for _ in range(7)]
    counts = {"otherScope": 0, "outsideWeek": 0, "differentTime": 0, "matchedRows": 0}
    for raw, source in zip(sources, origins, strict=True):
        a.need(
            type(source) is str
            and merchant.NAME.fullmatch(source)
            and type(raw) is bytes
        )
        for scope, instant, price, _ in merchant.rows(raw, merchant.PRICES):
            index = instant.toordinal() - EPOCH - day + 7
            if list(scope) != key:
                counts["otherScope"] += 1
            elif not 0 <= index < 7:
                counts["outsideWeek"] += 1
            elif instant.time() != slot:
                counts["differentTime"] += 1
            else:
                values[index][source.lower()].add(price)
                counts["matchedRows"] += 1
    reasons = []
    prices = []
    for v in values:
        all_prices = set().union(*v.values())
        reason = (
            "conflict"
            if len(all_prices) > 1
            else "empty"
            if not v
            else "single"
            if len(v) == 1
            else "agreed"
        )
        reasons.append(reason)
        prices.append(next(iter(all_prices)) if reason == "agreed" else None)
    return a.history(key, prices, day, compact=True), {
        **counts,
        "upstreams": len({x.lower() for x in origins}),
        "days": reasons,
    }


def summary(sale, sources, origins, clock):
    return extract(sale, sources, origins, clock)[0]


def read_files(offer, files, origins, clock):
    paths = [p.absolute() for p in (offer, *files)]
    a.need(len(paths) == len(set(paths)) == 4)

    def stamps():
        return [policy.agent.db.signature(p) for p in paths]

    before = stamps()
    result = extract(
        policy.agent.load(paths[0]),
        [merchant.read_file(p) for p in paths[1:]],
        origins,
        clock,
    )
    a.need(before == stamps())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("offer", type=Path)
    parser.add_argument("observations", type=Path, nargs=3)
    parser.add_argument("--origins", nargs=3, required=True)
    parser.add_argument("--utc", required=True)
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    try:
        result, review = read_files(
            args.offer, args.observations, args.origins, args.utc
        )
        if args.review:
            import json

            print(json.dumps(review))
        else:
            sys.stdout.buffer.write(result)
        return 0
    except policy.agent.ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
