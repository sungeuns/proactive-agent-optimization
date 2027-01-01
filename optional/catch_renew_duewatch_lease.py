"""Audit late pixel samples relative to an actual local file replacement."""

import json

from . import catch_renew_duewatch as primary
from . import catch_renew_duewatch_lease_capture as capture
from .catch_renew_crossing_woo import check, digest, same
from .catch_renew_wave import MS

PIN = "3d6dc2f9a3a43b733616edabf63ddeca157ce39294333c754448309c9734017c"


def cases():
    repeat = primary.load("repeat")
    receipt = repeat["changes"][3]["received"]
    intervals = sorted(
        receipt - cart["issue"][0] // MS
        for r in repeat["requests"]
        for cart in r["carts"]
        if "issue" in cart and cart["cart"]["result"]["sku"] == "OW-B"
    )[:3]
    same(intervals, [616, 676, 755], "observed gaps")
    return [
        ("stable", 0),
        *(("held", n) for n in intervals),
        ("revoked", 200),
        ("changed", 200),
        ("other", 200),
        ("invalid", 200),
        ("revoked", -100),
    ]


def audit(doc):
    same(doc["sources"], capture.sources(), "capture sources")
    a, b = doc["templates"]
    same(a, b, "virtual displays")
    same(sorted(a.values()), ["blank", "exact", "wrong"], "templates")
    result = []
    for (mode, delay), r in zip(cases(), doc["trials"], strict=True):
        same([r["mode"], r["delay"]], [mode, delay], "time")
        start = r["start"]
        active = mode not in ("stable", "other")
        if mode == "stable":
            same(r["change"], None, "stable")
            cutoff = start + 1000 * MS
        else:
            begin, stop = r["change"]
            check(
                start + delay * MS <= begin <= stop < start + (delay + 50) * MS,
                "change",
            )
            cutoff = stop if active else start + 1000 * MS
        same(len(r["frames"]), 103, "frames")
        scores = []
        for i, (e, frames) in enumerate(
            zip(r["events"], zip(*r["frames"], strict=True), strict=True)
        ):
            if delay < 0:
                same(e, {"issue": None, "clear": None, "state": "skip"}, "withdrawn")
            else:
                before, after, key, timeout = e["issue"]
                check(
                    start <= before <= after < start + 100 * MS
                    and key > 0
                    and timeout == 760,
                    "opening",
                )
                if i:
                    c, d, tag = e["clear"]
                    check(after < c <= d and tag == key, "close")
                    check((begin if active else start + 750 * MS) <= c, "after update")
                    same(e["state"], "changed" if active else "elapsed", "cleanup")
                else:
                    same([e["state"], e["clear"]], ["fixed", None], "control")
            first = last = None
            run = over = late = unknown = 0
            for tick, (ns, pixel) in enumerate(frames, -2):
                check(
                    start + tick * 10 * MS <= ns and (not last or ns > last),
                    "sample clock",
                )
                check(pixel in ("blank", "exact", "unknown"), "other product")
                if pixel != "exact":
                    unknown += int(pixel == "unknown")
                    first = None
                else:
                    check(delay >= 0 and before <= ns, "unexpected display")
                    if not first or ns - last > 100 * MS:
                        first = ns
                    if ns < cutoff:
                        run = max(run, (ns - first) // MS)
                    else:
                        late += 1
                        over = max(over, (ns - cutoff) // MS)
                last = ns
            scores.append(
                {
                    "beforeMs": run,
                    "overMs": over,
                    "lateFrames": late,
                    "unknown": unknown,
                }
            )
        result.append([mode, delay, *scores])
    return result


def compute():
    raw = capture.OUT.read_bytes()
    same(digest(raw), PIN, "receipt")
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(PIN, compute())
