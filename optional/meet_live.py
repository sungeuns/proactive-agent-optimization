"""Replay or capture one of two authorized, isolated shop panels."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as shop
from .carry_extra import RATES, items

# Independent second schedule. Two short sales shift and stock changes.
DATES = {
    "A": [(2, 6, 98), (5, 8, 96), (7, 9, 98), (1, 3, 97), (9, 11, 98)],
    "B": [(3, 5, 97), (6, 9, 98), None, (1, 6, 98), (7, 11, 97)],
}
FAVOR = {"A": [2, 3, 6, 7, 10], "B": [1, 2, 5, 6, 9, 10]}
FEES = {k: tuple(2000 if i in s else 4000 for i in range(12)) for k, s in FAVOR.items()}


def shifted(key, step):
    batch = []
    for i, period in enumerate(DATES[key]):
        active = period and period[0] <= step < period[1]
        p = period[2] if active else 110
        if (key, i, step) == ("B", 4, 7):
            p = 102
        batch.append(
            {
                "sku": key + str(i),
                "price": p * 1000,
                "stock": (key, i, step) not in {("A", 0, 2), ("B", 1, 6)},
            }
        )
    return batch


PINS = [
    [
        "cd627d69ef5e4d07d4844856835fed22634456e3cf889d591347b673fd9c8238",
        "419c0f87fd8e3d6d5ff88809f79e5c8d56ea21a86ed32c5bae067b32ee1a799c",
    ],
    [
        "3f9d794ad2e26078502e83df85090d9c8d78b907c3517899cd830bdd984183c8",
        "b79f12972dfa15e2741eeeba94a99b069753935906f6632be8f0b6222b3b20f4",
    ],
]
SCRIPT = Path(__file__).with_suffix(".cjs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--capture", choices=("live", "live-repeat", "shift", "shift-repeat")
    )
    target = parser.parse_args().capture
    for panel, name in enumerate(["live", "shift"]):
        kw = {
            "products": shifted if panel else items,
            "rates": FEES if panel else RATES,
            "steps": 12,
        }
        for j, suffix in enumerate(["", "-repeat"]):
            stem = name + suffix
            path = shop.OUT.with_name("meet-" + stem + ".json")
            if target:
                if target != stem:
                    continue
                require(not path.exists())
                raw = (
                    json.dumps(
                        shop.capture(
                            **kw, script=SCRIPT.with_name("meet_" + name + ".cjs")
                        ),
                        separators=(",", ":"),
                    )
                    + "\n"
                ).encode()
                subprocess.run(
                    ["node", SCRIPT, "--pipe", str(panel)], input=raw, check=True
                )
                with path.open("xb") as f:
                    f.write(raw)
            else:
                raw = path.read_bytes()
                require(sha256(raw).hexdigest() == PINS[panel][j])
                shop.validate(json.loads(raw), **kw)
            print(path.name, sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
