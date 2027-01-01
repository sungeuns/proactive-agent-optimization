"""Re-run the private receipt and offline display lab with fixed SKU groups."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require

from . import since_live as case

OUT = case.OUT.with_name("aisle-live.json")
SCRIPT = Path(__file__).with_suffix(".cjs")
PIN = "7327bfeaf84ba397486504a3d09b1f781c9769a3d4573017d788be9b2a3bf077"
REPEAT_PIN = "cc1aa0ebc15be23d30e835ef73a8decde26a9426158b38f1318c6950c8f45098"


def capture():
    return case.live.capture(products=case.items, rates=case.RATES, script=SCRIPT)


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
    for path, digest in ((OUT, PIN), (OUT.with_name("aisle-repeat.json"), REPEAT_PIN)):
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest)
        case.live.validate(json.loads(raw), products=case.items, rates=case.RATES)
        print(path.name, digest)


if __name__ == "__main__":
    main()
