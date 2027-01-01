"""Reconcile individual catalog edits, rolling changes, recovered transactions and pixels."""

import argparse
import json
from email.utils import parsedate_to_datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from . import lantern_catchup_run as run
from .lantern_catchup_run import (
    ACTIVE,
    ALL,
    DURATION,
    FAULTS,
    GAPS,
    MODES,
    WATCH,
    base,
    channel,
    mirror,
    need,
    wire,
)
from .lantern_forecast_trial import canonical, exact, frames
from .lantern_rollcall_trial import cart, size

FILE = base.ROOT / "results/measured/lantern-catchup.json"
PIN = "7bc9d94658fdb2fdce69df5d56d2f52f3df2e576d7b21c4bed9a999500513f41"


def load(path=None):
    raw = (path or FILE).read_bytes()
    if path is None:
        exact(base.digest(raw), PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def cost():
    return {
        "products": 0,
        "boards": 0,
        "body": 0,
        "list_body": 0,
        "bytes": 0,
        "target": 0,
        "registered": 0,
        "initial_bytes": 0,
        "db": 0,
        "shown": 0,
        "wrong": 0,
        "traces": {},
    }


def changes(old, new):
    return [
        f"{prefix}{n:03d}"
        for prefix, x, y in zip("AZ", old, new, strict=True)
        for n in range(min(x, y) + 1, max(x, y) + 1)
    ]


def path(**params):
    return "/wp-json/wc/store/v1/products?" + urlencode(
        {
            **params,
            "on_sale": "true",
            "per_page": 100,
            "orderby": "title",
            "order": "asc",
            "_fields": "id,sku,prices.price,prices.currency_code",
        }
    )


def ledger(t, i):
    a = 100 + i % 2
    z = 180 - a
    rows = [[n + 35, f"A{n:03d}", 95000] for n in range(1, a + 1)]
    rows.extend([n + 155, f"Z{n:03d}", 95000] for n in range(1, z + 1))
    if t >= 2:
        rows.append([10 + t, ALL[t], 97501 if t == 2 else 97500])
    return sorted(rows)


def product(n, sku, amount):
    return {
        "id": n,
        "sku": sku,
        "prices": {
            "price": str(amount),
            "regular_price": "111000",
            "sale_price": str(amount),
            "price_range": None,
            "currency_code": "KRW",
            "currency_symbol": "₩",
            "currency_minor_unit": 0,
            "currency_decimal_separator": ".",
            "currency_thousand_separator": ",",
            "currency_prefix": "",
            "currency_suffix": "₩",
        },
    }


def catalog(source, first, last, t):
    gap = GAPS[t] if t >= 0 else 1
    prior = 100 + (GAPS[t - 1] - 1) % 2 if t > 0 else 100
    exact(len(source["editions"]), gap)
    for i, release in enumerate(source["editions"]):
        a = 100 + i % 2
        exact(release["edits"], changes([prior, 180 - prior], [a, 180 - a]))
        exact(release["rows"], ledger(t, i))
        need(first <= release["clock"] <= last)
        first = release["clock"]
        prior = a
    all_rows = sorted([product(*x) for x in ledger(t, gap - 1)], key=lambda x: x["sku"])
    group = [r for r in all_rows if r["id"] in WATCH]
    for k, rows, url, count in (
        ("one", all_rows[:100], path(page=1), len(all_rows)),
        ("two", all_rows[100:], path(page=2), len(all_rows)),
        ("direct", group, path(include=",".join(map(str, WATCH))), len(group)),
    ):
        info = source[k]
        need(first <= info["begin"] <= info["finish"] <= last)
        first = info["finish"]
        exact(
            [info["total"], info["pages"], info["path"], info["rows"]],
            [count, (count + 99) // 100, url, rows],
        )
        exact(info["body"], len(json.dumps(rows, separators=(",", ":"))))
        modified = parsedate_to_datetime(info["modified"])
        need(
            modified.tzinfo is not None
            and int(modified.timestamp()) <= info["finish"] // 1000
        )


def merchant(st, t, s, at, previous):
    exact([st["t"], st["branch"]], [t, s])
    end = previous
    sale = t >= 2
    unit = 111000 if not sale else 97501 if t == 2 else 97500
    close = at + DURATION
    if sale:
        first, plan, last = st["scheduled"]
        need(end <= first <= last < at)
        exact(plan, {"jobs": [at // 1000, close // 1000], "regular": 111000})
        for edge, due, old, new in (
            ("start", at, 111000, unit),
            ("end", close, unit, 111000),
        ):
            first, obj, last = st[edge]
            need(due <= first <= last < due + 1000)
            exact(
                obj,
                {
                    "due": due // 1000,
                    "edge": edge,
                    "was": old,
                    "saved": new,
                    "updates": 1,
                },
            )
    else:
        need(not set(st).intersection({"start", "end", "scheduled"}))
    first, source, last = st["catalog"]
    need((st["start"][2] if sale else at) <= first <= last < close)
    catalog(source, first, last, t)
    cart(st["control"], s, unit, last, close)
    cart(st["after"], s, 111000, close + 1100, close + 3000)
    return unit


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
        need(db["finish"] < at + DURATION)
    if not alert:
        exact(sorted(r), ["db", "wire"])
        return
    score["db"] += 1
    exact(base.window(page), [at, at + DURATION])
    cart(r["cart"], s, unit, db["finish"], at + DURATION)
    decision = r["decision"]
    need(r["cart"][2] <= decision)
    permit = base.host.eligible(
        r["cart"][1] | {"quantity": 1},
        s,
        unit,
        100000,
        now=decision,
        start=at,
        end=at + DURATION,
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
    result = frames([sent, replay], decision, at + DURATION)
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


def observe(kind, body, path):
    return body, channel.receipt(kind, body, path)


def schedule(stage, t, at, scores, previous, notices, seq, guarded):
    exact(sorted(stage["receipts"]), sorted(MODES))
    exact(stage["prior"], [previous[0], mirror.digest(previous[1])])
    exact(stage["pending"], [])
    requests = {}
    fault = FAULTS[t]
    last = stage["control"][2]
    next_state = None
    for k in MODES:
        begin, proofs, reason, finish = stage["receipts"][k]
        need(last <= begin <= finish < at + DURATION)
        last = finish
        picks, expected, why, restored = run.decide(
            stage["catalog"][1], k, begin, notices, previous, observe
        )
        exact([reason, proofs], [why, expected])
        can = t >= 2 and t != 3
        if k in ("last", "three"):
            can = (
                can
                and GAPS[t] <= (1 if k == "last" else 3)
                and fault not in ("stale", "missing", "shared")
            )
        if k == "resume":
            can = can and (guarded or fault != "shared")
            status = (
                "stale"
                if fault == "stale"
                else "mismatch"
                if fault == "missing" or (guarded and fault == "shared")
                else "gap"
                if GAPS[t] > 3
                else "changes"
            )
            exact(why, status)
            exact(len(proofs), 1 if status == "changes" else 3)
            rows = ledger(t, GAPS[t] - 1)
            if fault == "shared" and not guarded:
                rows = [r for r in rows if r[0] != 10 + t]
            exact(restored, rows)
            receipts = []
            if fault == "before":
                receipts.append([91, previous[0], mirror.digest(previous[1]), []])
            receipts.append(
                [92 if fault == "after" else 0, seq, mirror.digest(rows), picks]
            )
            exact(stage["commits"], receipts)
            next_state = [seq, rows, []]
        exact(picks, [[t + 10, ALL[t], 97501 if t == 2 else 97500]] if can else [])
        requests[k] = [v[1] for v in picks]
        score = scores[k]
        score["boards"] += len(proofs)
        score["target"] += sum(len(p["target"].encode()) for p in proofs)
        score["list_body"] += sum(p["bytes"] for p in proofs)
        score["body"] += sum(p["bytes"] for p in proofs)
        score["bytes"] += sum(size(p) for p in proofs)
    return requests, last, next_state


def verify(doc, *, guarded=False):
    exact(doc["writer"], "catchup")
    exact(doc["sources"], run.sources())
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
    exact(c["case"], "catchup")
    exact([len(c["stages"]), len(c["reads"])], [26, 27])
    scores = {k: cost() for k in MODES}
    begin, setup, finish = c["prepare"]
    need(c["revoked"] <= begin <= finish)
    exact(setup, {"edits": changes([0, 0], [100, 80])})
    first, source, previous = c["initial"]
    need(finish <= first <= previous)
    catalog(source, first, previous, -1)
    history = [ledger(-1, 0)]
    prior = [0, history[0], []]
    older = {}
    _, bootstrap, _, _ = run.decide(source, "full", previous, {}, None, observe)
    exact(bootstrap, c["bootstrap"])
    scores["resume"]["bootstrap"] = sum(size(p) for p in bootstrap)
    tally = {}
    with patch.dict(wire.MIME, run.MIME):
        for t in range(-1, 26):
            if t < 0:
                requests = {k: list(ALL) for k in MODES}
                last = at = 0
                unit = 111000
                until = c["revoked"]
            else:
                st = c["stages"][t]
                at = st["epoch"]
                need(at % 1000 == 0)
                unit = merchant(st, t, ALL[t], at, previous)
                notices, seq = run.issue(history, st, older)
                if FAULTS[t] != "stale":
                    older = notices
                requests, last, prior = schedule(
                    st, t, at, scores, prior, notices, seq, guarded
                )
                until = at + DURATION
                previous = st["after"][2]
            block = c["reads"][t + 1]
            exact(block["t"], t)
            first, pages, end = block["pages"]
            need(last <= first <= end < until)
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
                verify_row(row, k, s, t, at, by_sku[s], end, unit, tally, scores[k])
                end = row["db"]["finish"]
            need(end <= until)
    exact(len(tally), 156)
    for score in scores.values():
        need(
            score["registered"] == 26 and score["boards"] <= 78 and score["wrong"] == 0
        )
        need("LOC04" not in score["traces"])

    return scores


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", type=Path)
    args = parser.parse_args()
    doc = load(args.fresh)
    for k, score in verify(doc).items():
        print(k, {name: value for name, value in score.items() if name != "traces"})
