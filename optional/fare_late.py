"""Move one WP-CLI rule read relative to the fixed deadline, including its cost."""

import argparse
import json
import time
from itertools import product

from tools.sale_times import require, unique

from . import fare, fold
from .fare import ITEMS, clock, digest, store

OUT = fare.OUT.with_name("fare-late.json")
PLAN = fare.PLAN.with_name("fare-late-plan.ko.md")
PIN = "527165800d0069c342da8cea3b2a4bdfdf9ab072ea400272a5605e355c02430c"
CASES = list(product((4000, 6000), (2000, 1000), ("early", "lead", "wait")))


def until(target):
    while (delay := target - clock()) > 0:
        time.sleep(delay / 1000)


def session(reverse):
    with (
        store.store() as (ask, ids, cli),
        fold.observer(late=True) as (browser, send, get),
    ):
        result = {
            "versions": ask("versions"),
            "browser": browser,
            "reverse": reverse,
            "cases": [],
        }
        nums = [ids[s] for s in ITEMS]
        for final, duration, mode in reversed(CASES) if reverse else CASES:
            first, middle, last = map(fare.policy, [3000, 6000, final])
            fare.change(ask, first)
            initial = cli(nums)
            registered = clock()
            end = (registered // 1000 + 9) * 1000
            start = end - duration
            fold.lab.begin(ask, end)
            current = cli(nums)
            require(current["fee"] == 3000)
            fare.change(ask, middle)
            control = store.quote(ask, ITEMS)
            require(control == fare.expected(middle))
            send(
                {
                    "initial": initial,
                    "current": current,
                    "items": ITEMS,
                    "registeredAt": registered,
                    "start": start,
                    "duration": duration,
                }
            )
            waiting = get()["waiting"]

            def read():
                t = clock()
                terms, timing = fare.read(cli, nums, True)
                return [t, clock(), terms, timing]

            if mode == "early":
                check = read()
            require(clock() < start - 1400)
            until(start - 1400)
            changed = clock()
            fare.change(ask, last)
            saved = clock()
            if mode != "early":
                until(start - (800 if mode == "lead" else 0))
                check = read()
            require(check[2] == (middle if mode == "early" else last))
            send({"terms": check[2]})
            response = get()
            cart = None
            if "skus" in response:
                skus = response["skus"]
                requested = clock()
                raw = ask("fare_quote", skus=skus)
                finished = clock()
                if raw == {"rejected": True}:
                    require(finished >= end)
                    rows = [[sku, None, None, None] for sku in skus]
                else:
                    rows = store.quote(lambda *a, data=raw, **kw: data, skus)
                cart = [requested, finished, raw]
                send({"rows": rows})
                response = get()
            require(clock() >= end)
            fold.lab.finish(ask, end)
            after = store.quote(ask, ITEMS)
            require(after == fare.expected(last, True))
            data = dict(
                final=final,
                duration=duration,
                mode=mode,
                registered=registered,
                start=start,
                end=end,
                waiting=waiting,
                control=control,
                changed=changed,
                saved=saved,
                check=check,
                cart=cart,
                after=after,
                **response,
            )
            result["cases"].append(data)
            print(
                reverse,
                final,
                duration,
                mode,
                check[0] - start,
                check[1] - start,
                saved - start,
                response["record"]["sent"],
                (cart[1] - start if cart else None),
                len(response["screen"]["runs"]),
                flush=True,
            )
        result["orders"] = ask("orders")["count"]
        return result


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
