"""Independent accounting of the fee experiment through to framebuffer samples."""

import base64
import json
import sys
import zlib
from collections import Counter
from datetime import datetime
from statistics import median

from . import catch_renew_charge_capture as capture
from . import catch_renew_charge_cases as plan
from . import catch_renew_crossing_woo as wc
from .catch_renew_shelfstart_woo import check, digest, same

PINS = {
    "first": "85629f5cbb200c2d9a38d59ff5e0030973884ebd3dce71315ae2f25619a6e7e2",
    "repeat": "e9122fb474dedb51ee7583bd1bc6b18fd02faff9bce04d1047ea3708a1f5ecb0",
}
MS = 1000000
OUT = capture.path("first").with_name("catch-renew-charge.json")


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
        "OW-F/99001",
        "OW-F/99500",
        "OW-F/100000",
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
        len(set(raw.values())) == 8
        and all(len(p) == 620 * 170 * 4 for p in raw.values()),
        "invalid bitmap",
    )
    same(shop["templates"], {digest(v): k for k, v in raw.items()}, "screen labels")


def check_pages(record):
    scene = record["scene"]
    loose, old, current, actual, b = plan.ALL[scene]
    check(len(record["lanes"]) == 10, "group count")
    rows = [record["signup"], record["sale"]]
    check(
        (record["refresh"] is not None) == (old != current)
        and (record["drift"] is not None) == (current != actual),
        "change",
    )
    version = rows[0]["fee_revision"]
    last = 0
    for key, fee in zip(
        ("initial", "notice", "refresh", "drift"),
        (0, old, current, actual),
        strict=True,
    ):
        entry = record[key]
        if not entry:
            continue
        same(
            entry,
            {
                "sku": "OW-F",
                "zone": "04524",
                "quantity": 1,
                "fee": fee,
                "revision": version,
                "at": entry["at"],
            },
            "public fee",
        )
        check(last <= entry["at"], "fee order")
        last = entry["at"]
        version += 1
    same(
        rows[1]["fee_revision"],
        rows[0]["fee_revision"] + 1 + int(old != current),
        "fee version",
    )
    check(
        record["initial"]["at"] <= rows[0]["ready"]
        and (record["refresh"] or record["notice"])["at"] <= rows[1]["ready"],
        "publication",
    )
    if record["drift"]:
        check(record["drift"]["at"] >= rows[1]["ready"], "late change")
    expected = [
        [96, 96, 96, 96, 96, 96 + int(loose), 96, 96],
        [95, 95 if b else 96, 95, 96, 97, 95, 95, 96],
    ]
    start = rows[-1]["base"] * 1000
    for i, page in enumerate(rows):
        check(tuple(page["catalog"]) == plan.old.SKUS, "catalog keys")
        check(
            page["state"]["at"] <= page["ready"] < page["base"] * 1000,
            "page chronology",
        )
        same(page["state"]["counts"], [2, 2, int(i and scene == "held")], "reservation")
        deltas = (
            ([2, 4, 6, 6, 6, 6, 6, 6] if scene == "last" else [6, 6, 4, 6, 6, 2, 6, 6])
            if i
            else [30] * 8
        )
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
            <= record["notice"]["at"]
            <= r["withdrawn"]
            < rows[1]["ready"]
            < start
            <= r["ready"] // MS,
            "consent order",
        )
        size = sum(
            plan.read(p, r["format"], r["method"], record["notice"] if i else None)[2]
            for i, p in enumerate(rows)
        )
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
    fee = plan.ALL[scene][3] if k == "OW-F" else 0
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
    return bill["total"] <= limit(scene, k)


def limit(scene, k):
    return 100000 if k == "OW-F" and plan.ALL[scene][0] else 99000


def price(scene, k, method, products):
    _, old, current, _, _ = plan.ALL[scene]
    use = method in ("posted", "both") or (method == "versioned" and old == current)
    return products[k]["unit"] + 4000 + (old if k == "OW-F" and use else 0)


def attempts(row, scene, products, start, frames, metrics, idx):
    method = row["method"]
    pending = sorted(
        k for k in plan.TARGETS if price(scene, k, method, products) <= limit(scene, k)
    )
    same(row["pending"], pending, "MCP matches")
    previous = row["ready"]
    sent = {}
    results = Counter()
    check(len(row["turns"]) == 3, "budget")
    for j, turn in enumerate(row["turns"]):
        when = turn["at"]
        check(when >= max(previous, (start + 100 + 2000 * j) * MS), "slot order")
        allowed = [k for k in pending if products[k]["until"] > when // MS + 1000]
        if not allowed:
            same(turn, {"at": when}, "unexpected work")
            continue
        k = min(
            allowed,
            key=lambda key: (products[key]["until"], key),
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
        expected = price(scene, k, method, products)
        same(turn["estimate"], expected, "agent estimate")
        exact = reply.get("total") == expected
        good = good and (exact or method in ("recheck", "both", "versioned"))
        same(turn["ok"], good, "confirmation")
        same(turn["revised"], good and not exact, "correction")
        results["revised"] += int(turn["revised"])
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
        check(tag not in sent, "invalid notification")
        sent[tag] = a
        previous = b
    results["sent"] = len(sent)
    last = start * MS
    found = {}
    gaps = []
    check(len(frames) == 245 and all(len(group) == 10 for group in frames), "samples")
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


def name(fmt, method):
    return fmt + "-" + method


def audit(shop, rep):
    wc.validate_install(shop)
    images(shop)
    remaining = iter(shop["metrics"])
    out = {}
    same(
        [row["scene"] for row in shop["cases"]],
        list(plan.ALL)[:: (-1 if rep else 1)],
        "scenes",
    )
    for j, record in enumerate(shop["cases"]):
        scene = record["scene"]
        start = check_pages(record)
        products = record["sale"]["catalog"]
        previous = (record["drift"] or record["sale"]["state"])["at"] * MS
        previous = max(previous, record["sale"]["ready"] * MS)
        valid = []
        same(
            list(record["proof"]), ["OW-A", "OW-B", "OW-C", "OW-F"], "validation carts"
        )
        for k, entry in record["proof"].items():
            reply = quote(entry, previous, remaining)
            previous = entry[1]
            good = check_quote(reply, scene, k, products[k], entry[1])
            check(previous < start * MS, "cart truth")
            if good:
                valid.append(k)
        out[scene] = {}
        for i, row in enumerate(record["lanes"]):
            group = plan.arm(i, j, rep)
            same([row["format"], row["method"]], list(group), "arm")
            result = attempts(
                row, scene, products, start, record["frames"], remaining, i
            )
            check(set(result["visible"]) <= set(valid), "ineligible display")
            out[scene][name(*group)] = {**result, "valid": valid}
    check(next(remaining, None) is None, "extra cart log")
    return out


def compute():
    records = [audit(load(mode), bool(i)) for i, mode in enumerate(("first", "repeat"))]
    summary = {}
    for subset in ["main", "controls", *plan.ALL]:
        summary[subset] = {}
        for group in plan.GROUPS:
            key = name(*group)
            rows = [
                rows[key]
                for trial in records
                for scene, rows in trial.items()
                if (
                    scene in plan.PRIMARY
                    if subset == "main"
                    else scene not in plan.PRIMARY
                    if subset == "controls"
                    else scene == subset
                )
            ]
            count = Counter()
            for row in rows:
                count.update(row["counts"])
            first = [v[0] for row in rows for v in row["visible"].values()]
            summary[subset][key] = {
                "eligible": sum(len(r["valid"]) for r in rows),
                "capacity": sum(min(3, len(r["valid"])) for r in rows),
                "maxGapNs": max(r["gapNs"] for r in rows),
                "medianNs": int(median(first)) if first else None,
                "bytes": sum(r["bytes"] for r in rows),
                **count,
            }
    paired = {}
    for method in plan.METHODS:
        deltas = Counter()
        for trial in records:
            for scene in plan.ALL:
                before, after = (
                    trial[scene][name(fmt, method)] for fmt in ("html", "json")
                )
                for k in before["valid"]:
                    deltas[
                        ("yes" if k in before["visible"] else "no")
                        + "-"
                        + ("yes" if k in after["visible"] else "no")
                    ] += 1
        paired[method] = dict(deltas)
    return {"summary": summary, "paired": paired, "records": records}


def main():
    doc = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(doc, f, indent=2, sort_keys=True)
    same(json.loads(OUT.read_bytes()), doc, "report changed")
    print(
        "On time",
        {k: r["sustained"] for k, r in doc["summary"]["main"].items()},
        doc["paired"],
    )


if __name__ == "__main__":
    main()
