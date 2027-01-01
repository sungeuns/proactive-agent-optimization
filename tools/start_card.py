"""Build an offline, manual rehearsal for an already public sale start time."""

import argparse
import json
from datetime import timedelta, timezone
from pathlib import Path

from . import sale_times
from .slot_report import render

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/start-card.ko.html"
TEMPLATE = ROOT / "tools/start-card.tpl"
EXAMPLE = ROOT / "examples/start/binding.json"


def example():
    row = json.loads(EXAMPLE.read_bytes())
    if row.get("publishStart") is not True:
        raise ValueError("Expected the approved synthetic exercise")
    start = sale_times.parse_time(row["savedStart"])
    sku = row["sku"]
    if not sale_times.ID.fullmatch(sku):
        raise ValueError("Invalid synthetic example identifier")
    return {
        "sku": sku,
        "feed": start.astimezone(timezone(timedelta(hours=9))).isoformat(),
        "saved": sale_times.iso(start),
        "at": sale_times.iso(start - timedelta(days=1)),
    }


def generate():
    return render(TEMPLATE, "__PUBLIC_EXAMPLE__", example())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    data = generate()
    if parser.parse_args().check:
        if OUTPUT.read_bytes() != data:
            raise SystemExit("Stale public start card")
    else:
        OUTPUT.write_bytes(data)
