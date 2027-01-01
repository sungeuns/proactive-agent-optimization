"""Replace a bounded public sale while seven independent watchers are running."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from tools.sale_times import Invalid, require, unique

from . import fold
from . import switch_store as z
from .fold import clock, digest

OUT = fold.OUT.with_name("switch.json")
PLAN = fold.PLAN.with_name("switch-plan.ko.md")
PIN = "e2c0c3019c41c57911a549f21e4717408f4ae42e13e6f52df6e0872b0592eb5a"
CASES = {
    "valid": (38, 0, 800, 38, 0),
    "blocked": (37, 0, 800, 37, 0),
    "other": (37, 0, 800, 39, 0),
    "move": (37, 0, 800, 38, 0),
    "rate": (38, 301, 800, 38, 0),
    "lateMove": (37, 0, 3500, 38, 0),
    "lateRate": (38, 301, 3500, 38, 0),
    "edge": (37, 0, 4900, 38, 0),
}
METHODS = ["now", "mid", "last", "once", "html", "json", "recover"]


def session(reverse):
    with (
        z.store() as (ask, export, _ids, _runtime),
        fold.observer(switch=True) as (browser, send, get),
        ThreadPoolExecutor(10) as pool,
    ):
        shop = {
            "versions": ask("versions"),
            "browser": browser,
            "reverse": reverse,
            "cases": {},
        }
        require(ask("orders")["count"] == 0)
        for name in reversed(CASES) if reverse else CASES:
            first, fee, wait, second, later = CASES[name]
            z.fees(ask, 301, fee)
            z.set_classes(ask, [first])
            registered = clock()
            end = (registered // 1000 + 10) * 1000
            at = end - 6000
            require(z.schedule(ask, end) == 9738)
            start = clock()
            initial = export()
            ready = clock()
            before = z.quote(ask, ["X38"], "63122")[0]
            require(clock() + 400 < at)
            send(
                {
                    "initial": initial,
                    "registered": registered,
                    "start": start,
                    "at": at,
                    "end": end,
                    "paths": METHODS[::-1] if reverse else METHODS,
                }
            )

            def replace(event, base, delay, old, new, prev, fee_end, deadline):
                time.sleep(max(0, (base + delay - clock()) / 1000))
                change = clock()
                if old != new:
                    z.set_classes(ask, [new])
                elif prev != fee_end:
                    z.fees(ask, 301, fee_end)
                changed = clock()
                target = pool.submit(z.quote, ask, ["X38"], "63122")
                read_at = clock()
                try:
                    snapshot = export()
                except Invalid:
                    if clock() < deadline:
                        raise
                    snapshot = None
                acquired = clock()
                send({"change": snapshot, "readAt": read_at})
                final = target.result()[0]
                event.set()
                return {
                    "change": change,
                    "changed": changed,
                    "readAt": read_at,
                    "acquired": acquired,
                    "snapshot": snapshot,
                    "final": final,
                }

            done = Event()
            correction = pool.submit(
                replace, done, at, wait, first, second, fee, later, end
            )
            jobs = {}

            def quote(k):
                began = clock()
                row = z.quote(ask, ["X38"], "63122")[0]
                finished = clock()
                send({"key": k, "row": row})
                return [began, finished, row]

            while True:
                obj = get()
                if obj == {"done": True}:
                    break
                require(
                    set(obj) == {"key", "item", "postcode"}
                    and obj["item"] == "X38"
                    and obj["postcode"] == "63122"
                    and obj["key"] in METHODS
                    and obj["key"] not in jobs
                )
                jobs[obj["key"]] = pool.submit(quote, obj["key"])
            fresh = correction.result()
            carts = {k: f.result() for k, f in jobs.items()}
            require(done.is_set() and clock() >= end)
            send({"end": True})
            results = get()
            after = z.finish(ask, end)
            require(after == 11000)
            shop["cases"][name] = dict(
                registered=registered,
                start=start,
                ready=ready,
                at=at,
                end=end,
                initial=initial,
                before=before,
                fresh=fresh,
                carts=carts,
                after=after,
                **results,
            )
            print(
                "reversed" if reverse else "forward",
                name,
                "edit",
                fresh["changed"] - at,
                "read",
                fresh["acquired"] - at,
                "end",
                end - at,
                "carts",
                len(carts),
                "runs",
                [
                    (s["key"], r[2], r[3] - r[2])
                    for s in results["screens"]
                    for r in s["screen"]["runs"]
                ],
                flush=True,
            )
        shop["orders"] = ask("orders")["count"]
        require(shop["orders"] == 0)
        return shop


def load():
    require(digest(OUT) == PIN)
    value = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(value["plan"] == digest(PLAN))
    require([s["reverse"] for s in value["stores"]] == [False, True])
    for s in value["stores"]:
        require(s["orders"] == 0 and set(s["cases"]) == set(CASES))
    return value


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", action="store_true")
    args = p.parse_args()
    if args.capture:
        require(not OUT.exists())
        trial = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        with OUT.open("x") as f:
            json.dump(trial, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")
    else:
        load()
    print(digest(OUT))


if __name__ == "__main__":
    main()
