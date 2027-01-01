"""Observe one ranked choice under a bounded guest-cart permission, across two zones."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import product

from tools.sale_times import require, unique

from . import fold
from . import zone_store as z
from .fold import clock, digest

OUT = fold.OUT.with_name("zone.json")
PLAN = fold.PLAN.with_name("zone-plan.ko.md")
PIN = "2b5115d05ed7bfcc563d82125617e3065e08fb5940b048f2cb365ce215999912"
CASES = {
    "same": (3000, 3000, 3000),
    "high": (3000, 6000, 6000),
    "low": (6000, 3000, 3000),
    "free": (6000, 6000, 6000),
    "excluded": (3000, 6001, 6001),
    "only": (6001, 6000, 6000),
    "down": (3000, 6000, 3000),
    "up": (6000, 3000, 6000),
}
METHODS = ["prefer", "cheap", "flat", "html", "json", "all"]
PRICES = [97000, 96000, 95000, 97000, 98000]
PRIORITY = ["A4", "A0", "A1", "A3", "A2"]


def expected(rule, regular=False):
    rows = []
    for sku, p in zip(z.SKUS, PRICES, strict=True):
        price = 110000 if regular else p
        fee = rule["fee"] if price < rule["threshold"] else 0
        rows.append([sku, str(price), str(price + fee), str(fee)])
    return rows


def collect(reverse):
    paths = list(product(z.POSTCODES, METHODS))
    if reverse:
        paths.reverse()
    with (
        z.store() as (ask, ids, cli),
        fold.observer(zone=True) as (browser, send, get),
        ThreadPoolExecutor(6) as pool,
    ):
        numbers = [ids[s] for s in z.SKUS]
        require(cli(numbers, reject=True) is None)
        shop = {
            "versions": ask("versions"),
            "browser": browser,
            "reverse": reverse,
            "cases": {},
        }

        def control(regions, regular=False):
            jobs = {
                code: pool.submit(z.quote, ask, z.SKUS, code) for code in z.POSTCODES
            }
            pairs = {k: j.result() for k, j in jobs.items()}
            require(
                pairs
                == {
                    k: expected(regions.get(k, regions["default"]), regular)
                    for k in z.POSTCODES
                }
            )
            return pairs

        def look(code, skus):
            stamp = clock()
            rows = z.quote(ask, skus, code)
            return [stamp, clock(), rows]

        for name in reversed(CASES) if reverse else CASES:
            a, b, c = CASES[name]
            threshold = 97000 if name == "free" else 100000
            zones = z.set_terms(ask, (a, 100000), (b, threshold))
            initial = z.snapshot(ask)
            require(initial["zones"] == zones)
            original = control(zones, True)
            registered = clock()
            end = (registered // 1000 + 9) * 1000
            at = end - 3500
            opened = z.begin(ask, end)
            export_at = clock()
            live = z.export(cli, numbers)
            exported = clock()
            require(live == z.snapshot(ask) and live["zones"] == zones)
            current = zones if b == c else z.set_terms(ask, (a, 100000), (c, threshold))
            require(z.policy(ask) == current)
            truth = control(current)
            ready = clock()
            require(ready + 400 < at)
            send(
                {
                    "initial": initial,
                    "live": live,
                    "paths": paths,
                    "at": at,
                    "end": end,
                    "registeredAt": registered,
                }
            )
            jobs = {}
            while True:
                req = get()
                if req == {"done": True}:
                    break
                require(set(req) == {"key", "postcode", "items"})
                key, code, items = req["key"], req["postcode"], req["items"]
                require(
                    key not in jobs
                    and (code, key.split("-")[-1]) in paths
                    and key.startswith(code + "-")
                )
                require(len(items) == (5 if key.endswith("-all") else 1))

                def respond(k, loc, skus):
                    row = look(loc, skus)
                    send({"key": k, "rows": row[2]})
                    return row

                jobs[key] = pool.submit(respond, key, code, items)
            carts = {k: j.result() for k, j in jobs.items()}
            require(clock() >= end)
            send({"end": True})
            record = get()
            require(len(record["screens"]) == len(record["paths"]) == 12)
            closed = z.finish(ask, end)
            after = control(current, True)
            shop["cases"][name] = {
                "registered": registered,
                "at": at,
                "end": end,
                "opened": opened,
                "exportAt": export_at,
                "exported": exported,
                "ready": ready,
                "closed": closed,
                "original": original,
                "initial": initial,
                "live": live,
                "current": current,
                "truth": truth,
                "carts": carts,
                "after": after,
                **record,
            }
            print(
                reverse,
                name,
                [
                    (s["postcode"], s["id"], (s["display"] or {}).get("item"))
                    for s in record["screens"]
                    if s["id"] in ("json", "all")
                ],
                max(v[1] - at for v in carts.values()),
                flush=True,
            )
        shop["orders"] = ask("orders")["count"]
        return shop


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        result = {"plan": digest(PLAN), "stores": [collect(False), collect(True)]}
        with OUT.open("x") as stream:
            json.dump(result, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
    require(args.capture or digest(OUT) == PIN)
    require(
        json.loads(OUT.read_bytes(), object_pairs_hook=unique)["plan"] == digest(PLAN)
    )
    print(digest(OUT))


if __name__ == "__main__":
    main()
