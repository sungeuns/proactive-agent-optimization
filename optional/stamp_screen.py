"""Observe real cart checks in re-opened Node agents and a local Chromium frame log."""

import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import fold
from . import stamp_store as ss
from .fold import clock, digest

OUT = fold.OUT.with_name("stamp-screen.json")
PLAN = fold.PLAN.with_name("stamp-screen-plan.ko.md")
MAIN = PLAN.with_name("stamp-plan.ko.md")
PIN = "13a3b5d1268a511521302a9adbb4c237273229ba9e200451365f686bb4b71a47"
METHODS = ["price", "change", "bit", "gap", "item", "stamp", "json", "full"]


@contextmanager
def store(fixture=ss):
    shop = ss.lab.shop
    lab = shop.sparse.zone_store.fold_store.tray.bounds_store.lab
    _, marker, body = shop._hook().partition("],true))")
    src = "require " + json.dumps(str(Path(shop.__file__).with_suffix(".php"))) + ";"
    text = Path(ss.lab.__file__).with_suffix(".php").read_text()
    functions = text[
        text.index("function patrol_refusal(") : text.index(
            "if ($role === 'patrol_edit') {"
        )
    ]
    route = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    require(body.count(src) == 1 and marker)
    hook = (
        "if (in_array($role,['stamp_one'"
        + marker
        + body.replace(src, functions + "\n" + route)
    )
    with patch.object(lab, "HOOK", hook + lab.HOOK), fixture.store() as state:
        yield state


def session(swapped, fixture=ss, designs=None, methods=METHODS, hold=False):
    rung = designs is not None
    with (
        store(fixture) as (ask, ids, runtime),
        fold.observer(stamp=True) as (browser, send, get),
        ThreadPoolExecutor(len(methods)) as pool,
    ):
        node = shutil.which("node")
        result = {
            "swapped": swapped,
            "versions": ask("versions"),
            "browser": browser,
            "cases": [],
        }
        mapping = fixture.roles(swapped)
        trials = designs if rung else [("gain", "gain", 10000), ("paid", "paid", 10000)]
        for role, key, budget in reversed(trials) if swapped else trials:
            item = mapping[key]
            order = [2, 1, 0] if role == "early" else [0, 1, 2]
            samples = []

            def sample(i, samples=samples, order=order):
                require(
                    ask(
                        "rung_edit" if rung else "stamp_edit",
                        **fixture.config(order[i], mapping),
                    )
                    == {"applied": True}
                )
                reading = ss.lab.sample(node, ids, runtime)
                samples.append(reading)
                return reading

            def receive(item=item):
                jobs = {}

                def quote(k):
                    start = clock()
                    cart = ask("stamp_one", sku=item)
                    stop = clock()
                    require(not cart["rejected"] and len(cart["rows"]) == 1)
                    sku, *money = cart["rows"][0]
                    require(sku == item)
                    row = [sku, *map(int, money)]
                    send({"key": k, "value": {"at": stop, "row": row}})
                    return [start, stop, row]

                while True:
                    m = get()
                    if m == {"done": True}:
                        break
                    k = m["key"]
                    require(
                        m == {"key": k, "item": item} and k in methods and k not in jobs
                    )
                    jobs[k] = pool.submit(quote, k)
                carts = {k: j.result() for k, j in jobs.items()}
                send({"end": True})
                return carts

            initial = sample(0)
            end = clock() + 10000
            info = {"item": item, "reverse": swapped, "until": end, "sample": initial}
            if rung:
                info["budget"] = budget
                info["rung"] = True
                info["hold"] = hold
            send(info)
            first = receive()
            advanced = clock()
            send([sample(1), sample(2)])
            second = receive()
            require(receive() == {})
            data = get()
            result["cases"].append(
                {
                    "role": role,
                    **({"advanced": advanced} if hold else {}),
                    **({"budget": budget} if rung else {}),
                    "item": item,
                    "until": end,
                    "samples": samples,
                    "carts": [first, second],
                    **data,
                }
            )
            print(
                swapped,
                role,
                len(first),
                len(second),
                [
                    s["runs"][0][3] - s["runs"][0][2] if s["runs"] else 0
                    for s in data["screens"]
                ],
                flush=True,
            )
        result["orders"] = ask("orders")["count"]
        return result


def check(data):
    require(data["plan"] == digest(PLAN) and data["main"] == digest(MAIN))
    require([s["swapped"] for s in data["stores"]] == [False, True])
    for s in data["stores"]:
        require(
            s["orders"] == 0
            and sorted(c["role"] for c in s["cases"]) == ["gain", "paid"]
        )
        for c in s["cases"]:
            require(
                sorted(c["methods"]) == sorted(METHODS)
                and len(c["screens"]) == len(METHODS)
            )
            require(c["until"] - c["start"] == 2500 and len(c["samples"]) == 3)
            require(len(c["carts"]) == 2)
            for step in ("first", "recovered", "replay"):
                require(len(c[step]["devices"]) == len(METHODS))
            for d in c["replay"]["devices"]:
                require(not d["events"] and not d["writes"])
    return sum(len(s["cases"]) for s in data["stores"]) * len(METHODS)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = {
            "plan": digest(PLAN),
            "main": digest(MAIN),
            "stores": [session(False), session(True)],
        }
        check(data)
        with OUT.open("x") as file:
            json.dump(data, file, separators=(",", ":"), ensure_ascii=False)
        print(digest(OUT))
    else:
        print("Stamp", check(load()), "screen traces")


if __name__ == "__main__":
    main()
