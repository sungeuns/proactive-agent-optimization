"""Fresh shared-price reads with same-day group messages and rechecks."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live

OUT = live.OUT.with_name("carry-extra.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PIN = "fd282c5a43dd621f308de309d02ef7ce0e0a5d2e60f76c14773cd4fb27a3dea4"
REPEAT_PIN = "96e34cc4950474448bd298920955ab73b721c467c27c5043a37b4fcd945950aa"


PATTERNS = {
    "A": (
        (104, 104, 97, 95, 96, 110, 110, 110, 110, 110),
        (98, 98, 98, 98, 110, 110, 110, 110, 110, 110),
        (110, 96, 96, 96, 96, 110, 110, 110, 110, 110),
        (110, 110, 110, 110, 110, 110, 110, 95, 110, 110),
        (110, 110, 110, 110, 110, 110, 110, 110, 98, 98),
    ),
    "B": (
        (110, 110, 98, 98, 98, 98, 98, 98, 98, 98),
        (110, 110, 98, 98, 98, 110, 110, 110, 110, 110),
        (110,) * 10,
        (110, 110, 96, 96, 96, 96, 96, 96, 96, 96),
        (110, 110, 102, 102, 102, 102, 102, 96, 96, 96),
    ),
}
RATES = {
    key: tuple(
        3000 if (key == "A" and t in (1, 2)) or (key == "B" and t in (3, 4)) else 2000
        for t in range(12)
    )
    for key in PATTERNS
}


def items(key, step):
    return [
        {
            "sku": key + str(i),
            "price": (110, *row, 110)[step] * 1000,
            "stock": not (key == "A" and i == 2 and step == 2),
        }
        for i, row in enumerate(PATTERNS[key])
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
    for path, digest in (
        (OUT, PIN),
        (OUT.with_name("carry-extra-repeat.json"), REPEAT_PIN),
    ):
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest)
        live.validate(json.loads(raw), products=items, rates=RATES, steps=12)
        print(path.name, digest)


if __name__ == "__main__":
    main()
