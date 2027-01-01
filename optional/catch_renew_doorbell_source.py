"""Offline, price-trigger timing vs independently sampled WooCommerce guest carts."""

import argparse
import hashlib
import json
import statistics
from pathlib import Path

from tools.offerwatch_renew_shelfstart_batch import HEADER

ROOT = Path(__file__).resolve().parents[1]
BASE = "catch-renew-doorbell-source"
OUT = ROOT / f"results/measured/{BASE}.json"
EX = ROOT / "examples/renew-doorbell/woo"
PLANS = [ROOT / f"research/{BASE}{suffix}-plan.ko.md" for suffix in ("", "-late")]
PIN = "87c6879b36a7055b71e88ad040922a46a3854cc1752e4dbfbc5844feb718a9fc"
FOLLOW = OUT.with_name(BASE + "-check.json")
FOLLOW_PIN = "5bfb4d765e088b44f42811e0c17167512f4271337ed4de99a982acbd8c29ef2f"
TRACK = ROOT / f"research/{BASE}-check-plan.ko.md"
ZONES = ("63122", "04524")
SKUS = ["CL-101", *(f"SKU-{i:03d}" for i in range(1, 8))]
ARMS = ("unit", "hook", "batch", "refill", "all", "direct")
CAP = 100000
FEES = [[4000, 4000]] * 3 + [[5000, 4000]] * 2 + [[5000, 3400], [3000, 3400]]
PRICES = [
    [120000] * 8,
    [96000] * 8,
    [98000] * 5 + [96000, 120000, 96000],
    [95000, 96000, 97000, 96000, 96500, 95000, 120000, 96000],
    *[[95000, 98000, 95000, 96000, 96500, 95000, 95000, 96000]] * 3,
]


def need(ok):
    if not ok:
        raise ValueError("wrong shop observation")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def inputs(paths):
    runs = [
        json.loads(line) for path in paths for line in path.read_text().splitlines()
    ]
    return {"plans": [digest(p) for p in PLANS], "runs": runs}


def csv(shop, z):
    lines = [HEADER]
    for r, f in enumerate(shop["frames"], 1):
        for sku, (unit, held) in zip(SKUS, f["items"], strict=True):
            t = f["at"]
            fields = [
                "DoorLab",
                sku,
                ZONES[z],
                r,
                t,
                unit,
                f["fares"][z],
                1 - held,
                t + 30000,
            ]
            lines.append(",".join(map(str, fields)))
    return ("\n".join(lines) + "\n").encode()


def cart(c, unit, held, fee, counts, at):
    need(at <= c["begin"] <= c["start"] <= c["finish"])
    need(c["counts"] == counts and c["public"] == [unit, True, True])
    need(c["cart"] == ([400] if held else [201, unit, fee, unit + fee]))


def validate(shop, reverse, late):
    need(
        shop["versions"]
        == {
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "database": "11.8.6",
            "db_schema": "11.4.1",
        }
    )
    need(shop["order"] is reverse and shop["skus"] == SKUS and shop["end"] == [0, 0, 0])
    frames = shop["frames"]
    need(len(frames) == 7)
    last = 0
    for r, f in enumerate(frames):
        need(last < f["start"] <= f["done"] <= f["at"])
        need(f["fares"] == FEES[r] and f["counts"] == [1, 1, int(r == 3)])
        need(
            f["items"] == [[u, int(r == 3 and i == 0)] for i, u in enumerate(PRICES[r])]
        )
        need(len(f["carts"]) == 16)
        for k, c in enumerate(f["carts"]):
            cart(c, *f["items"][k // 2], f["fares"][k % 2], f["counts"], f["at"])
        last = max(x["finish"] for x in f["carts"])
        need(last - f["at"] < 30000)
        seq = ([], list(range(8)), list(range(8)), list(range(7)), [1, 2], [], [])[r]
        hooks = [["p", i] for i in seq[:: (-1 if reverse else 1)]]
        if r == 3:
            hooks.insert(0 if reverse else len(hooks), ["f", 0])
        if r == 4 and late:
            hooks.extend([["p", 6], ["s", 6]])
        if r >= 5:
            hooks.append(["f", 6 - r])
        need([h[:2] for h in f["events"]] == hooks)
        units = PRICES[max(0, r - 1)].copy()
        fares = FEES[max(0, r - 1)].copy()
        stamp = f["start"]
        for tag, i, t, values, fees in f["events"]:
            need(stamp <= t <= f["done"])
            stamp = t
            if tag == "f":
                fares[i] = FEES[r][i]
                need(values == [[u, 0] for u in units])
            else:
                units[i] = PRICES[r][i]
                need(values == [units[i], 0])
            need(fares == fees)
        if r == 3:
            target = f["target"]
            need(target > last and len(shop["late"]) == 2)
            for z, c in enumerate(shop["late"]):
                cart(c, 95000, 0, f["fares"][z], f["counts"], target)
            last = max(c["finish"] for c in shop["late"])
        else:
            need(f["target"] is None)
        if r == 4:
            need(
                (f["done"] < target + 1000)
                if not late
                else (f["start"] >= target + 1200)
            )
            if late:
                a, b = f["boundary"]
                need(a[1:] == [120000, 95000, True] and b[1:] == [95000, 95000, False])
                need(f["start"] <= a[0] <= f["events"][2][2] <= b[0] <= f["done"])


def observations(f, i, z):
    for tag, key, t, records, fees in f["events"]:
        if tag == "p" and key == i:
            yield tag, t, records, fees[z]
        if tag == "f" and key == z:
            yield tag, t, records[i], fees[z]


def feed(frames, i, z, method):
    """Only post-display states. Never inspect a future price to trigger earlier."""
    for index in range(2, len(frames)):
        f = frames[index]
        before = frames[index - 1]
        events = list(observations(f, i, z))
        if method in ("unit", "hook"):
            for tag, t, (price, held), fee in events:
                if method == "hook" or tag == "p":
                    yield index, t, price, fee, not held
        elif method == "direct":
            c = f["carts"][2 * i + z]
            status, *values = c["cart"]
            price, fee = values[:2] if status == 201 else [0, 0]
            yield index, c["finish"], price, fee, status == 201
        else:
            due = bool(before["items"][i][1]) or (
                i == 6 and before["target"] and before["target"] <= f["at"]
            )
            if method == "all" or events or (method == "refill" and due):
                price, held = f["items"][i]
                yield index, f["at"], price, f["fares"][z], not held


def arm(shop, method):
    frames = shop["frames"]
    hits = extra = bad = dropped = reads = stale = eligible = late = 0
    elapsed = []
    for i in range(8):
        for z in range(2):
            seq = [f["carts"][2 * i + z]["cart"] for f in frames]
            need(seq[1][-1] == CAP and seq[1][0] == 201)
            high = None
            truth = []
            for r, c in enumerate(seq[2:], 2):
                if c[0] == 201 and c[-1] > CAP:
                    high = r
                if high is not None and c[0] == 201 and c[-1] <= CAP:
                    truth.append(r)
            eligible += bool(truth)
            seen = False
            last = seq[1][1]
            for r, t, price, fee, ok in feed(frames, i, z, method):
                reads += 1
                ready = (
                    price < last if method == "unit" else seen and price + fee <= CAP
                )
                last = price
                if ok and ready:
                    elapsed.append(t - frames[r]["start"])
                    if r in truth:
                        if r == truth[0]:
                            hits += 1
                        else:
                            late += 1
                    else:
                        bad += 1
                        extra += not truth
                    stale += seq[r][0] != 201 or seq[r][-1] != price + fee
                    break
                if ok and price + fee > CAP:
                    seen = True
            else:
                dropped += bool(truth)
    need(eligible == hits + late + bad - extra + dropped)
    return {
        "eligible": eligible,
        "first": hits,
        "later": late,
        "invalid": bad,
        "unneeded": extra,
        "no_signal": dropped,
        "stale": stale,
        "inspected": reads,
        "elapsed": elapsed,
    }


def check(doc):
    need(doc["plans"] == [digest(p) for p in PLANS])
    need(len(doc["runs"]) == 4)
    reports = []
    for i, shop in enumerate(doc["runs"]):
        validate(shop, bool(i % 2), i >= 2)
        scores = {m: arm(shop, m) for m in ARMS}
        need(
            scores["all"]["first"]
            == scores["direct"]["first"]
            == scores["all"]["eligible"]
        )
        reports.append(scores)
    return reports


def tracked(doc):
    need(doc["plans"] == [digest(TRACK)])
    need(len(doc["runs"]) == 2)
    result = []
    for i, shop in enumerate(doc["runs"]):
        validate(shop, bool(i), False)
        times = []
        count = 0
        for r, f in enumerate(shop["frames"]):
            item = f["selected"]
            need(f["done"] <= item["start"] <= item["finish"] <= f["at"])
            need(item["items"] == f["items"] and item["fares"] == f["fares"])
            expect = [0] * 8
            if r == 3:
                expect[6] = f["target"]
            need(item["future"] == expect)
            ids = ([list(range(8))] * 3 + [list(range(7)), [0, 1, 2, 6], [], []])[r]
            need(item["read"] == ids)
            count += len(ids)
            times.append(item["finish"] - item["start"])
        result.append([count, times])
    return result


def summary(doc):
    reports = check(doc)
    for i, d in enumerate(reports):
        print("Shop", i + 1)
        for method, row in d.items():
            times = row["elapsed"]
            print(
                method,
                [v for k, v in row.items() if k != "elapsed"],
                [min(times), statistics.median(times), max(times)],
            )
    return reports


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--inputs", nargs=2, type=Path)
    p.add_argument("--track", type=Path)
    args = p.parse_args()
    if args.inputs:
        summary(inputs(args.inputs))
        return
    if args.track:
        print(tracked({"plans": [digest(TRACK)], "runs": inputs([args.track])["runs"]}))
        return
    need(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    summary(doc)
    need(digest(FOLLOW) == FOLLOW_PIN)
    print("On-store checks", tracked(json.loads(FOLLOW.read_bytes())))
    for z, key in enumerate(ZONES):
        need(csv(doc["runs"][0], z) == (EX / f"region-{key}.csv").read_bytes())


if __name__ == "__main__":
    main()
