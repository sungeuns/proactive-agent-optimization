"""Reconstruct price selection, intermediate Store API actions and virtual display outcomes."""

import argparse
import json
from collections import Counter

from tools.basket_choice import options, verify_quote

from .woo.basket import (
    LANES,
    PENDING,
    PLAN,
    PROGRESS,
    REPEAT,
    REPORT,
    conditions,
    decide,
    document,
)
from .woo.prices import require
from .woo.reader import SKU
from .woo.screen import decode, inspect
from .woo.sweep_wire import tag


def ground(price, used, terms):
    discount = 10000 if used else 0
    subtotal = price - discount
    fee = (
        terms["fee"]
        if (price if terms["before_coupon"] else subtotal) < terms["minimum"]
        else 0
    )
    return {
        "status": "ready",
        "count": 1,
        "sku": SKU,
        "currency": "KRW",
        "decimals": 0,
        "coupon_applied": used,
        "discount": discount,
        "shipping": fee,
        "tax": 0,
        "total": subtotal + fee,
    }


def check_steps(r, method, ref, low, high):
    plain, use = ref["plain"], ref["use"]
    steps = [
        ["product", "GET"],
        ["cart", "GET"],
        ["cart/update-customer", "POST"],
        ["cart/add-item", "POST", plain["total"], plain["shipping"]],
    ]
    key = "plain"
    if method in ("use", "undo") or (method == "first" and plain["total"] > 100000):
        steps.append(["cart/apply-coupon", "POST", use["total"], use["shipping"]])
        key = "use"
        if method == "undo" and use["total"] >= plain["total"]:
            steps.append(
                ["cart/remove-coupon", "POST", plain["total"], plain["shipping"]]
            )
            key = "plain"
    require(
        r["method"] == method
        and r["steps"] == steps
        and r["quote"] == ref[key]
        and low <= r["start"] <= r["end"] <= high
        and r["sql"] > 0,
        "Invalid checkout state, sequence or clock",
    )
    return key


def verify(r, spec, docs):
    name, price, before, fee, policy = spec
    base = r["base"]
    stop = base + 2000
    require(
        tuple(r["spec"]) == spec
        and base % 1000 == 0
        and base <= r["began"] <= r["sent"] < stop
        and r["scheduled"] == {"alarm": base // 1000, "end": stop // 1000}
        and r["actual"] == {"fee": fee, "before_coupon": before, "minimum": 100000}
        and r["disclosed"] == conditions(spec),
        "Sale window or shipping changed",
    )
    require(
        r["initial"] == r["after"] == ground(150000, policy != "never", r["actual"]),
        "Initial/final total",
    )
    revoked = name == "revoke"
    if revoked:
        require(
            type(r["revoked"]) is int and base - 3000 <= r["revoked"] < base,
            "Missing revocation",
        )
    else:
        require(r["revoked"] is None, "Unexpected revocation")
    active = set() if revoked else set(LANES)
    require(
        set(r["lanes"]) == set(r["reads"]) == active
        and set(r["receipts"]) == set(r["screens"]) == set(LANES)
        and set(r["controls"]) == {"plain", "use"},
        "Missing path",
    )
    ref = {}
    for key, (start, end, q) in r["controls"].items():
        require(
            r["sent"] <= start <= end < stop
            and q == ground(price, key == "use", r["actual"]),
            "Invalid reference",
        )
        ref[key] = q
    best = min(ref[k]["total"] for k in options(policy))
    eligible = not revoked and best <= 100000
    results = {}
    if not revoked:
        original = {k: docs[r["reads"][k][0]] for k in ("html", "markup")}
        require(original["markup"].startswith(original["html"]), "Unequal HTML")
    for k in LANES:
        v = r["screens"][k]
        asked = v["requested_ms"]
        c = Counter(eligible=int(eligible))
        results[k] = c
        amount = None
        if not revoked:
            key, at = r["reads"][k]
            body = docs[key]
            require(
                r["began"] <= at <= r["sent"]
                and body == document(k, original, r["disclosed"]),
                "Different public data",
            )
            obs, methods = decide(k, body, policy)
            row = r["lanes"][k]
            require(
                obs == price
                and len(methods) == len(row["checks"])
                and row["when"] < stop,
                "Price selection",
            )
            finished = r["sent"]
            chosen = []
            for client, mode in zip(row["checks"], methods, strict=True):
                path = check_steps(client, mode, ref, r["sent"], row["when"])
                require(
                    path in options(policy)
                    and verify_quote(client["quote"], SKU, price, 10000, policy)[0]
                    == path,
                    "Wrong choice",
                )
                finished = max(finished, client["end"])
                chosen.append(path)
                c.update(
                    api=len(client["steps"]),
                    sql=client["sql"],
                    guests=1,
                    removed=int(len(client["steps"]) == 6),
                )
            pick = min(chosen, key=lambda path: ref[path]["total"])
            amount = ref[pick]["total"]
            inside = amount <= 100000
            require(
                row["total"] == amount
                and row["option"] == pick
                and row["state"] == ("recorded" if inside else "ineligible"),
                "Substituted choice",
            )
            if inside:
                require(
                    eligible
                    and type(asked) is int
                    and finished <= base + asked <= row["when"]
                    and r["receipts"][k] == [[SKU, amount]],
                    "Unexpected receipt",
                )
            c.update(
                public=len(body.encode()),
                saved=int(inside),
                least=int(inside and amount == best),
                regret=(amount - best if inside else 0),
            )
        if amount is None or amount > 100000:
            require(asked is None and not r["receipts"][k], "Unexpected alert")
        score = inspect(v["samples"], start=0, end=2000, eligible=eligible)
        require(
            score == v["score"]
            and all(asked is not None and asked <= b["by"] for b in score["brackets"]),
            "Display mismatch",
        )
        c.update(
            confirmed=int(score["confirmed"]),
            best=int(score["confirmed"] and amount == best),
            quiet=int(score["outcome"] == "quiet"),
            uncertain=int(not score["coverage"]),
            samples=score["counts"]["samples"],
            wrong=score["counts"]["wrong"],
        )
    return results


def observed_errors(row, index):
    require(row["offset"] == index % len(LANES), "Incorrect work order")
    expected = {
        (k, i)
        for k, v in row["screens"].items()
        for i, (_, state) in enumerate(decode(v["samples"]))
        if state == "unknown"
    }
    for key, i, elapsed, raw in row["unknown"]:
        require(
            (key, i) in expected
            and type(elapsed) is int
            and elapsed >= 0
            and raw in ("unknown", "wrong", "blank", "exact")
            and (raw == "unknown" or elapsed > 2),
            "Missing uncertainty",
        )
        expected.remove((key, i))
    require(not expected, "Gap in uncertainty tracking")


def audit(data, *, partial=False, repeat=False):
    if not partial:
        require(
            len(data["rows"]) == len(PLAN) and data.get("orders") == 0,
            "Incomplete study",
        )
    for code, body in data["docs"].items():
        require(tag(body.encode()) == code, "Wrong public source")
    groups = {}
    last = 0
    for i, r in enumerate(data["rows"]):
        require(r["base"] > last, "Overlapping trials")
        last = r["base"] + 2000
        record = verify(r, PLAN[i], data["docs"])
        if repeat:
            observed_errors(r, i)
        else:
            require("offset" not in r and "unknown" not in r, "Mismatched series")
        for group in ("all", r["spec"][0], r["spec"][-1] + "_policy"):
            for k, c in record.items():
                groups.setdefault(group, {}).setdefault(k, Counter()).update(c)
    return groups


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept-run", action="store_true")
    cli.add_argument("--repeat", action="store_true")
    args = cli.parse_args()
    src, dst = (PROGRESS, REPEAT) if args.repeat else (PENDING, REPORT)
    raw = (src if args.accept_run else dst).read_bytes()
    checks = audit(json.loads(raw), repeat=args.repeat)
    if args.accept_run:
        with dst.open("xb") as f:
            f.write(raw)
    print(json.dumps(checks["all"], indent=2))
