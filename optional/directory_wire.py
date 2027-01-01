"""Loopback HTTP/2 study of a public merchant directory and its alternatives."""

import argparse
import hashlib
import json
import random
import subprocess
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/directory-wire.json"
NODE = Path(__file__).with_suffix(".cjs")
TICKS = 24
PRODUCTS = 8
COHORTS = {16: (4, 16), 192: (4, 16, 192)}
RATES = {"quiet": (2, 0), "noise": (2, 25), "busy": (50, 25)}
MODES = ("shops", "item", "directory", "updates", "prices", "changes")
RECONNECT = (TICKS, 6)
BYTES = {
    "sent_bytes",
    "received_bytes",
    "setup_bytes",
    "cold_bytes",
    "total_bytes",
    "body_bytes",
    "seller_bytes",
    "shared_bytes",
}


def history(n, signal, noise):
    """Draw the same disturbances even when a condition does not activate them."""
    path = [[] for _ in range(TICKS)]
    for seller in range(n):
        rng = random.Random(272602 + seller)
        prices = [rng.randrange(200, 2000) * 100 for _ in range(PRODUCTS)]
        path[0].append(prices.copy())
        for step in path[1:]:
            change = rng.randrange(100) < signal
            incidental = rng.randrange(100) < noise
            other = rng.randrange(1, PRODUCTS)
            for index, active in ((0, change), (other, incidental)):
                replacement = rng.randrange(200, 2000) * 100
                if active:
                    prices[index] = (
                        replacement
                        if replacement != prices[index]
                        else replacement + 100
                    )
            step.append(prices.copy())
    return path


def cases():
    for n, counts in COHORTS.items():
        order = list(range(n))
        random.Random(272601).shuffle(order)
        for name, rates in RATES.items():
            yield {
                "name": f"{n}.{name}",
                "path": history(n, *rates),
                "watches": [sorted(order[:count]) for count in counts],
            }


def expected(path, watch, reconnect, mode):
    """Count contacts from price changes, independent of any HTTP metadata."""
    digest = hashlib.sha256()
    bundled = mode in {"directory", "updates"}
    shared = mode not in {"shops", "item"}
    direct = mode not in {"prices", "changes"}
    seller_requests = same = sessions = 0
    prior = None
    for tick, rows in enumerate(path):
        if tick % reconnect == 0:
            opened = set()
            sessions += int(shared)
        if mode in {"directory", "prices"} and rows == prior:
            same += 1
        for shop in watch:
            digest.update(f"{tick}/{shop}/{rows[shop][0]}\n".encode("ascii"))
            if not direct:
                continue
            changed = prior is None or rows[shop] != prior[shop]
            if bundled and not changed:
                continue
            if shop not in opened:
                opened.add(shop)
                sessions += 1
            seller_requests += 1
            if mode == "item":
                changed = prior is None or rows[shop][0] != prior[shop][0]
            if not changed:
                same += 1
        prior = rows
    shared_requests = len(path) if shared else 0
    total = seller_requests + shared_requests
    return {
        "sessions": sessions,
        "prices_checked": len(path) * len(watch),
        "price_trace_sha256": digest.hexdigest(),
        "seller_requests": seller_requests,
        "shared_requests": shared_requests,
        "requests": total,
        "status304": same,
        "status200": total - same,
    }


def verify(result):
    if not all(result.get(k) for k in ("node", "nghttp2", "zlib")):
        raise ValueError("Missing runtime versions")
    profiles = result["profiles"]
    names = set()
    for case in cases():
        for watch in case["watches"]:
            for reconnect in RECONNECT:
                for mode in MODES:
                    key = f"{case['name']}.{len(watch)}.{reconnect}.{mode}"
                    names.add(key)
                    row = profiles.get(key, {})
                    wanted = expected(case["path"], watch, reconnect, mode)
                    if row.keys() != wanted.keys() | BYTES or any(
                        row[k] != v for k, v in wanted.items()
                    ):
                        raise ValueError(f"Unexpected HTTP behavior or prices in {key}")
                    if not all(
                        type(v) is int and v >= 0
                        for k, v in row.items()
                        if k != "price_trace_sha256"
                    ):
                        raise ValueError(f"Invalid count in {key}")
                    if not (
                        row["total_bytes"]
                        == row["sent_bytes"] + row["received_bytes"]
                        == row["seller_bytes"] + row["shared_bytes"]
                        and 0 < row["setup_bytes"] < row["total_bytes"]
                        and 0 < row["cold_bytes"] < row["total_bytes"]
                        and 0 < row["body_bytes"] < row["received_bytes"]
                        and row["sent_bytes"] > 9 * row["requests"]
                        and row["received_bytes"]
                        > row["body_bytes"] + 9 * row["requests"]
                        and all(
                            bool(row[f"{peer}_bytes"]) == bool(row[f"{peer}_requests"])
                            for peer in ("seller", "shared")
                        )
                    ):
                        raise ValueError(f"Unexpected transfer counts in {key}")
    if names != profiles.keys():
        raise ValueError("Unknown profile")


def measure():
    data = {"cases": list(cases()), "reconnect": RECONNECT, "modes": MODES}
    proc = subprocess.run(
        ["node", str(NODE)],
        input=json.dumps(data).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=240,
    )
    return json.loads(proc.stdout)


def compare(profiles, mode, baseline):
    """Count strict wins on each metric, including paired tenfold gains."""
    wins = {"requests": 0, "bytes": 0, "both": 0, "tenfold_both": 0}
    for name, row in profiles.items():
        condition, strategy = name.rsplit(".", 1)
        if strategy != mode:
            continue
        old = profiles[f"{condition}.{baseline}"]
        requests = row["requests"] < old["requests"]
        size = row["total_bytes"] < old["total_bytes"]
        wins["requests"] += requests
        wins["bytes"] += size
        wins["both"] += requests and size
        wins["tenfold_both"] += (
            10 * row["requests"] <= old["requests"]
            and 10 * row["total_bytes"] <= old["total_bytes"]
        )
    return wins


def break_even(profiles, condition, mode="changes"):
    """Post hoc bound with one store-wide poller and identical agents.

    Do not assume a publisher can obtain its inputs without doing any work.
    Each agent pays the measured downstream cost. The publisher pays for one
    independent scan of all shops, including those the agents do not watch.
    """
    if mode not in ("updates", "changes"):
        raise ValueError("Expected a public change file")
    n, rate, _, interval = condition.split(".")
    collector = profiles[f"{n}.{rate}.{n}.{interval}.shops"]
    direct = profiles[f"{condition}.item"]
    subscriber = profiles[f"{condition}.{mode}"]
    result = {}
    for key in ("requests", "total_bytes"):
        saved = direct[key] - subscriber[key]
        result[key] = 1 + collector[key] // saved if saved > 0 else None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--check", action="store_true", help="validate recorded study offline"
    )
    group.add_argument("--save", action="store_true", help="measure and save")
    group.add_argument("--measure", action="store_true", help="measure without saving")
    args = parser.parse_args()
    result = json.loads(REPORT.read_bytes()) if args.check else measure()
    verify(result)
    if args.save:
        REPORT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    profiles = result["profiles"]
    print(len(profiles), "conditions")
    for metric in ("sessions", "requests", "status304", "prices_checked"):
        print(metric, sum(row[metric] for row in profiles.values()))
    for mode in ("directory", "updates", "changes"):
        for baseline in MODES:
            if mode != baseline:
                print(mode, "vs", baseline, compare(profiles, mode, baseline))
    for count in (4, 16, 192):
        print(
            "Shared collector, quiet, 192 shops,",
            count,
            "watched",
            break_even(profiles, f"192.quiet.{count}.24"),
        )


if __name__ == "__main__":
    main()
