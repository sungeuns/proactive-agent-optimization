"""Restart a local committed receiver now or at the next price revision."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tools.sale_times import require, unique

from . import fold
from . import gauge_screen as ref
from .fold import clock, digest

OUT = ref.OUT.with_name("rebound.json")
PLAN = ref.PLAN.with_name("rebound-plan.ko.md")
PIN = "a7f9306b3f7e08eef20d0556729e2f2038409caa958e0bb84fb3af5c33b9652b"
KEYS = list(ref.lab.SKUS)
ROUTES = ("low", "two", "html", "pull", "all", "fast")
STOPS = ({"A": 3, "B": 7}, {"A": 6, "B": 1})
WINDOW = 4000


def session(swap, preview=False):
    base = ref.load()["shops"][int(swap)]
    stops = STOPS[int(swap)] if not preview else {"A": 1, "B": 2}
    with (
        ref.store(swap) as ask,
        fold.observer(rebound=True) as (browser, send, get),
        ThreadPoolExecutor(12) as pool,
    ):
        send({"keys": KEYS, "stops": stops})
        require(get() == {"count": 576})
        shop = {
            "swap": swap,
            "versions": ask("versions"),
            "browser": browser,
            "stops": stops,
            "cases": [],
        }
        for turn, old in enumerate(base["cases"], 1):
            scene = old["scene"]
            send({"begin": turn})
            start = get()["start"]

            def buyer(items, scene=scene):
                t = clock()
                v = ask("gauge_buy", scene=scene, swap=swap, items=items)
                return [t, clock(), v]

            seller = buyer(KEYS)
            require(seller[2] == old["truth"])
            send(seller[2])
            request = get()
            jobs = request["jobs"]
            names = list(jobs)
            if names:
                pos = turn % len(names)
                names = (names[pos:] + names[:pos])[:: -1 if swap else 1]
            tasks = {}
            for name in names:
                items = jobs[name]
                require(
                    name[0] in stops
                    and name[1:] in ROUTES
                    and items
                    and items == sorted(set(items))
                    and set(items) <= set(KEYS)
                )
                tasks[pool.submit(buyer, items)] = name
            checks = {}
            for done in as_completed(tasks):
                name = tasks[done]
                rows = checks[name] = done.result()
                require(
                    list(rows[2]) == jobs[name]
                    and all(old["truth"][k] == v for k, v in rows[2].items())
                )
                send({"name": name, "rows": rows[2]})
            send({"done": True})
            result = get()
            shop["cases"].append(
                {
                    "scene": scene,
                    "start": start,
                    "seller": seller,
                    "request": request,
                    "checks": checks,
                    **result,
                }
            )
            print(
                swap,
                turn,
                scene,
                request["ready"] - start,
                len(checks),
                sum(map(len, jobs.values())),
                len(result["screen"]["runs"]),
                result["screen"]["late"],
                flush=True,
            )
            if preview and turn == 3:
                break
        shop["orders"] = ask("orders")["count"]
        require(shop["orders"] == 0)
        return shop


def sources():
    return {
        p.name: digest(p)
        for p in [
            PLAN,
            ref.OUT,
            ref.lab.SCRIPTS[1],
            Path(ref.__file__).with_suffix(".php"),
            Path(__file__).with_suffix(".cjs"),
            Path(__file__).with_name("rebound_sink.cjs"),
            Path(fold.__file__).with_suffix(".cjs"),
            ref.lab.ROOT / "tools/rebound.cjs",
        ]
    }


def check(data):
    require(data["sources"] == sources())
    for j, (shop, base) in enumerate(
        zip(data["shops"], ref.load()["shops"], strict=True)
    ):
        require(
            shop["versions"] == base["versions"]
            and shop["swap"] is bool(j)
            and shop["orders"] == 0
            and shop["stops"] == STOPS[j]
        )
        grants = set()
        past = {k: [] for k in KEYS}
        for turn, (case, old) in enumerate(
            zip(shop["cases"], base["cases"], strict=True), 1
        ):
            t = case["start"]
            a, b, rows = case["seller"]
            req = case["request"]
            require(t <= a <= b <= req["at"] <= req["ready"] < t + WINDOW)
            require(rows == old["truth"] and case["scene"] == old["scene"])
            targets = {}
            for k, (_, _, total) in rows.items():
                rank = sum(p <= total for p in past[k]) + 1
                past[k].append(total)
                if total > 10000:
                    continue
                for copy, stop in STOPS[j].items():
                    for way in ROUTES:
                        if stop == turn and way != "fast":
                            continue
                        hit = (
                            rank == 1
                            or way == "all"
                            or (way in ("two", "html") and rank == 2)
                            or (way == "pull" and turn == stop + 1)
                        )
                        name = copy + way
                        if hit and (name, k) not in grants:
                            targets.setdefault(name, []).append(k)
                            grants.add((name, k))
            require(req["jobs"] == targets and set(targets) == set(case["checks"]))
            for name, (u, v, body) in case["checks"].items():
                require(
                    req["ready"] <= u <= v < t + WINDOW
                    and list(body) == targets[name]
                    and all(rows[k] == y for k, y in body.items())
                )
            f = case["screen"]
            require(not f["late"] and not f["remaining"])
            seen = set()
            for label, amount, left, right, n in f["runs"]:
                name, k = label.split(".")
                require(
                    label not in seen
                    and k in targets[name]
                    and amount == f"{rows[k][2]:,}원"
                )
                require(0 <= left <= right < WINDOW and n > 0)
                seen.add(label)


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
        hits = Counter(
            label.split(".")[0][1:]
            for s in load()["shops"]
            for c in s["cases"]
            for label, _, a, b, _ in c["screen"]["runs"]
            if b - a >= 500
        )
        print(dict(hits))


if __name__ == "__main__":
    main()
