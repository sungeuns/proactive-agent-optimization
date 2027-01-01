"""Compare total store and receiver work including the cold publication path."""

import argparse
import json
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import fold
from . import gauge_screen as ref
from . import gauge_store as lab
from .fold import clock, digest

PLAN = lab.PLAN.with_name("basis-plan.ko.md")
OUT = lab.OUT.with_name("basis.json")
PIN = "862bb0f8ed0f7421d8a6d2be87583aad1106b154d29f1d562df0c3b9a42de314"
WINDOW = 3200
MODES = ("direct", "full", "group", "markup", "wide")
KEYS = list(lab.SKUS)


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
    # Add elapsed time around the unchanged private quote loop.
    cart = Path(ref.__file__).with_suffix(".php").read_text()
    require(cart.count("ow_reply($rows);") == cart.count("wc_load_cart();") == 1)
    cart = (
        cart.removeprefix("<?php")
        .replace("wc_load_cart();", "$tick=hrtime(true); wc_load_cart();")
        .replace("ow_reply($rows);", "ow_reply([$rows,hrtime(true)-$tick]);")
    )
    target = (
        shared
        + "if ($role==='basis_terms') {"
        + dest
        + "} else { $role='gauge_buy'; "
        + cart
        + "}"
    )
    hook = (
        "if (in_array($role,['basis_terms','basis_cart'"
        + mark
        + body.replace(src, target)
    )
    with patch.object(lib, "HOOK", hook + lib.HOOK), ref.store(swap) as ask:
        yield ask


def session(swap, warmup=False):
    base = ref.load()["shops"][int(swap)]
    with (
        store(swap) as ask,
        fold.observer(basis=True) as (browser, send, get),
        ThreadPoolExecutor(7) as pool,
    ):
        send({"items": KEYS, "duration": WINDOW, "shop": "B" if swap else "A"})
        require(get() == {"count": 240})
        shop = {
            "swap": swap,
            "browser": browser,
            "versions": ask("versions"),
            "cases": [],
        }
        for i, old in enumerate(base["cases"]):
            scene = "across" if warmup else old["scene"]
            send({"begin": i + 1})
            start = get()["start"]
            terms = ask("basis_terms", scene=scene, swap=swap)
            at = clock()
            require(terms["html"] == list(base["html"].values()))
            send(terms)
            pending = {}
            calls = {}
            events = []

            def buyer(keys, scene=scene):
                t = clock()
                rows, elapsed = ask("basis_cart", scene=scene, swap=swap, items=keys)
                return [t, clock(), rows, elapsed]

            while True:
                command = get()
                events.append(command)
                jobs = list(command["jobs"].items())
                if (i + int(swap)) % 2:
                    jobs.reverse()
                for path, keys in jobs:
                    require(
                        keys and keys == sorted(set(keys)) and set(keys) <= set(KEYS)
                    )
                    require(path not in calls and path not in pending.values())
                    pending[pool.submit(buyer, keys)] = path
                if not pending:
                    break
                completed, _ = wait(pending, return_when=FIRST_COMPLETED)
                task = min(completed, key=lambda k: k.result()[1])
                path = pending.pop(task)
                _a, _b, rows, _elapsed = calls[path] = task.result()
                send({"path": path, "rows": rows})
            send({"done": True})
            screen = get()
            c = {
                "scene": scene,
                "start": start,
                "at": at,
                "elapsed": terms["elapsed"],
                "items": terms["items"],
                "calls": calls,
                "events": events,
                "screen": screen,
            }
            shop["cases"].append(c)
            print(
                swap,
                scene,
                at - start,
                [(k, len(r), b - a) for k, (a, b, r, _) in calls.items()],
                len(screen["runs"]),
                screen["late"],
                flush=True,
            )
            if warmup:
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
            lab.SCRIPTS[1],
            Path(ref.__file__).with_suffix(".php"),
            Path(__file__).with_suffix(".php"),
            Path(__file__).with_suffix(".cjs"),
            Path(fold.__file__).with_suffix(".cjs"),
            lab.ROOT / "tools/gauge_caps.cjs",
            lab.ROOT / "tools/basis_groups.cjs",
        ]
    }


def check(data):
    require(data["sources"] == sources())
    for s, old in zip(data["shops"], ref.load()["shops"], strict=True):
        require(
            s["orders"] == 0
            and all(s[k] == old[k] for k in ("versions", "browser", "swap"))
        )
        for c, r in zip(s["cases"], old["cases"], strict=True):
            truth = r["truth"]
            require(c["scene"] == r["scene"])
            require(c["start"] < c["at"] <= c["events"][0]["at"])
            classes = {}
            for i, (key, unit, ship, fee) in enumerate(c["items"]):
                require(KEYS[i] == key and 9700 + i == unit)
                classes.setdefault((ship, fee), key)
                require(truth[key][:2] == truth[classes[ship, fee]][:2])
            planned = {"all": KEYS, "select": list(classes.values())}
            require(all(c["events"][0]["jobs"][k] == v for k, v in planned.items()))
            todo = {}
            for e in c["events"]:
                require(not set(e["jobs"]) & set(todo))
                todo.update(e["jobs"])
            require(set(c["calls"]) == set(todo))
            for k, (a, b, rows, elapsed) in c["calls"].items():
                require(
                    list(rows) == todo[k]
                    and all(truth[p] == q for p, q in rows.items())
                )
                require(c["at"] <= a <= b and 0 < elapsed <= (b - a + 1) * 1000000)
            screen = c["screen"]
            require(not screen["late"] and not screen["remaining"])
            for label, amount, t, end, n in screen["runs"]:
                mode, sku = label.split(".")
                require(mode in MODES and sku in todo[mode] and truth[sku][2] <= 10000)
                require(
                    amount == f"{truth[sku][2]:,}원"
                    and 0 <= t <= end < WINDOW
                    and n > 0
                )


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
        print(sum(len(s["cases"]) for s in load()["shops"]), "end-to-end local rounds")


if __name__ == "__main__":
    main()
