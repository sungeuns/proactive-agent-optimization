"""Measure when updating a price comparison point is safe after a private quote."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live

OUT = live.OUT.with_name("since-live.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PIN = "a4ba9453ad9fd42efccddddd011b61cb537ba2494ca8da41528433b47de2ab84"
RATES = {
    "A": (3000, 3000, 2000, 2000, 3000, 3000),
    "B": (3000, 3000, 3000, 1000, 1000, 3000),
}
COSTS = {
    "A": [
        (98, 98, 110, 110),
        (98, 99, 97, 110),
        (97, 97, 110, 110),
        (102, 98, 98, 110),
        (98, 98, 110, 110),
    ],
    "B": [
        (99, 99, 99, 99),
        (96, 97, 98, 99),
        (98, 99, 99, 110),
        (110, 100, 110, 110),
        (99, 99, 110, 110),
    ],
}


def items(key, step):
    return [
        x | {"price": (110, *prices, 110)[step] * 1000}
        for x, prices in zip(live.items(key, step), COSTS[key], strict=True)
    ]


def capture():
    return live.capture(products=items, rates=RATES, script=SCRIPT)


def verify(raw):
    data = json.loads(raw)
    live.validate(data, products=items, rates=RATES)
    subprocess.run(["node", SCRIPT, "--pipe"], input=raw, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    if p.parse_args().measure:
        raw = (json.dumps(capture(), separators=(",", ":")) + "\n").encode()
        verify(raw)
        if not OUT.exists():
            with OUT.open("xb") as f:
                f.write(raw)
        return
    raw = OUT.read_bytes()
    require(sha256(raw).hexdigest() == PIN)
    live.validate(json.loads(raw), products=items, rates=RATES)
    print(OUT.name, PIN)


if __name__ == "__main__":
    main()
