"""Deliver five variants to a real local shopper screen with fixed deadlines."""

import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import fold
from . import rung_store as fixture
from . import stamp_screen as host
from .fold import clock, digest

PLAN = fixture.PLAN.with_name("dispatch-screen-plan.ko.md")
OUT = fixture.OUT.with_name("dispatch-screen.json")
PIN = "1c8c2295a1063ee25e6f082339240c972eef424eeb45bc6687e303f604f417af"
MODES = ("unit", "html", "direct", "chunk", "shared")
CASES = ((8, 8, 1500), (2000, 512, 1000), (2000, 512, 3000))


def session(swap, designs=None, *, log=False):
    node = shutil.which("node")
    mapping = fixture.roles(swap)
    order = [mapping[k] for k in ("gain", "price", "late", "restock")]
    trials = [(m, w, n, t) for w, n, t in CASES for m in MODES]
    if designs is not None:
        trials = list(designs)
    if swap:
        order.reverse()
        trials.reverse()
    root = Path(__file__).resolve().parents[1]
    with (
        host.store(fixture) as (ask, ids, runtime),
        fold.observer(dispatch=True) as (browser, send, get),
        ThreadPoolExecutor(4) as pool,
        TemporaryDirectory(dir=root, prefix=".dispatch-") as tmp,
    ):
        s = {
            "swap": swap,
            "browser": browser,
            "versions": ask("versions"),
            "order": order,
            "cases": [],
            "before": [],
        }
        for step in range(3):
            require(
                ask("rung_edit", **fixture.config(step, mapping)) == {"applied": True}
            )
            s["before"].append(fixture.lab.sample(node, ids, runtime))

        def quote(item):
            a = clock()
            cart = ask("stamp_one", sku=item)
            b = clock()
            require(not cart["rejected"] and len(cart["rows"]) == 1)
            sku, *cash = cart["rows"][0]
            require(sku == item)
            row = [sku, *map(int, cash)]
            send({"item": item, "row": row, "at": b})
            return [a, b, row]

        for index, (m, w, n, t, *extra) in enumerate(trials):
            snapshot = fixture.lab.sample(node, ids, runtime)
            require(snapshot[2] == s["before"][-1][2])
            case = {"mode": m, "width": w, "n": n, "duration": t}
            if extra:
                case["dense"] = extra[0]
            send(
                {
                    **case,
                    "order": order,
                    "log": log,
                    "samples": [*s["before"], snapshot],
                    "file": str(Path(tmp) / f"case-{index}.sqlite"),
                }
            )
            jobs = {}
            while True:
                msg = get()
                if msg == {"done": True}:
                    break
                k = msg["item"]
                require(k in fixture.lab.SKUS and k not in jobs)
                jobs[k] = pool.submit(quote, k)
            carts = {k: j.result() for k, j in jobs.items()}
            send({"end": True})
            result = get()
            row = {**case, "sample": snapshot, "carts": carts, **result}
            s["cases"].append(row)
            print(
                swap,
                m,
                n,
                t,
                row["finish"] - row["begin"],
                len(carts),
                row["outcomes"],
                [v[3] - v[2] for v in row["screen"]["runs"]],
                flush=True,
            )
        s["orders"] = ask("orders")["count"]
        return s


def check(data):
    require(data["plan"] == digest(PLAN))
    require([s["swap"] for s in data["stores"]] == [False, True])
    for shop in data["stores"]:
        require(shop["orders"] == 0)
        cases = shop["cases"]
        require(
            sorted((c["mode"], c["width"], c["n"], c["duration"]) for c in cases)
            == sorted((m, *v) for m in MODES for v in CASES)
        )
        for c in cases:
            require(c["until"] - c["start"] == c["duration"])
            require(c["sample"][2] == shop["before"][-1][2])
            require(sum(c["outcomes"].values()) == sum(c["replay"].values()) == c["n"])
            require(set(c["replay"]) <= {"duplicate", "closed", "late"})
            require(len(c["carts"]) <= c["checks"] <= 8)
    return sum(len(s["cases"]) for s in data["stores"])


def load():
    require(digest(OUT) == PIN)
    d = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(d)
    return d


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    a = p.parse_args()
    if not a.measure:
        print(check(load()), "timed fresh cart screens")
        return
    require(not OUT.exists())
    data = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
    check(data)
    with OUT.open("x") as out:
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
    print(digest(OUT))


if __name__ == "__main__":
    main()
