"""Measure two single-item checks versus one batched request at a fixed cutoff."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

from tools.sale_times import require, unique

from . import fold, zone
from . import zone_store as z
from .fold import clock, digest

OUT = zone.OUT.with_name("zone-pair.json")
PLAN = zone.PLAN.with_name("zone-pair-plan.ko.md")
PIN = "b23baebad2bab6328f45b17b55abd628389db17df8b9be19fe6d36919318fb3e"
CASES = {
    "three": (3000, 3000),
    "four": (4000, 4000),
    "five": (5000, 5000),
    "six": (6000, 6000),
    "down": (6000, 3000),
    "up": (3000, 6000),
    "middle": (6000, 4000),
    "inside": (6001, 5000),
}
METHODS = ["serial", "priceTwo", "areaOne", "areaTwo", "all"]


def session(reverse):
    paths = METHODS[::-1] if reverse else METHODS
    with (
        z.store() as (ask, ids, cli),
        fold.observer(pair=True) as (browser, send, get),
        ThreadPoolExecutor(5) as pool,
    ):
        shop = {
            "versions": ask("versions"),
            "browser": browser,
            "reverse": reverse,
            "cases": {},
        }

        def reply(k, items):
            start = clock()
            rows = z.quote(ask, items, "63122")
            finish = clock()
            send({"key": k, "rows": rows})
            return [start, finish, rows]

        for key in reversed(CASES) if reverse else CASES:
            first, last = CASES[key]
            z.set_terms(ask, z.DEFAULT, (first, 100000))
            initial = z.snapshot(ask)
            registered = clock()
            end = (registered // 1000 + 6) * 1000
            at = end - 1500
            z.begin(ask, end)
            live = z.export(cli, [ids[s] for s in z.SKUS])
            require(live == z.snapshot(ask))
            current = z.set_terms(ask, z.DEFAULT, (last, 100000))
            truth = z.quote(ask, z.SKUS, "63122")
            ready = clock()
            require(ready + 400 < at and truth == zone.expected(current["63122"]))
            send(
                {
                    "initial": initial,
                    "live": live,
                    "at": at,
                    "end": end,
                    "registeredAt": registered,
                    "paths": paths,
                }
            )
            jobs = {}
            while True:
                msg = get()
                if msg == {"done": True}:
                    break
                k = msg["key"]
                require(
                    k not in jobs
                    and k in [mode + "-0" for mode in paths] + ["serial-1"]
                )
                jobs[k] = pool.submit(reply, k, msg["items"])
            require(clock() >= end)
            carts = {k: j.result() for k, j in jobs.items()}
            send({"end": True})
            results = get()
            z.finish(ask, end)
            after = z.quote(ask, z.SKUS, "63122")
            require(after == zone.expected(current["63122"], True))
            shop["cases"][key] = {
                "registered": registered,
                "end": end,
                "at": at,
                "initial": initial,
                "live": live,
                "current": current,
                "truth": truth,
                "ready": ready,
                "carts": carts,
                "after": after,
                **results,
            }
            print(
                reverse,
                key,
                [
                    (r["id"], (r["display"] or {}).get("item"))
                    for r in results["screens"]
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
        data = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        with OUT.open("x") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    require(
        json.loads(OUT.read_bytes(), object_pairs_hook=unique)["plan"] == digest(PLAN)
    )
    print(digest(OUT))


if __name__ == "__main__":
    main()
