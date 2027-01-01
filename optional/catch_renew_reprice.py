"""Offline cross-check of change events, WooCommerce receipts, MCP reads and displays."""

import base64
import json
import sys
import zlib
from collections import Counter
from itertools import product
from statistics import median

from tools import offerwatch_renew_reprice as link

from . import catch_renew_crossing_woo as wc
from . import catch_renew_reprice_capture as capture
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

OUT = capture.path("first").with_name("catch-renew-reprice.json")
PINS = {
    "first": "70eae21768fec36c05f2075a3814f417cd782241635ceb01e6f4f775b125cddc",
    "repeat": "b5bde2786ef0911962361ba52ef034c8fedcb5dce4863f07cb4b3f0a76cfaafe",
}
MS = 10**6
ITEMS = [f"RP-{k:02d}" for k in range(1, 13)]
ZONE = "63122"
METHODS = ["current", "one", "named", "all", "before"]
ORDER = list(product(("html", "json"), METHODS))
SCENES = [("normal", k) for k in ITEMS] + list(
    zip(
        ("silent", "wrong", "flat", "withdraw", "late", "after"),
        ITEMS[1:7],
        strict=True,
    )
)


def read(key):
    raw = capture.path(key).read_bytes()
    need(sha(raw) == PINS[key])
    d = json.loads(raw)
    need(d["mode"] == key and d["sources"] == capture.sources())
    return d["shop"]


def cart(entry, earliest, fee, metrics):
    t, end, x = entry
    need(earliest <= t and end - t >= x["ns"] and x["arm"] == "one")
    same(
        x["bill"],
        {
            "unit": 96000,
            "shipping": 4000 + fee,
            "fee": 0,
            "total": 100000 + fee,
            "status": 201,
        },
        "actual cart",
    )
    wc.audit_trace(x, [["POST", "lab-quote", 200]], 0, metrics)
    return end


def edited(event, at, sku, rise, extra, area=ZONE):
    rule = [sku, ZONE, extra]
    need(event["before"] >= at // MS and event["after"] >= event["before"])
    need(
        event["was"] == ([] if rise else rule)
        and event["saved"] == (rule if rise else [])
    )
    need(event["legacy"] == [])
    same(event["events"], ["fee"] if area else [], "fee event")
    same(event["scopes"], [[sku, area]] if area else [], "public scope")
    return event["after"] * MS


def visible(r, frames, start, sku, eligible):
    count = longest = 0
    previous = start
    first = last = head = None
    unknown = False
    for j, frame in enumerate(frames):
        need(len(frame) == 10)
        t, label = frame[r["screen"]]
        need(
            t >= max(previous, start + j * 25 * MS)
            and label in ("blank", "unknown", sku)
        )
        unknown |= label == "unknown" or t - previous > 150 * MS
        if label == sku:
            need(r["issued"] and r["issued"][0] <= t)
            if head is None:
                head = t
                count += 1
            if first is None:
                first = t
            longest = max(longest, t - head)
            last = t
        else:
            head = None
        previous = t
    need(len(frames) == 166)
    if unknown:
        return "unknown", None
    if count == 0:
        return ("miss" if eligible else "quiet"), None
    if count != 1 or not eligible:
        return "wrong", None
    if longest < 1000 * MS or not any(
        last < row[r["screen"]][0] < start + 4000 * MS
        and row[r["screen"]][1] == "blank"
        for row in frames
    ):
        return "short", None
    return "shown", (first - start) // MS


def window(case, previous, n, reverse, metrics):
    sku, mode = case["sku"], case["scene"]
    start = case["start"] * MS
    expiry = case["start"] + 4000
    need(
        list(case["base"]) == ITEMS
        and list(case["truth"]) == (ITEMS[::-1] if reverse else ITEMS)
    )
    for key in ITEMS:
        previous = cart(case["base"][key], previous, 0, metrics)
    extra = int(mode != "flat")
    area = None if mode == "silent" else "04524" if mode == "wrong" else ZONE
    tick = edited(case["signal"], previous, sku, True, extra, area)
    for k, v in case["truth"].items():
        tick = cart(v, tick, int(k == sku) * extra, metrics)
    tick = cart(case["other"], tick, 0, metrics)
    if mode != "after":
        tick = cart(case["pre"], tick, extra, metrics)
    tick = edited(case["clear"], tick, sku, False, extra)
    if mode == "after":
        tick = cart(case["pre"], tick, 0, metrics)
    tick = cart(case["low"], tick, 0, metrics)
    if mode == "late":
        tick = edited(case["edit"], tick, sku, True, 1)
    else:
        need(case["edit"] is None and case["reset"] is None)
    need(cart(case["proof"], tick, int(mode == "late"), metrics) < start)
    need(len(case["lanes"]) == 10)
    eligible = mode not in ("withdraw", "late", "flat")
    current = case["low"][1] // MS
    records = []
    for i, r in enumerate(case["lanes"]):
        fmt, method = ORDER[(i + n) % 10] if not reverse else ORDER[9 - (i + n) % 10]
        need((r["format"], r["method"], r["screen"]) == (fmt, method, i))
        data = [["Demo", sku, ZONE, 3, current, 96000, 4000, 1, expiry]]
        high = None
        if method == "before":
            high = case["pre"]
        elif (
            (method == "named" and area == ZONE)
            or method == "all"
            or (method == "one" and sku == ITEMS[0])
        ):
            high = case["truth"][sku]
        if high:
            data.insert(
                0,
                [
                    "Demo",
                    sku,
                    ZONE,
                    2,
                    high[1] // MS,
                    96000,
                    high[2]["bill"]["shipping"],
                    1,
                    current,
                ],
            )
        packet = link.pack(data, fmt)
        need(
            len(packet) == r["bytes"]
            and sha(packet) == r["sha"]
            and link.unpack(packet, fmt) == data
        )
        need(start <= r["start"] <= r["published"] <= r["at"])
        expect = bool(high and data[0][6] > 4000 and mode != "withdraw")
        want = (
            [{"sku": sku, "revision": 3, "total": 100000, "until": expiry}]
            if expect
            else []
        )
        same(r["items"], want, "diagnostic MCP result")
        need(type(r["woke"]) is bool and (not r["woke"] or expect))
        end = None
        if r["cart"]:
            need(r["woke"] and r["again"] == want)
            end = cart(r["cart"], r["at"], int(mode == "late"), metrics)
        else:
            need(r["again"] is None)
        if r["issued"]:
            t, done, hint = r["issued"]
            need(
                end
                and end <= t <= done
                and hint > 0
                and t < start + 2551 * MS
                and mode != "late"
            )
        outcome, lag = visible(r, case["frames"], start, sku, eligible)
        checks = {
            "before": 1,
            "current": 0,
            "one": 1,
            "named": int(area == ZONE),
            "all": 12,
        }[method]
        records.append(
            {
                "scene": mode,
                "sku": sku,
                "format": fmt,
                "method": method,
                "burden": checks,
                "eligible": eligible,
                "bytes": r["bytes"],
                "woke": r["woke"],
                "cart": bool(end),
                "sent": bool(r["issued"]),
                "screen": outcome,
                "firstMs": lag,
                "wakeMs": (r["at"] - start) // MS if r["woke"] else None,
                "publicAgeMs": case["start"] - current,
            }
        )
    end = max(x[0] for x in case["frames"][-1])
    if mode == "late":
        end = edited(case["reset"], end, sku, False, 1)
    return records, end


def audit(shop, rev):
    wc.validate_install(shop)
    need(
        list(shop["catalog"]) == ITEMS
        and len(set(shop["catalog"].values())) == len(ITEMS)
    )
    need(set(shop["images"]) == set(ITEMS) | {"blank"})
    stamps = {}
    for name, s in shop["images"].items():
        raw = zlib.decompress(base64.b64decode(s, validate=True))
        need(len(raw) == 620 * 170 * 4)
        stamps[sha(raw)] = name
    need(stamps == shop["templates"] and len(stamps) == 13)
    metrics = iter(shop["metrics"])
    time = shop["public"]["at"] * MS
    rows = []
    for n, (run, key) in enumerate(
        zip(shop["runs"], SCENES[::-1] if rev else SCENES, strict=True)
    ):
        need((run["scene"], run["sku"]) == key)
        records, time = window(run, time, n, rev, metrics)
        rows.extend(records)
    need(next(metrics, None) is None)
    return rows


def recap(rows):
    shown = [r["firstMs"] for r in rows if r["screen"] == "shown"]
    return {
        "cases": len(rows),
        "screens": dict(Counter(r["screen"] for r in rows)),
        "medianMs": median(shown) if shown else None,
        **{
            k: sum(x[k] for x in rows)
            for k in ("burden", "bytes", "eligible", "woke", "cart", "sent")
        },
    }


def payload(*, pins=PINS, fetch=read):
    rows = [
        {"store": key, **r}
        for i, key in enumerate(pins)
        for r in audit(fetch(key), bool(i))
    ]
    return {
        "sources": pins,
        "runs": rows,
        "ordinary": {
            m: {
                fmt: recap(
                    [
                        r
                        for r in rows
                        if r["scene"] == "normal"
                        and r["method"] == m
                        and r["format"] == fmt
                    ]
                )
                for fmt in ("html", "json")
            }
            for m in METHODS
        },
        "controls": {
            s: {
                m: recap([r for r in rows if r["scene"] == s and r["method"] == m])
                for m in METHODS
            }
            for s, _ in SCENES[12:]
        },
        "total": recap(rows),
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "replay")
    print("reprice", result["total"])


if __name__ == "__main__":
    main()
