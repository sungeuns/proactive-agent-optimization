"""Independently calculate a bounded area score, then audit the fresh-store and edge tests."""

import json
from hashlib import sha256

from . import catch_renew_firstagain_area_capture as cap
from . import catch_renew_firstagain_peaks as baseline

need = baseline.need
OUT = baseline.OUT.with_name("catch-renew-firstagain-area.json")
RAW = baseline.RAW.with_name(OUT.name)
PIN = "99f07cbf7e96b399e24bfa1e93a811d25b08a3b81c24fb5858d407153d67153b"
old_publish = baseline.peaks.publish


def publish(rows, new, policy):
    if policy == "anchor":
        return old_publish(rows, new, policy)
    need(
        policy == "high" and len(rows) <= 8 and (not rows or new[0] == rows[-1][0] + 1)
    )

    def amount(r):
        return r[2] + r[3]

    keep = [r for r in rows if amount(r) > amount(new)] + [new]
    if len(keep) == 9:

        def score(i):
            older = keep[i - 1][0] if i else 0
            return (keep[i][0] - older) * (amount(keep[i]) - amount(keep[i + 1]))

        keep.pop(min(range(8), key=score))
    return keep


def summarize(data):
    need(data["sources"] == cap.sources())
    total = {}
    details = {}
    setups = [
        ("matched", "high", baseline.live.CASES),
        ("thinAnchor", "anchor", cap.area.CASES),
        ("thinArea", "high", cap.area.CASES),
    ]
    for shop, (label, method, cases) in zip(data["stores"], setups, strict=True):
        total[label], details[label] = baseline.audit(
            shop, method, advance=publish, scenarios=cases
        )
    return {"pin": PIN, "total": total, "cases": details, "browser": data["browser"]}


def frozen():
    data = RAW.read_bytes()
    need(sha256(data).hexdigest() == PIN)
    return json.loads(data, object_pairs_hook=baseline.live.app.unique)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
