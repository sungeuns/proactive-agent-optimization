"""Fresh shared-price reads with same-day group messages and rechecks."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live
from .carry_extra import RATES, items

OUT = live.OUT.with_name("carry-fees.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PIN = "f7ff6286ef7c8ccbb26b4f379f47e73b83abbe3fff11682155e7ea7ca6cd66b7"
REPEAT_PIN = "54ab647bfb915d9f4a0c64e7cdf433182e4ec528d2701efa6a631d3dbcdc9816"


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
        (OUT.with_name("carry-fees-repeat.json"), REPEAT_PIN),
    ):
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest)
        live.validate(json.loads(raw), products=items, rates=RATES, steps=12)
        print(path.name, digest)


if __name__ == "__main__":
    main()
