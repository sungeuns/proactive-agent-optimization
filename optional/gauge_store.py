"""Merchant-side shadow checks in disposable stores, without real users."""

import argparse
import json
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import switch_store as fixture
from .fold import digest

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/gauge-plan.ko.md"
OUT = ROOT / "results/measured/gauge-store.json"
SCRIPTS = [PLAN, Path(__file__).with_suffix(".php")]
PIN = "2299a634f15ef04fca6e78a3faa15739f2f5f02040c2c499d982ea965de582fc"
SCENES = [
    "same",
    "plus",
    "minus",
    "zone",
    "class",
    "single",
    "patch",
    "across",
    "blend",
    "pack",
    "added",
    "route",
    "routeDrop",
]
METHODS = ["rates", "total", "add", "api"]
CODES = ["04524", "63122"]
SKUS = fixture.SKUS[:48]


@contextmanager
def store(swap):
    lab = fixture.sparse.zone_store.fold_store.tray.bounds_store.lab
    _, marker, body = fixture._hook().partition("],true))")
    source = (
        "require " + json.dumps(str(Path(fixture.__file__).with_suffix(".php"))) + ";"
    )
    require(marker and body.count(source) == 1)
    target = "require " + json.dumps(str(SCRIPTS[1])) + ";"
    hook = "if (in_array($role,['gauge'" + marker + body.replace(source, target)
    with patch.object(lab, "HOOK", hook + lab.HOOK), fixture.store() as (ask, _, _, _):
        require(ask("switch_fees", normal=301, special=301) == [301, 301])
        require(
            ask("switch_set", indices=list(range(int(swap), 48, 2))) == {"saved": 24}
        )
        yield ask


def run(ask, swap, scene, how):
    start = time.perf_counter_ns()
    result = ask("gauge", scene=scene, swap=swap, how=how)
    result["wall"] = time.perf_counter_ns() - start
    return result


def order(swap):
    calls = []
    for i, scene in enumerate(SCENES):
        for j in range(4):
            calls.append((scene, METHODS[(i + j) % 4]))
    return calls[::-1] if swap else calls


def session(swap):
    with store(swap) as ask:
        shop = {"versions": ask("versions"), "swap": swap, "cases": {}}
        for scene, how in order(swap):
            c = run(ask, swap, scene, how)
            check_run(c, scene, how, swap)
            shop["cases"].setdefault(scene, {})[how] = c
            print(
                swap,
                scene,
                how,
                c["elapsed"] // 1000000,
                c["wall"] // 1000000,
                c["writes"],
                flush=True,
            )
        shop["orders"] = ask("orders")["count"]
        require(shop["orders"] == 0)
    return shop


def expected(scene, how, swap, code, i):
    member = i % 2 == int(swap)
    remote = code == "63122"
    api = how == "api"
    cost = 301 + {
        "plus": 1,
        "minus": -1,
        "zone": -30 if remote else 0,
        "class": -38 if member else 0,
        "single": -35 if remote and i == (24 if swap else 23) else 0,
        "patch": (-42 if remote else 1) if i % 5 == 2 else 0,
        "across": -60,
        "blend": -25,
        "routeDrop": -60 if api and i % 4 == 3 else 0,
    }.get(scene, 0)
    fee = (
        0
        if how == "rates"
        else {
            "pack": int(i % 3 == 1),
            "blend": 5,
            "added": int(how in ("api", "add") and i % 4 == 1),
            "route": int(api and i % 4 == 3),
        }.get(scene, 0)
    )
    return [cost, fee, 9700 + i + cost + fee]


def check_run(c, scene, how, swap):
    require(list(c["rows"]) == CODES)
    for code in CODES:
        require(
            c["rows"][code]
            == {sku: expected(scene, how, swap, code, i) for i, sku in enumerate(SKUS)},
            f"{scene} {how} {code} price mismatch",
        )
    require(
        c["wall"] >= c["elapsed"] >= sum(c["spans"])
        and len(c["spans"]) == 96
        and min(c["spans"]) > 0
    )
    require(c["counts"][0] == c["n"] == (96 if how in ("api", "add") else 0))
    require(c["counts"][2] == 96 and c["reads"] > 0)


def hashes():
    return {p.name: digest(p) for p in SCRIPTS}


def check(data):
    require(data["sources"] == hashes())
    require([s["swap"] for s in data["shops"]] == [False, True])
    for shop in data["shops"]:
        require(shop["orders"] == 0 and shop["versions"]["woocommerce"] == "11.4.1")
        require(
            [(s, h) for s, methods in shop["cases"].items() for h in methods]
            == order(shop["swap"])
        )
        for name, methods in shop["cases"].items():
            for method, c in methods.items():
                check_run(c, name, method, shop["swap"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    if p.parse_args().measure:
        data = {"sources": hashes(), "shops": [session(s) for s in (False, True)]}
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
        else:
            print("Retained the original measurement")
        print(digest(OUT))
    else:
        print(
            sum(len(order(s["swap"])) for s in load()["shops"]),
            "isolated WooCommerce passes",
        )


if __name__ == "__main__":
    main()
