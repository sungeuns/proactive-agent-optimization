"""Fresh one-cart control and recovery over loopback in private WooCommerce stores."""

import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import fold, standby
from . import rung_store as fixture
from . import stamp_screen as host
from .fold import clock, digest
from .standby_base import shared_pool

PLAN = fixture.PLAN.with_name("still-plan.ko.md")
OUT = fixture.OUT.with_name("still-screen.json")
PIN = "494f148d59248323125ea88f39eb22075942e4d8927d9686f07c4414bfde0b48"
STEPS = {
    "repeat": ["sale"],
    "outside": ["outside"],
    "zone": ["zone"],
    "oneWon": ["oneWon"],
    "over": ["over"],
    "price": ["price"],
    "sold": ["sold"],
    "restored": ["sold", "sale"],
    "feeBack": ["oneWon", "sale"],
    "revoke": ["outside", "price"],
    "gap": ["sold", "sale"],
    "expired": ["sale"],
}


def config(key, mapping):
    values = fixture.config(2, mapping)

    def price(role, won):
        values["prices"][fixture.lab.SKUS.index(mapping[role])] = won

    price("late", 9700)
    if key == "start":
        values["prices"] = [9999] * 8
    if key == "outside":
        price("deep", 9698)
    if key == "zone":
        values["base"] = 299
    if key == "oneWon":
        values["special"] = 300
    if key == "over":
        values["special"] = 301
    if key == "price":
        price("price", 9698)
    if key == "sold":
        values["missing"] = fixture.lab.SKUS.index(mapping["restock"])
    return values


def rows(sample):
    first, _, snap = sample
    normal, member, limit = snap["zones"]["63122"]
    return {
        "at": first,
        "rows": [
            [k, None, None]
            if p is None
            else [k, int(p), 0 if int(p) >= limit else member if marked else normal]
            for k, p, _, marked in snap["items"]
        ],
    }


def designs(swap, short, solo=False):
    cases = []
    for i, name in enumerate(STEPS):
        if solo:
            paths = ["item", "pool", "inline", "repair"]
            cases.extend((name, paths[(i + k) % 4]) for k in range(4))
            continue
        modes = ["pool", "inline"] if short else ["pool"]
        cases.extend((name, m) for m in (modes[::-1] if i % 2 else modes))
    return cases[::-1] if swap else cases


def session(swap, *, short=False, solo=False):
    mapping = fixture.roles(swap)
    interests = [mapping[k] for k in ("gain", "price", "late", "restock")]
    node = shutil.which("node")
    with (
        host.store(fixture) as (ask, ids, rt),
        shared_pool(rt) as cart,
        fold.observer(still=True) as (browser, send, get),
        ThreadPoolExecutor(4) as pool,
        ThreadPoolExecutor(1) as single,
        TemporaryDirectory(dir=PLAN.parents[1], prefix=".still-") as dst,
    ):
        shop = {
            "swap": swap,
            "browser": browser,
            "versions": ask("versions"),
            "startup": cart.startup,
            "interests": interests,
            "cases": [],
        }

        cmd = standby.script(rt["root"]) if short else None
        revision = 0

        def issue(key):
            nonlocal revision
            revision += 1
            return standby.writer(
                rt, cmd, mapping, f"e{revision}", settings=config(key, mapping)
            )

        def sample(key):
            if short:
                with issue(key) as (meta, _):
                    return meta["sample"]
            require(ask("rung_edit", **config(key, mapping)) == {"applied": True})
            return fixture.lab.sample(node, ids, rt)

        def confirm(sku, reader):
            start = clock()
            answer = reader(sku)
            stop = clock()
            require(
                not answer["rejected"]
                and len(answer["rows"]) == 1
                and answer["rows"][0][0] == sku
            )
            row = [sku, *map(int, answer["rows"][0][1:])]
            send({"sku": sku, "row": row, "checked": stop})
            return [start, stop, row]

        def collect(reader, workers):
            jobs = {}
            while True:
                msg = get()
                if msg == {"done": True}:
                    break
                sku = msg["sku"]
                require(msg == {"sku": sku} and sku in interests and sku not in jobs)
                jobs[sku] = workers.submit(confirm, sku, reader)
            return {sku: j.result() for sku, j in jobs.items()}, get()

        for i, (scenario, mode) in enumerate(designs(swap, short, solo)):
            initial = sample("start")
            send(
                {
                    "items": interests,
                    "name": scenario,
                    "short": short,
                    "solo": mode if solo else None,
                    "initial": rows(initial),
                    "file": str(Path(dst) / f"case-{i}.sqlite"),
                }
            )
            disconnected = get()["disconnected"]
            early = sample("sale")
            send(rows(early))
            carts, first = collect(cart, pool)
            with ExitStack() as stack:
                later = [sample(key) for key in STEPS[scenario][:-1]]
                last_key = STEPS[scenario][-1]
                reader, workers = cart, pool
                if short:
                    meta, inline = stack.enter_context(issue(last_key))
                    later.append(meta["sample"])
                    if mode == "inline":
                        reader, workers = inline, single
                else:
                    later.append(sample(last_key))
                oracle = ask("patrol_cart", postcode="63122")
                send(
                    {"changes": [rows(s) for s in later], "complete": scenario != "gap"}
                )
                fresh, last = collect(reader, workers)
            c = {
                "name": scenario,
                "samples": [initial, early, *later],
                "offline": disconnected,
                "early": carts,
                "stored": first,
                "oracle": oracle,
                "fresh": fresh,
                **last,
            }
            if short:
                c.update(
                    mode=mode, writer={k: v for k, v in meta.items() if k != "sample"}
                )
            shop["cases"].append(c)
            print(swap, scenario, len(carts), len(fresh), last["counts"], flush=True)
        shop["orders"] = ask("orders")["count"]
        return shop


def check(data, *, short=False, plan=PLAN):
    require(data["plan"] == digest(plan))
    require([s["swap"] for s in data["stores"]] == [False, True])
    for shop in data["stores"]:
        require(shop["orders"] == 0)
        expect = [name for name in STEPS for _ in range(2 if short else 1)]
        require(
            [c["name"] for c in shop["cases"]]
            == (expect[::-1] if shop["swap"] else expect)
        )
        for c in shop["cases"]:
            require(len(c["early"]) == 4 and c["stored"]["saved"] == 16)
            require(c["samples"][0][1] <= c["offline"] <= c["samples"][1][0])
            require(
                max(v[1] for v in c["early"].values())
                <= c["stored"]["at"]
                <= c["samples"][2][0]
            )
            require(
                c["samples"][-1][1] <= c["start"]
                and c["duration"] == (700 if short else 1200)
            )
            require(
                c["replay"] == 0
                and not c["screen"]["late"]
                and not c["screen"]["remaining"]
            )
            require(c["status"]["item"] == c["status"]["json"])
            actual = {r[0]: r[2] for r in c["oracle"]["rows"]}
            seen = set()
            for slot, cash, a, b, n in c["screen"]["runs"]:
                method, sku = slot.split(".")
                require(slot not in seen and 0 <= a <= b < c["duration"] and n > 0)
                seen.add(slot)
                require(
                    c["status"][method][sku] == "ready"
                    and actual[sku] is not None
                    and int(actual[sku]) <= 10000
                    and cash == f"{int(actual[sku]):,}원"
                )
    return sum(len(s["cases"]) for s in data["stores"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if not parser.parse_args().measure:
        print(check(load()), "reconnect trials")
        return
    data = {"plan": digest(PLAN), "stores": [session(s) for s in (False, True)]}
    check(data)
    if OUT.exists():
        print("Repeat complete, retained original data")
        return
    with OUT.open("x") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(digest(OUT))


if __name__ == "__main__":
    main()
