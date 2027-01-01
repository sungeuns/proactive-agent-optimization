"""Replay cheaper-than-posted shipping. Only monthly aggregates leave memory."""

import argparse
import json
from pathlib import Path

from . import counter_history as past
from .counter_history import require

OUT = past.OUT.with_name("counter-expiry.json")
MONTHS = past.MONTHS[1:]
CUTS = (0, 25, 50, 100, 150, 200, 250)
METHODS = ("unit", "fixed", "current", "delay", "expire")
FIELDS = ("on_time", "later", "lost", "reads", "carts", "requests")


def discount(t, cut):
    return cut if 28 <= t < 56 else 0


def observe(prices, cap, cut, method):
    """A slot is six hours. Only the current cart can authorize a hit."""
    reads = carts = 0
    for t, p in prices:
        reads += 1
        if not p or p > cap:
            continue
        reduction = discount(t, cut)
        if method == "current":
            announced = reduction
        elif method in ("delay", "expire"):
            announced = discount(t - 4, cut)
        else:
            announced = 0
        unknown = method == "expire" and (28 <= t < 32 or 56 <= t < 60)
        if method != "unit" and not unknown and past.source.amount(p, announced) > cap:
            continue
        carts += 1
        total = past.source.amount(p, reduction) + (0 if 28 <= t < 56 else 100)
        if total <= cap:
            return t, reads, carts
    return None, reads, carts


def compare(rows, cut):
    out = {key: dict.fromkeys(FIELDS, 0) for key in METHODS}
    for prices, cap in rows:
        first = observe(prices, cap, cut, "unit")[0]
        for key, cell in out.items():
            t, reads, carts = observe(prices, cap, cut, key)
            require(t is None or first is not None and first <= t)
            if first is not None:
                result = "lost" if t is None else "later" if t > first else "on_time"
                cell[result] += 1
            cell["reads"] += reads
            cell["carts"] += carts
            cell["requests"] += reads + 3 * (1 + carts)
    return out


def replay(root):
    data = {}
    for month in MONTHS:
        _, _, customers, slots = past.load(root, month)
        rows = [
            ([(t, slots[t].get(sku, 0)) for t in range(phase, 68, 4)], cap)
            for draw, phase, sku, cap in customers
            if draw < 10
        ]
        data[month] = {str(cut): compare(rows, cut) for cut in CUTS}
        print(month, len(rows), flush=True)
    return data


def check(data):
    reference = json.loads(past.OUT.read_text())
    past.validate(reference)
    require(set(data) == set(MONTHS))
    for month, samples in data.items():
        old = reference[month]["ten"]
        pairs = old["counts"]["pairs"]
        require(set(samples) == set(map(str, CUTS)))
        for cut, methods in samples.items():
            require(set(methods) == set(METHODS))
            n = methods["unit"]["on_time"]
            require(0 <= n <= pairs)
            for key, c in methods.items():
                require(set(c) == set(FIELDS))
                require(all(type(x) is int and x >= 0 for x in c.values()))
                require(c["on_time"] + c["later"] + c["lost"] == n)
                require(n - c["lost"] <= c["carts"] <= c["reads"] <= 17 * pairs)
                require(c["requests"] == c["reads"] + 3 * (pairs + c["carts"]))
                require(c["reads"] >= methods["unit"]["reads"])
                if key in ("unit", "current", "expire"):
                    require(
                        c["on_time"] == n and c["reads"] == methods["unit"]["reads"]
                    )
                if cut == "0":
                    require(n == old["counts"]["hits"])
                    if key != "expire":
                        baseline = old["methods"][
                            "unit" if key == "unit" else "shipping"
                        ]
                        require(c["requests"] == baseline["direct_requests"])
                        require(c["carts"] == n + baseline["rejections"])
            require(
                methods["current"]["carts"]
                <= methods["expire"]["carts"]
                <= methods["unit"]["carts"]
            )


def total(data, cut, key):
    return {k: sum(x[str(cut)][key][k] for x in data.values()) for k in FIELDS}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cosmetics", type=Path)
    folder = cli.parse_args().cosmetics
    results = replay(folder) if folder else json.loads(OUT.read_text())
    check(results)
    if folder:
        OUT.write_text(
            json.dumps(results, sort_keys=True, separators=(",", ":")) + "\n"
        )
    print(*FIELDS)
    for cut in CUTS:
        for key in METHODS:
            print(cut, key, *total(results, cut, key).values())
