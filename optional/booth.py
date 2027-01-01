"""Compare server-side guest cart steps in disposable WooCommerce stores."""

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import gauge_store as lab
from .fold import clock, digest

PLAN = lab.PLAN.with_name("booth-plan.ko.md")
OUT = lab.OUT.with_name("booth.json")
PIN = "20d8b9b4154b80fe3a3c8eafa4d4d044568f3b810b137ba372e859447f8640c5"
KEYS = list(lab.SKUS)
REGIONS = ["04524", "63122"]
EXTRA = ["address", "exception", "read", "joint", "cancel"]
ORDER = lab.SCENES + EXTRA
MODES = ["full", "address", "read", "single"]


@contextmanager
def store(swap):
    fx = lab.fixture
    lib = fx.sparse.zone_store.fold_store.tray.bounds_store.lab
    _, mark, body = fx._hook().partition("],true))")
    src = "require " + json.dumps(str(Path(fx.__file__).with_suffix(".php"))) + ";"
    data = lab.SCRIPTS[1].read_text()
    shared = data[
        data.index("function gauge_check(") : data.index("function gauge_calc(")
    ]
    require(mark and body.count(src) == 1 and "function gauge_api(" in shared)
    dest = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    hook = "if (in_array($role,['booth_cart'" + mark + body.replace(src, shared + dest)
    with patch.object(lib, "HOOK", hook + lib.HOOK), lab.store(swap) as ask:
        yield ask


def sources():
    return {
        str(p.relative_to(lab.ROOT)): digest(p)
        for p in (PLAN, Path(__file__).with_suffix(".php"), lab.SCRIPTS[1], lab.OUT)
    }


def session(swap):
    with store(swap) as ask:
        cases = []
        shop = {"swap": swap, "cases": cases, "versions": ask("versions")}
        for t, scene in enumerate(ORDER[::-1] if swap else ORDER):
            modes = (MODES[t % 4 :] + MODES[: t % 4])[:: -1 if swap else 1]
            runs = {}
            for mode in modes:
                t0 = clock()
                data = ask("booth_cart", scene=scene, swap=swap, mode=mode, limit=48)
                data["wall"] = clock() - t0
                runs[mode] = data
            cases.append({"scene": scene, "runs": runs})
            print(
                swap, scene, [runs[m]["elapsed"] // 1000000 for m in MODES], flush=True
            )
        return shop


def expected(scene, mode, swap, region, i):
    if scene in lab.SCENES:
        return lab.expected(scene, "api", swap, region, i)
    a = mode in ("address", "full")
    r = mode in ("read", "full")
    ship = 301
    fee = int(
        a
        and (
            scene in ("address", "cancel")
            or scene == "exception"
            and i == (24 if swap else 23)
        )
    )
    if r:
        if scene == "read" and i % 4 == 3:
            ship -= 60
        if scene == "joint" and a and region == "63122":
            ship -= 45
        if scene == "cancel":
            ship -= 1
    return [ship, fee, 9700 + i + ship + fee]


def approved(scene):
    if scene in lab.SCENES:
        return "single"
    return {
        "read": "read",
        "address": "address",
        "exception": "address",
        "joint": "full",
        "cancel": "full",
    }[scene]


def check(data):
    require(data["sources"] == sources() and len(data["shops"]) == 2)
    gauge = lab.load()
    for pos, shop in enumerate(data["shops"]):
        swap = bool(pos)
        old = gauge["shops"][pos]
        require(shop["swap"] is swap and shop["versions"] == old["versions"])
        require([c["scene"] for c in shop["cases"]] == (ORDER[::-1] if swap else ORDER))
        for t, c in enumerate(shop["cases"]):
            scene = c["scene"]
            runs = c["runs"]
            require(
                list(runs) == (MODES[t % 4 :] + MODES[: t % 4])[:: -1 if swap else 1]
            )
            gold = runs["full"]["rows"]
            if scene in lab.SCENES:
                require(gold == old["cases"][scene]["api"]["rows"])
            require(gold == runs[approved(scene)]["rows"])
            for mode, run in runs.items():
                n = run["n"]
                require(
                    type(n) is int
                    and type(run["calls"]) is int
                    and n == 96
                    and run["calls"]
                    == n * {"single": 1, "full": 3, "read": 2, "address": 2}[mode]
                )
                require(
                    len(run["spans"]) == n
                    and all(type(x) is int and x > 0 for x in run["spans"])
                )
                require(
                    sum(run["spans"]) <= run["elapsed"] < (1 + run["wall"]) * 1000000
                )
                require(
                    all(
                        type(run[k]) is int and run[k] > 0
                        for k in ("elapsed", "wall", "bytes", "reads", "writes")
                    )
                )
                # One cart update for the empty session, one per added SKU,
                # plus one per supplied address and one initial GET, if present.
                reads = int(mode in ("full", "read"))
                updates = n * (1 + int(mode in ("full", "address")))
                require(
                    type(run["signals"]) is list
                    and all(type(x) is int for x in run["signals"])
                )
                require(run["signals"] == [n, updates + 1 + reads, n, updates + reads])
                require(list(run["rows"]) == REGIONS)
                for region, rows in run["rows"].items():
                    require(list(rows) == KEYS)
                    for i, k in enumerate(KEYS):
                        require(
                            type(rows[k]) is list
                            and all(type(x) is int for x in rows[k])
                        )
                        require(rows[k] == expected(scene, mode, swap, region, i))


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def totals(data, scenes=ORDER):
    result = {}
    for mode in [*MODES, "policy"]:
        tally = dict.fromkeys(
            (
                "n",
                "calls",
                "bytes",
                "reads",
                "writes",
                "elapsed",
                "wall",
                "different",
                "amount",
                "extra",
                "lost",
            ),
            0,
        )
        for shop in data["shops"]:
            for c in shop["cases"]:
                scene = c["scene"]
                if scene not in scenes:
                    continue
                runs = c["runs"]
                run = runs[approved(scene) if mode == "policy" else mode]
                for k in ("n", "calls", "bytes", "reads", "writes", "elapsed", "wall"):
                    tally[k] += run[k]
                for region, rows in run["rows"].items():
                    for sku, item in rows.items():
                        ref = runs["full"]["rows"][region][sku]
                        tally["different"] += int(ref != item)
                        tally["amount"] += int(ref[2] != item[2])
                        tally["extra"] += int(item[2] <= 10000 < ref[2])
                        tally["lost"] += int(ref[2] <= 10000 < item[2])
        result[mode] = tally
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = {"sources": sources(), "shops": [session(s) for s in (False, True)]}
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
            print(digest(OUT))
    else:
        data = load()
    for m, row in totals(data).items():
        print(m, row)


if __name__ == "__main__":
    main()
