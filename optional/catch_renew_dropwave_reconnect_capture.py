"""Frozen replay inputs for a localhost-only Chromium reconnect trial."""

import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "results/measured/catch-renew-dropwave-reconnect.json"
PRIOR = ROOT / "results/measured/catch-renew-dropline-warm.json"
WARM = "f3c3e71d048544a73cffbaf0c4ce1ec064f40b50855e67a8a2ae42e3a19a7a13"
SCRIPT = "optional/catch_renew_dropwave_reconnect.cjs"
FILES = (
    SCRIPT,
    "optional/catch_renew_dropwave_reconnect_capture.py",
    "research/catch-renew-dropwave-reconnect-plan.ko.md",
)
PRICES = {
    "entry": [120, 105],
    "return": [100, 120, 100],
    "lower": [105, 100, 95],
    "equal": [100, 100, 100],
    "further": [105, 120, 105, 95],
    "twice": [120, 105, 120, 105],
    "expired": [120, 100, 120],
    "brief": [120, 105, 120],
    "closing": [120, 105, 120],
    "trim": [105, 120, 105, 100],
    "reset": [105, 120, 105],
    "withdraw": [120, 100],
    "cancel": [120, 105],
}


def plans():
    runs = [
        {"name": key, "prices": [x * 1000 for x in prices], "retry": ms}
        for key, prices in PRICES.items()
        for ms in (240, 600)
    ]
    return runs + list(reversed(runs))


def sources():
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}


def products():
    raw = PRIOR.read_bytes()
    if sha256(raw).hexdigest() != WARM:
        raise ValueError("source")
    catalog = {}
    for i, row in enumerate(json.loads(raw)["steps"]):
        x = row["edit"]["result"]["amount"]
        if x not in (120000, 105000, 100000, 95000):
            continue
        if any(v["result"]["amount"] != x for v in row.values()):
            raise ValueError("reference price")
        catalog.setdefault(
            str(x),
            {
                "step": i,
                "html": row["read"]["result"]["html"],
                "cart": row["cold"]["result"]["amount"],
            },
        )
    return catalog


def run(probe=False):
    before = sources()
    work = ROOT / "artifacts/ow-dropwave-reconnect"
    work.mkdir(exist_ok=True, parents=True)
    catalog = products()
    path = plans()[:26:2] if probe else plans()
    doc = json.loads(
        subprocess.check_output(
            ["node", SCRIPT],
            input=json.dumps({"plans": path, "products": catalog}).encode(),
            cwd=ROOT,
            env={**os.environ, "TMPDIR": str(work)},
            timeout=170,
        )
    )
    if before != sources():
        raise RuntimeError("source changed")
    return {"sources": before, "prior": WARM, "products": catalog} | doc


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        d = run(True)
        print(
            [
                (
                    t["plan"]["name"],
                    t["client"]["received"],
                    len(t["client"]["display"]),
                )
                for t in d["trials"]
            ]
        )
    elif sys.argv[1:] == ["--capture"] and not MAIN.exists():
        data = run()
        with MAIN.open("xb") as f:
            f.write(
                json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
                + b"\n"
            )
        print(sha256(MAIN.read_bytes()).hexdigest())
    else:
        raise SystemExit("Use --probe or --capture with a fresh destination")
