"""One price check now or one poll later on historical clocks. No cart or real delivery."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import station_history as fuel
from . import surprise_bands as spot

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/lantern-wait.json"
PLAN = ROOT / "research/lantern-wait-plan.ko.md"
PIN = "0fb794cb1b58872062e0d0084cc0efcea66ee960fbf4b99a20b46495cd111eef"
LAGS = (0, 900, 3600, 21600)
READ = 15
BANDS = ("near", "room")
PANELS = {
    "spot": ("2024-04", "2024-05", "2024-06", "2024-07"),
    "fuel": ("2025-01-06", "2025-04-07", "2025-07-07", "2025-11-03"),
}
PAIR = ("better", "equal", "worse", "lost", "gained", "neither")
UNAVAILABLE = ("deadline", "over", "masked")
FIELDS = ("n", "now", "valid", "returned", "lower_half", "waited", *PAIR, *UNAVAILABLE)
ARMS = [(0, False)] + [(t, guard) for t in LAGS[1:] for guard in (False, True)]
SOURCES = {
    **spot.base.MONTHS,
    **spot.SOURCES,
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs():
    return {
        str(f.relative_to(ROOT)): digest(f)
        for f in (
            PLAN,
            Path(fuel.__file__),
            Path(spot.__file__),
            Path(spot.base.__file__),
        )
    }


def band(price, cap):
    require(0 < price <= cap)
    return "near" if (cap - price) * 200 < cap else "room"


def completion(start, end, delay, guard):
    """Depends only on the current clock and the known authorization boundary."""
    require(0 <= start < end and delay in LAGS)
    now = start + READ
    if guard and now + delay >= end:
        return now
    return now + delay


def name(delay, guard):
    return ("guard" if guard and delay else "fixed") + str(delay)


def empty():
    return {b: {name(*a): dict.fromkeys(FIELDS, 0) for a in ARMS} for b in BANDS}


def price_at(times, prices, cap, end, stamp):
    if stamp >= end:
        return None, "deadline"
    p = prices[bisect_right(times, stamp) - 1]
    if not p:
        return None, "masked"
    if p > cap:
        return None, "over"
    return p, None


def contribute(tab, times, prices, cap, end):
    """Read until first qualifying report, then score the same starting state for every arm."""
    require(times[0] == 0 and prices[0] > cap and len(times) == len(prices))
    i = next((j for j, p in enumerate(prices) if p and p <= cap), None)
    if i is None:
        return
    cells = tab[band(prices[i], cap)]
    start = times[i]
    # Schedule before looking at any price after the trigger.
    actions = [(cells[name(d, g)], completion(start, end, d, g)) for d, g in ARMS]
    now, _ = price_at(times, prices, cap, end, start + READ)
    stop = next(
        (
            times[j]
            for j in range(i + 1, len(times))
            if not prices[j] or prices[j] > cap
        ),
        end,
    )
    for cell, when in actions:
        last, reason = price_at(times, prices, cap, end, when)
        cell["n"] += 1
        cell["now"] += int(now is not None)
        cell["waited"] += int(start + READ < when < end)
        if last is None:
            cell[reason] += 1
            label = "neither" if now is None else "lost"
        else:
            cell["valid"] += 1
            cell["returned"] += int(when >= stop)
            if now is None:
                label = "gained"
            else:
                label = "better" if last < now else "worse" if last > now else "equal"
                cell["lower_half"] += int(200 * last <= 199 * now)
        cell[label] += 1


def total(rows):
    result = Counter(dict.fromkeys(FIELDS, 0))
    for row in rows:
        result.update(row)
    return dict(result)


def train(training):
    """No evaluation period is consulted. Choose a clock per margin band."""
    selected = {}
    for b in BANDS:
        best, score = 0, 0
        for delay in LAGS[1:]:
            row = total(tab[b][name(delay, True)] for tab in training)
            advantage = row["better"] - row["worse"]
            if (
                row["now"] >= 100
                and row["lost"] * 100 <= row["now"]
                and advantage > score
            ):
                best, score = delay, advantage
        selected[b] = best
    return selected


def outcome(tab, policy):
    return total(tab[b][name(policy[b], True)] for b in BANDS)


def replay():
    result = {"inputs": inputs(), "panels": {}}
    for market, periods in PANELS.items():
        block = {"periods": {}}
        if market == "fuel":
            _, weeks = fuel.load()
        for i, period in enumerate(periods):
            if i == 2:
                block["chosen_seconds"] = train(
                    [x["bands"] for x in block["periods"].values()]
                )
            table = empty()
            if market == "spot":
                meta, days = spot.archive(period)
                source = meta["sha256"]
                watches = meta["enrolled_products"] * meta["days"]
                for day in days:
                    for w in day:
                        contribute(
                            table, w.times, w.prices, 99 * w.prices[0] // 100, spot.DAY
                        )
                del days
            else:
                source = fuel.DIGEST
                watches = len(weeks[i])
                for w in weeks[i]:
                    contribute(table, w.times, w.totals, w.ceiling, fuel.WEEK)
            row = {"sha256": source, "watches": watches, "bands": table}
            if i >= 2:
                row["evaluation"] = outcome(table, block["chosen_seconds"])
            block["periods"][period] = row
        result["panels"][market] = block
    return result


def verify_counts(c):
    require(set(c) == set(FIELDS))
    require(all(type(v) is int and 0 <= v <= c["n"] for v in c.values()))
    require(c["n"] == sum(c[k] for k in PAIR))
    require(c["now"] + c["gained"] + c["neither"] == c["n"])
    require(c["valid"] == c["now"] - c["lost"] + c["gained"])
    require(c["valid"] + sum(c[k] for k in UNAVAILABLE) == c["n"])
    require(c["returned"] <= c["valid"] and c["lower_half"] <= c["better"])
    require(c["waited"] + c["deadline"] <= c["n"])


def check(data):
    require(data["inputs"] == inputs() and set(data["panels"]) == set(PANELS))
    for market, periods in PANELS.items():
        block = data["panels"][market]
        require(set(block["periods"]) == set(periods))
        training = []
        for i, p in enumerate(periods):
            row = block["periods"][p]
            require(
                row["sha256"] == (SOURCES[p][1] if market == "spot" else fuel.DIGEST)
            )
            table = row["bands"]
            require(set(table) == set(BANDS))
            for cells in table.values():
                require(set(cells) == {name(*a) for a in ARMS})
                first = cells["fixed0"]
                for c in cells.values():
                    verify_counts(c)
                    require(c["n"] == first["n"] and c["now"] == first["now"])
                require(first["now"] == first["equal"] and first["waited"] == 0)
                last = 0
                for delay in LAGS[1:]:
                    base = cells[name(delay, False)]
                    safe = cells[name(delay, True)]
                    require(last <= base["deadline"])
                    last = base["deadline"]
                    require(base["waited"] == safe["waited"] == base["n"] - last)
                    require(safe["deadline"] == first["deadline"])
                    require(safe["lost"] <= base["lost"])
                    require(
                        all(
                            base[k] == safe[k]
                            for k in ("better", "worse", "gained", "lower_half")
                        )
                    )
                    require(
                        safe["equal"] - base["equal"] == base["lost"] - safe["lost"]
                    )
            require(
                sum(cells["fixed0"]["n"] for cells in table.values()) <= row["watches"]
            )
            if i < 2:
                require("evaluation" not in row)
                training.append(table)
            else:
                require(block["chosen_seconds"] == train(training))
                verify_counts(row["evaluation"])
                require(row["evaluation"] == outcome(table, train(training)))
    return data


def load():
    require(digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(check(replay()) == data)
    for key, periods in PANELS.items():
        block = data["panels"][key]
        for p in periods[2:]:
            r = block["periods"][p]
            late = total(c["fixed3600"] for c in r["bands"].values())
            print(
                key,
                p,
                "immediate / 1 h / selected",
                late["now"],
                late["valid"],
                r["evaluation"]["valid"],
            )


if __name__ == "__main__":
    main()
