"""Reconstruct isolated timer wakes, MCP reads, independent HTTP and screen holds."""

import json
import sys
from collections import Counter
from itertools import product

from . import catch_renew_duewatch_capture as capture
from . import catch_renew_rechecktime as prev
from .catch_renew_crossing_woo import check, digest, same
from .catch_renew_wave import MS

PINS = {
    "first": "a0139997f1e56270a97e7e06415402289f29c00468430ac7eb93c22ff8ddb15c",
    "repeat": "375443243c4b3cbfde3bbfa1e95644cb3398c8335ed18d24ce518584795bb596",
}
OUT = capture.path("first").with_name("catch-renew-duewatch.json")
METHODS = ["direct", "fast", "slow", "changes", "timer", "hybrid"]
LANES = list(product(("html", "json"), METHODS))
END = prev.END
DUE = prev.DUE
START = {**prev.OPEN, "OW-F": 80}
CHANGES = {**prev.CHANGE, 78: ("OW-G", False)}


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "archive")
    data = json.loads(raw)
    same(data["sources"], capture.sources(), "sources")
    same(data["mode"], mode, "mode")
    return data["shop"]


def capture_check(shop, repeat, stats):
    prev.inspect(shop)
    origin = shop["origin"]
    b = 38 if repeat else 36
    same(shop["begin"], b, "start")
    init = {"board": Counter(), "cart": Counter()}
    tables = prev.d.announce(shop["sale"], origin + b * 1000)
    prev.probe({**shop, "board": tables}, stats, init, b)
    same(shop["hints"], tables["fine"], "timers")
    lanes = shop["lanes"]
    same(
        [(r["format"], r["method"]) for r in lanes],
        LANES[:: -1 if repeat else 1],
        "conditions",
    )
    start = origin + 1000 * b
    for lane in lanes:
        method = lane["method"]
        row, ends, size = prev.d.prices.read(shop["sale"], lane["format"], True)
        same(size, lane["size"], "price size")
        same(
            row["items"],
            [{"sku": k, "price": 100000, "available": True} for k in DUE],
            "offer",
        )
        same(ends, {k: origin + v * 1000 for k, v in END.items()}, "deadlines")
        check(shop["verify"][-1]["end"] <= lane["joined"] < origin * MS, "enrolment")
        offset = 1050 if repeat else 250
        check(
            start * MS
            <= lane["opened"]
            <= (start + offset) * MS
            <= lane["started"]
            < (start + offset + 1000) * MS,
            "start time",
        )
        if method != "direct":
            before, after = lane["session"]
            check(shop["blocked"][-1]["end"] <= before < after < start * MS, "session")
            check(
                lane["opened"] <= lane["published"] < lane["started"],
                "initial schedule",
            )
    for (t, (k, release)), change in zip(CHANGES.items(), shop["changes"], strict=True):
        after = origin + 1000 * t + 50
        if t == 78:
            same(change["action"], None, "device revocation")
        else:
            prev.action(change["action"], k, t, release, origin)
            after = change["action"]["end"]
        at = change["received"]
        check(after <= at < origin + 1000 * (t + 1), "received")
        same(change["t"], t, "change slot")
        same(
            change["row"],
            {
                "sku": k,
                "state": "revoked" if t == 78 else "active",
                "receivedAt": start if t == 78 else at,
                "until": origin + 1000 * END[k],
                "cost": 1000,
                "hint": tables["fine"][k]
                if t == 78
                else {"reviewAt": at if release else None},
            },
            "new schedule",
        )
        for lane, when in zip(lanes, change["updates"], strict=True):
            if lane["method"] == "direct":
                same(when, None, "direct")
            else:
                check(at * MS <= when < (origin + 1000 * (t + 1)) * MS, "replacement")
    return init


def valid_at(k, ms):
    return k in START and START[k] * 1000 <= ms < min(
        (END[k] - 1) * 1000, 51000 if k == "OW-E" else 66000 if k == "OW-B" else 999999
    )


def pull(row, prev_ns, origin, cost):
    start, end, keys = row
    check(prev_ns <= start < end, "MCP order")
    same(
        keys, sorted(k for k in START if valid_at(k, start // MS - origin)), "fresh MCP"
    )
    cost.update(mcp=1)
    return end, keys


def audit(shop, rep):
    stats = iter(shop["metrics"])
    initial = capture_check(shop, rep, stats)
    lanes = shop["lanes"]
    origin = shop["origin"]
    meters = [
        Counter(mcp=0, requests=0, items=0, carts=0, issued=0, signals=0) for _ in lanes
    ]
    seen = [set() for _ in lanes]
    approved = [set() for _ in lanes]
    issues = [{} for _ in lanes]
    lags = [{} for _ in lanes]
    revoked = set()
    prior = 0
    for event in shop["requests"]:
        i = event["lane"]
        lane = lanes[i]
        method = lane["method"]
        meter = meters[i]
        heard = event["heard"]
        take = event["take"]
        check(lane["started"] <= heard <= take and prior <= take, "queue chronology")
        prior = take
        if "revoked" in event:
            check(
                i not in revoked
                and (origin + 78050) * MS <= event["revoked"]
                and take <= event["revoked"],
                "revocation",
            )
            prior = event["revoked"]
            revoked.add(i)
        if take // MS >= origin + 78050:
            check(i in revoked, "must revoke")
        if method == "direct":
            planned = (
                origin
                + (38 if rep else 36) * 1000
                + (1050 if rep else 250)
                + 2000 * (meter["signals"] + 1)
            ) * MS
            check(planned <= heard < planned + 500 * MS, "direct check")
            now = event["now"]
            check(prior // MS <= now <= event["finish"] // MS, "observed")
            keys = [
                k
                for k in DUE
                if k not in approved[i]
                and not (k == "OW-G" and i in revoked)
                and now + 1000 < origin + END[k] * 1000
            ]
            same(bool(keys), "full" in event, "direct search")
            targets = []
            if keys:
                q = event["full"]
                check(prior <= q["start"] < q["end"], "HTTP order")
                t = (q["result"]["at"] - origin) / 1000
                prev.board(q, keys, t, stats, meter)
                prior = q["end"]
                targets = [k for k in keys if prev.in_stock(k, t)]
        else:
            doc = event["signal"]
            keys = [x["sku"] for x in doc["items"]]
            check(keys and keys == sorted(set(keys)), "group")
            same(
                doc, {"state": "ready", "items": [{"sku": k} for k in keys]}, "signals"
            )
            check(
                all(
                    k not in seen[i] and valid_at(k, heard // MS - origin) for k in keys
                ),
                "time and duplicate",
            )
            seen[i].update(keys)
            prior, due = pull(event["read"], prior, origin, meter)
            targets = [k for k in keys if k in due]
        meter.update(signals=1)
        for k, item in zip(targets, event["carts"], strict=True):
            meter.update(carts=1)
            cart = item["cart"]
            check(prior <= cart["start"] < cart["end"], "independent cart")
            t = (cart["start"] // MS - origin) / 1000
            amount = prev.quote(cart, k, t, stats, meter)
            prior = cart["end"]
            if amount is None:
                same(list(item), ["cart"], "unavailable")
                continue
            check(k not in approved[i] and k != "OW-G", "unique local confirmation")
            approved[i].add(k)
            same(item["ok"], amount <= 100000, "fee and cap")
            current = True
            if method != "direct":
                prior, due = pull(item["read"], prior, origin, meter)
                current = k in due
            at = item["decided"]
            check(prior <= at, "decision")
            prior = at
            last = (origin + (END[k] - 1) * 1000) * MS
            same(
                "issue" in item,
                current and item["ok"] and at < last,
                "decision to display",
            )
            if "issue" in item:
                before, after, tag = item["issue"]
                check(
                    at <= before < last
                    and before <= after
                    and tag > 0
                    and k in prev.OPEN,
                    "display time",
                )
                issues[i][k] = before
                epoch = origin + 1000 * prev.OPEN[k]
                lags[i][k] = [
                    heard // MS - epoch,
                    at // MS - epoch,
                    before // MS - epoch,
                ]
                prior = after
                meter.update(issued=1)
        check(prior <= event["finish"], "completion")
        prior = event["finish"]
    check(not list(stats), "remaining receipts")
    screens = prev.screens(shop, issues)
    result = []
    for i, lane in enumerate(lanes):
        method = lane["method"]
        cost = meters[i]
        if method == "direct":
            same(cost["signals"], 26, "periodic checks")
        else:
            counts = lane["stats"]
            same(counts["holds"], 0, "valid files")
            same(counts["groups"], cost["signals"], "all signals")
            same(counts["items"], len(seen[i]), "signals per SKU")
            same(counts["reads"], 2 * counts["scans"], "stable snapshots")
            same(
                counts["scans"],
                1 + sum(counts[k] for k in ("timer", "guard", "changes")),
                "causes",
            )
            same(
                counts["changes"],
                5 if method in ("changes", "hybrid") else 0,
                "file changes",
            )
            if method in ("fast", "slow"):
                same(counts["scans"], counts["guard"] + 1, "polling")
            else:
                same(counts["guard"], 0, "no periodic fallback")
            if method == "changes":
                same(counts["timer"], 0, "no timer")
            cost.update({k: v for k, v in counts.items() if k != "items"})
        cost.update(targets=5)
        result.append(
            {
                "method": method,
                "format": lane["format"],
                "msToWakeDecisionIssue": lags[i],
                **cost,
                **screens[i],
            }
        )
    return {
        "setup": initial,
        "frames": len(shop["frames"]) * len(lanes),
        "lanes": result,
    }


def summarize(shop, result):
    origin = shop["origin"]
    b = shop["changes"][3]
    limits = {
        "plan": 66000,
        "shop": b["action"]["end"] - origin,
        "received": b["received"] - origin,
    }
    for i, lane in enumerate(result["lanes"]):
        frames = [r[i][0] // MS - origin for r in shop["frames"] if r[i][1] == "OW-B"]
        lane["lastB"] = max(frames, default=0)
        for k, end in limits.items():
            lane[k + "Residual"] = max(0, lane["lastB"] - end)
        lane["clean"] = sum(
            n >= 500 and (k != "OW-B" or lane["lastB"] < 66000)
            for k, n in lane["longestMs"].items()
        )
        same(lane["bad"], int(lane["lastB"] >= 66000), "unexpected display")
    return result


def compute():
    totals = {m: Counter() for m in METHODS}
    records = []
    for mode in PINS:
        shop = load(mode)
        record = summarize(shop, audit(shop, mode == "repeat"))
        records.append(record)
        for lane in record["lanes"]:
            c = totals[lane["method"]]
            c.update(
                {
                    k: lane[k]
                    for k in (
                        "requests",
                        "wireBytes",
                        "queries",
                        "items",
                        "carts",
                        "signals",
                        "mcp",
                        "issued",
                        "targets",
                        "valid",
                        "clean",
                        "bad",
                        "unknown",
                        "phpUs",
                    )
                }
            )
            for k in ("scans", "reads", "timer", "guard", "changes", "wakes"):
                if k in lane:
                    c[k] += lane[k]
            for k in ("plan", "shop", "received"):
                c[k + "Late"] += int(lane[k + "Residual"] > 0)
    return {"totals": totals, "records": records, "sources": PINS}


def main():
    data = compute()
    check(sys.argv[1:] in ([], ["--write"]), "arguments")
    if sys.argv[1:]:
        with OUT.open("x") as f:
            json.dump(data, f, sort_keys=True, indent=2)
            f.write("\n")
    same(data, json.loads(OUT.read_bytes()), "report")
    print(OUT.name, digest(OUT.read_bytes()))


if __name__ == "__main__":
    main()
