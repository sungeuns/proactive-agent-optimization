"""Verify the no-cart extraction sweep across description lengths and placements."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from itertools import product

from . import markup_channel as channel
from .markup_live import exact, fields, need, parse

PLAN = channel.PLAN.with_name("markup-depth-plan.ko.md")
OUT = channel.OUT.with_name("markup-depth.json")
MEASURED = OUT.parent / "measured" / OUT.name
LENGTHS = (1, 2, 4, 8, 16, 32, 64, 80, 128, 512)
PLACEMENTS = ("summary", "lead", "tail")
SHIPPING = (4000, 2500)


def observation(arms, length, shipping, mode, index):
    fields(arms, channel.VARIANTS)
    counts = Counter(triplets=1)
    previous = 0
    cart = {"unit": 97500, "shipping": shipping}
    for variant in channel.VARIANTS:
        entry = arms[variant]
        need(isinstance(entry, dict))
        meta = entry.copy()
        size = meta.pop("input", None)
        standalone = meta.pop("standalone", None)
        normalized = channel.digest(meta.pop("normalized", None))
        need(type(size) is int and previous < size <= 800 * 1024)
        previous = size
        channel.remember(index, ("input", length, shipping, variant), size)
        need(type(standalone) is bool)
        # The standalone test in this sweep matches only the expected sentence.
        seen = channel.quote("line" if standalone else "unknown", cart)
        channel.extracted((mode, shipping), meta, seen, cart, index)
        channel.remember(index, ("raw", meta["sha256"]), normalized)
        # The sample replacement is exactly six ASCII bytes on both sides.
        channel.remember(index, ("output", normalized), (meta["bytes"], meta["ld"]))
        channel.remember(
            index,
            ("normalized", normalized, shipping),
            (standalone, meta["quotes"]),
        )
        counts.update(
            n=1,
            quotes_present=int(meta["quotes"] > 0),
            standalone=int(standalone),
            truncated=int(meta["truncated"]),
            ld=int(meta["ld"]),
        )
    for key, metric in (("sha256", "raw_equal"), ("normalized", "normalized_equal")):
        counts[metric] = int(len({arm[key] for arm in arms.values()}) == 1)
    return counts


def audit(data):
    fields(data, ("plan_sha256", "version", "gets", "orders", "cartCount", "rows"))
    need(data["plan_sha256"] == sha256(PLAN.read_bytes()).hexdigest())
    need(data["version"] == channel.VERSION and isinstance(data["rows"], list))
    exact([data["orders"], data["cartCount"]], [0, 0])
    groups, index, totals = {}, {}, Counter()
    schedule = product(LENGTHS, PLACEMENTS, SHIPPING, channel.MODES)
    for row, expected in zip(data["rows"], schedule, strict=True):
        fields(row, ("length", "placement", "shipping", "mode", "arms"))
        exact([row["length"], row["placement"], row["shipping"], row["mode"]], expected)
        length, placement, shipping, mode = expected
        counts = observation(row["arms"], length, shipping, mode, index)
        groups.setdefault((length, placement), Counter()).update(counts)
        totals.update(counts)
    exact(data["gets"], totals["n"])
    return {
        **data,
        "totals": totals,
        "rows": [
            {"length": length, "placement": placement, **counts}
            for (length, placement), counts in groups.items()
        ],
    }


def report():
    raw = MEASURED.read_bytes()
    return {"measured_sha256": sha256(raw).hexdigest(), **audit(parse(raw))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print("Description sweep verified", doc["totals"])


if __name__ == "__main__":
    main()
