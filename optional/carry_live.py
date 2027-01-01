"""Fresh shared-price reads with same-day group messages and rechecks."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import pricewindow_live as live
from .when_live import RATES, items

OUT = live.OUT.with_name("carry-live.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PIN = "072bc714da2ff5adbf8dfe11685570ee89a2b8e78b6b05db6a566ebaa699fc50"
REPEAT_PIN = "22faaa06b5758ebc5a6e9b12a4e595418744d62b1e39739db2deb3af9e68e323"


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
    for path, digest in ((OUT, PIN), (OUT.with_name("carry-repeat.json"), REPEAT_PIN)):
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest)
        live.validate(json.loads(raw), products=items, rates=RATES, steps=12)
        print(path.name, digest)


if __name__ == "__main__":
    main()
