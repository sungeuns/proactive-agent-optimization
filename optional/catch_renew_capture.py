"""Rebuild the two-region Pocket histories from an isolated WooCommerce trial."""

import hashlib
import json
import statistics
import sys
from pathlib import Path

from tools import offerwatch_renew_pocket as watch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-capture.json"
PLAN = "research/catch-renew-capture-plan.ko.md"
PLAN_PIN = "860b19bead2a6a703b1818f7f25712e3c734b3aef0052603d8036a14e93112d8"
PIN = "603d14832ad1e6fafea4fc4f9ae7b90e765f947b53af50d64f4993729e154163"
ZONES = ("63122", "04524")
# Explicit independent transcript of the plan. Do not import the live host.
PRICES = (
    95000,
    96000,
    96000,
    96000,
    96000,
    96000,
    96000,
    96000,
    99000,
    99000,
    99000,
    96000,
    120000,
    95000,
    95000,
    95000,
)
AREA_A = (
    4000,
    4000,
    4001,
    4000,
    4000,
    9000,
    4000,
    4000,
    1000,
    1001,
    1000,
    4000,
    4000,
    4000,
    0,
    4000,
)
AREA_B = (
    4000,
    4000,
    4000,
    4000,
    4000,
    4001,
    4000,
    4000,
    1000,
    1000,
    1000,
    4000,
    4000,
    4000,
    3000,
    4000,
)
STATES = [
    (u, a, b, int(5 <= i <= 7))
    for i, (u, a, b) in enumerate(zip(PRICES, AREA_A, AREA_B, strict=True), 1)
]


def need(ok):
    if not ok:
        raise ValueError("Invalid event-capture evidence")


def encode(x):
    return (json.dumps(x, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    files = [
        PLAN,
        "tools/offerwatch_renew_capture.php",
        "optional/catch_renew_capture.php",
        "optional/catch_renew_capture_live.py",
        "optional/catch_renew_capture_run.sh",
        "optional/catch_renew_clerk.php",
        "optional/woo/bootstrap.php",
        "optional/woo/runtime.py",
        "optional/woo/patch.php",
        "tools/offerwatch_renew_pocket.py",
        "tools/offerwatch_renew_landed.py",
        "tools/offerwatch_renew_postage.py",
    ]
    return {name: sha((ROOT / name).read_bytes()) for name in files}


def history(records):
    out = {zone: [watch.postage.HEADER] for zone in ZONES}
    for i, r in enumerate(records, 1):
        for j, z in enumerate(ZONES):
            fields = [
                "PocketLab",
                "CL-101",
                z,
                i,
                r["t"],
                r["unit"],
                r["fees"][j],
                r["available"],
                r["until"],
            ]
            out[z].append(",".join(map(str, fields)))
    return {z: "\n".join(entries) + "\n" for z, entries in out.items()}


def cart(event, unit, fee, held):
    need(event["begin"] <= event["start"] <= event["finish"])
    need(
        event["counts"] == [1, 1, held]
        and encode(event["public"]) == encode([unit, True, True])
    )
    need(event["cart"] == ([400] if held else [201, unit, fee, unit + fee]))
    return event["finish"]


def validate_edit(edit, previous, state):
    need(edit["counts"] == [1, 1, state[-1]])
    changed = ["sale_price", "price"] if previous[0] != state[0] else []
    need(edit["changed"] == changed)
    need(
        encode(edit["rates"])
        == encode([x != y for x, y in zip(previous[1:3], state[1:3], strict=True)])
    )


def validate_record(row, state, events, t_start, t_end):
    t = row["t"]
    need(t_start <= t <= row["end"] <= min(t + 1000, t_end))
    need(row["until"] == t + 30000 and row["recheck"] is bool(state[-1]))
    need(
        encode([row["unit"], *row["fees"], row["available"]])
        == encode([*state[:3], 1 - state[-1]])
    )
    need(row["events"] == events and row["queries"] > 0 and row["read_us"] > 0)


def validate_series(data, active, previous_time):
    need(data["seed"] == [1, 1, 0] and data["end"] == [0, 0, 0])
    need(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    previous = (120000, None, None, 0)
    for i, (f, state) in enumerate(zip(data["frames"], STATES, strict=True), 1):
        need(previous_time <= f["begin"] and f["wall_us"] > 0)
        need(abs(f["finish"] - f["begin"] - f["wall_us"] / 1000) <= 2)
        previous_time = f["begin"]
        partial = {9: [(99000, 4000, 4000, 0)], 12: [(96000, 1000, 1000, 0)]}.get(i, [])
        events = {}
        for edit, next_state in zip(f["steps"], [*partial, state], strict=True):
            validate_edit(edit, previous, next_state)
            need(previous_time <= edit["at"] <= f["finish"])
            previous_time = edit["at"]
            if edit["changed"]:
                events["woocommerce_update_product"] = 1
            if any(edit["rates"]):
                events["added_option" if i == 1 else "updated_option"] = sum(
                    edit["rates"]
                )
            if next_state[-1] > previous[-1]:
                events.update(
                    woocommerce_order_hold_stock_minutes=1,
                    woocommerce_order_note_added=1,
                )
            if next_state[-1] < previous[-1]:
                events["recheck"] = 1
            previous = next_state
        if i == 9:
            need(f["interim_export"] == ({"status": "hold"} if active else None))
            need(f["steps"][0]["at"] <= f["interim"]["begin"])
            need(cart(f["interim"], 99000, 4000, 0) <= f["steps"][1]["at"])
        else:
            need("interim" not in f and "interim_export" not in f)
        if active:
            bundle = data["records"][:i]
            row = bundle[-1]
            validate_record(row, state, events, previous_time, f["finish"])
            if i == 8:
                # This marker is created after snapshot(), unlike a save hook.
                need(row["end"] <= row["first"] <= f["finish"])
            else:
                need(f["begin"] <= row["first"] <= f["steps"][0]["at"])
            need(f["bytes"] == [len(text) for text in history(bundle).values()])
            need(f["export_us"] > 0)
        else:
            need("export_us" not in f and "bytes" not in f)
        previous_time = f["finish"]
        for g, fee in zip(f["guests"], state[1:3], strict=True):
            need(previous_time <= g["begin"])
            previous_time = cart(g, state[0], fee, state[-1])
            if active:
                need(previous_time < row["until"])
    burst = data["burst"]
    need(
        previous_time <= burst["begin"]
        and burst["wall_us"] > 0
        and len(burst["steps"]) == 24
    )
    previous_time = burst["begin"]
    for k, edit in enumerate(burst["steps"]):
        state = (95000, 4001 - k % 2, 4000, 0)
        validate_edit(edit, previous, state)
        need(previous_time <= edit["at"] <= burst["finish"])
        previous_time = edit["at"]
        previous = state
    if active:
        validate_record(
            burst["record"],
            STATES[-1],
            {"updated_option": 24},
            previous_time,
            burst["finish"],
        )
        need(burst["begin"] <= burst["record"]["first"] <= burst["steps"][0]["at"])
    else:
        need("record" not in burst)
    return burst["finish"]


def controls(d, last):
    final = STATES[-1]
    high = (95000, 5001, 4000, 0)
    prior = final
    for m, state in zip(d["misses"], [high, final], strict=True):
        validate_edit(m["edit"], prior, state)
        need(last <= m["edit"]["at"] <= m["guest"]["begin"])
        need(m["plate"] == 17 and m["last"] == d["burst"]["record"])
        last = cart(m["guest"], state[0], state[1], 0)
        need(last < m["last"]["until"])
        prior = state
    update = d["refresh"]
    need(last <= update["at"])
    validate_record(
        update["record"], final, {"refresh": 1}, update["at"], d["abort"]["at"]
    )
    validate_edit(d["abort"], final, high)
    need(d["blocked"] == {"status": "hold"})
    baseline = d["baseline"]
    need(baseline["versions"] == d["versions"])
    last = validate_series(baseline, False, d["abort"]["at"])
    bad = d["invalid"]
    need(bad["seed"] == [1, 1, 0] and bad["end"] == [0, 0, 0])
    need(bad["before"] == "ok" and bad["after"] == bad["again"] == {"status": "hold"})
    for x in (bad["formula"], bad["fixed"]):
        need(
            x["counts"] == [1, 1, 0] and not x["changed"] and x["rates"] == [True, True]
        )
        need(last <= x["at"] <= d["finish"])
        last = x["at"]


def decision(part):
    """One independent, historical 100,000 KRW comparison, with the first row as anchor."""
    state = {
        "active": True,
        "anchor": part[0][0],
        "budget": 100000,
        "rows": part[:1],
        "ready": None,
        "pending": None,
    }
    expected = (
        any(r[4] and r[2] + r[3] > 100000 for r in part[:-1])
        and part[-1][4]
        and sum(part[-1][2:4]) <= 100000
    )
    result = watch.consider(state, part, part[-1][1] + 5)
    need(result["status"] == ("ask" if expected else "skip"))
    return result["status"]


def replay(d):
    checks = {}
    for zone in ZONES:
        scope, rows = watch.parse(d["csv"][zone])
        need(scope == ["PocketLab", "CL-101", zone])
        checks[zone] = {
            f"{a}-{b}": decision(rows[a - 1 : b])
            for a, b in ((1, 4), (4, 8), (8, 9), (9, 11), (11, 14), (14, 16))
        }
        need(
            checks[zone]
            == {
                "1-4": "ask" if zone == ZONES[0] else "skip",
                "4-8": "skip",
                "8-9": "skip",
                "9-11": "ask" if zone == ZONES[0] else "skip",
                "11-14": "ask",
                "14-16": "skip",
            }
        )
    return checks


def stats(values):
    return {
        "n": len(values),
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
        "sum": sum(values),
    }


def assess(d):
    need(len(d["records"]) == 16 and d["csv"] == history(d["records"]))
    controls(d, validate_series(d, True, d["start"]))
    checks = replay(d)
    frames = d["frames"]
    base = d["baseline"]["frames"]
    for f, b in zip(frames, base, strict=True):
        need([x["cart"] for x in f["guests"]] == [x["cart"] for x in b["guests"]])
    totals = [g["cart"][0] for f in frames for g in f["guests"]]
    product = sum("woocommerce_update_product" in r["events"] for r in d["records"])
    rate_only = sum(set(r["events"]) == {"updated_option"} for r in d["records"])
    with_plugin = [x["wall_us"] for i, x in enumerate(frames, 1) if i != 9]
    without = [x["wall_us"] for i, x in enumerate(base, 1) if i != 9]
    split = frames[8]
    return {
        "requests": len(frames),
        "rows": len(totals),
        "matched_totals": totals.count(201),
        "denied": totals.count(400),
        "product_requests": product,
        "fee_only_requests": rate_only,
        "hold_only": 1,
        "release_only": 1,
        "callbacks": sum(sum(row["events"].values()) for row in d["records"]) - 1,
        "interim": {
            "edit_gap_ms": split["steps"][1]["at"] - split["steps"][0]["at"],
            "before": split["interim"]["cart"][-1],
            "final": split["guests"][0]["cart"][-1],
        },
        "missed_totals": [m["guest"]["cart"][-1] for m in d["misses"]],
        "refresh_total": d["refresh"]["record"]["unit"]
        + d["refresh"]["record"]["fees"][0],
        "queries": stats([r["queries"] for r in d["records"]]),
        "microseconds": {
            "request": stats(with_plugin),
            "control_request": stats(without),
            "paired_delta": stats(
                [x - y for x, y in zip(with_plugin, without, strict=True)]
            ),
            "read": stats([r["read_us"] for r in d["records"]]),
            "export": stats([f["export_us"] for f in frames]),
        },
        "burst": {
            "edits": len(d["burst"]["steps"]),
            "revisions": 1,
            "read_us": d["burst"]["record"]["read_us"],
            "queries": d["burst"]["record"]["queries"],
            "wall_us": d["burst"]["wall_us"],
            "control_us": d["baseline"]["burst"]["wall_us"],
        },
        "historical_checks": checks,
    }


def package(raw):
    manifest = sources()
    need(manifest[PLAN] == PLAN_PIN)
    return {
        "raw": raw,
        "raw_sha256": sha(encode(raw)),
        "summary": assess(raw),
        "sources": manifest,
    }


def read():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return json.loads(data)


def audit(d):
    need(encode(package(d["raw"])) == encode(d))
    return d["summary"]


def main(args):
    if args == ["--from-raw"]:
        return encode(package(json.load(sys.stdin)))
    d = read()
    summary = audit(d)
    if not args:
        return encode(summary)
    if args == ["--rebuild"]:
        return encode(package(d["raw"]))
    if len(args) in (2, 3) and args[0] == "--csv" and args[1] in ZONES:
        n = int(args[2]) if len(args) == 3 else 16
        need(1 <= n <= 16)
        return history(d["raw"]["records"][:n])[args[1]].encode()
    raise SystemExit("Use --csv 63122|04524 [1..16], --from-raw or --rebuild")


if __name__ == "__main__":
    sys.stdout.buffer.write(main(sys.argv[1:]))
