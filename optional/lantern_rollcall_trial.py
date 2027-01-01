"""Reconcile product IDs, clock edges, receipts, carts, private writes and screen pixels."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

from tools import lantern_rollcall as receipt

from . import lantern_chime_wire as wire
from . import lantern_rollcall_bulk as bulk
from . import lantern_rollcall_run as run
from .lantern_forecast_trial import canonical, exact, frames
from .lantern_rollcall_run import ACTIVE, ALL, MODES, ORDER, base, need, pid

FILE = base.ROOT / "results/measured/lantern-rollcall.json"
PIN = "71864ec0a06b2461ca63d7dd094af7af666f73b2955b16e242159cfa63334d16"


SECOND = FILE.with_name("lantern-rollcall-bulk.json")
SECOND_PIN = "cc31e8b2dfb5edcb77b27aadc35d4e2590865ea9e10bc6bbd2528458bdb24146"


def load(path=None, again=False):
    raw = (path or (SECOND if again else FILE)).read_bytes()
    if path is None:
        exact(base.digest(raw), SECOND_PIN if again else PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def cart(record, s, price, low, high):
    begin, detail, end = record
    need(low <= begin <= end < high)
    exact(
        detail,
        {
            "status": "added",
            "id": pid(s),
            "sku": s,
            "currency": "KRW",
            "decimals": 0,
            "shipping": 2500,
            "fee": 0,
            "tax": 0,
            "unit": price,
            "total": price + 2500,
        },
    )


def merchant(c, t, s, at):
    r = c["stages"][t]
    exact([r["branch"], r["t"]], [s, t])
    sale = s not in ALL[:2]
    unit = (97501 if s == "LOC03" else 97500) if sale else 111000
    if sale:
        begin, plan, enrolled = c["scheduled"][s]
        need(c["revoked"] <= begin <= enrolled < c["epoch"])
        exact(plan, {"regular": 111000, "jobs": [at // 1000, at // 1000 + 3]})
        for edge, offset, prev, result in (
            ("start", 0, 111000, unit),
            ("end", 3000, unit, 111000),
        ):
            first, obj, last = r[edge]
            need(at + offset <= first <= last < at + offset + 1000)
            exact(
                obj,
                {
                    "due": (at + offset) // 1000,
                    "edge": edge,
                    "saved": result,
                    "was": prev,
                    "updates": 1,
                },
            )
    else:
        need("start" not in r and "end" not in r)
    cart(r["control"], s, unit, r["start"][2] if sale else at, at + 3000)
    cart(r["after"], s, 111000, max(at + 4100, r["end"][2] if sale else at), at + 5000)
    return unit


def size(proof):
    return sum(proof[k] for k in ("request", "headers", "bytes"))


def cost():
    return {
        "body": 0,
        "list_body": 0,
        "unfiltered": 0,
        "products": 0,
        "boards": 0,
        "bytes": 0,
        "board_bytes": 0,
        "registered": 0,
        "initial_bytes": 0,
        "db": 0,
        "shown": 0,
        "wrong": 0,
        "traces": {},
    }


def schedule(stage, t, at, seen, scores):
    exact(sorted(stage["receipts"]), sorted(MODES[3:]))
    requests = {k: run.blind(k, t) for k in MODES[:3]}
    last = stage["control"][2]
    for k in MODES[3:]:
        kind = "html" if k == "korean" else "json"
        begin, text, proof, end = stage["receipts"][k]
        need(max(last, at + 400) <= begin <= end < at + 3000)
        last = end
        raw = text.encode()
        exact(proof, wire.receipt(kind, raw))
        published = receipt.decode(raw, shop="demo", slot=at // 1000, kind=kind)
        exact(published, run.board(t, k == "fault"))
        requests[k] = [s for s in published if s in ACTIVE and s not in seen[k]]
        seen[k].update(requests[k])
        scores[k]["boards"] += 1
        scores[k]["bytes"] += size(proof)
        scores[k]["board_bytes"] += size(proof)
        scores[k]["list_body"] += len(raw)
        scores[k]["body"] += len(raw)
    return requests, last


def verify_row(r, k, s, t, at, page, earliest, unit, tally, score):
    db = r["db"]
    key = k + "-" + s
    raw = run.build(page)
    proof = r["wire"]
    exact(proof, wire.receipt("product", raw))
    (req,) = db["requests"]
    exact(req[1], proof["digest"])
    need(earliest <= db["start"] <= req[0] <= db["finish"])
    need(db["start"] // 1000 <= db["last"] <= db["finish"] // 1000)
    alert = unit <= 98000
    tally[key] = tally.get(key, 0) + int(alert)
    exact(
        [
            db["key"],
            db["price"],
            db["current"],
            db["notified"],
            db["total"],
            db["title"],
        ],
        [
            key,
            unit,
            unit,
            alert,
            tally[key],
            f"Price drop: {s} (₩{unit:,})" if alert else None,
        ],
    )
    if t < 0:
        score["registered"] += 1
        score["initial_bytes"] += size(proof)
        need(not alert and base.window(page) is None)
    else:
        score["products"] += 1
        score["body"] += len(raw)
        score["bytes"] += size(proof)
        score["traces"].setdefault(s, {"checks": []})["checks"].append(t)
        need(db["finish"] < at + 3000)
    if not alert:
        exact(sorted(r), ["db", "wire"])
        return
    score["db"] += 1
    exact(base.window(page), [at, at + 3000])
    cart(r["cart"], s, unit, db["finish"], at + 3000)
    decision = r["decision"]
    need(r["cart"][2] <= decision)
    permit = base.host.eligible(
        r["cart"][1] | {"quantity": 1},
        s,
        unit,
        100000,
        now=decision,
        start=at,
        end=at + 3000,
        allowed=s in ACTIVE,
        notified=alert,
    )
    exact("screen" in r, permit)
    trace = score["traces"][s]
    trace["total"] = r["cart"][1]["total"]
    if not permit:
        return
    sent, samples = r["screen"]
    need(all(label in ("blank", "unknown", s) for _, label, _ in samples))
    replay = [
        [start, ("exact" if label == s else label), end]
        for start, label, end in samples
    ]
    result = frames([sent, replay], decision, at + 3000)
    need(result["gap"] <= 100)
    if s in ALL[:4] or trace.get("shown"):
        score["wrong"] += 1
    score["shown"] += result["ok"]
    trace.update(
        shown=result["ok"],
        first=result["first"] - at,
        cleared=result["cleared"] - at,
        visible=result["visible"],
        gap=result["gap"],
    )


def strong(record, requests, t, at, first, seen, scores):
    begin, source, finish = record
    need(first <= begin <= finish < at + 3000)
    exact(sorted(source), ["batch", "spread"])
    prev = begin
    for k in MODES[:2]:
        reply = source[k]
        need(prev <= reply["begin"] <= reply["finish"] <= finish)
        prev = reply["finish"]
        rows = reply["rows"]
        for row in rows:
            exact(sorted(row), ["on_sale", "sku"])
            need(type(row["sku"]) is str and type(row["on_sale"]) is bool)
        names = [row["sku"] for row in rows]
        need(len(set(names)) == len(names))
        if k == "batch":
            need(set(ALL) <= set(names))
        exact(reply["body"], len(canonical(rows)) - 1)
        need(reply["before"] >= reply["body"])
        scores[k]["unfiltered"] += reply["before"]
        scores[k]["body"] += reply["body"]
        scores[k]["list_body"] += reply["body"]
        scores[k]["boards"] += 1
        requests[k] = sorted(
            {r["sku"] for r in rows if r["on_sale"] and r["sku"] in ACTIVE} - seen[k]
        )
        seen[k].update(requests[k])
    requests["prior"] = bulk.adjacent(t)
    return finish


def verify(doc, again=False):
    exact(doc["writer"], "rollcall_bulk" if again else "rollcall")
    exact(doc["sources"], bulk.sources() if again else run.sources())
    exact(doc["upstream"], base.lab.UPSTREAM)
    exact(
        doc["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(
        doc["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    exact(
        doc["pricebuddy"],
        {"arms": list(MODES), "cache": 720, "laravel": "13.47.0", "php": "8.5.4"},
    )
    exact(doc["servers"], ["1.12.2 (2025-03-05)"] * 6)
    exact(doc["orders"], {"count": 0})
    for mode in MODES:
        templates = doc["templates"][mode]
        exact(
            sorted(templates.values()),
            sorted(["blank", *ALL, *[s + "-over" for s in ALL]]),
        )
        exact(templates, doc["templates"][MODES[0]])
    (c,) = doc["cases"]
    exact(len(c.get("bulk", [])), 26 if again else 0)
    exact(c["case"], "rollcall")
    exact(sorted(c["scheduled"]), list(ALL[2:]))
    exact([len(c["stages"]), len(c["reads"])], [26, 27])
    zero = c["epoch"]
    need(zero % 1000 == 0 and 0 < c["revoked"] < zero)
    scores = {k: cost() for k in MODES}
    seen = {k: set() for k in MODES}
    tally = {}
    with patch.dict(wire.MIME, run.MIME):
        for t in range(-1, 26):
            at = zero + t * 5000
            if t < 0:
                requests = {k: list(ALL) for k in MODES}
                last = 0
                unit = 111000
            else:
                unit = merchant(c, t, ORDER[t], at)
                requests, last = schedule(c["stages"][t], t, at, seen, scores)
                if again:
                    last = strong(
                        c["bulk"][t],
                        requests,
                        t,
                        at,
                        c["stages"][t]["control"][2],
                        seen,
                        scores,
                    )
                    need(last <= c["stages"][t]["receipts"]["korean"][0])
            block = c["reads"][t + 1]
            exact(block["t"], t)
            first, pages, end = block["pages"]
            need(last <= first <= end < (c["revoked"] if t < 0 else at + 3000))
            exact(
                [p["sku"] for p in pages],
                sorted({s for group in requests.values() for s in group}),
            )
            by_sku = {p["sku"]: p for p in pages}
            order = MODES[t % 6 :] + MODES[: t % 6]
            pairs = [
                (k, requests[k][i])
                for i in range(max(map(len, requests.values())))
                for k in order
                if i < len(requests[k])
            ]
            for (k, s), row in zip(pairs, block["users"], strict=True):
                price = unit if t >= 0 and ORDER[t] == s else 111000
                verify_row(row, k, s, t, at, by_sku[s], end, price, tally, scores[k])
                end = row["db"]["finish"]
            if t < 0:
                need(end <= c["revoked"])
    exact(len(tally), 156)
    for score in scores.values():
        need(
            score["registered"] == 26
            and score["boards"] + score["products"] <= 52
            and score["wrong"] == 0
        )
        need("LOC04" not in score["traces"])
    if again:
        for k in MODES[:2]:
            scores[k]["bytes"] = None
            scores[k]["board_bytes"] = None
    return scores


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", type=Path)
    parser.add_argument("--bulk", action="store_true")
    args = parser.parse_args()
    for mode, score in verify(load(args.fresh, args.bulk), args.bulk).items():
        print(mode, {k: v for k, v in score.items() if k != "traces"})
