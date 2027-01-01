"""Measure shipping edits in two real local WooCommerce sale schedules."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from tools.sale_times import require, unique

from . import fare_store as store
from . import fold, meter_probe
from .fold import ITEMS, clock, digest

OUT = fold.OUT.with_name("fare.json")
PLAN = fold.PLAN.with_name("fare-plan.ko.md")
PIN = "fe4639608fd3c60ad8c6ef8e1ce4bea5fcb1e6b3cc03333ed37430ce59c7155f"
CASES = {
    "same": (3000, 3000, 3000),
    "rise": (3000, 6000, 6000),
    "riseHTML": (3000, 6000, 6000),
    "fall": (6000, 3000, 3000),
    "fallHTML": (6000, 3000, 3000),
    "edge": (6001, 6000, 6000),
    "free": (6000, 6000, 6000),
    "twice": (3000, 6000, 4000),
    "over": (3000, 6001, 6001),
}
PATHS = ["base", "device", "seller", "both"]


def policy(fee, threshold=100000):
    return {"fee": fee, "threshold": threshold}


def expected(rule, regular=False):
    rows = []
    for sku, p in zip(ITEMS, fold.tray.PRICES, strict=True):
        unit = 110000 if regular else p
        fee = rule["fee"] if unit < rule["threshold"] else 0
        rows.append([sku, str(unit), str(unit + fee), str(fee)])
    return rows


def change(ask, rule):
    require(
        ask("terms", cost=rule["fee"], threshold=rule["threshold"])
        == {"fee": rule["fee"], "minimum": rule["threshold"], "before_coupon": False}
    )


def read(cli, ids, light):
    t = time.monotonic_ns()
    if light:
        with patch.object(
            meter_probe, "SCRIPT", meter_probe.SCRIPT.with_name("fare.php")
        ):
            data = cli(["shipping"])
    else:
        data = cli(ids)
    size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()) + 1
    return data, [round((time.monotonic_ns() - t) / 1e6, 3), size]


def scene(key):
    a, b, c = CASES[key]
    threshold = 97000 if key == "free" else 100000
    return policy(a), policy(b, threshold), policy(c, threshold)


def session(reverse):
    order = PATHS[::-1] if reverse else PATHS
    with (
        store.store() as (ask, ids, cli),
        fold.observer(fare=True) as (browser, send, get),
        ThreadPoolExecutor(4) as pool,
    ):
        numbers = [ids[k] for k in ITEMS]
        data = {
            "reverse": reverse,
            "versions": ask("versions"),
            "chromium": browser,
            "cases": {},
        }
        for ix, key in enumerate(reversed(CASES) if reverse else CASES):
            before, checked, live = scene(key)
            change(ask, before)
            initial = cli(numbers)
            original = store.quote(ask, ITEMS)
            require(original == expected(before, True))
            registered = clock()
            end = (registered // 1000 + 9) * 1000
            start = end - 2000
            opened = fold.lab.begin(ask, end)
            current = cli(numbers)
            prepared = clock()
            change(ask, checked)
            local = store.policy(ask)
            times = {}
            records = {}
            for mode in ["full", "rule"] if (ix + reverse) % 2 else ["rule", "full"]:
                records[mode], times[mode] = read(cli, numbers, mode == "rule")
            require(records["rule"] == checked == local)
            require(current == {**before, "products": records["full"]["products"]})
            require(records["full"] == {**checked, "products": current["products"]})
            confirmed = clock()
            if live != checked:
                change(ask, live)
            truth = store.quote(ask, ITEMS)
            require(truth == expected(live))
            ready = clock()
            require(start - ready > 350)
            publication = "plain" if key.endswith("HTML") else "json"
            send(
                {
                    "initial": initial,
                    "current": current,
                    "terms": records["rule"],
                    "full": records["full"],
                    "items": ITEMS,
                    "registeredAt": registered,
                    "start": start,
                    "paths": order,
                    "publication": publication,
                }
            )

            def actual(path, skus):
                requested = clock()
                rows = store.quote(ask, skus)
                finished = clock()
                send({"id": path, "rows": rows})
                return [requested, finished, rows]

            jobs = {}
            while True:
                msg = get()
                if "done" in msg:
                    require(msg == {"done": True} and clock() >= end)
                    carts = {k: jobs[k].result() for k in order if k in jobs}
                    send({"end": True})
                    break
                path = msg["id"]
                require(
                    path in order and path not in jobs and set(msg) == {"id", "skus"}
                )
                selected = checked if path in ("seller", "both") else before
                require(
                    msg["skus"]
                    == [s for s, p, t, _ in expected(selected) if int(t) <= 101000]
                )
                jobs[path] = pool.submit(actual, path, msg["skus"])
            result = get()["record"]
            late = clock()
            closed = fold.lab.finish(ask, end)
            after = store.quote(ask, ITEMS)
            require(after == expected(live, True))
            data["cases"][key] = {
                "registered": registered,
                "start": start,
                "end": end,
                "opened": opened,
                "prepared": prepared,
                "confirmed": confirmed,
                "ready": ready,
                "late": late,
                "closed": closed,
                "rules": [before, checked, live],
                "times": times,
                "original": original,
                "truth": truth,
                "after": after,
                "carts": carts,
                **result,
            }
            print(
                reverse,
                key,
                [
                    (
                        r["id"],
                        sum(len(x["items"]) for x in r["checks"]),
                        sum((b - a) >= 200 for _, _, a, b, n in r["screen"]["runs"]),
                    )
                    for r in result["results"]
                ],
                times,
                flush=True,
            )
        data["orders"] = ask("orders")["count"]
        return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", action="store_true")
    args = p.parse_args()
    if args.capture:
        require(not OUT.exists())
        result = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        with OUT.open("x") as f:
            json.dump(result, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    require(
        json.loads(OUT.read_bytes(), object_pairs_hook=unique)["plan"] == digest(PLAN)
    )
    print(digest(OUT))


if __name__ == "__main__":
    main()
