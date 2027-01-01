"""Independent accounting of the three-way crossover through to framebuffer samples."""

import base64
import json
import sys
import zlib
from collections import Counter
from datetime import datetime
from statistics import median

from . import catch_renew_clock_capture as capture
from . import catch_renew_clock_cases as plan
from . import catch_renew_crossing_woo as wc
from .catch_renew_shelfstart_woo import check, digest, same

PINS = {
    "first": "50151b2c04954e2330e579d8961524600f5825bd58bf0e4da7cf84bcc7e9d20b",
    "repeat": "e9aed272dc95b22cac4aba3f26d354e36bbd92c9411e411c6555384314191e8f",
}
MS = 1000000
OUT = capture.path("first").with_name("catch-renew-clock.json")


def load(mode):
    data = capture.path(mode).read_bytes()
    check(digest(data) == PINS[mode], "record changed")
    parsed = json.loads(data)
    same(parsed["mode"], mode, "mode")
    same(parsed["sources"], capture.sources(), "source drift")
    return parsed["shop"]


def images(shop):
    keys = {
        "blank",
        "OW-A/99000",
        "OW-B/100000",
        "OW-B/99000",
        "OW-C/99000",
        "OW-F/99000",
    }
    check(set(shop["images"]) == keys, "images missing")
    raw = {
        k: zlib.decompress(base64.b64decode(x, validate=True))
        for k, x in shop["images"].items()
    }
    check(
        len(set(raw.values())) == 6
        and all(len(p) == 620 * 170 * 4 for p in raw.values()),
        "invalid bitmap",
    )
    same(shop["templates"], {digest(v): k for k, v in raw.items()}, "screen labels")


def check_pages(record):
    scene = record["scene"]
    offsets = plan.SCENES[scene]
    check(len(record["lanes"]) == 8, "group count")
    rows = [record[x] for x in ("signup", "missing", "sale")]
    # Independent price table in thousands. No parser or per-agent state is used as truth.
    mid = 96 if scene == "direct" else 97
    b = 95 if scene == "direct" else 96
    f = 95 if scene == "fee" else 96
    expected = [
        [96, 96, 96, 95, 96, 96, 96, 96],
        [96, mid, 96, 97, 96, 96, 96, 96],
        [95, b, 95, 95, 95, f, 95, 97],
    ]
    start = rows[-1]["base"] * 1000
    for i, page in enumerate(rows):
        check(tuple(page["catalog"]) == plan.SKUS, "catalog keys")
        check(
            page["state"]["at"] <= page["ready"] < page["base"] * 1000,
            "page chronology",
        )
        same(
            page["state"]["counts"],
            [2, 2, int(scene == "held" and i == 2)],
            "held stock",
        )
        deltas = (*offsets, 6, 6, 2, 6, 6) if i == 2 else [30] * 8
        for p, x, delta in zip(
            page["catalog"].values(), expected[i], deltas, strict=True
        ):
            off = p["offer"]
            iso = datetime.fromisoformat(off["validThrough"].replace("Z", "+00:00"))
            check(
                iso.tzinfo is not None
                and iso.timestamp() == page["base"] + delta == p["until"] // 1000,
                "expiry",
            )
            check(
                p["until"] % 1000 == 0 and p["unit"] == x * 1000 == int(off["price"]),
                "public price",
            )
            check(
                off["availability"].endswith("/InStock")
                and off["priceCurrency"] == "KRW",
                "delivery",
            )
    for r in record["lanes"]:
        check(
            rows[0]["ready"]
            <= r["joined"]
            < rows[1]["ready"]
            <= r["withdrawn"]
            < rows[2]["ready"]
            < start
            <= r["ready"] // MS,
            "consent order",
        )
        pages = rows if r["history"] else rows[::2]
        size = sum(plan.read(p, r["format"], r["timed"])[2] for p in pages)
        same(size, r["bytes"], "price bytes")
    return start


def quote(entry, earliest, metrics):
    a, b, x = entry
    check(earliest <= a and 0 < x["ns"] <= b - a and x["arm"] == "one", "cart timing")
    wc.audit_trace(x, [["POST", "lab-quote", 200]], 0, metrics)
    return x["bill"]


def check_quote(bill, scene, k, p, received):
    if k == "OW-C" and scene == "held":
        same(bill, {"status": 400, "error": wc.HELD}, "reservation check")
        return False
    check(bill["status"] == 201, "unexpected status")
    unit = bill["unit"]
    fee = int(k == "OW-F" and scene == "fee")
    check(
        unit == p["unit"] or (received >= p["until"] * MS and unit == 120000),
        "quoted item",
    )
    same(
        bill,
        {
            "status": 201,
            "unit": unit,
            "shipping": 4000,
            "fee": fee,
            "total": unit + 4000 + fee,
        },
        "delivery",
    )
    return bill["total"] == p["unit"] + 4000


def candidates(scene, history):
    return (
        ["OW-A", "OW-C"]
        + (["OW-B"] if history or scene == "direct" else [])
        + (["OW-F"] if scene == "fee" else [])
    )


def attempts(row, scene, products, start, frames, metrics, idx):
    pending = sorted(candidates(scene, row["history"]))
    same(row["pending"], pending, "MCP matches")
    previous = row["ready"]
    sent = {}
    results = Counter()
    check(len(row["turns"]) == 3, "budget")
    for j, turn in enumerate(row["turns"]):
        when = turn["at"]
        check(when >= max(previous, (start + 100 + 2000 * j) * MS), "slot order")
        allowed = [
            k
            for k in pending
            if not row["timed"] or products[k]["until"] > when // MS + 1000
        ]
        if not allowed:
            same(turn, {"at": when}, "unexpected work")
            continue
        k = min(
            allowed,
            key=lambda key: (products[key]["until"] if row["timed"] else 0, key),
        )
        pending.remove(k)
        same(turn["sku"], k, "cart selection")
        results["checks"] += 1
        p = products[k]
        reply = quote(turn["cart"], when, metrics)
        a, b = turn["cart"][:2]
        good = check_quote(reply, scene, k, p, b)
        previous = turn["after"]
        check(b <= previous, "re-read timing")
        if "ok" not in turn:
            check(
                previous // MS + 1000 >= p["until"] - 2 and "issued" not in turn,
                "missing confirmation",
            )
            results["lateCheck"] += 1
            continue
        same(turn["ok"], good, "confirmation")
        if not good:
            check("issued" not in turn, "bad cart")
            results["rejected"] += 1
            continue
        if "issued" not in turn:
            results["lateCheck"] += 1
            continue
        a, b, h = turn["issued"]
        check(
            previous <= a <= b and a // MS + 1000 <= p["until"] and h > 0,
            "notification order",
        )
        tag = f"{k}/{reply['total']}"
        check(tag not in sent and k != "OW-F", "invalid notification")
        sent[tag] = a
        previous = b
    results["sent"] = len(sent)
    last = start * MS
    found = {}
    gaps = []
    check(len(frames) == 245 and all(len(group) == 8 for group in frames), "samples")
    for n, group in enumerate(frames):
        when, key = group[idx]
        check(when >= max(last, (start + n * 25) * MS), "sample time")
        gaps.append(when - last)
        last = when
        if key == "unknown":
            results["unknownFrames"] += 1
        elif key != "blank":
            check(key in sent and when >= sent[key], "unissued pixels")
            found.setdefault(key, []).append(when)
    check(frames[0][idx][1] == frames[-1][idx][1] == "blank", "screen boundary")
    visible = {}
    for label, points in found.items():
        sku = label.split("/")[0]
        cutoff = products[sku]["until"] * MS
        first = points[0]
        end = points[-1]
        longest = 0
        start_run = last_seen = first
        for t in points:
            if t >= cutoff:
                results["lateFrames"] += 1
                continue
            if t - last_seen > 100 * MS:
                start_run = t
            longest = max(longest, t - start_run)
            last_seen = t
        if first < cutoff:
            visible[sku] = [first - start * MS, end - start * MS, longest]
            results["sustained"] += int(longest >= 500 * MS and end < cutoff)
    results["shown"] = len(visible)
    return {
        "visible": visible,
        "counts": dict(results),
        "gapNs": max(gaps),
        "bytes": row["bytes"],
    }


def name(fmt, timed, history):
    return "-".join(
        [fmt, "exact" if timed else "plain", "history" if history else "latest"]
    )


def audit(shop, rep):
    wc.validate_install(shop)
    images(shop)
    remaining = iter(shop["metrics"])
    out = {}
    same(
        [row["scene"] for row in shop["cases"]],
        list(plan.SCENES)[:: (-1 if rep else 1)],
        "scenes",
    )
    for j, record in enumerate(shop["cases"]):
        scene = record["scene"]
        start = check_pages(record)
        products = record["sale"]["catalog"]
        previous = record["sale"]["ready"] * MS
        same(
            list(record["proof"]), ["OW-A", "OW-B", "OW-C", "OW-F"], "validation carts"
        )
        for k, entry in record["proof"].items():
            reply = quote(entry, previous, remaining)
            previous = entry[1]
            good = check_quote(reply, scene, k, products[k], entry[1])
            check(
                previous < start * MS
                and good == ((scene, k) not in (("held", "OW-C"), ("fee", "OW-F"))),
                "cart truth",
            )
        out[scene] = {}
        for i, row in enumerate(record["lanes"]):
            group = plan.arm(i, j, rep)
            same([row[k] for k in ("format", "timed", "history")], list(group), "arm")
            out[scene][name(*group)] = attempts(
                row, scene, products, start, record["frames"], remaining, i
            )
    check(next(remaining, None) is None, "extra cart log")
    return out


def compute():
    records = [audit(load(mode), bool(i)) for i, mode in enumerate(("first", "repeat"))]
    summary = {}
    for subset in ["main", "tie", "held", "fee", "direct"]:
        summary[subset] = {}
        for group in plan.GROUPS:
            key = name(*group)
            rows = [
                rows[key]
                for trial in records
                for scene, rows in trial.items()
                if (scene in plan.MAIN if subset == "main" else scene == subset)
            ]
            count = Counter()
            for row in rows:
                count.update(row["counts"])
            first = [v[0] for row in rows for v in row["visible"].values()]
            summary[subset][key] = {
                "eligible": len(rows) * (2 if subset == "held" else 3),
                "maxGapNs": max(r["gapNs"] for r in rows),
                "medianNs": int(median(first)) if first else None,
                "bytes": sum(r["bytes"] for r in rows),
                **count,
            }
    paired = {}
    for i, factor in enumerate(("json", "exact", "history")):
        deltas = Counter()
        for group in plan.GROUPS:
            if group[i] == ("json" if i == 0 else True):
                continue
            flip = list(group)
            flip[i] = "json" if i == 0 else True
            for trial in records:
                for scene in plan.MAIN:
                    before = trial[scene][name(*group)]["visible"]
                    after = trial[scene][name(*flip)]["visible"]
                    for k in plan.SKUS[:3]:
                        deltas[
                            ("yes" if k in before else "no")
                            + "-"
                            + ("yes" if k in after else "no")
                        ] += 1
        paired[factor] = dict(deltas)
    return {"summary": summary, "paired": paired, "records": records}


def main():
    doc = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(doc, f, indent=2, sort_keys=True)
    same(json.loads(OUT.read_bytes()), doc, "report changed")
    print(
        "On time",
        {k: r["shown"] for k, r in doc["summary"]["main"].items()},
        doc["paired"],
    )


if __name__ == "__main__":
    main()
