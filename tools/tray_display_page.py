"""Package a screen-time replay directly from the local headless buyer trials."""

import argparse
import hashlib
import json
from pathlib import Path

from optional import tray_display as capture
from optional.tray_wire import lab
from tools.sale_times import require, unique

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs/tray-display.ko.html"


def project():
    body = capture.OUT.read_bytes()
    require(hashlib.sha256(body).hexdigest() == capture.PIN)
    data = capture.check(json.loads(body, object_pairs_hook=unique))
    trials = []
    for shop in data["stores"]:
        trial = {}
        for name, row in shop["cases"].items():
            stamps = row["screen"]["stamps"]
            trial[name] = {
                "bytes": row["total"],
                "calls": len(row["checks"]),
                "cells": [stamps.get(sku) for sku in lab.SKUS],
            }
        trials.append(trial)
    return {"stores": trials, "skus": lab.SKUS}


def build():
    template = (HERE / "tray_display.html").read_text()
    script = (HERE / "tray_display_ui.js").read_text()
    data = json.dumps(project(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return template.replace("{{DATA}}", data).replace("{{JS}}", script).encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    data = build()
    if args.check:
        require(data == OUT.read_bytes())
    else:
        OUT.write_bytes(data)
    print("OfferWatch · display", len(data), "bytes")


if __name__ == "__main__":
    main()
