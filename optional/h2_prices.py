"""Loopback h2c measurements and independent offline checks of public price reads."""

import argparse
import json
import random
import subprocess
from pathlib import Path

from optional import page_cost

REPORT = page_cost.REPORT.with_name("h2-prices.json")
NODE = Path(__file__).with_suffix(".cjs")
RATES = (1, 10, 100)
WIDTHS = page_cost.WIDTHS
WIRE = {
    "sent_bytes",
    "received_bytes",
    "setup_bytes",
    "cold_bytes",
    "total_bytes",
    "body_bytes",
}


def portfolios():
    order = list(range(page_cost.ITEMS))
    random.Random(page_cost.SEED).shuffle(order)
    return {
        **{f"sample{n}": sorted(order[:n]) for n in WIDTHS},
        "packed8": list(range(8)),
        "packed32": list(range(32)),
    }


def expected(history, watch, width):
    starts = {i - i % width for i in watch}
    requests = len(starts) * len(history)
    status200 = rows = 0
    for start in starts:
        previous = None
        for snapshot in history:
            page = snapshot["items"][start : start + width]
            if page != previous:
                status200 += 1
                rows += len(page)
            previous = page
    return {
        "requests": requests,
        "prices_checked": len(history) * len(watch),
        "rows_sent": rows,
        "status200": status200,
        "status304": requests - status200,
    }


def verify(result):
    if (
        result["portfolios"] != portfolios()
        or result["snapshots"] != page_cost.SNAPSHOTS
    ):
        raise ValueError("Unexpected price workload")
    if not all(result[key] for key in ("node", "nghttp2", "zlib")):
        raise ValueError("Expected measurement versions")
    profiles = result["profiles"]
    keys = set()
    for rate in RATES:
        history = list(page_cost.catalog(rate))
        for name, watch in portfolios().items():
            for width in WIDTHS:
                key = f"{name}.c{rate}.w{width}"
                keys.add(key)
                row = profiles.get(key, {})
                counts = expected(history, watch, width)
                if (
                    row.keys() != WIRE | counts.keys()
                    or not all(type(v) is int and v >= 0 for v in row.values())
                    or any(row[k] != v for k, v in counts.items())
                ):
                    raise ValueError(f"Unexpected HTTP counts for {key}")
                if not (
                    row["total_bytes"] == row["sent_bytes"] + row["received_bytes"]
                    and 0 < row["setup_bytes"] < row["cold_bytes"] < row["total_bytes"]
                    and 0 < row["body_bytes"] < row["received_bytes"]
                    and row["sent_bytes"] > row["requests"] * 9
                    and row["received_bytes"] > row["body_bytes"] + row["requests"] * 9
                ):
                    raise ValueError(f"Inconsistent HTTP/2 bytes for {key}")
    if keys != profiles.keys():
        raise ValueError("Unexpected profiles")


def measure():
    data = {
        "histories": {r: list(page_cost.catalog(r)) for r in RATES},
        "portfolios": portfolios(),
        "widths": WIDTHS,
    }
    process = subprocess.run(
        ["node", str(NODE)],
        input=json.dumps(data).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=100,
    )
    return json.loads(process.stdout) | {
        "portfolios": portfolios(),
        "snapshots": page_cost.SNAPSHOTS,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--save", action="store_true", help="measure on loopback and save"
    )
    mode.add_argument(
        "--measure", action="store_true", help="measure on loopback without saving"
    )
    mode.add_argument(
        "--check", action="store_true", help="verify the archived report offline"
    )
    args = parser.parse_args()
    result = json.loads(REPORT.read_bytes()) if args.check else measure()
    verify(result)
    if args.save:
        REPORT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    profiles = result["profiles"]
    print(
        len(profiles),
        "sessions,",
        sum(row["requests"] for row in profiles.values()),
        "GETs,",
        sum(row["prices_checked"] for row in profiles.values()),
        "prices",
    )
    if args.measure:
        for key, row in sorted(profiles.items()):
            print(key, row["total_bytes"], "bytes,", row["status304"], "304s")


if __name__ == "__main__":
    main()
