"""Rescore the local shipping-change trial from mailbox, checkout and screen evidence."""

import json
from collections import Counter
from statistics import median

from pao.core import require
from tools.basket_choice import verify_quote

from .surprise_evidence import eligible, stats
from .woo import change_trial as trial
from .woo.screen import decode, inspect

EXAMPLE = trial.ROOT / "examples/surprise/changes.json"


def bounds(r):
    _, first, _, lag, span = r["case"]
    return (
        r["release"] if lag is not None else first * 1000,
        1000 * (first + (lag + span if lag is not None else 5)),
    )


def check_mail(r):
    mode, first, hint, lag, _ = r["case"]
    require(r["typed"] == (r["n"] + r["n"] // 2) % 2)
    require(len(r["readings"]) == 2)
    ready, sent = r["worker"]
    require(first * 1000 + 10 <= ready < first * 1000 + 1000)
    require((sent is None) == (mode in ("no_price", "no_both")))
    require(r["remaining"] == ([2, 2] if sent is None else [0, 0]))
    if sent:
        require(len(sent) == 2 and sent[0]["ack"] <= sent[1]["created"])
        for m in sent:
            require(
                max(ready, 1000 * first + (2150 if mode == "late_price" else 190))
                <= m["created"]
                <= m["start"]
                <= m["ack"]
            )
    before = None
    for i, reader in enumerate(r["readings"]):
        require(reader["ready"] < 0 and reader["searches"] > 0)
        events = reader["events"]
        times = [x["read"] for x in events]
        require(times == sorted(times) and all(0 <= t < 11000 for t in times))
        require(all(0 < x["bytes"] <= 65536 for x in events))
        hints = [x for x in events if "hint" in x]
        require(len(hints) == int(bool(sent)))
        if sent:
            require(
                hints[0]["hint"] == (first + hint) * 1000
                and hints[0]["read"] >= sent[i]["start"]
            )
        changes = [x for x in events if "change" in x]
        require(len(hints) + len(changes) == len(events))
        expected = trial.changes(r["case"])
        require(len(expected) == len(r["log"]))
        for rev, ((tick, op), change) in enumerate(
            zip(expected, r["log"], strict=True), 1
        ):
            require(change["op"] == op and "free_shipping" in change["hooks"])
            require(
                tick * 1000 <= change["start"] <= change["ready"] < (tick + 1) * 1000
            )
            if op == "before":
                before = change["ready"]
            record = change["record"]
            require(
                record
                == {
                    "rev": rev,
                    "price": record["price"],
                    "basis": "before" if op == "before" else "after",
                    "fee": 15000,
                    "minimum": 95000 if op == "lower" else 100000,
                }
            )
            require(
                record["price"]
                in ((100000, 150000) if tick == first + 5 else (100000,))
            )
            arrivals = [x for x in changes if x["change"]["rev"] == rev]
            delay = (
                {"late_change": 1070, "reversed": 1400}.get(mode, 0)
                if op == "before"
                else 0
            )
            offsets = [] if mode in ("no_change", "no_both") else [delay]
            if mode == "duplicate" and op == "lower":
                offsets.append(2180)
            require(len(offsets) == len(arrivals) == len(change["sent"]))
            for offset, attempt, arrival in zip(
                offsets, change["sent"], arrivals, strict=True
            ):
                start, ack = attempt[i]
                require(len(attempt) == 2 and change["ready"] + offset <= start <= ack)
                require(start <= arrival["read"] and arrival["change"] == record)
        require(len(changes) == sum(len(item["sent"]) for item in r["log"]))
    require(before == r["release"] and (lag is None) == (before is None))
    require((mode == "revoked") == (r["revoked"] is not None))
    if mode == "revoked":
        require(first * 1000 + 650 <= r["revoked"] < r["release"])


def cart(r, q, tick, phase):
    _, first, _, lag, span = r["case"]
    sale = first <= tick < first + 5
    cheap = lag is not None and first + lag <= tick < first + lag + span
    expected = 90000 if cheap else (105000 if sale else 140000)
    require(
        verify_quote(q["quote"], "UTC", 100000 if sale else 150000, 10000, "required")
        == ("use", expected)
    )
    require(
        q["total"] == expected
        and tick * 1000 + phase <= q["start"] <= q["end"] < (tick + 1) * 1000
    )
    if cheap:
        require(r["release"] <= q["start"])


def check_lane(r, k):
    lane = r["lanes"][k]
    screen = r["screens"][k]
    events = r["readings"][r["typed"] if k == "tag" else 1 - r["typed"]]["events"]
    prefix = []
    expected = []
    sent = screen["requested_ms"]
    for slot in range(10):
        base = slot * 1000
        cutoff = base + trial.OFFSET
        if expected or (r["revoked"] is not None and r["revoked"] <= cutoff):
            break
        known = [x for x in events if x["read"] <= cutoff]
        if not trial.decision(k, slot, prefix, known):
            continue
        require(len(prefix) < len(lane["checks"]) and (k == "dense" or len(prefix) < 2))
        q = lane["checks"][len(prefix)]
        prefix.append(q)
        require(q["slot"] == slot)
        cart(r, q, slot, trial.OFFSET)
        if q["end"] >= base + trial.DEADLINE:
            require(q["commit"] is None and q["decision"] == "slow")
            continue
        require(q["end"] <= q["commit"] < base + 1000)
        if q["total"] == 90000:
            require(q["decision"] == "recorded" and eligible(r))
            expected.append([len(prefix) + 1, 90000])
            if q["commit"] < base + trial.DEADLINE:
                require(
                    sent is not None and q["commit"] <= sent < base + trial.DEADLINE
                )
            else:
                require(sent is None)
        else:
            require(q["decision"] == "ineligible")
    require(prefix == lane["checks"] and expected == lane["receipts"])
    require(expected or sent is None)
    start, end = bounds(r)
    score = inspect(screen["samples"], start=start, end=end, eligible=eligible(r))
    require(score == screen["score"])
    require(set(score["flags"]) <= {"gap", "unknown_pixels"})
    for b in score["brackets"]:
        require(sent is not None and sent <= b["by"] < end)
    require(
        [
            j
            for j, (_, state) in enumerate(decode(screen["samples"]))
            if state == "unknown"
        ]
        == [j for arm, j, _, _ in r["unknown"] if arm == k]
    )


def verify_row(r, n, cases=trial.PLAN, keys=trial.KEYS):
    require(r["case"] == list(cases[n]) and r["n"] == n and r["orders"] == 0)
    check_mail(r)
    require(r["initial"]["end"] < 0 and r["after"]["start"] >= 10000)
    for q in (r["initial"], r["after"]):
        require(
            q["total"] == 140000
            and verify_quote(q["quote"], "UTC", 150000, 10000, "required")
            == ("use", 140000)
        )
    first = r["case"][1]
    for tick, q in zip(range(first, first + 5), r["controls"], strict=True):
        cart(r, q, tick, 240)
    require(set(r["lanes"]) == set(r["screens"]) == set(keys))
    for key in keys:
        check_lane(r, key)


def verify(doc, cases=trial.PLAN, keys=trial.KEYS):
    require(doc["smtp"] == trial.SERVER_PIN and doc["wpc"] == trial.PIN)
    require(len(doc["rows"]) == len(cases))
    for n, r in enumerate(doc["rows"]):
        verify_row(r, n, cases, keys)
    return doc["rows"]


def public_rows(rows, keys=trial.KEYS):
    """Only relative clocks and counters. No causal guess for a combined policy."""
    output = []
    for r in rows:
        start, end = bounds(r)

        def clock(t, origin=start):
            return t - origin if t is not None else None

        row = {
            "id": r["n"] + 1,
            "end": end - start,
            "eligible": eligible(r),
            "revoked": clock(r["revoked"]),
            "mode": r["case"][0],
            "price": int(bool(r["worker"][1])),
            "changes": sum(len(x["sent"]) for x in r["log"]),
            "lanes": {},
        }
        for k in keys:
            messages = r["readings"][r["typed"] if k == "tag" else 1 - r["typed"]][
                "events"
            ]
            score = r["screens"][k]["score"]
            checks = r["lanes"][k]["checks"]
            unknown = not score["coverage"] or bool(score["flags"])
            q = next((q for q in checks if q["decision"] == "recorded"), None)
            # Use the message for the actual opening, even when earlier edits spent both attempts.
            mail = read = None
            if k in ("bell", "copy", "tag"):
                index = r["typed"] if k == "tag" else 1 - r["typed"]
                opening = next(
                    (m for m in r["log"] if m["op"] == "before" and m["sent"]), None
                )
                if opening:
                    mail = opening["sent"][0][index][0]
                    read = next(
                        m["read"]
                        for m in messages
                        if m.get("change") == opening["record"]
                    )
            elif k == "retry" and r["worker"][1]:
                mail = r["worker"][1][1 - r["typed"]]["created"]
                read = next(m["read"] for m in messages if "hint" in m)
            if q and read is not None and read > q["start"]:
                mail = read = None
            hit = score["confirmed"]
            row["lanes"][k] = {
                "trace": {
                    "mail": clock(mail),
                    "arrive": None,
                    "read": clock(read),
                    "quote": clock(q["end"] if q else None),
                    "show": clock(score["brackets"][0]["by"] if hit else None),
                    "count": None if unknown else int(hit),
                    "exact": True if hit else None,
                },
                "starts": [clock(x["start"]) for x in checks],
                "slow": sum(x["decision"] == "slow" for x in checks),
            }
        output.append(row)
    return output


def describe(rows):
    print("count", len(rows), "eligible", sum(map(eligible, rows)))
    print("path • checks / opportunities / slow-only / saved / displays / uncertain")
    for k in trial.KEYS:
        print(k, *stats(rows, k))
    print("mails", sum(len(z["events"]) for r in rows for z in r["readings"]))
    print(
        "samples",
        sum(
            p["score"]["counts"]["samples"] for r in rows for p in r["screens"].values()
        ),
    )
    for k in ("bell", "blend", "adaptive", "tag", "pair", "dense"):
        print(
            "copy vs",
            k,
            Counter(
                (
                    x["screens"]["copy"]["score"]["confirmed"],
                    x["screens"][k]["score"]["confirmed"],
                )
                for x in rows
                if eligible(x)
            ),
        )
    latencies = [
        m["read"] - change["ready"]
        for r in rows
        for change in r["log"]
        for address in r["readings"]
        for m in address["events"]
        if m.get("change") == change["record"]
    ]
    if latencies:
        print("shipping state confirmed to parsed (ms)", median(latencies))


if __name__ == "__main__":
    data = verify(json.loads(trial.OUT.read_bytes()))
    describe(data[: len(trial.GRID)])
    describe(data[len(trial.GRID) :])
