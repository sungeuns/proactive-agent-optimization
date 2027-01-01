"""Verify pinned Woo receipts offline, then replay observers on the same writes."""

import json
from collections import Counter
from itertools import pairwise

from . import catch_renew_shelfstart_woo as woo
from . import catch_renew_tracegap_woo_capture as capture
from . import catch_renew_tracegap_woo_cases as design
from . import catch_renew_tracegap_woo_expiry as expiry
from .catch_renew_shelfstart_woo import check, same

ARCHIVE = "0e4c697284e6070ad6a153078662a6f1567879f6c143a2489866d11e657b2070"
EXPIRY = "4baff597a6e8ffed230067020425fe77c72941f30d88b82bfe09d8b58894301d"
STOCK = ["quantity", "status", "product", "stock"]
SIGNALS = {
    "raise": ["product"],
    "lower": ["product"],
    "zero": STOCK,
    "refill": STOCK,
    "higher": ["rate"],
    "lowerRate": ["rate"],
    "hold": ["explicit"],
    "release": ["explicit"],
    "checkout": ["checkout"],
    "exception": ["exception"],
}
EXPANDED = set(STOCK) | {"rate", "checkout", "exception"}
POLICIES = {
    "product": {"product"},
    "expanded": EXPANDED,
    "end": {"end"},
    "expandedEnd": EXPANDED | {"end"},
    "explicit": EXPANDED | {"explicit"},
    # Post hoc. A stock setter outside these ten paths may skip product entirely.
    "compact": {"product", "rate", "checkout", "exception", "explicit"},
}
CHANGES = {
    "raise": ("unit", 96001),
    "lower": ("unit", 96000),
    "zero": ("stock", 0),
    "refill": ("stock", 1),
    "higher": ("shipping", 4001),
    "lowerRate": ("shipping", 4000),
    "hold": ("held", 1),
    "release": ("held", 0),
    "checkout": ("held", 1),
    "exception": ("held", 0),
}


def read():
    raw = capture.OUT.read_bytes()
    check(woo.digest(raw) == ARCHIVE, "Woo capture changed")
    return json.loads(raw)


def ordered(*stamps):
    check(
        all(type(x) is int and x > 0 for x in stamps)
        and all(x < y for x, y in pairwise(stamps)),
        "clock order",
    )


def receipt(cart, state):
    ordered(cart["begin"], cart["end"])
    return verify_guest(cart["receipt"], state)


def verify_guest(r, state):
    ordered(r["started"], r["finished"])
    if state["stock"] <= state["held"]:
        expected = {"status": 400, "error": woo.HELD if state["held"] else woo.OUT}
    else:
        p, s = state["unit"], state["shipping"]
        expected = {"status": 201, "unit": p, "shipping": s, "fee": 0, "total": p + s}
    same(
        r, dict(expected, started=r["started"], finished=r["finished"]), "guest receipt"
    )
    return r.get("total")


def verify_row(row, case, mode):
    same(
        [row["case"], row["mode"], row["prepared"]["counts"]],
        [case, mode, [2, 2, 0]],
        "setup",
    )
    ordered(row["prepared"]["at"], row["before"]["receipt"]["started"])
    state = {"unit": 96000, "shipping": 4000, "stock": 1, "held": 0}
    receipt(row["before"], state)
    prev = row["before"]["end"]
    path = design.PATHS[case]
    steps = []
    for group, call in zip(
        [path] if mode == "together" else [[s] for s in path], row["calls"], strict=True
    ):
        ordered(prev, call["start"])
        prev = call["start"]
        events = iter(call["events"])
        for idx, (step, w, cart) in enumerate(
            zip(group, call["writes"], call["carts"], strict=True), 1
        ):
            same(w["step"], step, "write order")
            ordered(
                prev, w["a"], w["b"], cart["begin"], cart["end"], w["c"], call["end"]
            )
            prev = w["c"]
            field, value = CHANGES[step]
            state[field] = value
            total = receipt(cart, state)
            marks = []
            lower = w["a"]
            for signal in SIGNALS[step] + (["end"] if idx == len(group) else []):
                event = next(events, None)
                check(event is not None, "missing event")
                same([event["phase"], event["signal"]], [idx, signal], "hook order")
                if signal == "end":
                    ordered(w["c"], event["begin"], event["end"], call["end"])
                else:
                    ordered(lower, event["begin"], event["end"], w["b"])
                    lower = event["end"]
                check(
                    type(event["queries"]) is int and event["queries"] >= 0, "queries"
                )
                # Quantity updates precede the stock status update in this capture.
                available = bool(state["stock"]) != (signal == "quantity")
                expected = {
                    **state,
                    "in": available,
                    "total": total if available else None,
                }
                same({k: event[k] for k in expected}, expected, "snapshot")
                marks.append(event)
            steps.append((total, marks))
        check(next(events, None) is None, "unexpected event")
        prev = call["end"]
    ordered(prev, row["after"]["begin"])
    final = receipt(row["after"], state)
    same(final, woo.CAP, "final cart")
    return steps, final


def evidence(observations, final):
    last = None
    for idx, total in observations:
        if total is None:
            last = None
        elif total > woo.CAP:
            last = idx
    return last if final is not None and final <= woo.CAP else None


def replay(steps, final, signals):
    truth = evidence([(i, v) for i, (v, _) in enumerate(steps)], final)
    seen = []
    score = Counter(rows=1, writes=len(steps), tp=0, tn=0, fp=0, fn=0, stale=0)
    for idx, (total, events) in enumerate(steps):
        marks = [e for e in events if e["signal"] in signals]
        if not marks:
            continue
        score["covered"] += 1
        score["matched"] += int(marks[-1]["total"] == total)
        seen.append((idx, marks[-1]["total"]))
        for mark in marks:
            score["reads"] += 1
            score["queries"] += mark["queries"]
            score["ns"] += mark["end"] - mark["begin"]
            score["transient"] += int(mark["total"] != total)
    predicted = evidence(seen, final)
    score[
        ("t" if (predicted is None) == (truth is None) else "f")
        + ("n" if predicted is None else "p")
    ] += 1
    if truth is not None and predicted is not None and predicted < truth:
        score["stale"] = int(
            any(steps[i][0] is None for i in range(predicted + 1, truth))
        )
    return score


def audit(data):
    same(data["sources"], capture.sources(), "lab inputs changed")
    groups = {k: {p: Counter() for p in POLICIES} for k in ("split", "together", "all")}
    carts = Counter()
    previous = 1
    for repeat, (zone, store) in enumerate(
        zip(design.ZONES, data["records"], strict=True)
    ):
        same(
            [store["zone"], store["versions"], store["ids"], store["close"]],
            [zone, woo.VERSIONS, woo.IDS, [0, 0, 0]],
            "store",
        )
        for (case, mode), row in zip(design.matrix(repeat), store["rows"], strict=True):
            ordered(previous, row["before"]["begin"])
            steps, final = verify_row(row, case, mode)
            previous = row["after"]["end"]
            for cart in [row["before"], row["after"]] + [
                v for c in row["calls"] for v in c["carts"]
            ]:
                carts.update([cart["receipt"].get("error", "ok")])
                carts["ns"] += cart["end"] - cart["begin"]
            for name, signals in POLICIES.items():
                score = replay(steps, final, signals)
                groups[mode][name].update(score)
                groups["all"][name].update(score)
    return {"carts": carts, **groups}


def read_expiry():
    raw = expiry.OUT.read_bytes()
    check(woo.digest(raw) == EXPIRY, "expiry capture changed")
    data = json.loads(raw)
    same(data["sources"], expiry.sources(), "expiry lab inputs changed")
    return data["record"]


def audit_expiry(d):
    same(
        [d["ids"], d["versions"], d["prepared"]["counts"], d["close"]],
        [woo.IDS, woo.VERSIONS, [2, 2, 0], [0, 0, 0]],
        "expiry setup",
    )
    totals = []
    for key, price, held in [
        ("initial", 96000, 0),
        ("held", 96001, 1),
        ("free", 96001, 0),
        ("final", 96000, 0),
    ]:
        totals.append(
            verify_guest(
                d[key], {"unit": price, "shipping": 4000, "stock": 1, "held": held}
            )
        )
    before, after = d["idle"]["before"], d["idle"]["after"]
    start = d["start"]["at"]
    for event, held, total in [
        (d["start"], 1, None),
        (before, 1, None),
        (after, 0, 100001),
        (d["drop"], 0, 100000),
    ]:
        same([event["held"], event["total"]], [held, total], "expiry status")
    marks = d["marks"]
    same(
        [[e["signal"], e["held"], e["total"]] for e in marks],
        [
            ["product", 0, 100001],
            ["explicit", 1, None],
            ["end", 1, None],
            ["end", 0, 100001],
            ["product", 0, 100000],
            ["end", 0, 100000],
        ],
        "expiry marks",
    )
    ordered(
        d["prepared"]["at"],
        d["initial"]["started"],
        d["initial"]["finished"],
        marks[0]["at"],
        marks[1]["at"],
        start,
        d["held"]["started"],
        d["held"]["finished"],
        before["at"],
        start + 60000,
        after["at"],
        marks[3]["at"],
        d["free"]["started"],
        d["free"]["finished"],
        marks[4]["at"],
        marks[5]["at"],
        d["final"]["started"],
        d["final"]["finished"],
    )
    check(
        start <= marks[2]["at"] < d["held"]["started"]
        and marks[4]["at"] <= d["drop"]["at"] <= marks[5]["at"],
        "expiry boundaries",
    )

    def found(signals):
        return (
            evidence(
                [
                    (i, m["total"])
                    for i, m in enumerate(marks)
                    if m["signal"] in signals
                ],
                totals[-1],
            )
            is not None
        )

    return {
        "probe_ms": [before["at"] - start, after["at"] - start],
        "carts": totals,
        "guestEligible": evidence(enumerate(totals), totals[-1]) is not None,
        "explicit": found(POLICIES["explicit"]),
        "explicitPlusIdleEnd": found(POLICIES["explicit"] | {"end"}),
    }


if __name__ == "__main__":
    print(
        json.dumps({**audit(read()), "expiry": audit_expiry(read_expiry())}, indent=2)
    )
