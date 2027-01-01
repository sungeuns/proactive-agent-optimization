"""Post hoc sensitivity analysis. Vary intent on the same two measured transitions."""

import argparse
import json
from pathlib import Path

from . import catch_origin_woo as origin
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-origin-woo-mix.json"


def encode_labels(skus, native, wanted):
    """A label can flip one SKU or the whole coupon. Prefer narrow edits on ties."""
    domain = set(skus)
    need(len(skus) == len(domain) > 0 and wanted <= domain and type(native) is bool)
    mismatch = domain - wanted if native else wanted
    flip = len(mismatch) > 1 + len(domain - mismatch)
    exceptions = domain - mismatch if flip else mismatch
    return flip, tuple(sorted(exceptions))


def explore(a, b):
    before, after = a["coupon"], b["coupon"]
    for item in (a, b):
        need(all(cart["ok"] and cart["total"] <= 100000 for cart in item["carts"]))
    origin.exact(before["links"], after["links"])
    skus = [sku for _, sku in after["links"]]
    native = before["id"] != after["id"]
    domain = set(skus)
    variants = []
    for size in range(len(skus) + 1):
        wanted = set(skus[:size])
        flip, exceptions = encode_labels(skus, native, wanted)
        selected = {sku for sku in skus if native ^ flip ^ (sku in exceptions)}
        need(selected == wanted)
        default = domain if native else set()
        broad = domain - default
        variants.append(
            {
                "new": size,
                "native_miss": len(wanted - default),
                "native_old": len(default - wanted),
                "flip_miss": len(wanted - broad),
                "flip_old": len(broad - wanted),
                "coupon_edits": int(flip),
                "sku_edits": len(exceptions),
            }
        )
    return variants


def analyze():
    raw = origin.FILE.read_bytes()
    report = json.loads(raw)
    origin.verify(report)
    snapshots = {row["op"]: row for row in report["rows"]}
    return {
        "kind": "post-hoc sensitivity on existing baskets",
        "additional_baskets": 0,
        "source": digest(raw),
        "python": digest(Path(__file__).read_bytes()),
        "reuse": explore(snapshots["init"], snapshots["resume"]),
        "clone": explore(snapshots["rename"], snapshots["clone"]),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    data = analyze()
    if parser.parse_args().write:
        FILE.write_bytes(origin.encode(data) + b"\n")
    origin.exact(json.loads(FILE.read_bytes()), data)
    for k in ("reuse", "clone"):
        print(
            k,
            [
                (v["new"], v["coupon_edits"], v["sku_edits"])
                for v in data[k]
                if v["new"] in (0, 1, 10, 50, 90, 91, 99, 100)
            ],
        )


if __name__ == "__main__":
    main()
