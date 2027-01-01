"""Compare seller class information against isolated guest carts, then replay choices."""

import argparse
import json
from pathlib import Path

from tools.sale_times import require, unique

from .fold import digest

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/zone-sparse-plan.ko.md"
OUT = ROOT / "results/measured/zone-sparse.json"
PLAN_PIN = "7179d6e1516b932ded41b98c6aa1ffb42d64f65cc09ed754d9f043ba63d7bcfa"
PIN = "30fe7da9ea8120429b1daebc82658d31ad04be02219394df3d890110086e79ea"
CASES = {
    "one": [37],
    "shift": [38],
    "five": list(range(3, 100, 20)),
    "ten": list(range(3, 100, 10)),
    "dense": list(range(100)),
    "none": [],
}
M = ("first", "cheapest", "sequential", "all", "current", "stale")
SKUS = tuple(f"X{i:02d}" for i in range(100))


def capture():
    from . import zone_sparse_store as z

    cases = []
    with z.store() as ask:
        require(ask("orders")["count"] == 0)
        for name, indices in CASES.items():
            saved = z.snapshot(ask) if name == "one" else z.configure(ask, indices)
            data = {
                "name": name,
                "snapshot": saved,
                "public": z.public(ask),
                "quotes": z.quote(ask, SKUS, "63122"),
                "other": z.quote(ask, SKUS, "04524") if name == "one" else None,
            }
            require(z.snapshot(ask) == saved)
            check(data)
            cases.append(data)
            print(name, "verified", len(indices), "qualifying items", flush=True)
        orders = ask("orders")["count"]
    require(orders == 0)
    return {"plan": digest(PLAN), "orders": orders, "cases": cases}


def eligible(unit, total, shipping):
    return (
        0 < unit < 11000
        and unit <= 9800
        and total == unit + shipping
        and 0 <= shipping <= 301
        and total <= 10000
    )


def check(case):
    name = case["name"]
    require(set(case) == {"name", "snapshot", "public", "quotes", "other"})
    saved = case["snapshot"]
    expected = [[sku, str(9700 + i)] for i, sku in enumerate(SKUS)]
    require(case["public"] == expected)
    require(
        saved
        == {
            "items": [[s, p, i in CASES[name]] for i, (s, p) in enumerate(expected)],
            "default": 301,
            "special": 0,
            "normal": 301,
        }
    )
    require(all(type(r[2]) is bool for r in saved["items"]))
    require(len(case["quotes"]) == 100)
    for i, (s, p) in enumerate(expected):
        fee = 0 if i in CASES[name] else 301
        require(case["quotes"][i] == [s, p, str(int(p) + fee), str(fee)])
    require(
        case["other"]
        == (
            [[s, p, str(int(p) + 301), "301"] for s, p in expected]
            if name == "one"
            else None
        )
    )


def project(snapshot):
    # The two fee groups are public for the whole postcode, never a buyer profile.
    candidates = set()
    for i, (_, p, free_class) in enumerate(snapshot["items"]):
        fee = snapshot["special" if free_class else "normal"]
        if eligible(int(p), int(p) + fee, fee):
            candidates.add(i)
    return candidates


def replay(case, prior):
    check(case)
    receipts = case["quotes"]
    prices = case["public"]
    cheapest = min(range(len(prices)), key=lambda i: int(prices[i][1]))
    current = project(case["snapshot"])
    old = project(prior["snapshot"])
    actual = {
        i for i, (_, p, t, f) in enumerate(receipts) if eligible(int(p), int(t), int(f))
    }
    methods = {
        k: {"checks": 0, "best": 0, "lower": 0, "miss": 0, "silent": 0} for k in M
    }
    for d in (1, -1):
        for start in range(100):
            order = [(start + d * j) % 100 for j in range(100)]
            best = next((i for i in order if i in actual), None)
            for key, row in methods.items():
                if key == "first":
                    queries = order[:1]
                elif key == "cheapest":
                    queries = [cheapest]
                elif key in ("all", "sequential"):
                    queries = order
                else:
                    hints = current if key == "current" else old
                    queries = [i for i in order if i in hints][:1]
                chosen = None
                for i in queries:
                    row["checks"] += 1
                    s, p, t, f = receipts[i]
                    require([s, p] == prices[i])
                    if chosen is None and eligible(int(p), int(t), int(f)):
                        chosen = i
                        if key != "all":
                            break
                if best is None:
                    require(chosen is None)
                    row["silent"] += 1
                elif chosen is None:
                    row["miss"] += 1
                else:
                    row["best" if chosen == best else "lower"] += 1
    return {
        "name": case["name"],
        "active": sorted(actual),
        "prior": sorted(old),
        "methods": methods,
    }


def summary():
    require(digest(PLAN) == PLAN_PIN and digest(OUT) == PIN)
    study = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(study["plan"] == PLAN_PIN and study["orders"] == 0)
    trials = study["cases"]
    require([c["name"] for c in trials] == list(CASES))
    return [replay(c, trials[i - 1 if i else 1]) for i, c in enumerate(trials)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists() and digest(PLAN) == PLAN_PIN)
        trial = capture()
        with OUT.open("x") as f:
            json.dump(trial, f, separators=(",", ":"))
            f.write("\n")
        print(digest(OUT))
        return
    for case in summary():
        print(case["name"], case["methods"])


if __name__ == "__main__":
    main()
