"""Deadline delivery after a merchant edits a shipping class or a rate in one request."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import product

from tools.sale_times import Invalid, require, unique

from . import fold, switch
from . import switch_store as z
from . import switch_update as u
from .fold import clock, digest

PLAN = switch.PLAN.with_name("switch-update-plan.ko.md")
OUT = switch.OUT.with_name("switch-inline.json")
PIN = "830cd6a41374c97f8cf4811fc67c8a5691d9c639cb207d0e01c3c84caf82cccf"
CASES = {
    "move": ("move", 1100),
    "rate": ("rate", 1100),
    "urgentMove": ("move", 800),
    "urgentRate": ("rate", 800),
    "other": ("other", 1100),
    "valid": ("none", 1100),
}
METHODS = ["last", "signal", "html", "json"]
PATHS = list(product(CASES, ["full", "terms"]))


def change(ask, send, role, mode, target):
    time.sleep(max(0, (target - clock()) / 1000))
    start = clock()
    read = u.change(ask, role, mode)
    returned = clock()
    send({"change": read["data"], "readAt": start, "terms": mode == "terms"})
    return {"start": start, "returned": returned, **read}


def quote(ask, at):
    time.sleep(max(0, (at - clock()) / 1000))
    start = clock()
    try:
        row = z.quote(ask, ["X38"], "63122")[0]
    except Invalid:
        row = None
    return [start, clock(), row]


def session(reverse):
    with (
        u.store() as (ask, export, _, _),
        fold.observer(switch=True) as (browser, send, get),
        ThreadPoolExecutor(8) as pool,
    ):
        shop = {
            "versions": ask("versions"),
            "browser": browser,
            "reverse": reverse,
            "cases": [],
        }
        require(ask("orders")["count"] == 0)
        for name, mode in reversed(PATHS) if reverse else PATHS:
            role, remaining = CASES[name]
            z.fees(ask, 301, 301 if role == "rate" else 0)
            z.set_classes(ask, [38] if role in ("rate", "none") else [37])
            registered = clock()
            end = (registered // 1000 + 8) * 1000
            at = end - 4000
            require(z.schedule(ask, end) == 9738)
            start = clock()
            initial = export()
            ready = clock()
            before = quote(ask, 0)
            require(before[2] and clock() + 400 < at)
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
            edit = pool.submit(change, ask, send, role, mode, end - remaining)
            witness = pool.submit(quote, ask, end - remaining + 350)
            jobs = {}

            def reply(k, deadline):
                result = quote(ask, 0)
                begin, finish, row = result
                require(row or finish >= deadline)
                send({"key": k, "row": row or ["X38", None, None, None]})
                return [begin, finish, row]

            while True:
                msg = get()
                if msg == {"done": True}:
                    break
                k = msg["key"]
                require(
                    k in METHODS
                    and k not in jobs
                    and msg == {"key": k, "postcode": "63122", "item": "X38"}
                )
                jobs[k] = pool.submit(reply, k, end)
            fresh = edit.result()
            final = witness.result()
            carts = {k: j.result() for k, j in jobs.items()}
            send({"end": True})
            results = get()
            after = z.finish(ask, end)
            require(after == 11000)
            shop["cases"].append(
                dict(
                    name=name,
                    mode=mode,
                    registered=registered,
                    start=start,
                    ready=ready,
                    initial=initial,
                    before=before,
                    at=at,
                    end=end,
                    fresh=fresh,
                    final=final,
                    carts=carts,
                    after=after,
                    **results,
                )
            )
            print(
                reverse,
                name,
                mode,
                "inner",
                fresh["readMs"],
                "returned",
                end - fresh["returned"],
                "witness",
                final[-1],
                "visible",
                [
                    (s["key"], r[3] - r[2])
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
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(data["plan"] == digest(PLAN))
    require([s["reverse"] for s in data["stores"]] == [False, True])
    for shop in data["stores"]:
        require(shop["orders"] == 0)
        require(
            [(c["name"], c["mode"]) for c in shop["cases"]]
            == (PATHS[::-1] if shop["reverse"] else PATHS)
        )
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", action="store_true")
    args = p.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        with OUT.open("x") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    else:
        load()
    print(digest(OUT))


if __name__ == "__main__":
    main()
