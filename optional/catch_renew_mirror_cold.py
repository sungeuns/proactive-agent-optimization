"""Reconstruct display timeouts and paired outcome counts on fresh desktops."""

import json
import sys
from collections import Counter
from itertools import product

from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_mirror as original
from . import catch_renew_mirror_cold_capture as capture
from .catch_renew_dispatch import need, sha

PIN = "0c9beb6270ad51f2ae384c2104fe334b210c1aed5f597ce090c54b240f4d1b76"
OUT = capture.RAW.with_name("catch-renew-mirror-cold.json")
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
        adaptive = (
            original.plan.METHODS.index(row["method"])
            + int(row["format"] == "json")
            + n
        ) % 2
        stamp = case["timeouts"][j]
        first = length = None
        if stamp:
            now, timeout = stamp
            t, done, _ = read["issued"]
            need(t // MS <= now <= done // MS)
            need(timeout == (duration(case["start"] + 4000, now) if adaptive else 1190))
            times = [f[j][0] for f in case["frames"] if f[j][1] == case["sku"]]
            if times:
                first = (times[0] - t) // MS
                length = (times[-1] - times[0]) // MS
        else:
            need(read["issued"] is None)
        row.update(
            trial=n + 1,
            policy="adaptive" if adaptive else "fixed",
            timeoutMs=stamp[1] if stamp else None,
            renderDelayMs=first,
            visibleSpanMs=length,
        )
        pairs[n, row["method"], adaptive] = row["status"] == "shown"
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
    print("Cold start", data["pairs"], sha(raw))


if __name__ == "__main__":
    main()
