"""Laboratory-only cold and warm Store API batch comparison."""

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import gauge_screen as ref
from .fold import digest

lab = ref.lab
PLAN = lab.PLAN.with_name("stow-plan.ko.md")
OUT = lab.OUT.with_name("stow-store.json")
MODES = ("plain", "fresh", "ready", "joined", "pair", "classpair")
KEYS = list(lab.SKUS)
PHP = Path(__file__).with_suffix(".php")
PIN = "949d4cd075996847b89285251a665efc118d5684964892b5553474a5ed487f24"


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
    # The lab hides paid shipping above 20,000 KRW. Keep that policy on joined carts.
    marker = "gauge_check($rate->get_method_id()==='flat_rate'"
    require(shared.count(marker) == 1)
    shared = shared.replace(
        marker,
        """if ($rate->get_method_id()==='free_shipping') {
                gauge_check($package['contents_cost']>=20000 && gauge_won($rate->get_cost())===0);
                continue;
            }
            """
        + marker,
    )
    dest = "require " + json.dumps(str(PHP)) + ";"
    hook = "if (in_array($role,['stow_cart'" + mark + body.replace(src, shared + dest)
    with patch.object(lib, "HOOK", hook + lib.HOOK), ref.store(swap) as ask:
        yield ask


def read(ask, swap, scene, mode, keys=None):
    if mode == "classpair":
        require(keys is None)
        keys = KEYS[::2] + KEYS[1::2]
    return ask(
        "stow_cart",
        scene=scene,
        swap=swap,
        mode=mode,
        keys=KEYS if keys is None else keys,
    )


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            PLAN.with_name("stow-classes-plan.ko.md"),
            PHP,
            lab.SCRIPTS[1],
            ref.OUT,
        )
    }


def session(swap):
    with store(swap) as ask:
        result = {"swap": swap, "versions": ask("versions"), "cases": []}
        for i, scene in enumerate(["same", *lab.SCENES[1:][:: -1 if swap else 1]]):
            order = (MODES[i % 6 :] + MODES[: i % 6])[:: -1 if swap else 1]
            paths = {mode: read(ask, swap, scene, mode) for mode in order}
            result["cases"].append({"scene": scene, "paths": paths})
            print(
                swap,
                scene,
                *(sum(c["ns"] for c in paths[m]) // 1_000_000 for m in MODES),
                flush=True,
            )
        result["orders"] = ask("orders")["count"]
    return result


def check(data):
    require(data["sources"] == sources())
    for index, (shop, old) in enumerate(
        zip(data["shops"], ref.load()["shops"], strict=True)
    ):
        swap = shop["swap"]
        require(
            swap is bool(index)
            and shop["versions"] == old["versions"]
            and shop["orders"] == 0
        )
        gold = {c["scene"]: c["truth"] for c in old["cases"]}
        gold["same"] = {key: [301, 0, 10001 + i] for i, key in enumerate(KEYS)}
        require([c["scene"] for c in shop["cases"]] == ["same", *list(gold)[:-1]])
        for case in shop["cases"]:
            scene = case["scene"]
            require(set(case["paths"]) == set(MODES))
            for mode, rows in case["paths"].items():
                n = {"pair": 2, "classpair": 2, "joined": 4}.get(mode, 1)
                keys = KEYS[::2] + KEYS[1::2] if mode == "classpair" else KEYS
                require(len(rows) * n == len(keys))
                for i, r in enumerate(rows):
                    group = keys[i * n : i * n + n]
                    require(
                        r["units"] == {k: 9700 + int(k[1:]) for k in group}
                        and list(r["units"]) == group
                    )
                    require(
                        sum(r["units"].values()) + r["ship"] + r["fees"] == r["total"]
                    )
                    require(
                        r["ns"] > 0
                        and r["changes"] == 1 + n
                        and min(q[2] for q in r["calls"]) > 0
                    )
                    routes = [["cart", 200]] if mode != "ready" else []
                    routes += (
                        [["cart/update-customer", 200], ["cart/add-item", 201]]
                        if mode == "plain"
                        else [["batch", 207]]
                    )
                    require([q[:2] for q in r["calls"]] == routes)
                    require(r["rate"] == ("free_shipping" if n == 4 else "flat_rate"))
                    if n == 1:
                        require(
                            [r["ship"], r["fees"], r["total"]] == gold[scene][group[0]]
                        )
                    elif n == 4:
                        require(r["ship"] == 0)


def metrics(data):
    out = {}
    for mode in MODES:
        rows = [
            row
            for shop in data["shops"]
            for case in shop["cases"]
            for row in case["paths"][mode]
        ]
        out[mode] = {
            "carts": len(rows),
            "calls": sum(len(r["calls"]) for r in rows),
            "writes": sum(r["changes"] for r in rows),
            "bytes": sum(q[2] for r in rows for q in r["calls"]),
            "ns": sum(r["ns"] for r in rows),
        }
    return out


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    if p.parse_args().measure:
        data = {"sources": sources(), "shops": [session(s) for s in [False, True]]}
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
            print(digest(OUT))
    else:
        data = load()
    print(metrics(data))


if __name__ == "__main__":
    main()
