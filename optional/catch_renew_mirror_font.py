"""Reconstruct first-paint timings and paired outcome counts on fresh desktops."""

import json
import sys
from collections import Counter
from itertools import product

from . import catch_renew_mirror as original
from . import catch_renew_mirror_font_capture as capture
from .catch_renew_dispatch import need, sha

PIN = "fd1ff6a5bce941b62f5c503552c3c89c6513b04d43b801eea0da6e1543c86d4c"
OUT = capture.RAW.with_name("catch-renew-mirror-font.json")
MS = original.MS


def compute():
    raw = capture.RAW.read_bytes()
    need(sha(raw) == PIN)
    data = json.loads(raw)
    need(capture.sources() == data["sources"])
    shop = data["shop"]
    rows = original.audit(shop, False, [("normal", "RP-03")] * 4)
    pairs = {}
    for i, row in enumerate(rows):
        n, j = divmod(i, 10)
        case = shop["runs"][n]
        read = case["lanes"][j]
        primed = (
            original.plan.METHODS.index(row["method"])
            + int(row["format"] == "json")
            + n // 2
        ) % 2
        prep = case["setup"][j]
        need(bool(prep) == bool(primed))
        start = case["start"]
        if prep:
            need(0 < prep[0] <= prep[1] < case["joined"] and prep[2] > 0)
        first = length = None
        if read["issued"]:
            t, done, _ = read["issued"]
            need(start * MS <= t <= done)
            times = [f[j][0] for f in case["frames"] if f[j][1] == case["sku"]]
            if times:
                first = (times[0] - t) // MS
                length = (times[-1] - times[0]) // MS
        row.update(
            trial=n + 1,
            policy="primed" if primed else "empty",
            setupMs=(prep[1] - prep[0]) // MS if prep else 0,
            cacheBytes=prep[2] if prep else 0,
            renderDelayMs=first,
            visibleSpanMs=length,
        )
        pairs[n, row["method"], primed] = row["status"] == "shown"
    counted = Counter(
        (pairs[n, k, 0], pairs[n, k, 1])
        for n, k in product(range(4), original.plan.METHODS)
    )
    return {
        "pin": PIN,
        "pairs": {
            "gained": counted[False, True],
            "lost": counted[True, False],
            "both": counted[True, True],
            "neither": counted[False, False],
        },
        "rows": rows,
    }


def main():
    data = compute()
    raw = (json.dumps(data, indent=2) + "\n").encode()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print("Font trial", data["pairs"], sha(raw))


if __name__ == "__main__":
    main()
