"""Prepared-desktop repeat. Keep each study and every timing denominator separate."""

import json
import sys
from collections import Counter
from statistics import median

from . import catch_renew_mirror as base
from . import catch_renew_mirror_ready_capture as capture
from .catch_renew_dispatch import need, sha

PINS = {
    "first": "25743208ea92684705a8f8b93410e8aaa0a4b192eb373eeccb3db19ae2058462",
    "repeat": "5ca7e747db1bbfc21378b16074323687eeea7a55c628fc398195428646eeeec2",
}
OUT = capture.path("first").with_name("catch-renew-mirror-ready.json")
MS = base.MS


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    data = json.loads(raw)
    need(data["mode"] == mode and data["sources"] == capture.sources())
    book = data["shop"]
    setup = book["fontSetup"]
    need(len(setup) == 10)
    order = book["public"]["at"] * MS
    for start, stop, size in setup:
        need(order < start < stop < book["runs"][0]["joined"] and size > 0)
        order = stop
    return book


def costs(book, rows):
    """Extra store cost for confirmation. Exclude the independent truth probes."""
    outputs = []
    for i, r in enumerate(rows):
        case = book["runs"][i // 10]
        lane = case["lanes"][i % 10]
        due = case["start"]
        target = case["sku"]
        start = case["sale"][1]
        received = next((x for x in lane["received"] if x[2] == 3), None)
        candidate = lane["candidate"]
        cart = lane["cart"]
        issued = lane["issued"]
        ticks = [
            frame[i % 10][0] for frame in case["frames"] if frame[i % 10][1] == target
        ]
        extra = sum(x[3] + x[4] for x in cart[2]["trace"]) if cart else 0
        need((extra > 0) == r["cart"] and (candidate is not None) == r["candidate"])
        if r["status"] == "shown":
            need(r["latencyMs"] == ticks[0] // MS - due and len(ticks) > 1 and issued)
        outputs.append(
            {
                "cartWire": extra,
                "saleAvailableMs": start // MS - due,
                "deviceAtMs": received[0] // MS - due if received else None,
                "candidateAtMs": candidate[0] // MS - due if candidate else None,
                "cartElapsedMs": (cart[1] - cart[0]) // MS if cart else None,
                "issuedMs": issued[0] // MS - due if issued else None,
                "paintMs": (ticks[0] - issued[0]) // MS if ticks else None,
                "visibleSpanMs": (ticks[-1] - ticks[0]) // MS if ticks else None,
            }
        )
    return outputs


def compute():
    rows = []
    details = []
    setup = []
    for mode in PINS:
        book = read(mode)
        setup.extend((b - a) // MS for a, b, _ in book["fontSetup"])
        study = base.audit(book, mode == "repeat")
        rows.extend(study)
        details.extend(costs(book, study))
    summary = base.summarize(rows)
    for total in summary["totals"]:
        cases = [
            (r, x)
            for r, x in zip(rows, details, strict=True)
            if r["method"] == total["method"] and r["format"] == total["format"]
        ]
        total["cartWire"] = sum(x["cartWire"] for _, x in cases)
        total["httpIncludingCart"] = total["wire"] + total["cartWire"]
        total["issued"] = sum(x["issuedMs"] is not None for _, x in cases)
        total["shownByScene"] = dict(
            Counter(r["scene"] for r, _ in cases if r["status"] == "shown")
        )
    need(len(setup) == 20 and len(details) == len(rows) == 460)
    return json.loads(
        json.dumps(
            {
                "pins": PINS,
                "setupMedianMs": median(setup),
                **summary,
                "rows": rows,
                "timingByRow": details,
            }
        )
    )


def main():
    data = compute()
    raw = (json.dumps(data, indent=2) + "\n").encode()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print("Prepared mirror", len(data["rows"]), sha(raw))


if __name__ == "__main__":
    main()
