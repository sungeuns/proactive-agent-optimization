"""Post-plan, offline replay of three merchant polling strategies at equal speed."""

import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import product
from unittest.mock import patch

from . import catch_renew_pool as pool
from . import catch_renew_pool_capture as lab
from . import catch_renew_pool_http as http

OUT = lab.RAW.with_name("catch-renew-pool-control.json")
ROUTES = ("sku", "full", "fast")
require = http.require


def compute():
    """Anchor the new comparisons to the original fast HTTP exchange."""
    captured = iter(r for r in pool.audit() if r["route"] == "fast")
    totals = {key: Counter() for key in product(http.SCENARIOS, http.FORMATS, ROUTES)}
    trials = []
    conditions = list(product(http.SCENARIOS, http.FORMATS))
    with patch.object(http, "INTERVAL", http.FAST):
        for mode in pool.MODES:
            offers = lab.offers(mode)
            events = lab.events(offers)
            found, receipts = {}, {}
            for scene, fmt in conditions if mode == "first" else reversed(conditions):
                # Check that changing only the ordinary delta poll interval
                # reproduces every request, response and poll in the fast arm.
                delta = http.run(events, scene, fmt, "changes")
                original = next(captured)
                require(delta | {"route": "fast", "mode": mode} == original)
                for route in ROUTES:
                    row = (
                        original
                        if route == "fast"
                        else (http.run(events, scene, fmt, route) | {"mode": mode})
                    )
                    # trial validates the exact watch IDs and millisecond times
                    # against the sale calendar, independently of the transport.
                    stats, seen = pool.trial(row, offers)
                    sales = [list(pair) for pair in seen]
                    require(found.setdefault(scene, sales) == sales)
                    totals[scene, fmt, route].update(stats)
                    receipts[f"{scene}-{fmt}-{route}"] = row["sha256"]
            trials.append(
                {"mode": mode, "salesFound": found, "exchangeSha256": receipts}
            )
    require(next(captured, None) is None)
    return {
        "kind": "post-plan offline replay",
        "httpSha256": pool.PIN,
        "agentSha256": sha256(
            (lab.ROOT / "tools/offerwatch_renew_pool.py").read_bytes()
        ).hexdigest(),
        "intervalMs": http.FAST,
        "rows": [
            {"scenario": scene, "format": fmt, "route": route, **stats}
            for (scene, fmt, route), stats in totals.items()
        ],
        "trials": trials,
    }


def main():
    require(sys.argv[1:] in ([], ["--write"]))
    data = compute()
    raw = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
    if sys.argv[1:]:
        with OUT.open("xb") as f:
            f.write(raw)
    require(OUT.read_bytes() == raw)
    print("Offline equal-interval replay", data["intervalMs"], sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
