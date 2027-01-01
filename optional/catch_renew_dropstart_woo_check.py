"""Audit the time used by WooCommerce, independently of cart completion time."""

import json
from collections import Counter
from hashlib import sha256
from statistics import median

from . import catch_renew_dropstart_woo as lab
from . import catch_renew_dropstart_woo_capture as trial

PIN = "0d808940de97b618b1fa999e5c64cdbd9b074f923b17e75f030c5422c68c3746"
capture = trial.capture


def need(ok, why):
    if not ok:
        raise ValueError("DropStart " + why)


def frozen():
    raw = trial.OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN, "recording drift")
    return json.loads(raw)


def amount(p, t):
    if t < p["open"] or t >= p["close"]:
        return 120000
    return p["price"] + p["fee"] if p["stock"] else None


def admissible(value):
    return value is not None and value <= 110000


def audit(doc):
    need(
        set(doc) == {"sources", "initial", "steps"}
        and doc["sources"] == trial.sources(),
        "source drift",
    )
    first = doc["initial"]
    lab.validate_quote(first, None)
    previous = first["end"]
    latencies = [previous - first["begin"]]
    periods = []
    phases = Counter()
    checks = Counter()
    for version, (row, params) in enumerate(
        zip(doc["steps"], trial.design(), strict=True), 1
    ):
        method, args, labels, lead = params
        need(
            set(row) == {"period", "method", "quotes"} and row["method"] == method,
            "design",
        )
        p = row["period"]
        need(p["version"] == version and p["armed"] >= previous, "schedule order")
        if method == "replace":
            last = periods[-1]
            args = (*args, last["open"], last["close"])
        lab.validate_schedule(p, args, method == "arm")
        periods.append(p)
        previous = p["armed"]
        seen = set()
        for q, goal in zip(row["quotes"], trial.targets(p, labels, lead), strict=True):
            lab.validate_quote(q, p)
            t = q["at"]
            end = q["end"]
            need(t >= max(previous, goal), "clock order")
            previous = end
            latencies.append(end - t)
            old = amount(p, t)
            new = amount(p, end)
            need(q["amount"] == old, "incorrect guest price")
            phase = (
                "before" if t < p["open"] else "during" if t < p["close"] else "after"
            )
            phases[phase] += 1
            seen.add(phase)
            checks.update(
                opens_at_tick=int(t == p["open"]),
                closes_at_tick=int(t == p["close"]),
                opening_crossed=int(t < p["open"] <= end),
                closing_crossed=int(t < p["close"] <= end),
                changed_by_end=int(old != new),
                false_if_displayed=int(admissible(old) and not admissible(new)),
                missed_if_trusted=int(not admissible(old) and admissible(new)),
                sold_out=int(q["status"] == 400),
                eligible=int(admissible(old)),
            )
        if version <= 8 or version == 12:
            need(seen == {"before", "during", "after"}, "missing phase")
        else:
            need(seen == {"during"}, "replacement outside active window")
    need(previous < periods[8]["close"], "old rule would no longer apply")
    need(len({p["html"] for p in periods}) == 1, "public display drift")
    return {
        "revisions": len(periods),
        "guest_carts_including_baseline": len(latencies),
        "php_ms_min_median_max": [min(latencies), median(latencies), max(latencies)],
        "scheduled_cart_phases": dict(phases),
        "checks": dict(checks),
        "replacement_amounts": [r["quotes"][0]["amount"] for r in doc["steps"][8:]],
    }
