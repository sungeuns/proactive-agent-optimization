"""Fresh shared-price reads with bounded local review schedules."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live

OUT = live.OUT.with_name("when-live.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PIN = "d8cd175b8353fc580078a2cacca487ccd26218b8299880983f36a4d2bd8cd87f"
REPEAT_PIN = "26d985f119bdca82b15751add19da35c90afc66600657d3a4928958f065f70ee"
WINDOWS = {
    "A": ((1, 3), (2, 6), (4, 9), (4, 10), (8, 11)),
    "B": ((3, 5), (2, 6), (0, 0), (5, 9), (6, 9)),
}
RATES = {
    k: tuple(3000 if (k == "B" and t == 2) else 2000 for t in range(12))
    for k in WINDOWS
}


def items(key, step):
    return [
        {
            "sku": key + str(i),
            "price": 98000 if a <= step < b else 110000,
            "stock": not (key == "B" and i == 3 and step == 8),
        }
        for i, (a, b) in enumerate(WINDOWS[key])
    ]


def capture():
    return live.capture(products=items, rates=RATES, script=SCRIPT, steps=12)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        raw = (json.dumps(capture(), separators=(",", ":")) + "\n").encode()
        subprocess.run(["node", SCRIPT, "--pipe"], input=raw, check=True)
        if not OUT.exists():
            with OUT.open("xb") as f:
                f.write(raw)
        return
    for path, digest in ((OUT, PIN), (OUT.with_name("when-repeat.json"), REPEAT_PIN)):
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest)
        live.validate(json.loads(raw), products=items, rates=RATES, steps=12)
        print(path.name, digest)


if __name__ == "__main__":
    main()
