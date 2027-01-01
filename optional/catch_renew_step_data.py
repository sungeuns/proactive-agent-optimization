"""Prepare fixed 100-product CSV panels from locally archived paid prices."""

import csv
import hashlib
import json
from pathlib import Path

from . import catch_renew_calendar as cal
from . import catch_renew_spacing as autumn

check = cal.check
CACHE = cal.ROOT / "artifacts" / "renew-step-panels.json"
PLAN = cal.PLAN.with_name("catch-renew-step-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-step.json")


def panels(lab):
    sources = lab.metadata()[:50]
    paths = {cc: {} for cc in cal.MARKETS}
    stamps = []
    for i, meta in enumerate(sources):
        file = lab.DATA / Path(meta["path"]).name
        check(
            file.stat().st_size == meta["size"] and cal.digest(file) == meta["sha256"]
        )
        stamps.append([cal.stamp(meta[k]) for k in ("start", "end")])
        with file.open(encoding="ascii", newline="") as f:
            rows = csv.reader(f)
            check(next(rows) == cal.source.HEADER)
            for app, cc, cur, reg, sale, pct, free in rows:
                market = paths[cc]
                if i and app not in market:
                    continue
                if (
                    free != "0"
                    or cur != cal.source.REGIONS[cc]
                    or not all(x.isdecimal() for x in (reg, sale, pct))
                ):
                    continue
                r, u, p = int(reg), int(sale), int(pct)
                if not (0 < u <= r and 0 <= p <= 100 and (u < r) == (p > 0)):
                    continue
                path = market.setdefault(app, [])
                check(len(path) <= i)
                if len(path) == i:
                    path.append((r, u))
        if not i:
            for cc, market in paths.items():
                ordered = sorted(
                    market, key=lambda a, m=market: (m[a][0][0] == m[a][0][1], int(a))
                )
                # A complete 100-product prefix suffices. Reject if it cannot be recovered.
                paths[cc] = {a: market[a] for a in ordered[:1000]}
    cal.model.validate_times(stamps)
    result = {}
    for cc, market in paths.items():
        selected = [a for a, v in market.items() if len(v) == 50][:100]
        check(len(selected) == 100)
        result[cc] = [
            [
                end,
                "\n".join(
                    f"{a},{start},{end},{market[a][i][0]},{market[a][i][1]}"
                    for a in selected
                )
                + "\n",
            ]
            for i, (start, end) in enumerate(stamps)
        ]
    return result


def prepare():
    return {"summer": panels(cal), "autumn": panels(autumn)}


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


if __name__ == "__main__":
    check(not CACHE.exists())
    raw = encode(prepare())
    with CACHE.open("xb") as f:
        f.write(raw)
    print(len(raw), hashlib.sha256(raw).hexdigest())
