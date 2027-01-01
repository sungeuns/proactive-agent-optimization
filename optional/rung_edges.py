"""Post-hoc ceiling alignments on recorded Rung carts. No store access."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require, unique

from . import rung_store

OUT = Path(__file__).resolve().parents[1] / "results/rung-edges.json"
EDGES = ("00", "99", "both")
LOW, HIGH = 9000, 10500
SCHEDULES = {
    "all": range(16),
    "miss": (0, *range(2, 16)),
    "alternate": range(0, 16, 2),
    "sparse": range(0, 16, 4),
}


def ceilings(total, g):
    """Return the first admissible amount on each of the three lattices."""
    require(type(total) is int and total > 0 and type(g) is int and g >= 2)
    zero = ((total + g - 1) // g) * g
    nine = ((total + g) // g) * g - 1
    return zero, nine, min(zero, nine)


def tracks(shop, g):
    for region in ("63122", "04524"):
        for series in zip(*(frame[region] for frame in shop["carts"]), strict=True):
            rows = []
            for sku, unit, total, fee in series:
                require(sku == series[0][0])
                if unit is None:
                    require(total is None and fee is None)
                    rows.append(None)
                else:
                    p, t, f = int(unit), int(total), int(fee)
                    require(t == p + f and p > 0 and f >= 0)
                    rows.append((p, t, ceilings(t, g)))
            yield rows


def disclosure(series, seen, g):
    """Positive prices and nonnegative fees. Only one public message at a time."""
    single = dict.fromkeys(EDGES, 0)
    offers = boundary = 0
    for track in series:
        for i in seen:
            if track[i] is None:
                continue
            p, t, upper = track[i]
            offers += 1
            boundary += t % g == 0
            # Previous allowed upper on each grid. The two adjacent edges
            # leave exactly one possible total when the smaller cap ends in 00.
            previous = (
                upper[0] - g,
                upper[1] - g,
                upper[2] - (1 if upper[2] % g == 0 else g - 1),
            )
            for key, last, cap in zip(EDGES, previous, upper, strict=True):
                lower = max(p, last + 1)
                require(lower <= t <= cap)
                single[key] += lower == cap
    return {"offers": offers, "single": single, "boundary": boundary}


def score(series, seen, budgets):
    """Count only through the first run. A valid upper cannot consume a check early."""
    totals = {"firsts": 0, "reachable": 0, "atOpen": 0}
    policies = {key: {"timely": 0, "found": 0, "checks": 0} for key in EDGES}
    for budget in budgets:
        for track in series:
            opening = next(
                (i for i, q in enumerate(track) if q and q[1] <= budget), None
            )
            if opening is None:
                continue
            totals["firsts"] += 1
            totals["atOpen"] += opening in seen
            # Qualification uses the full seller path, including offline steps.
            caps = []
            for i in range(opening, len(track)):
                quote = track[i]
                if quote is None or quote[1] > budget:
                    break
                if i in seen:
                    caps.append(quote[2])
            if not caps:
                continue
            totals["reachable"] += 1
            for k, method in enumerate(EDGES):
                row = policies[method]
                attempted = next(
                    (j for j, c in enumerate(caps) if c[k] <= budget), None
                )
                if attempted is not None:
                    row["timely"] += attempted == 0
                    row["found"] += 1
                    row["checks"] += 1
    return {**totals, "policies": policies}


def run():
    raw = rung_store.OUT.read_bytes()
    source = sha256(raw).hexdigest()
    require(source == rung_store.PIN)
    data = json.loads(raw, object_pairs_hook=unique)
    rung_store.check(data)
    stores = []
    for shop in data["stores"]:
        store = {}
        for g in data["quanta"]:
            series = list(tracks(shop, g))
            store[str(g)] = {
                name: {
                    "disclosure": disclosure(series, seen, g),
                    "budgets": {
                        str(b): score(series, seen, [b]) for b in data["budgets"]
                    },
                    "stress": score(series, seen, range(LOW, HIGH + 1)),
                }
                for name, seen in SCHEDULES.items()
            }
        stores.append(store)
    require(len(stores) == 2 and stores[0] == stores[1])
    return {
        "exploratory": True,
        "source": source,
        "budgets": data["budgets"],
        "range": [LOW, HIGH],
        "stores": stores,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    encoded = (json.dumps(run(), separators=(",", ":")) + "\n").encode("ascii")
    if args.record:
        with OUT.open("xb") as output:
            output.write(encoded)
    require(OUT.read_bytes() == encoded)
    print("Rung edges", sha256(encoded).hexdigest())


if __name__ == "__main__":
    main()
