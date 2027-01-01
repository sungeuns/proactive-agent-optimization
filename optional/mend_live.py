"""Fresh shared-price reads with revised schedules and unchanged check limits."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live
from .when_live import RATES, items

OUT = live.OUT.with_name("mend-full.json")
FULL = "41d23466bb2b1dd7300cbea3597b0c02bd97c79159d9fcbf8e2680ae982db736"
SECOND = "7dd506be9a228f0c16ec784c40ece405d9ad21817706bc1867c7a73800091a2a"
SCRIPT = Path(__file__).with_suffix(".cjs")
PIN = "904f926a448ccffee3f45568826593615ba167c6500aeb4f85fb8def0280e683"
REPEAT_PIN = "6cc6ceb54e43de819db4c5a60507fc73245bae8b7d1a3fad79d544ab92b9dd8b"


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
        (OUT, FULL),
        (OUT.with_name("mend-full-repeat.json"), SECOND),
        (OUT.with_name("mend-live.json"), PIN),
        (OUT.with_name("mend-repeat.json"), REPEAT_PIN),
    ):
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest)
        live.validate(json.loads(raw), products=items, rates=RATES, steps=12)
        print(path.name, digest)


if __name__ == "__main__":
    main()
