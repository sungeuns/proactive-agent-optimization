"""Check paired real shutdowns, fresh carts and observed browser receipts."""

import json
import re
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstinbox_capture as cap

live = cap.live
ROOT = cap.ROOT
need = live.need
REPORT = ROOT / "results/catch-renew-firstinbox.json"
RAW = REPORT.parent / "measured" / REPORT.name
PIN = "d13c6eca60f446cfb913ded3eb27e8b42bcc77b2ccb127b7029ab145eb7eb550"
RETRIES = {
    "grid": {"write"},
    "inbox": {"write", "commit", "output", "paint", "free", "fee"},
}


def verify_sale(row, ids):
    slot = row["slot"]
    kind = row["kind"]
    start = row["started"]
    stop = row["stop"]
    need(
        stop % 1000 == 0 and start <= row["sale"]["at"] <= row["rounds"][0]["at"] < stop
    )
    expected = [
        {
            "id": pid,
            "sku": f"OW-{i + 1:02}",
            "name": f"여행 가방 {i // 3 + 1}호",
            "price": 118000,
            "stock": True,
            "start": stop // 1000 - 30,
            "stop": stop // 1000,
        }
        for i, pid in enumerate(ids)
    ]
    need(row["base"] == expected)
    expected[slot]["price"] = 105000
    need(row["sale"]["rows"] == expected)
    if kind in ("stock", "restore"):
        if kind == "stock":
            expected[slot]["stock"] = False
        else:
            expected[slot]["price"] = 118000
        need(
            row["change"]["rows"] == expected
            and row["sale"]["at"] < row["change"]["at"] <= row["rounds"][1]["at"]
        )
    else:
        need("change" not in row)
    need(
        row["closed"]
        == {"prices": [125000] * 24, "orders": 0, "holds": 0, "customers": 0}
    )
    need((row["rounds"][1]["at"] >= stop) == (kind == "expired"))


def verify_attempt(mode, event, job, cart, cut, stop):
    first = event["first"]
    need(cart["end"] <= first["at"] <= event["end"] < stop)
    need(event["exit"] == (0 if cut == "normal" else -9))
    over = cart["result"]["total"] > 110000
    draw = cut in {"normal", "paint", "ack"} and not over
    complete = draw and cut != "paint"
    if mode == "grid":
        need(event["pending"] == int(cut == "write" or over))
    else:
        phase = "waiting" if cut == "write" or over else "idle" if complete else "ready"
        need(event["phase"] == phase)
    need(("display" in event) == draw and ("finish" in event) == complete)
    if cut in ("write", "commit"):
        need(first == {"stage": cut, "at": first["at"]})
        return
    card = first["card"]
    if over:
        need(card == {"action": "over"})
        return
    amount = cart["result"]["total"]
    need(
        card["sku"] == cart["sku"]
        and card["id"] == cart["id"]
        and card["total"] == amount
    )
    if mode == "grid":
        need(card["stop"] == stop // 1000 and card["action"] == "eligible")
    else:
        need(
            card["until_ms"] == stop
            and card["action"] == "replace"
            and re.fullmatch("[a-f0-9]{32}", card["card"])
            and card["request"] == job["request"]
        )
    if draw:
        screen = event["display"]
        need(screen["nodes"] == 1 and screen["key"] == card.get("card", "grid"))
        need(screen["text"] == f"{mode} · {cart['sku']} · {amount:,}원")
        need(first["at"] <= screen["append"] <= screen["shown"] <= event["end"])
        if complete:
            need(
                screen["shown"] <= event["finish"]["at"] <= event["end"]
                and event["finish"]["stage"] == "finished"
            )


def validate(row, ids):
    verify_sale(row, ids)
    item = row["sale"]["rows"][row["slot"]]
    kind = row["kind"]
    stop = row["stop"]
    first, second = row["rounds"]
    need(first["at"] <= second["at"] <= row["end"])
    common = {k: item[k] for k in ("id", "sku", "price", "stop")}
    counts = {mode: Counter() for mode in live.MODES}
    requests = set()
    leads = []
    for i, data in enumerate((first, second)):
        cut = kind if kind in live.CASES[:6] else "output"
        if i:
            cut = "normal"
        expected = {mode for mode in live.MODES if not i or kind in RETRIES[mode]}
        need(set(data["jobs"]) == set(live.MODES))
        need(("cart" in data) == bool(expected))
        if expected:
            cart = data["cart"]
            fee = {"free": 0, "fee": 5001}.get(kind, 5000) if i else 5000
            need(
                cart["id"] == item["id"]
                and cart["sku"] == item["sku"]
                and cart["status"] == 201
            )
            need(data["at"] <= cart["begin"] <= cart["end"] < stop)
            need(cart["result"] == {"items": 105000, "fee": fee, "total": 105000 + fee})
        for mode in live.MODES:
            jobs = data["jobs"][mode]
            need(
                (mode in data) == (mode in expected)
                and len(jobs) == int(mode in expected)
            )
            if not jobs:
                continue
            job = jobs[0]
            if mode == "grid":
                need(job == common)
            else:
                token = job["request"]
                need(
                    job == common | {"store": "trial", "request": token}
                    and token not in requests
                    and re.fullmatch("[a-f0-9]{32}", token)
                )
                requests.add(token)
            event = data[mode]
            verify_attempt(mode, event, job, cart, cut, stop)
            need(event["end"] <= (row["end"] if i else second["at"]))
            c = counts[mode]
            c["quotes"] += 1
            c["kills"] += int(event["exit"] == -9)
            if "display" in event:
                screen = event["display"]
                need(screen["reused"] == bool(c["draws"]))
                if screen["reused"]:
                    need(screen["key"] == first[mode]["display"]["key"])
                    c["redraws"] += 1
                else:
                    c["displays"] += 1
                c["draws"] += 1
                leads.append(stop - screen["shown"])
    need(row["tail"]["grid"] == [])
    tail = row["tail"]["inbox"]
    need(len(tail) == int(kind == "fee"))
    if tail:
        need(tail[0]["request"] not in requests and tail[0]["sku"] == item["sku"])
    for mode, c in counts.items():
        good = kind in live.CASES[:7] and (
            mode == "inbox" or kind not in ("commit", "output", "free")
        )
        need(c["displays"] == int(good))
    return counts, leads


def summarize(raw):
    need(raw["sources"] == cap.sources() and len(raw["stores"]) == 2)
    by_kind = {case: {mode: Counter() for mode in live.MODES} for case in live.CASES}
    leads = []
    totals = {mode: Counter() for mode in live.MODES}
    for i, (zone, shop) in enumerate(
        zip(cap.lab.arms.ZONES, raw["stores"], strict=True)
    ):
        info = shop["versions"]
        need(
            info["timezone"] == zone
            and info["wordpress"] == "7.2"
            and info["woocommerce"] == "11.4.1"
        )
        ids = shop["ids"]
        need(len(ids) == len(set(ids)) == 24 and sorted(ids) == ids)
        need(
            [r["kind"] for r in shop["trials"]]
            == list(live.CASES[::-1] if i else live.CASES)
        )
        for j, row in enumerate(shop["trials"]):
            need(row["slot"] == i * 12 + j)
            counts, margin = validate(row, ids)
            leads.extend(margin)
            for mode, c in counts.items():
                by_kind[row["kind"]][mode].update(c)
                totals[mode].update(c)
    return {
        "pin": PIN,
        "browser": raw["browser"],
        "positive": 14,
        "controls": 10,
        "minimumLeadMs": min(leads),
        "totals": totals,
        "byKind": by_kind,
    }


def replay():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return summarize(json.loads(raw, object_pairs_hook=live.pages.reader.unique))


def check():
    summary = replay()
    need(json.loads(REPORT.read_bytes()) == summary)
    return summary


if __name__ == "__main__":
    print(json.dumps(check()["totals"]))
