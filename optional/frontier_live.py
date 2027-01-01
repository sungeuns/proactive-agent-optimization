"""Two guest cart panels, price and delivered ceilings, and a missed first opportunity."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live

OUT = live.OUT.with_name("frontier-live.json")
REPEAT = OUT.with_name("frontier-repeat.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PINS = [
    "0db8a747d7eb9306ed384cdf290c613e1913b3f208c3b0a84840989b5bd6e346",
    "f966b6004fa6aacd0130107e84e2c30a767f318d23d2e89891260aa4dc2b64ec",
]
# Unit thousands of KRW. A0 and B0 deliberately have crossing price/fee minima.
PRICES = {
    "A": [
        [98, 95, 97, 97, 110, 110, 110, 110, 110, 110],
        [99, 97, 97, 97, 97, 110, 110, 110, 110, 110],
        [110, 110, 110, 110, 110, 96, 96, 96, 110, 110],
        [110, 110, 110, 110, 110, 110, 110, 110, 97, 110],
        [110, 110, 110, 110, 98, 98, 97, 97, 98, 110],
    ],
    "B": [
        [110, 110, 98, 95, 97, 97, 110, 110, 110, 110],
        [98, 98, 110, 110, 110, 110, 110, 110, 110, 110],
        [110] * 10,
        [110, 110, 110, 110, 110, 97, 97, 97, 97, 110],
        [110, 110, 110, 110, 110, 110, 96, 96, 97, 97],
    ],
}
RATES = {
    "A": tuple(1000 * x for x in [3, 1, 6, 3, 3, 2, 4, 2, 2, 3, 2, 3]),
    "B": tuple(1000 * x for x in [3, 2, 3, 1, 6, 3, 3, 2, 4, 2, 3, 3]),
}


def items(key, step):
    return [
        {
            "sku": key + str(i),
            "price": 1000 * [110, *prices, 110][step],
            "stock": (key, i, step) not in {("A", 2, 6), ("B", 3, 6)},
        }
        for i, prices in enumerate(PRICES[key])
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", choices=["live", "repeat"])
    capture = parser.parse_args().capture
    for i, path in enumerate([OUT, REPEAT]):
        if capture:
            if capture != ("live", "repeat")[i]:
                continue
            require(not path.exists())
            raw = (
                json.dumps(
                    live.capture(products=items, rates=RATES, script=SCRIPT, steps=12),
                    separators=(",", ":"),
                )
                + "\n"
            ).encode()
            subprocess.run(["node", SCRIPT, "--pipe"], input=raw, check=True)
            with path.open("xb") as stream:
                stream.write(raw)
        else:
            raw = path.read_bytes()
            require(sha256(raw).hexdigest() == PINS[i])
            live.validate(json.loads(raw), products=items, rates=RATES, steps=12)
        print(path.name, sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
