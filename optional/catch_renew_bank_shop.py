"""Compare independent weekly cart budgets over identical isolated store snapshots."""

import argparse
import hashlib
import json
from pathlib import Path

from .catch_renew_bank_shop_fixture import SKUS, ZONES, inputs

ROOT = Path(__file__).resolve().parents[1]
BASE = "catch-renew-bank-shop"
OUT = ROOT / f"results/measured/{BASE}.json"
PLAN = ROOT / f"research/{BASE}-plan.ko.md"
EX = ROOT / "examples/renew-bank/woo"
PIN = "fe56526526efa50f9c57aa023164090a76f9fda9d0cceb5d8bf343b11583690e"
CAP = 100000
STEPS = ("early", "settled")
ARMS = ("fixed", "fallback", "rigid", "bank", "rigid_stock", "bank_stock")
QUEUES = ("all", "asc", "desc", "first_asc", "first_desc")


def need(ok):
    if not ok:
        raise ValueError("bank shop mismatch")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def refs():
    return {
        f.name: digest(f)
        for f in [
            PLAN,
            *(
                Path(__file__).with_name("catch_renew_bank_shop" + ext)
                for ext in (".php", "_fixture.py", "_live.py", "_run.sh")
            ),
        ]
    }


def import_runs(path):
    return {
        "files": refs(),
        "stores": [json.loads(line) for line in path.read_text().splitlines()],
    }


def validate(shop, z, calendar=inputs):
    need(shop["zone"] == ZONES[z] and shop["skus"] == list(SKUS))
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
    need(len(shop["days"]) == 29 and shop["end"] == [0, 0, 0])
    last = 0
    for d, row in enumerate(shop["days"]):
        need(d == row["day"])
        for step in STEPS:
            state = row[step]
            expected = calendar(d, step == "settled")
            need(last <= state["start"] <= state["done"] <= state["at"])
            last = state["at"]
            need(state["counts"] == [1, 1, expected["hold"]])
            need(state["fee"] == expected["fees"][z])
            need(
                state["items"]
                == [
                    [p, expected["hold"] if i == 0 else 0]
                    for i, p in enumerate(expected["prices"])
                ]
            )
        final = row["settled"]
        need(len(row["guests"]) == len(SKUS))
        for obj, (unit, held) in zip(row["guests"], final["items"], strict=True):
            need(final["at"] <= obj["begin"] <= obj["start"] <= obj["finish"])
            need(obj["counts"] == final["counts"])
            need(obj["public"] == [unit, True, True])
            fee = final["fee"]
            need(obj["cart"] == ([400] if held else [201, unit, fee, unit + fee]))
            last = max(last, obj["finish"])


def panel(shop, step):
    need(step in STEPS)
    for row in shop["days"][1:]:
        state = row[step]
        records = []
        for (unit, held), g in zip(state["items"], row["guests"], strict=True):
            cart = g["cart"]
            records.append(
                (unit + state["fee"], bool(held), cart[-1] if cart[0] == 201 else 0)
            )
        yield records


def csv(shop, step):
    rows = ["day,sku,total,cart"]
    for d, values in enumerate(panel(shop, step), 1):
        rows.extend(
            f"{d},{sku},{total},{cart}"
            for sku, (total, _, cart) in zip(SKUS, values, strict=True)
        )
    return ("\n".join(rows) + "\n").encode()


def schedule(listings, arm, queue="all"):
    """Process public snapshots only. A refusal before opening a cart is free."""
    need(arm in ARMS and queue in QUEUES)
    need(queue == "all" or arm not in ("fixed", "fallback"))
    n = len(SKUS)
    ceiling = 2 if arm.startswith("bank") else 1
    previous = [CAP] * n
    left = [0] * n
    used = [0] * n
    for day, records in enumerate(listings, 1):
        need(len(records) == n)
        if day % 7 == 1:
            left = [min(x + 1, ceiling) for x in left]
            used = [0] * n
        requests = []
        for i, (total, held) in enumerate(records):
            crossed = previous[i] > CAP >= total
            previous[i] = total
            if (not left[i]) or (held and arm.endswith("_stock")):
                continue
            signal = crossed and arm != "fixed"
            if signal or (day % 7 == 0 and arm in ("fixed", "fallback")):
                requests.append((i, signal))
        if queue.endswith("desc"):
            requests.reverse()
        if queue.startswith("first_"):
            requests.sort(key=lambda pair: used[pair[0]])
        accepted = requests if queue == "all" else requests[:2]
        for i, _ in accepted:
            used[i] += 1
            left[i] -= 1
            need(0 <= left[i] < ceiling and 1 <= used[i] <= ceiling)
        yield accepted, requests[len(accepted) :]


def score(days, arm, queue="all"):
    """Count paid requests and compare their answers against the independent cart panel."""
    public = ([(total, held) for total, held, _ in row] for row in days)
    decisions = schedule(public, arm, queue)
    n = len(SKUS)
    last_above = [False] * n
    episode = [0] * n
    found = set()
    calls = [0] * n
    peak = blocked = held = mismatch = repeats = idle = later = 0
    for day, (row, (paid, denied)) in enumerate(zip(days, decisions, strict=True), 1):
        peak = max(peak, len(paid))
        blocked += len(denied)
        for i, (_, _, bill) in enumerate(row):
            if bill:
                if last_above[i] and bill <= CAP:
                    episode[i] += 1
                last_above[i] = bill > CAP
        for i, signal in paid:
            calls[i] += 1
            need(calls[i] <= (day + 6) // 7)
            total, _, bill = row[i]
            if not bill:
                held += 1
            elif total != bill:
                mismatch += 1
            elif bill <= CAP and episode[i] and (i, episode[i]) not in found:
                found.add((i, episode[i]))
                later += not signal
            elif signal:
                repeats += 1
            else:
                idle += 1
    need(sum(calls) == held + mismatch + len(found) + repeats + idle)
    return {
        "episodes": sum(episode),
        "hits": len(found),
        "paid": sum(calls),
        "refused": held,
        "mismatch": mismatch,
        "repeats": repeats,
        "idle": idle,
        "without_signal": later,
        "peak": peak,
        "blocked": blocked,
        "covered": len({i for i, _ in found}),
    }


def check(doc):
    need(doc["files"] == refs() and len(doc["stores"]) == len(ZONES))
    output = {}
    for z, shop in enumerate(doc["stores"]):
        validate(shop, z)
        for step in STEPS:
            records = list(panel(shop, step))
            for queue in QUEUES:
                for arm in ARMS if queue == "all" else ARMS[2:]:
                    key = (step, queue, arm)
                    x = score(records, arm, queue)
                    if key not in output:
                        output[key] = x
                    else:
                        for name, num in x.items():
                            output[key][name] = (
                                max(num, output[key][name])
                                if name == "peak"
                                else output[key][name] + num
                            )
    need(len({r["episodes"] for r in output.values()}) == 1)
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", type=Path)
    args = parser.parse_args()
    if args.inputs:
        doc = import_runs(args.inputs)
    else:
        need(digest(OUT) == PIN)
        doc = json.loads(OUT.read_bytes())
        for step in STEPS:
            need(csv(doc["stores"][0], step) == (EX / f"{step}.csv").read_bytes())
    scores = check(doc)
    print("stage queue policy", *next(iter(scores.values())))
    for key, result in scores.items():
        print(*key, *result.values())


if __name__ == "__main__":
    main()
