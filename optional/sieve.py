"""Check exact merchant publications against fresh WooCommerce guest carts."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import fold
from . import gauge_store as lab
from .fold import clock, digest

PLAN = lab.PLAN.with_name("sieve-plan.ko.md")
OUT = lab.OUT.with_name("sieve.json")
PIN = "f6a606d58d771b3a734fab8c9c375212efe53fff7b6b2ed95bd285057463725f"
KEYS = list(lab.SKUS)
DURATION = 4000
ORDER = [*lab.SCENES[:3], "same", *lab.SCENES[3:7], "same", *lab.SCENES[7:], "same"]


def units(t):
    offsets = [
        0,
        -9 * (t // 3),
        (-18 if t % 4 == 2 else 0),
        5 * (t // 3),
        (-48 if 5 <= t <= 9 else 0),
        (-64 if t >= 13 else 0),
    ]
    return {k: 9700 + i + offsets[i % 6] for i, k in enumerate(KEYS)}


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
    hook = (
        "if (in_array($role,['sieve_update','sieve_terms','sieve_cart'"
        + mark
        + body.replace(src, shared + dest)
    )
    with patch.object(lib, "HOOK", hook + lib.HOOK), lab.store(swap) as ask:
        yield ask


def sources():
    return {
        str(p.relative_to(lab.ROOT)): digest(p)
        for p in (
            PLAN,
            Path(__file__).with_suffix(".php"),
            Path(__file__).with_suffix(".cjs"),
            lab.SCRIPTS[1],
            lab.ROOT / "tools/switch.php",
            lab.ROOT / "tools/sieve.cjs",
            Path(fold.__file__).with_suffix(".cjs"),
        )
    }


def session(swap):
    scope = ("B" if swap else "A") + ".63122"
    with (
        store(swap) as ask,
        fold.observer(sieve=True) as (browser, send, get),
        ThreadPoolExecutor(4) as pool,
    ):
        send({"scope": scope, "duration": DURATION, "keys": KEYS})
        require(get() == {"registered": 144})
        shop = {
            "swap": swap,
            "versions": ask("versions"),
            "browser": browser,
            "cases": [],
        }
        prev = units(0)
        for tick, scene in enumerate(ORDER[::-1] if swap else ORDER, 1):
            current = units(tick)
            changes = ask("sieve_update", units=current)
            require(changes == [k for k in KEYS if prev[k] != current[k]])
            prev = current
            send({"begin": tick})
            start = get()["start"]
            items = ask("sieve_terms", scene=scene, swap=swap)
            require([r[:2] for r in items] == [[k, current[k]] for k in KEYS])
            send(items)

            def cart(skus, scene=scene):
                t = clock()
                rows = ask("sieve_cart", scene=scene, swap=swap, items=skus)
                return [t, clock(), rows]

            def execute(jobs, tick=tick):
                jobs = list(jobs.items())
                if (tick + int(swap)) % 2:
                    jobs.reverse()
                for _, skus in jobs:
                    require(
                        skus and skus == sorted(set(skus)) and set(skus) <= set(KEYS)
                    )
                tasks = {pool.submit(cart, skus): path for path, skus in jobs}
                records = {tasks[task]: task.result() for task in as_completed(tasks)}
                send({m: r[2] for m, r in records.items()})
                return records

            quote = get()
            seller = execute(quote["jobs"])
            posted = get()
            buyer = execute(posted["jobs"])
            screen = get()
            shop["cases"].append(
                {
                    "scene": scene,
                    "start": start,
                    "items": items,
                    "seller": seller,
                    "buyer": buyer,
                    "prepared": quote["at"],
                    "published": posted["at"],
                    "issued": posted["issued"],
                    "screen": screen,
                }
            )
            print(
                scope,
                tick,
                scene,
                len(posted["issued"]),
                len(screen["runs"]),
                screen["maxGap"],
                flush=True,
            )
        return shop


def check(data):
    require(data["sources"] == sources() and len(data["shops"]) == 2)
    for n, shop in enumerate(data["shops"]):
        swap = bool(n)
        require(shop["swap"] is swap and shop["browser"] and shop["versions"])
        require([c["scene"] for c in shop["cases"]] == (ORDER[::-1] if swap else ORDER))
        records = {k: [] for k in KEYS}
        versions = {}
        paid = set()
        end = 0
        for tick, c in enumerate(shop["cases"], 1):
            start = c["start"]
            require(end <= start < c["prepared"] <= c["published"] < start + DURATION)
            end = start + DURATION
            require(len(c["items"]) == len(KEYS))
            truth = {}
            posted = []
            jobs = {"full": KEYS}
            buyers = {}
            for i, k in enumerate(KEYS):
                unit = units(tick)[k]
                ship, extra, _ = lab.expected(c["scene"], "api", swap, "63122", i)
                fee = ship + extra
                token = c["scene"] if fee != 301 else "base"
                low, high = (241, 290) if fee < 290 else (290, 310)
                require(c["items"][i] == [k, unit, low, high, token])
                require(low <= fee <= high and versions.setdefault(token, fee) == fee)
                total = unit + fee
                truth[k] = [ship, extra, total]
                prev = records[k]

                def needed(value, i=i, prev=prev):
                    return value <= 10000 + i and sum(v <= value for v in prev) < 2

                if needed(unit + low):
                    jobs.setdefault("none", []).append(k)
                    for label, key in (("sku", (k, token)), ("shared", token)):
                        if key not in paid:
                            jobs.setdefault(label, []).append(k)
                            paid.add(key)
                if needed(total):
                    posted.append([k, total])
                if total <= 10000:
                    old = sum(v <= 10000 for v in prev)
                    for m in (
                        ("json", "table")
                        if old == 0
                        else ("retry",)
                        if old == 1
                        else ()
                    ):
                        buyers.setdefault(m, []).append(k)
                prev.append(total)
            require(c["issued"] == posted)
            expected = {}
            for field, batch, before, after in [
                ("seller", jobs, c["prepared"], c["published"]),
                ("buyer", buyers, c["published"], end - 1),
            ]:
                require(set(c[field]) == set(batch))
                for m, keys in batch.items():
                    a, b, r = c[field][m]
                    require(
                        before <= a < b <= after
                        and list(r) == keys
                        and r == {k: truth[k] for k in keys}
                    )
                    if field == "buyer":
                        for k in keys:
                            expected[m + "." + k] = (f"{truth[k][2]:,}원", b - start)
            s = c["screen"]
            require(
                s["late"] == s["remaining"] == 0
                and s["first"] < s["cleared"] < DURATION <= s["last"]
            )
            require(len(s["runs"]) == len(s["writes"]) == len(expected))
            writes = {k: (v, t) for k, v, t in s["writes"]}
            require(set(writes) == set(expected) == {r[0] for r in s["runs"]})
            for k, text, a, b, frames in s["runs"]:
                value, confirmed = expected[k]
                require(
                    writes[k][0] == text == value
                    and confirmed <= writes[k][1] <= a <= b - 500
                    and b < DURATION
                    and 1 < frames <= s["frames"]
                    and b - a <= (frames - 1) * s["maxGap"]
                )


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def summary(data):
    cases = [c for shop in data["shops"] for c in shop["cases"]]
    totals = {
        m: sum(len(c[field][m][2]) for c in cases if m in c[field])
        for field, modes in (
            ("seller", ("full", "none", "sku", "shared")),
            ("buyer", ("json", "table", "retry")),
        )
        for m in modes
    }
    runs = [r for c in cases for r in c["screen"]["runs"]]
    totals.update(
        posts=sum(len(c["issued"]) for c in cases),
        min_ms=min(r[3] - r[2] for r in runs),
        latest_ms=max(r[2] for r in runs),
        gap_ms=max(c["screen"]["maxGap"] for c in cases),
    )
    return totals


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
    print(summary(data))


if __name__ == "__main__":
    main()
