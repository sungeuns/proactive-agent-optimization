"""Check the real WP-CLI reads, Pocket histories and separate guest outcomes."""

import hashlib
import json
import sys
from pathlib import Path

from tools import offerwatch_renew_pocket as pocket
from tools import offerwatch_renew_postage as postage

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLAN = ROOT / "research/catch-renew-clerk-plan.ko.md"
PLAN_PIN = "70eccb5ec34d767d31ae463c8fea50257a8c2348729cecb420430a77414ef558"
OUT = ROOT / "results/measured/catch-renew-clerk.json"
PIN = "ccb48e5e8b512fa581b5f744feb0e93828d623e1f783687094834d30d72d2b1c"
PREFIX = ["PocketLab", "CL-101"]
ZONES = ["63122", "04524"]
STEPS = [
    [95000, 4000, 4000, 0],
    [96000, 4000, 4000, 0],
    [96000, 4001, 4000, 0],
    [96000, 4000, 4000, 0],
    [96000, 9000, 4001, 1],
    [96000, 4000, 4000, 1],
    [96000, 4000, 4000, 0],
    [120000, 4000, 4000, 0],
    [95000, 4000, 4000, 0],
    [95000, 0, 3000, 0],
    [95000, 4000, 4000, 0],
    [95000, 4000, 4000, 0],
]
BAD = [
    "other_sku",
    "other_zone",
    "private",
    "hidden",
    "virtual",
    "orders",
    "formula",
    "extra",
    "multiple",
]


def need(ok):
    if not ok:
        raise ValueError("Unexpected Clerk sample")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(d):
    return (json.dumps(d, separators=(",", ":"), allow_nan=False) + "\n").encode()


def prefix(csv, n):
    need(type(n) is int and 1 <= n <= len(STEPS))
    lines = csv.splitlines()
    need(len(lines) == len(STEPS) + 1 and lines[0] == postage.HEADER)
    return "\n".join(lines[: n + 1]) + "\n"


def sources():
    paths = [
        PLAN,
        HERE / "catch_renew_clerk_live.py",
        HERE / "catch_renew_clerk.php",
        HERE / "catch_renew_clerk_run.sh",
        HERE / "woo/runtime.py",
        HERE / "meter_probe.py",
        HERE / "woo/bootstrap.php",
        HERE / "woo/patch.php",
        ROOT / "tools/offerwatch_renew_clerk.php",
        ROOT / "tools/offerwatch_renew_clerk.py",
        ROOT / "tools/offerwatch_renew_pocket.py",
        ROOT / "tools/offerwatch_renew_postage.py",
        ROOT / "tools/offerwatch_renew_landed.py",
    ]
    return {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in paths} | {
        "wp-cli.phar": "9fa301a5a49818abc77f5a0c70656978487cefc53150c1abc3ac2562d733a161"
    }


def replay(rows, anchor=1):
    state = {
        "budget": 100000,
        "active": True,
        "anchor": anchor,
        "rows": [rows[0]],
        "ready": None,
        "pending": None,
    }
    answer = pocket.consider(state, rows, rows[-1][1] + 10)
    return {k: v for k, v in answer.items() if k != "ticket"}


def diagnosis(csv):
    key, rows = pocket.parse(csv)
    need(len(rows) == 12 and key[:2] == PREFIX)
    all_rows = rows[:4]
    gap = all_rows[:2] + all_rows[3:]
    altered = [r.copy() for r in rows[3:7]]
    for row in altered:
        row[4] = True
    priced = postage.publish(csv)
    lean = postage.read(postage.p.pack(priced))
    need(lean["scope"] == key)
    return {
        "all": replay(all_rows),
        "missing3": replay(gap),
        "stock": replay(rows[3:7], 4),
        "ignore_stock": replay(altered, 4),
        "published_bytes": len(postage.p.pack(lean)),
        "protocol": lean["profile"],
    }


def assess(d):
    need(d["versions"]["woocommerce"] == "11.4.1" and d["cli"] == "WP-CLI 3.0.1")
    need(d["seed"] == [1, 1, 0] and d["end"] == [0, 0, 0])
    need(d["rejections"] == [[name, 1, 0, True] for name in BAD])
    need(d["stopped"] == [[2, 0], [2, 0]])
    need(list(d["csv"]) == ZONES and len(d["frames"]) == len(STEPS))
    seen = accepted = held_denied = ready = last = 0
    times = []
    anchors = [1, 1]
    for rev, (frame, step) in enumerate(zip(d["frames"], STEPS, strict=True), 1):
        unit, _, _, held = step
        edit = frame["edit"]
        need(last <= edit["at"] and edit["counts"] == [1, 1, held])
        prev = STEPS[rev - 2] if rev > 1 else [120000, None, None, 0]
        need(edit["changed"] == ([] if unit == prev[0] else ["sale_price", "price"]))
        need(edit["rates"] == [step[i] != prev[i] for i in [1, 2]])
        last = edit["at"]
        for j, (zone, r) in enumerate(zip(ZONES, frame["zones"], strict=True)):
            guest = r["guest"]
            fee = step[1 + j]
            sample = r["sample"]
            csv = prefix(d["csv"][zone], rev)
            need(len(csv.encode()) == r["bytes"])
            scope, rows = pocket.parse(csv)
            t = sample[3]
            need(
                last
                <= r["before"]
                <= t
                <= r["client_at"]
                <= guest["begin"]
                <= guest["start"]
                <= guest["finish"]
                < t + 29000
            )
            last = guest["finish"]
            times.append(r["client_at"] - r["before"])
            need(
                scope == [*PREFIX, zone]
                and encode(sample)
                == encode(scope + [t, unit, fee, 1 - held, t + 30000])
            )
            need(rows[-1] == [rev, t, unit, fee, not held, t + 30000])
            need(
                guest["counts"] == edit["counts"]
                and guest["public"] == [unit, True, True]
            )
            need(guest["cart"] == ([400] if held else [201, unit, fee, unit + fee]))
            seen += 1
            accepted += not held
            held_denied += held
            status = "watching" if rev == 1 else None
            if rev in (4, 7, 9, 12):
                anchor = anchors[j]
                interval = rows[anchor - 1 :]
                expected = any(x[4] and x[2] + x[3] > 100000 for x in interval[:-1])
                status = (
                    "ask" if expected and not held and unit + fee <= 100000 else "skip"
                )
                need(replay(interval, anchor)["status"] == status)
            need(r["sync"] == status)
            if status == "ask":
                msg = {
                    "status": "ready",
                    "revision": rev,
                    "sku": scope[1],
                    "total": unit + fee,
                    "currency": "KRW",
                    "until": sample[-1],
                }
                need(r["receipt"] == [msg, msg, {"status": "empty"}])
                anchors[j] = rev
                ready += 1
            else:
                need("receipt" not in r)
    cases = {z: diagnosis(d["csv"][z]) for z in ZONES}
    for i, case in enumerate(cases.values()):
        need(case["all"]["status"] == ("ask" if not i else "skip"))
        need(case["missing3"] == {"status": "incomplete", "missing": 1, "next": 3})
        need(
            case["stock"] == {"status": "skip"}
            and case["ignore_stock"] == {"status": "ask", "revision": 7}
        )
    times.sort()
    return {
        "samples": seen,
        "cart_totals_matched": accepted,
        "held_cart_rejected": held_denied,
        "syncs": 8,
        "taken_once": ready,
        "unsupported_refused": len(BAD),
        "collection_ms": {
            "min": times[0],
            "median": sum(times[11:13]) / 2,
            "max": times[-1],
        },
        "controls": cases,
    }


def package(raw):
    need(digest(PLAN.read_bytes()) == PLAN_PIN)
    return {
        "raw": raw,
        "raw_sha256": digest(encode(raw)),
        "summary": assess(raw),
        "sources": sources(),
    }


def read():
    data = OUT.read_bytes()
    need(digest(data) == PIN)
    return json.loads(data)


def audit(record):
    need(encode(package(record["raw"])) == encode(record))
    return record["summary"]


def main(args):
    if args == ["--from-raw"]:
        return encode(package(json.load(sys.stdin)))
    doc = read()
    summary = audit(doc)
    if not args:
        return encode(summary)
    if args == ["--rebuild"]:
        return encode(package(doc["raw"]))
    if len(args) in (2, 3) and args[0] == "--csv" and args[1] in ZONES:
        n = int(args[2]) if len(args) == 3 else len(STEPS)
        return prefix(doc["raw"]["csv"][args[1]], n).encode()
    raise SystemExit("Use --csv 63122|04524 [1..12], --rebuild or --from-raw")


if __name__ == "__main__":
    sys.stdout.buffer.write(main(sys.argv[1:]))
