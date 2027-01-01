"""Offline first-wave comparison against guest carts from the parcel screen trial.

Give all five methods identical inventory and timing metadata. The extra native
control cannot use the extension's timing metadata. Coverage, payable amount
and validity are separate scores. Only the extension path reached a screen.
"""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PATH = Path(__file__).resolve().parents[1] / "results/parcel-live.json"
# Seed and administrative schedule in parcel_live.py and parcel_live.php.
INITIAL = {"minimum": 100000, "fee": 4000}
LIMIT = 100000


def require(ok):
    if not ok:
        raise ValueError("Inconsistent parcel comparison evidence")


def numbered(rows, items):
    indexed = {items[r["id"]]: r for r in rows}
    require(len(indexed) == len(rows))
    return indexed


def observation(row, mode, rule):
    if not row["is_in_stock"] or not row["is_purchasable"] or row["is_on_backorder"]:
        return None
    price = int(row["prices"]["price"])
    if mode == "native":
        return price, price, None
    meta = row["extensions"]["offerwatch-delivery"]
    if mode == "public":
        amount = meta["total"]
    elif mode == "unit":
        amount = price
    else:
        terms = INITIAL if mode == "fixed" else rule
        amount = price + (terms["fee"] if price < terms["minimum"] else 0)
    return price, amount, meta["until"], meta["sale_from"], meta["sale_end"]


def score(data):
    ids = data["ids"]
    items = {pid: i for i, pid in enumerate(ids, 1)}
    require(len(ids) == len(items) == 12 and data["orders"] == 0)
    arm = data["armed"]["plan"]
    require(arm["limit"] == LIMIT and arm["interval"] == 60000)
    frame = next(t for t, label in data["frames0"] if label == "expected")
    now = arm["next"] + frame
    traffic = data["traffic"]
    require(len(traffic) == 6 and traffic[3]["prepared"] <= now)
    base, first, second = (numbered(c["rows"], items) for c in traffic[1:4])
    require(set(base) == set(first) == set(items.values()))
    tokens = set()
    for call, rows in zip(traffic[1:4], (base, first, second), strict=True):
        token = parse_qs(urlsplit(call["path"]).query)["offerwatch_check"][0]
        require(token not in tokens)
        tokens.add(token)
        for i, row in rows.items():
            require(
                row["sku"] == f"PARCEL-{i:02d}"
                and row["prices"]["currency_code"] == "KRW"
            )
            meta = row["extensions"]["offerwatch-delivery"]
            if not meta:
                require(not row["is_in_stock"])
                continue
            require(
                meta["id"] == row["id"]
                and meta["sku"] == row["sku"]
                and meta["check"] == token
            )
            require(
                meta["unit"] == int(row["prices"]["price"])
                and meta["unit"] + meta["shipping"] == meta["total"]
            )
            require(
                meta["until"]
                == min(
                    meta["sale_end"] or data["approval"]["until"],
                    data["approval"]["until"],
                )
            )
    # Cart snapshots do not contain sale dates. Use independently specified
    # campaign lengths, including the shortened #7, only for reference scoring.
    start = data["drop"]["from"]
    approval = data["approval"]["until"]
    deadlines = {
        i: approval if i == 3 else min(approval, start + {5: 95, 7: 450}.get(i, 540))
        for i in base
    }
    carts = {
        phase: numbered(data[phase], items)
        for phase in ("base", "first", "confirmed", "second")
    }
    require(all(set(rows) == set(base) for rows in carts.values()))
    eligible = set()
    short = []
    for i in sorted(base):
        initial = carts["base"][i]["cart"]
        require(
            initial["status"] == "ready"
            and initial["total"] > LIMIT
            and initial["sku"] == base[i]["sku"]
        )
        require(initial["total"] == observation(base[i], "fixed", INITIAL)[1])
        c = carts["confirmed"][i]["cart"]
        require(carts["confirmed"][i]["at"] >= now)
        if c["status"] == "unavailable":
            continue
        require(
            c["status"] == "ready"
            and c["sku"] == base[i]["sku"]
            and c["count"] == 1
            and c["currency"] == "KRW"
        )
        if c["total"] <= LIMIT:
            if deadlines[i] * 1000 - now >= 60000:
                eligible.add(i)
            else:
                short.append(i)
    methods = {}
    for label, mode, repeat in (
        ("price_only", "unit", False),
        ("fixed_shipping", "fixed", False),
        ("current_rule", "known", False),
        ("public_once", "public", False),
        ("public_twice", "public", True),
        ("current_rule_twice", "known", True),
        ("native_without_deadlines", "native", False),
    ):
        picked = {}
        skipped = []
        for i, row in first.items():
            if observation(base[i], mode, INITIAL)[1] <= LIMIT:
                skipped.append(i)
                continue
            quote = observation(row, mode, data["drop"])
            if quote is None or quote[1] > LIMIT:
                continue
            if mode != "native" and (
                quote[2] * 1000 - now < 60000 or quote[3] * 1000 > now
            ):
                continue
            if repeat:
                require(i in second)
                if quote != observation(second[i], mode, data["drop"]):
                    continue
            picked[i] = quote
        hit = set(picked) & eligible
        exact = {
            i for i in hit if picked[i][1] == carts["confirmed"][i]["cart"]["total"]
        }
        methods[label] = {
            "extra_public_gets_after_registration": 1 + int(repeat),
            "already_below_at_registration": sorted(skipped),
            "picked": sorted(picked),
            "eligible": sorted(hit),
            "false": sorted(set(picked) - eligible),
            "missed": sorted(eligible - hit),
            "numeric_total_matches": sorted(exact),
            "total_and_deadline_matches": None
            if label == "native_without_deadlines"
            else sorted(i for i in exact if picked[i][2] == deadlines[i]),
        }
    shown = []
    for phase in (0, 1):
        status = data[f"shown{phase}"]
        visible = (
            arm["next"]
            + phase * arm["interval"]
            + next(t for t, label in data[f"frames{phase}"] if label == "expected")
        )
        hits = numbered(status["plan"]["events"][0]["hits"], items)
        require(status["notes"] == 1)
        for i, h in hits.items():
            reference = carts["second" if phase else "confirmed"][i]["cart"]
            require(
                reference["status"] == "ready"
                and h["total"] == reference["total"] <= LIMIT
                and h["until"] == deadlines[i]
                and h["until"] * 1000 - visible >= 60000
            )
        shown.append(sorted(hits))
    require(shown[0] == methods["public_twice"]["picked"])
    return {
        "eligible_first": sorted(eligible),
        "too_short": short,
        "methods": methods,
        "shown": shown,
        "eligible_first_shown_later": sorted(eligible.intersection(shown[1])),
        "first_screen_ms": now,
        "first_remaining_ms": {str(i): deadlines[i] * 1000 - now for i in sorted(base)},
        "independent_cart_count": sum(
            len(data[k]) for k in ("base", "first", "confirmed", "second")
        ),
        "actual_public_gets": len(traffic),
        "registration_gets": 2,
        "notifications": [data[f"shown{i}"]["notes"] for i in (0, 1)],
    }


if __name__ == "__main__":
    print(json.dumps(score(json.loads(PATH.read_bytes())), indent=2))
