"""Two isolated guest cart panels using both portable schedule readers."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live

OUT = live.OUT.with_name("mixed-live.json")
REPEAT = OUT.with_name("mixed-repeat.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PINS = [
    "c194cc99294d0454a0f65130a13e657e4f0b485785e41f5dedeaac093cc69b0d",
    "e372fdf918db26d507e66f94e00675c51df3b0a32323ff8cd9ee48d3124bd994",
]
WINDOWS = {
    "A": ((1, 3), (2, 5), (5, 8), (5, 7), (9, 11)),
    "B": ((1, 4), (4, 7), (0, 0), (7, 10), (7, 9)),
}
RATES = {
    s: tuple(3000 if (s, t) in {("A", 2), ("B", 7)} else 2000 for t in range(12))
    for s in WINDOWS
}


def items(key, step):
    return [
        {
            "sku": key + str(i),
            "price": 98000 if a <= step < b else 110000,
            "stock": (key, i, step) != ("B", 3, 8),
        }
        for i, (a, b) in enumerate(WINDOWS[key])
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
