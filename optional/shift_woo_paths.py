"""Reproduce scheduled sale writes through WooCommerce REST and CSV paths."""

import argparse
import hashlib
import json
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools import launch_kit
from tools.sale_times import require

from . import shift_woo as shop

OUT = shop.OUT.with_name("shift-woo-paths.json")


def measure():
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        root = Path(work)
        folder = root / "hints"
        folder.mkdir(mode=0o700)
        cart = root / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        with shop.fixture(folder, cart) as (ask, change):
            start = int(time.time()) + 60
            change(start, start + 100)
            data = ask("shift_store", mode="paths", start=start)
            data["versions"] = ask("versions")
            data["plugin"] = hashlib.sha256(shop.PLUGIN.read_bytes()).hexdigest()
            data["mapper"] = shop.shift_store.launch_store.feed_export.VERSION
            return data


def verify(data):
    shop.check_metadata(data)
    prior = shop.packet(data["initial"])
    require(prior["revision"] == 1 and prior["start"] is not None)
    expected = [
        (route, kind)
        for route in ("put", "batch", "csv")
        for kind in (
            ("z", "offset", "local")
            if route == "csv"
            else ("z", "offset", "local", "gmt", "gmt_offset", "gmt_bare")
        )
    ]
    require([(r["route"], r["kind"]) for r in data["rows"]] == expected)
    require(data["calls"] == 0 and data["mapped"] == len(expected))
    counts = {"put": 0, "batch": 0, "csv": 0}
    base = prior["start"] + 2 * 86400
    for i, row in enumerate(data["rows"]):
        target = base + 63 * i
        kind = row["kind"]

        def iso(stamp, kind=kind):
            d = datetime.fromtimestamp(stamp, timezone.utc)
            if kind in ("local", "offset", "gmt_offset"):
                d = d.astimezone(timezone(timedelta(hours=9)))
            if kind in ("local", "gmt_bare"):
                d = d.replace(tzinfo=None)
            return d.isoformat().replace("+00:00", "Z")

        require(
            row["target"] == target
            and row["from"] == iso(target)
            and row["until"] == iso(target + 930)
        )
        require(
            row["result"]
            == (
                {"updated": [11], "failed": 0, "warnings": 0}
                if row["route"] == "csv"
                else {"status": 200, "id": 11, "error": None}
            )
        )
        require(row["mapper"] == 1)
        require(row["saved"] == [target, target + 930])
        rec = shop.packet(row["record"])
        require(
            rec["revision"] == prior["revision"] + 1
            and rec["start"] == target
            and rec["saved_ms"] >= prior["saved_ms"]
        )
        counts[row["route"]] += 1
        prior = rec
    return counts


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        sample = measure()
        verify(sample)
        OUT.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n")
    print(verify(json.loads(OUT.read_bytes())))
