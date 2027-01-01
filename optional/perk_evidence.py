"""Reconstruct each recorded campaign from its controls, mail, carts and pixels."""

import json
from statistics import median

from pao.core import require
from tools import perks
from tools.basket_choice import verify_quote

from .inbox_lab import PIN
from .perk_panel import (
    CEILING,
    KEYS,
    PLAN,
    PRICE,
    REFRESH,
    REFRESH_KEYS,
    RESULT,
    ROOT,
    RPATH,
    SKU,
    doc,
    items,
    local,
)
from .variant_evidence import ABSENT, score
from .woo.reader import page
from .woo.rule_mail import wire
from .woo.screen import decode, encode, inspect

SAMPLE = ROOT / "examples/perks/measured.json"
REJECTED = ABSENT | {"status": "coupon_rejected"}


def off(c):
    return c["amount"] * (1100 if c["kind"] == "percent" else 1)


def total(c, mode=""):
    if c["minimum"] > PRICE or c["sku"] != SKU:
        return None
    free = c["free"]
    if c["code"] == "perk01":
        if mode in ("spent", "member"):
            return None
        if mode in ("added", "removed"):
            free = mode == "added"
    return PRICE - off(c) + (0 if free or off(c) <= 10000 else 15000)


def expected(key, coupons, approved):
    rows = [c for c in coupons if c["code"] in approved]
    if not rows or key == "price":
        return []
    if key == "all":
        return [c["code"] for c in rows]
    if key == "first":
        return [rows[0]["code"]]
    if key == "face":
        return [max(rows, key=off)["code"]]
    valid = [c for c in rows if total(c) is not None]
    if key == "limits":
        return [max(valid, key=off)["code"]] if valid else []
    ranked = sorted((c for c in valid if total(c) <= CEILING), key=total)
    return [c["code"] for c in ranked[: 2 if key == "retry" else 1]]


def audit_decision(r, k, targets, controls, codes, truth, parallel, size, window):
    """Check separate cart results, a single receipt and pixel-level display timing."""
    e = r["read"][k]
    winner = min(truth, key=truth.get, default=None)
    require(e["targets"] == targets)
    calls = e["calls"]
    require(len(calls) <= len(targets))
    rejected = count = 0
    valid = []
    last = e["at"]
    for i, a in enumerate(calls):
        code = targets[i]
        require(k == "all" or not valid and (not i or calls[i - 1] is not None))
        if a is None:
            continue
        require(a["code"] == code and code in codes and a["quote"] == controls[code])
        require(
            e["at"] <= a["queued"] <= a["start"] < window - 240
            and a["start"] <= a["end"] < window
        )
        if k != "all":
            require(last <= a["queued"])
        last = max(last, a["end"])
        parallel.extend([(a["start"], 1), (a["end"], -1)])
        count += 1
        rejected += int(a["quote"] == REJECTED)
        if code in truth:
            valid.append(code)
    require(
        len(calls) == len(targets)
        or (k in ("retry", "two", "largest") and calls and (valid or calls[-1] is None))
    )
    slow = e["decision"] == "slow"
    selected = min(valid, key=truth.get, default=None) if not slow else None
    require(e["chosen"] == selected)
    receipt = None
    if selected:
        require(
            e["decision"] == "recorded"
            and last <= e["commit"] < window
            and e["replay"] == "inactive"
        )
        receipt = {
            "code": selected,
            "sku": SKU,
            "total": truth[selected],
            "until": r["deadline"],
        }
    else:
        require(e["commit"] is None and e["replay"] is None)
        require(slow or e["decision"] == ("revoked" if not codes else "no_match"))
    require(receipt == r["receipts"][k])
    screen = r["screens"][k]
    if screen["requested_ms"] is not None:
        require(receipt and e["commit"] <= screen["requested_ms"] < window - 240)
    out = score(r, k, receipt and receipt | {"sku": selected}, truth, end=window)
    delayed = {
        idx
        for lane, idx, ms, state in r["unknown"]
        if lane == k and ms > 2 and state != "unknown"
    }
    samples = [v for i, v in enumerate(decode(screen["samples"])) if i not in delayed]
    secondary = inspect(
        encode(samples), start=r["released"], end=window, eligible=bool(truth)
    )
    return {
        "checks": count,
        "rejected": rejected,
        "saved": int(bool(receipt)),
        "confirmed": int(out["confirmed"]),
        "lowest": int(bool(out["confirmed"] and truth[selected] == truth[winner])),
        "sensitivity": int(secondary["confirmed"]),
        "unknown": int(not out["coverage"] or "ambiguous" in out["flags"]),
        "bad": int(
            bool(
                set(out["flags"])
                & {
                    "incorrect",
                    "duplicate",
                    "early",
                    "late",
                    "unauthorized",
                    "visible_at_or_after_end",
                }
            )
        ),
        "mail": size,
        "delay": out["brackets"][0]["by"] - r["released"] if out["confirmed"] else None,
    }


def audit(r, n, refresh=False):
    case = (REFRESH if refresh else PLAN)[n]
    keys = REFRESH_KEYS if refresh else KEYS
    mode = case[0]
    require(r["n"] == n and r["case"] == list(case) and r["orders"] == 0)
    require(
        0 <= r["began"] <= r["released"] <= r["ready"] < 4760 and r["reset"] >= 5000
    )
    require(page(r["page"], False) == PRICE)
    require(verify_quote(r["prior"], SKU, PRICE, 10000, "never") == ("plain", PRICE))
    expires = perks.stamp(r["local"]["expires"])
    require(expires > r["deadline"] and r["local"] == local(case, expires))
    codes = [] if mode == "revoked" else r["local"]["allowed"]
    coupons = items(case)
    notice = doc(coupons, r["deadline"])
    require(notice == r["notice"])
    updated = items(case)
    require(("refresh" in r) == refresh)
    if refresh:
        if mode in ("added", "removed"):
            updated[0]["free"] = mode == "added"
        event = r["refresh"]
        require(r["released"] <= event["start"] <= event["end"] <= r["ready"])
        require(event["notice"] == doc(updated, r["deadline"]))
    controls = {}
    truth = {}
    for c, a in zip(coupons, r["control"], strict=True):
        code = c["code"]
        require(a["code"] == code and r["released"] <= a["start"] <= a["end"] < 5000)
        net = total(c, mode)
        q = controls[code] = a["quote"]
        if net is None:
            require(q == REJECTED)
        else:
            require(verify_quote(q, SKU, PRICE, off(c), "required") == ("use", net))
            if code in codes and net <= CEILING:
                truth[code] = net
    after = r["after"]
    require(
        after["code"] == "perk01"
        and after["start"] >= r["reset"]
        and after["end"] >= after["start"]
        and after["quote"] == REJECTED
    )
    require(all(k in keys for k, *_ in r["unknown"]))
    for name in ("sent", "read", "labels", "screens", "receipts"):
        require(set(r[name]) == set(keys))
    winner = min(truth, key=truth.get, default=None)
    result = {"case": r["case"], "eligible": bool(truth), "winner": winner, "by": {}}
    parallel = []
    for j, k in enumerate(keys):
        e = r["read"][k]
        body = e["body"]
        seen = updated if k in ("latest", "latest_json") else coupons
        require(
            perks.parse(body, k in ("typed", "latest_json")) == doc(seen, r["deadline"])
        )
        start, prepared, submitted, ack, size = r["sent"][k]
        require(r["ready"] <= start <= prepared <= submitted <= ack)
        require(e["ready"] < 0 and submitted <= e["arrival"] <= e["at"])
        require(len(wire((j + n) % 8, body)) == size == e["inbox"] - 129)
        targets = expected(k, seen, codes)
        result["by"][k] = audit_decision(
            r, k, targets, controls, codes, truth, parallel, size, 5000
        )
    level = 0
    for _, change in sorted(parallel):
        level += change
        require(0 <= level <= 7)
    return result


def load(file=RESULT, refresh=False):
    data = json.loads(file.read_bytes())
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
    require(len(data["rows"]) == len(REFRESH if refresh else PLAN))
    return [audit(r, n, refresh) for n, r in enumerate(data["rows"])]


def summary(rows, columns=KEYS):
    for group in (rows[:24], rows[24:]):
        if not group:
            continue
        print(len(group), "eligible", sum(x["eligible"] for x in group))
        for k in columns:
            data = [x["by"][k] for x in group]
            keys = [x for x in data[0] if x != "delay"]
            if k == columns[0]:
                print(*keys, "median_ms")
            d = [v["delay"] for v in data if v["delay"] is not None]
            print(k, *(sum(v[x] for v in data) for x in keys), median(d) if d else "-")


if __name__ == "__main__":
    summary(load())
    summary(load(RPATH, True), REFRESH_KEYS)
