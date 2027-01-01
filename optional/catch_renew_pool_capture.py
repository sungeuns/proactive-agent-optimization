"""Create a fresh local HTTP receipt for the frozen two-store price replay."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from . import catch_renew_bridge as source
from . import catch_renew_pool_http as http

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/catch-renew-pool-http.json"
SCRIPT = "optional/catch_renew_pool_http.py"
CASES = (
    "normal",
    "coalesced",
    "reject",
    "no_record",
    "stale",
    "missing_header",
    "after_commit",
    "backup_commit",
    "no_start",
    "no_start_commit",
    "already",
    "all_commit",
)
START = (1000, 1520, 1640, 1750, 2600, 3300, 4200, 4550, 4720, 5100, 5600, 5900)
SHORT = (150, 250, 350, 450, 750, 950)


def inputs():
    return {
        name: sha256((ROOT / name).read_bytes()).hexdigest()
        for name in (
            "research/catch-renew-pool-plan.ko.md",
            SCRIPT,
            "optional/catch_renew_pool_capture.py",
            "optional/catch_renew_bridge.py",
        )
    } | source.PINS


def offers(mode):
    shop = source.read(mode)
    runs = {x["scene"]: x for x in shop["runs"]}
    http.require(tuple(sorted(shop["catalog"])) == http.SKU)
    products = []
    for i, name in enumerate(CASES):
        case = runs[name]
        _, rise, high, ok = case["rise"]["updates"][0]
        _, drop, low, stock = case["final"]["updates"][0]
        http.require(ok == stock == 1 and rise < drop < case["expiry"])
        start = START[i] + (drop - rise) % 87
        duration = SHORT[i] if i < len(SHORT) else case["expiry"] - drop
        products.append(
            {
                "sku": http.SKU[i],
                "start": start,
                "until": start + duration,
                "before": high,
                "price": low,
                "available": i != 11,
            }
        )
    return products


def events(products):
    items = []
    for p in products:
        regular = {"sku": p["sku"], "price": p["before"], "until": 0, "available": True}
        sale = {k: v for k, v in p.items() if k not in ("start", "before")}
        items.extend([(0, regular), (p["start"], sale), (p["until"], regular)])
    return sorted(items, key=lambda t: t[0])


def capture():
    # Pass only public product changes into an isolated network namespace.
    before = inputs()
    data = {mode: events(offers(mode)) for mode in source.PINS}
    script = (ROOT / SCRIPT).resolve()
    cmd = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        str(script),
        "/lab.py",
        "/usr/bin/python3",
        "-I",
        "-B",
        "-S",
        "/lab.py",
    ]
    rows = json.loads(subprocess.check_output(cmd, input=http.dump(data), timeout=180))
    http.require(inputs() == before)
    return http.dump({"inputs": before, "traces": rows})


if __name__ == "__main__":
    body = capture()
    if sys.argv[1:] == ["--write"]:
        with RAW.open("xb") as output:
            output.write(body)
    http.require(RAW.read_bytes() == body)
    print("HTTP replay", len(body), sha256(body).hexdigest())
