"""Verify page transitions from independently reconstructed catalogs, private carts and pixels."""

import argparse
import json
from email.utils import parsedate_to_datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from . import lantern_folio_run as run
from .lantern_folio_run import (
    ACTIVE,
    ALL,
    DURATION,
    MODES,
    PAIRS,
    base,
    need,
    wire,
)
from .lantern_forecast_trial import canonical, exact, frames
from .lantern_rollcall_trial import cart, size

FILE = base.ROOT / "results/measured/lantern-folio.json"
PIN = "b18a13e2741b26736a8f6df56aab86af40014668e6240aaeb0d65608a8c44dec"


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


def background(left, t):
    return [left, 180 - (t >= 2) - left]


def catalog(t, left):
    a, z = background(left, t)
    rows = [(j + 35, f"A{j:03d}") for j in range(1, a + 1)]
    if t >= 2:
        rows.append((10 + t, f"LOC{t + 1:02d}"))
    rows.extend((j + 155, f"Z{j:03d}") for j in range(1, z + 1))
    return [{"id": n, "sku": sku, "on_sale": True} for n, sku in rows]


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
            "_fields": "id,sku,on_sale",
        }
    )


def merchant(st, t, s, at, previous):
    left, right = PAIRS[t]
    exact([st["t"], st["branch"]], [t, s])
    before = background(left, t)
    after = background(right, t)
    prior = background(PAIRS[t - 1][1], t - 1) if t else [0, 0]
    begin, data, end = st["prepare"]
    need(previous <= begin <= end < at)
    exact(data, {"edits": changes(prior, before)})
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
    exact(source["edits"], changes(before, after))
    one, two = catalog(t, left), catalog(t, right)
    groups = {
        "block": list(range(1, 101)),
        "direct": [n for n in range(10, 36) if n != 13],
    }
    expected = {
        "one": (one[:100], path(page=1)),
        "fixed": (one[100:], path(page=2)),
        "two": (two[100:], path(page=2)),
        "overlap": (two[80:], path(offset=80)),
    }
    for key, ids in groups.items():
        expected[key] = (
            [r for r in two if r["id"] in ids],
            path(include=",".join(map(str, ids))),
        )
    expected["check"] = (two[:100], path(page=1))
    exact(sorted(source), sorted([*expected, "edits"]))
    for key, (rows, url) in expected.items():
        info = source[key]
        need(first <= info["begin"] <= info["finish"] <= last)
        first = info["finish"]
        count = len(rows) if key in groups else 180
        exact(
            [info["total"], info["pages"], info["body"], info["path"], info["rows"]],
            [count, (count + 99) // 100, len(canonical(rows)) - 1, url, rows],
        )
        modified = parsedate_to_datetime(info["modified"])
        need(
            modified.tzinfo is not None
            and int(modified.timestamp()) <= info["finish"] // 1000
        )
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


def observe(kind, body):
    return body, wire.receipt(kind, body)


def schedule(stage, t, at, scores):
    exact(sorted(stage["receipts"]), sorted(MODES))
    requests = {}
    before, after = PAIRS[t]
    last = stage["control"][2]
    for k in MODES:
        begin, proofs, end = stage["receipts"][k]
        need(last <= begin <= end < at + DURATION)
        last = end
        picks, expected = run.decide(stage["catalog"][1], k, at, begin, observe)
        exact(proofs, expected)
        limit = {"api": 100, "html": 100, "overlap": 80}.get(k, 0)
        included = t >= 2 and t != 3 and (before < 100 or after >= limit)
        exact(picks, [ALL[t]] if included else [])
        requests[k] = picks
        count = sum(x["bytes"] for x in proofs)
        scores[k]["boards"] += len(proofs)
        scores[k]["body"] += count
        scores[k]["list_body"] += count
        scores[k]["target"] += sum(len(x["target"].encode()) for x in proofs)
    return requests, last


def verify(doc):
    exact(doc["writer"], "folio")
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
    exact(c["case"], "folio")
    exact([len(c["stages"]), len(c["reads"])], [26, 27])
    scores = {k: cost() for k in MODES}
    previous = 0
    tally = {}
    with patch.dict(wire.MIME, run.MIME):
        for t in range(-1, 26):
            if t < 0:
                requests = {k: list(ALL) for k in MODES}
                last = at = 0
                unit = 111000
                until = previous = c["revoked"]
            else:
                st = c["stages"][t]
                at = st["epoch"]
                need(at % 1000 == 0)
                unit = merchant(st, t, ALL[t], at, previous)
                requests, last = schedule(st, t, at, scores)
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
            score["registered"] == 26 and score["boards"] <= 52 and score["wrong"] == 0
        )
        need("LOC04" not in score["traces"])
        score.pop("bytes")
    return scores


def transitions(doc):
    (case,) = doc["cases"]
    output = []
    for stage in case["stages"]:
        s = stage["catalog"][1]
        ids = {k: {r["id"] for r in v["rows"]} for k, v in s.items() if k != "edits"}
        first, second = ids["one"], ids["two"]
        opening = first | ids["fixed"]
        closing = ids["check"] | second
        keep = opening & closing
        missing = keep - (first | second)
        overlap = first | ids["overlap"]
        retry = not (first & ids["overlap"])
        repaired = overlap | ids["check"] if retry else overlap
        output.append(
            {
                "same": s["one"]["modified"] == s["two"]["modified"],
                "repeat": len(first & second),
                "stable": len(keep),
                "missing": len(missing),
                "missOverlap": len(keep - overlap),
                "retry": retry,
                "missRepaired": len(keep - repaired),
                "late": len(closing - opening),
                "absent": len(closing - opening - repaired),
                "retired": len(repaired - closing),
            }
        )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", type=Path)
    args = parser.parse_args()
    doc = load(args.fresh)
    for k, score in verify(doc).items():
        print(k, {name: value for name, value in score.items() if name != "traces"})
    stats = transitions(doc)
    print({name: sum(r[name] for r in stats) for name in stats[0]})
