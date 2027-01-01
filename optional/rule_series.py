"""Serialize 100 consecutive public changes. No delivery or checkout."""

import json

from pao.core import require

from .rule_evidence import EXAMPLE, length, snapshot
from .woo.rule_mail import decode, documents

FILE = EXAMPLE.with_name("series.json")


def series(size):
    names = ["UTC"] + [f"LAB-{i:03}" for i in range(1, size)]
    old = snapshot(100000, 1, names)
    initial = length(documents("common", old, None)[0])
    out = {"initial": initial, "changes": []}
    for n in range(1, 101):
        current = snapshot(100000, n + 1, names, n % 2 == 1)
        row = {}
        for k in ("digest", "common", "recover"):
            (body,) = documents(k, current, old)
            require(decode(k, old, body) == current)
            row[k] = length(body)
        out["changes"].append(row)
        old = current
    return out


def tracks(data, base, every):
    left = right = data["initial"]
    ratios = []
    for n, row in enumerate(data["changes"], 1):
        left += row[base]
        right += row["recover"] + (row["common"] if every and n % every == 0 else 0)
        ratios.append(left / right)
    return ratios


def first_and_stable(seq, target):
    first = next((n for n, x in enumerate(seq, 1) if x >= target), None)
    last = max((i for i, x in enumerate(seq, 1) if x < target), default=0)
    return first, last + 1 if last < len(seq) else None


if __name__ == "__main__":
    sets = {str(size): series(size) for size in [48, 192]}
    FILE.write_text(json.dumps(sets, separators=(",", ":")) + "\n")
    for size, data in sets.items():
        for base in ("digest", "common"):
            for every in (0, 10, 5):
                seq = tracks(data, base, every)
                print(
                    size,
                    base,
                    every,
                    round(seq[-1], 3),
                    first_and_stable(seq, 10),
                    first_and_stable(seq, 100),
                )
