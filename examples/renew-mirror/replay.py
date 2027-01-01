"""Replay one missed repricing cycle on this device, never issue an alert."""

import argparse
import json
import runpy
from pathlib import Path


def compare(publish, consume, raw, sku, cap, at, withdraw, below_start=False):
    # Example: enrolled with the first document; updates 2 and 3 arrived together.
    pages = json.loads(publish(raw, since=0, expect=3))
    first, high, latest = pages
    prices = [
        {item["sku"]: item["price"] for item in p["products"]}.get(sku) for p in pages
    ]
    if None in prices or prices[1] < prices[0]:
        raise ValueError(
            "Expected the same SKU on all pages and a nondecreasing second price"
        )
    if below_start:
        # KRW integral prices. One won is the smallest measurable saving.
        cap = min(cap, prices[0] - 1)
    if at <= 1 or cap <= 0:
        raise ValueError("invalid time or price")
    watch = [{"id": "local", "sku": sku, "cap": cap, "since": at - 1, "end": at + 1}]

    def apply(previous, page):
        if page["base"] != previous.get("revision", 0):
            raise ValueError("unexpected revision")
        prices = {p["sku"]: p for p in previous.get("products", [])}
        prices.update({p["sku"]: p for p in page["products"]})
        return {
            "shop": page["shop"],
            "revision": page["revision"],
            "products": list(prices.values()),
        }

    baseline = apply({}, first)
    init, _ = consume(baseline, watch, {}, at - 1)
    if withdraw:
        watch = []
    current = apply({}, json.loads(publish(raw, expect=3))[0])
    _, direct = consume(current, watch, init, at)
    middle = apply(baseline, high)
    state, _ = consume(middle, watch, init, at)
    final = apply(middle, latest)
    if final != current:
        raise ValueError("unmatched reconstruction")
    state, ordered = consume(final, watch, state, at)
    _, repeat = consume(final, watch, state, at)
    return {"latest": len(direct), "ordered": len(ordered), "duplicate": len(repeat)}


def main():
    base = Path(__file__).resolve().parent
    vendor = runpy.run_path(str(base / "publish.py"))
    consume = runpy.run_path(str(base / "watch.py"))["consume"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--sku", default="RP-02")
    parser.add_argument("--cap", type=int, default=100000)
    parser.add_argument("--at", type=int)
    parser.add_argument("--withdraw", action="store_true")
    parser.add_argument(
        "--below-start",
        action="store_true",
        help="Require a saving versus the enrolled price, in KRW.",
    )
    args = parser.parse_args()
    if args.csv and args.at is None:
        parser.error("Choose --at in Unix milliseconds to replay a custom CSV")
    if args.at is None:
        args.at = 1798627780000
    try:
        if args.csv:
            with args.csv.open("rb") as f:
                raw = f.read(vendor["MAX_BYTES"] + 1)
        else:
            raw = vendor["sample"]()
        print(
            json.dumps(
                compare(
                    vendor["publish"],
                    consume,
                    raw,
                    args.sku,
                    args.cap,
                    args.at,
                    args.withdraw,
                    args.below_start,
                )
            )
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
