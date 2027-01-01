"""Paired time shifts of the earlier trial. Compare gains and regressions per start."""

import argparse
import json
from itertools import product

from tools.sale_times import require

from . import unsignalled_sweep as base

OUT = base.OUT.with_name("mismatch-sweep.json")
RULES = ("line", "reconcile", "second", "hold", "catchup", "last")


def replay(windows, delay, interval, phase, cap, rule, latency=1000):
    require(rule in RULES and interval >= phase >= 1)
    contested = last = under = confirmed = None
    sent = []
    attempts = 0
    for sec in [0, *range(phase, 179, interval)]:
        if len(sent) >= 2 or attempts == cap:
            break
        t = sec * 1000
        index = max(
            i for i, row in enumerate(windows) if i == 0 or row[2] + delay * 1000 <= t
        )
        amount = windows[index][3]
        label = (base.PRICES[index], amount)
        public = amount if index != 3 else None
        if under is None:
            ask = True
        elif public is None:
            ask = label != last
        else:
            ask = under != (public <= 100000)
            if rule == "hold" and contested == public:
                ask = False
            if contested is not None and public != contested:
                if rule in ("reconcile", "hold") or (
                    rule == "second" and sent and not under
                ):
                    ask = True
                if (
                    rule == "catchup"
                    and sent
                    and contested > confirmed > 100000
                    and public == confirmed
                ):
                    ask = True
        if rule == "last" and under is False and sec + interval >= 179:
            ask = True
        if not ask:
            last = label
            continue
        attempts += 1
        for i, (start, end, _, total) in enumerate(windows):
            if start <= t and t + latency < end:
                last = label
                contested = public if public != total else None
                confirmed = total
                if under is False and total <= 100000:
                    sent.append(i)
                under = total <= 100000
                break
    require(attempts <= cap and set(sent) <= {2, 6})
    return [int(2 in sent), int(6 in sent), attempts]


def experiment(reference):
    windows = reference["intervals"]
    original = {tuple(r[:3]): r[4:8] for r in reference["rows"] if r[3] == "line"}
    rows = []
    for lag, period, cap in product(base.DELAYS, base.PERIODS, base.BUDGETS):
        key = (lag, period, cap)
        pairs = {}
        for rule in RULES:
            events = [
                replay(windows, lag, period, offset, cap, rule)
                for offset in range(1, period + 1)
            ]
            pairs[rule] = events
            first, second, quotes = (sum(col) for col in zip(*events, strict=True))
            both = sum(a * b for a, b, _ in events)
            up = down = 0
            for (a, b, _), (c, d, _) in zip(pairs["line"], events, strict=True):
                up += c * d > a * b
                down += c * d < a * b
            if rule == "line":
                require(original[key] == [both, first, second, quotes])
            rows.append([*key, rule, both, first, second, quotes, up, down])
    return {
        "columns": [
            "lag",
            "period",
            "budget",
            "rule",
            "both",
            "first",
            "second",
            "quotes",
            "gained",
            "lost",
        ],
        "rows": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = experiment(json.loads(base.OUT.read_bytes()))
    if cli.parse_args().write:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    require(data == json.loads(OUT.read_bytes()))
    for row in data["rows"]:
        if row[2] == 4 and row[1] == 30:
            print(*row)
    for rule in RULES:
        subset = [r for r in data["rows"] if r[3] == rule]
        print(
            rule,
            sum(r[1] for r in subset),
            [sum(r[k] for r in subset) for k in range(4, 10)],
        )
