"""Re-evaluate each SKU, shipping threshold, approval and screen from the trial records."""

import json
from statistics import median

from pao.core import require
from tools import variants
from tools.basket_choice import verify_quote

from .inbox_lab import PIN
from .variant_markup import products
from .variant_panel import (
    CLOSED,
    KEYS,
    PLAN,
    RESULT,
    ROOT,
    K,
    Q,
    approval,
    catalog,
    notice,
    public,
)
from .woo.rule_mail import wire
from .woo.screen import decode, encode, inspect

SAMPLE = ROOT / "examples/variants/measured.json"
ABSENT = dict.fromkeys(
    ("sku", "currency", "decimals", "shipping", "discount", "tax", "total")
) | {"count": 0, "coupon_applied": False, "status": "unavailable"}


def net(p, before):
    return p - 10000 + (15000 if p < (100000 if before else 110000) else 0)


def quote(c, name, v, before):
    require(c["sku"] == name and c["start"] <= c["end"])
    if not v["stock"]:
        require(c["quote"] == ABSENT)
        return None
    price = v["price"]
    amount = net(price, before)
    require(verify_quote(c["quote"], name, price, 10000, "required") == ("use", amount))
    return amount


def planned(key, mail, active):
    if key == "first":
        return active[:1]
    if key == "pair":
        return active
    rule = mail["terms"]
    if key == "stored":
        rule = CLOSED
    require((rule is None) == (key in ("html", "linked")))
    options = []
    for v in mail["items"]:
        sku = v["sku"]
        if sku in active and v["stock"]:
            p = v["price"]
            due = net(p, rule["before_coupon"]) if rule else p - 10000
            if due <= 100000:
                options.append((0 if key == "prefer" else due, active.index(sku), sku))
    return [min(options)[2]] if options else []


def score(r, key, receipt, good, *, end=4000):
    screen = r["screens"][key]
    samples = screen["samples"]
    labels = decode({"states": r["labels"][key], "ticks": samples["ticks"]})
    target = None
    if receipt:
        require(good.get(receipt["sku"]) == receipt["total"])
        target = f"{receipt['sku']}/{receipt['total']}"
    recovered = encode(
        [
            [t, s if s in ("blank", "unknown") else "exact" if s == target else "wrong"]
            for t, s in labels
        ]
    )
    require(recovered == samples)
    bad = set()
    for k, index, ms, state in r["unknown"]:
        if k == key:
            require((ms > 2 or state == "unknown") and index not in bad)
            bad.add(index)
    require(bad == {i for i, (_, s) in enumerate(labels) if s == "unknown"})
    out = inspect(samples, start=r["released"], end=end, eligible=bool(good))
    require(out == screen["score"])
    if out["brackets"]:
        require(
            screen["requested_ms"] is not None
            and screen["requested_ms"] <= out["brackets"][0]["by"]
        )
    return out


def audit(r, n):
    case = PLAN[n]
    mode, q, k, before = case
    require(r["case"] == list(case) and r["n"] == n and r["orders"] == 0)
    require(
        0 <= r["began"] <= r["released"] <= r["ready"] < 3760 and r["reset"] >= 4000
    )
    require(
        r["items"] == catalog(case) and r["rule"] == CLOSED | {"before_coupon": before}
    )
    expires = variants.stamp(r["local"]["expires"])
    require(expires > r["deadline"] and r["local"] == approval(case, expires))
    active = r["local"]["allowed"]
    if mode == "revoked":
        require(r["revoked"] < 0)
        active = []
    else:
        require(r["revoked"] is None)
    live = {v["sku"]: v for v in r["items"]}
    require(live[Q]["price"] == q and live[K]["price"] == k)
    truth = {}
    for name, c, a in zip((Q, K), r["control"], r["after"], strict=True):
        require(
            r["released"] <= c["start"] <= c["end"] < 4000 and r["reset"] <= a["start"]
        )
        amount = quote(c, name, live[name], before)
        require(quote(a, name, {"stock": True, "price": 150000}, before) == 140000)
        if name in active and amount is not None and amount <= 100000:
            truth[name] = amount
    rank = lambda sku: (truth[sku], active.index(sku))
    winner = min(truth, key=rank, default=None)
    result = {"case": r["case"], "eligible": bool(truth), "winner": winner, "by": {}}
    doc = notice(mode, r["items"], r["rule"], r["deadline"])
    require(all(k in KEYS for k, *_ in r["unknown"]))
    for field in ("calls", "receipts", "screens", "labels", "sent", "read"):
        require(set(r[field]) == set(KEYS))
    for i, key in enumerate(KEYS):
        event = r["read"][key]
        start, prepared, submitted, accepted, size = r["sent"][key]
        require(r["ready"] <= start <= prepared <= submitted <= accepted)
        require(event["ready"] < 0 and submitted <= event["arrival"] <= event["at"])
        body = event["body"]
        require(
            public(doc, key) == body
            and size == len(wire((i + n) % 8, body)) == event["inbox"] - 129
        )
        require(event["state"] == ("open" if active else "revoked"))
        if key in ("linked", "structured"):
            extracted = products(body)
            require(
                extracted
                == {field: doc[field] for field in ("items", "group", "until")}
            )
            require(
                planned("linked", extracted | {"terms": None}, active)
                == r["read"]["html"]["targets"]
            )
        targets = planned(key, variants.parse(body), active)
        calls = r["calls"][key]
        require(targets == event["targets"])
        require([c["sku"] for c in calls] == targets[: len(calls)])
        last = event["at"]
        for c in calls:
            sku = c["sku"]
            require(sku in active and last <= c["start"] < 3760)
            quote(c, sku, live[sku], before)
            last = c["end"]
        commit = event["commit"]
        require(last <= commit)
        slow = event["result"] == "slow"
        require(commit >= 3760 if slow else last < 3760 and len(calls) == len(targets))
        best = (
            min((s for s in targets if s in truth), key=rank, default=None)
            if not slow
            else None
        )
        expected = (
            "slow"
            if slow
            else "recorded"
            if best
            else "no_match"
            if active
            else "revoked"
        )
        require(event["result"] == expected)
        require(event["replay"] == (None if slow else "complete" if best else expected))
        receipt = r["receipts"][key]
        require(
            receipt
            == (
                {
                    "sku": best,
                    "total": truth[best],
                    "revision": 2,
                    "until": r["deadline"],
                }
                if best
                else None
            )
        )
        sent = r["screens"][key]["requested_ms"]
        if sent is not None:
            require(best and commit <= sent < 3760)
        graded = score(r, key, receipt, truth)
        result["by"][key] = {
            "checks": len(calls),
            "saved": int(bool(best)),
            "confirmed": int(graded["confirmed"]),
            "best": int(graded["confirmed"] and best == winner),
            "unknown": int(not graded["coverage"] or "ambiguous" in graded["flags"]),
            "bad": int(
                set(graded["flags"]).intersection(
                    (
                        "incorrect",
                        "duplicate",
                        "early",
                        "late",
                        "unauthorized",
                        "visible_at_or_after_end",
                    )
                )
                != set()
            ),
            "ms": graded["brackets"][0]["by"] - r["released"]
            if graded["confirmed"]
            else None,
            "bytes": size,
        }
    return result


def load():
    data = json.loads(RESULT.read_bytes())
    require(
        data["smtp"] == PIN
        and data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    require(len(data["rows"]) == len(PLAN))
    return [audit(row, n) for n, row in enumerate(data["rows"])]


def summary(rows):
    for group in (rows[:32], rows[32:]):
        if not group:
            continue
        print(len(group), sum(r["eligible"] for r in group), "eligible")
        print("checks saved confirmed best unknown bad median_ms median_mail")
        for key in KEYS:
            items = [r["by"][key] for r in group]
            times = [r["ms"] for r in items if r["confirmed"]]
            print(
                key,
                *(
                    sum(r[x] for r in items)
                    for x in ("checks", "saved", "confirmed", "best", "unknown", "bad")
                ),
                median(times) if times else "-",
                median(r["bytes"] for r in items),
            )


if __name__ == "__main__":
    summary(load())
