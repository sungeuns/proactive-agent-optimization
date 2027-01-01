"""Actual isolated WooCommerce quotes and offline Chromium before a four-second expiry."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tools.sale_times import require, unique

from . import fold
from . import stow_store as store
from .fold import clock, digest

OUT = store.OUT.with_name("stow-screen.json")
PLAN = store.PLAN.with_name("stow-screen-plan.ko.md")
KEYS = store.KEYS
ROUTES = {"unit": "plain", "table": "plain", "fresh": "fresh", "ready": "ready"}
DURATION = 4000
PIN = "941309392ef2456772fa08f6c700062980202842006587822430e5778fdbd5e3"


def sources():
    return store.sources() | {
        p.name: digest(p)
        for p in (
            PLAN,
            Path(__file__).with_suffix(".cjs"),
            Path(store.__file__),
            Path(fold.__file__).with_suffix(".cjs"),
            PLAN.parents[1] / "tools/stow.cjs",
            PLAN.parents[1] / "tools/rebound_drop.cjs",
        )
    }


def amounts(raw):
    return {next(iter(r["units"])): r["total"] for r in raw}


def snapshot(raw):
    return dict(
        issuer="lab",
        zone="63122",
        currency="KRW",
        revision=1,
        **{"from": 100},
        until=200,
        kind="solo",
        quantity=1,
        items=[
            {
                "sku": k,
                "unit": u,
                "shipping": r["ship"],
                "fees": r["fees"],
                "total": r["total"],
                "stock": True,
            }
            for r in raw
            for k, u in r["units"].items()
        ],
    )


def session(swap):
    ref = store.ref.load()["shops"][int(swap)]
    with (
        store.store(swap) as ask,
        fold.observer(stow=True) as (browser, send, get),
        ThreadPoolExecutor(4) as pool,
    ):

        def unit(scene):
            return ask("gauge_view", scene=scene, swap=swap, items=[])

        html = unit("same")
        baseline = store.read(ask, swap, "same", "fresh")
        truth = store.read(ask, swap, "same", "plain")
        require(
            amounts(baseline)
            == amounts(truth)
            == {k: 10001 + i for i, k in enumerate(KEYS)}
        )
        send({"snapshot": snapshot(baseline), "html": html, "duration": DURATION})
        accepted = get()
        require(accepted["approved"]["watch"] == KEYS)
        shop = {
            "swap": swap,
            "versions": ask("versions"),
            "browser": browser,
            "html": html,
            "initial": {"seller": baseline, "check": truth, "accepted": accepted},
            "cases": [],
        }
        for tick, case in enumerate(ref["cases"], 1):
            scene = case["scene"]
            require(unit(scene) == html)
            send({"begin": tick})
            start = get()["start"]
            prices = {k: v[2] for k, v in case["truth"].items()}

            def cart(mode, skus, scene=scene, expected=prices):
                t = clock()
                rows = store.read(ask, swap, scene, mode, skus)
                e = clock()
                require(amounts(rows) == {k: expected[k] for k in skus})
                return [t, e, rows]

            seller = cart("fresh", KEYS)
            send(amounts(seller[2]))
            req = get()
            jobs = req["jobs"]
            pending = {
                pool.submit(cart, ROUTES[name], items): name
                for name, items in jobs.items()
            }
            checks = {}
            for done in as_completed(pending):
                label = pending[done]
                checks[label] = done.result()
                send({"name": label, "checks": amounts(checks[label][2])})
            result = get()
            shop["cases"].append(
                dict(
                    scene=scene,
                    start=start,
                    seller=seller,
                    request=req,
                    checks=checks,
                    **result,
                )
            )
            print(
                swap,
                scene,
                req["at"] - start,
                len(result["screen"]["runs"]),
                len(req["issued"]),
                flush=True,
            )
        shop["orders"] = ask("orders")["count"]
        return shop


def check(data):
    require(data["sources"] == sources())
    for j, (shop, ref) in enumerate(
        zip(data["shops"], store.ref.load()["shops"], strict=True)
    ):
        require(
            shop["swap"] is bool(j)
            and shop["orders"] == 0
            and shop["versions"] == ref["versions"]
        )
        require(shop["initial"]["accepted"]["approved"]["watch"] == KEYS)
        require(
            shop["initial"]["accepted"]["batches"]
            == [KEYS[i : i + 16] for i in range(0, 48, 16)]
        )
        used = set()
        for tick, (case, old) in enumerate(
            zip(shop["cases"], ref["cases"], strict=True)
        ):
            screen = case["screen"]
            start = case["start"]
            require(
                case["scene"] == old["scene"]
                and not screen["remaining"]
                and not screen["late"]
            )
            require(
                start
                <= case["seller"][0]
                < case["seller"][1]
                <= case["request"]["at"]
                < start + DURATION
            )
            prices = {k: v[2] for k, v in old["truth"].items()}
            require(amounts(case["seller"][2]) == prices)
            expected = {}
            for name in ROUTES:
                wanted = (
                    KEYS
                    if name == "unit" and not tick
                    else []
                    if name == "unit"
                    else [k for k, p in prices.items() if k not in used and p <= 10000]
                )
                if wanted:
                    expected[name] = wanted
            require(
                case["request"]["jobs"] == expected
                and set(case["checks"]) == set(expected)
            )
            good = {}
            for mode, asked in expected.items():
                a, b, r = case["checks"][mode]
                require(
                    case["request"]["at"] <= a < b
                    and amounts(r) == {k: prices[k] for k in asked}
                )
                good.update(
                    {
                        mode + "." + k: f"{prices[k]:,}원"
                        for k in asked
                        if prices[k] <= 10000
                    }
                )
            require(len(screen["runs"]) == len(good))
            require(
                {
                    k: v
                    for k, v, a, b, n in screen["runs"]
                    if 0 <= a <= b - 500 and b < DURATION
                }
                == good
            )
            used.update(expected.get("fresh", []))
        require(len(used) == len(KEYS))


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
    print(
        {
            m: sum(
                k.startswith(m + ".")
                for s in data["shops"]
                for c in s["cases"]
                for k, *_ in c["screen"]["runs"]
            )
            for m in ROUTES
        }
    )


if __name__ == "__main__":
    main()
