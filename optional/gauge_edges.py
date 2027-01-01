"""Compare three cutoffs against actual scoped Store API quotes."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tools.sale_times import require, unique

from . import fold
from . import gauge_screen as previous
from . import gauge_store as lab
from .fold import clock, digest

PLAN = lab.PLAN.with_name("gauge-edges-plan.ko.md")
OUT = lab.OUT.with_name("gauge-edges.json")
PIN = "b1ca749453a1aa25b60aba7bd429d38d12b64002385d2d8cfb6ac14ad191b887"
CAPS = [9999, 10000, 10001]
MODES = ["rounded", "paired", "bands"]
ARMS = [m + str(b) for b in CAPS for m in MODES]
DURATION = 2400


def session(swap, *, fit=False):
    cases = previous.load()["shops"][int(swap)]["cases"]
    with (
        previous.store(swap) as ask,
        fold.observer(edges=not fit, gauge_fit=fit) as (browser, send, get),
        ThreadPoolExecutor(9) as pool,
    ):
        send(
            {
                "keys": list(lab.SKUS),
                "duration": DURATION,
                "store": "two" if swap else "one",
            }
        )
        require(get() == {"registered": 429})
        result = {
            "swap": swap,
            "browser": browser,
            "versions": ask("versions"),
            "cases": [],
        }
        for turn, original in enumerate(cases):
            scene = original["scene"]
            truth = ask("gauge_buy", scene=scene, swap=swap, items=list(lab.SKUS))
            require(truth == original["truth"])
            send(truth)
            req = get()
            require(list(req["want"]) == ARMS)
            tasks = {}
            checked = {}

            def buyer(keys, scene=scene):
                t = clock()
                rows = ask("gauge_buy", scene=scene, swap=swap, items=keys)
                return [t, clock(), rows]

            order = (ARMS[turn % 9 :] + ARMS[: turn % 9])[:: (-1 if swap else 1)]
            for k in order:
                keys = req["want"][k]
                require(keys == sorted(set(keys)) and set(keys) <= set(lab.SKUS))
                if keys:
                    tasks[pool.submit(buyer, keys)] = k
            for job in as_completed(tasks):
                key = tasks[job]
                _start, _end, body = checked[key] = job.result()
                require(
                    list(body) == req["want"][key]
                    and all(v == truth[s] for s, v in body.items())
                )
                send({"key": key, "body": body})
            send({"done": True})
            reply = get()
            record = {
                "scene": scene,
                "truth": truth,
                "requests": req,
                "checked": checked,
                "response": reply,
            }
            result["cases"].append(record)
            print(
                swap,
                scene,
                len(reply["screen"]["runs"]),
                [len(req["want"][k]) for k in ARMS],
                reply["screen"]["late"],
                flush=True,
            )
        result["orders"] = ask("orders")["count"]
        require(result["orders"] == 0)
        return result


def sources():
    return {
        f.name: digest(f)
        for f in (
            PLAN,
            previous.OUT,
            Path(__file__).with_suffix(".cjs"),
            lab.ROOT / "tools/gauge_caps.cjs",
            lab.ROOT / "tools/rung.js",
            lab.ROOT / "tools/stamp.js",
        )
    }


def check(data):
    require(
        data["sources"] == sources()
        and [s["swap"] for s in data["shops"]] == [False, True]
    )
    for shop, ref in zip(data["shops"], previous.load()["shops"], strict=True):
        require(shop["orders"] == 0 and shop["versions"] == ref["versions"])
        taken = set()
        for c, orig in zip(shop["cases"], ref["cases"], strict=True):
            require(c["scene"] == orig["scene"] and c["truth"] == orig["truth"])
            req = c["requests"]
            expected = {}
            for b in CAPS:
                for name in MODES:
                    a = name + str(b)
                    expected[a] = []
                    for i, (sku, (_, _, v)) in enumerate(c["truth"].items()):
                        limit = ((v + 499) // 500) * 500
                        if name == "paired":
                            limit = min(limit, ((v + 500) // 500) * 500 - 1)
                        if name == "bands":
                            limit = v
                        if limit <= b < 10001 + i and (a, sku) not in taken:
                            expected[a].append(sku)
                            taken.add((a, sku))
            require(req["want"] == expected)
            require(set(c["checked"]) == {k for k, v in expected.items() if v})
            for a, (start, end, rows) in c["checked"].items():
                require(
                    req["at"] <= req["start"] <= start <= end
                    and list(rows) == expected[a]
                    and all(v == c["truth"][sku] for sku, v in rows.items())
                )
            screen = c["response"]["screen"]
            require(not screen["late"] and not screen["remaining"])
            seen = set()
            for slot, amount, t, e, n in screen["runs"]:
                a, sku = slot.split(".")
                require(slot not in seen and sku in expected[a])
                require(
                    amount == f"{c['truth'][sku][2]:,}원"
                    and 0 <= t <= e < DURATION
                    and n > 0
                )
                seen.add(slot)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    if p.parse_args().measure:
        data = {"sources": sources(), "shops": [session(x) for x in (False, True)]}
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        print(digest(OUT))
    else:
        print(sum(len(s["cases"]) for s in load()["shops"]), "price boundary trials")


if __name__ == "__main__":
    main()
