"""Regrade the isolated WooCommerce mail trial. No plugin, server, or desktop needed."""

import json
from collections import Counter
from itertools import pairwise

from pao.core import require
from tools.basket_choice import verify_quote
from tools.price_bands import solve

from .woo import mail_trial as run
from .woo.reader import page
from .woo.screen import decode, inspect


def bands(price, shipping):
    result = solve(
        {
            "cap": 100000,
            "first": 10001,
            "last": 150000,
            "coupon": {"fixed": 10000},
            "choice": "required",
            **shipping,
        }
    )
    return any(lo <= price <= hi for lo, hi in result["candidate_bands"])


def event(trial, case):
    key, p, early, q, later, op = case
    require(trial["case"] == key and trial["orders"] == 0)
    require(
        trial["versions"]["wordpress"] == "7.2"
        and trial["versions"]["woocommerce"] == "11.4.1"
    )
    require(
        verify_quote(trial["initial"], "UTC", 150000, 10000, "required")
        == ("use", 140000)
    )
    stages = trial["stages"]
    require(
        len(stages) == 2
        and set(trial["screens"]) == set(trial["inbox"]) == set(run.LANES)
    )
    stats = {k: Counter() for k in run.LANES}
    charges = Counter()
    expected = {k: [] for k in run.LANES}
    messages = Counter()
    totals = []
    seen = set()
    for i, s in enumerate(stages):
        src = s["source"]
        price, rule = ((p, early), (q or p, later))[i]
        require(set(s["rows"]) == set(run.LANES))
        require(src["plugin"] == "1.1.3" and src["price"] == price)
        require(src["terms"] == run.terms(rule))
        require(s["prior"] == (run.terms(not rule) if op == "stale" else None))
        require(src["stock"] == (op != "restock" or i == 1))
        for mode in ("html", "markup"):
            require(page(src["page"][mode], mode == "markup") == price)
        start, end, quote = s["ref"]
        require(0 < s["received"] <= start < end <= s["end"] < 3000)
        total = None
        if src["stock"]:
            _, total = verify_quote(quote, "UTC", price, 10000, "required")
            required = price if rule else price - 10000
            require(total == price - 10000 + (15000 if required < 100000 else 0))
            require((total <= 100000) == bands(price, src["terms"]))
        else:
            require(quote["status"] == "unavailable")
        revoked = op == "withdraw" and i == 1
        good = total is not None and total <= 100000 and not revoked
        totals.append(total if good else None)
        allowed = set()
        for idx, amount, ok in src["calls"]:
            require(
                idx in (0, 1)
                and idx not in seen
                and amount == price <= (100000, 110000)[idx]
            )
            seen.add(idx)
            require(ok is (op != "reject"))
            who = run.LANES[idx]
            messages[who + "_calls"] += 1
            if ok:
                allowed.add(who)
                messages[who + "_accepted"] += 1
                messages[who + "_valid_now"] += good
            else:
                messages["reject"] += 1
        require(
            src["states"] == ["notified" if j in seen else "pending" for j in (0, 1)]
        )
        queued, done = src["tasks"]
        require(0 <= len(src["calls"]) <= done <= queued)
        messages["tasks"] += done
        for lane, entry in s["rows"].items():
            state = (
                "revoked" if revoked else ("complete" if expected[lane] else "active")
            )
            require(entry["entry"] == state)
            if lane in {"mail100", "mail110"}:
                trigger = lane in allowed
            elif lane == "again":
                trigger = "mail110" in allowed or charges[lane] == 1
            else:
                trigger = (
                    src["stock"]
                    and price <= 110000
                    and (charges[lane] == 0 or lane == "each")
                )
                if lane in ("copy", "typed"):
                    trigger = trigger and bands(price, s["prior"] or src["terms"])
            require(("check" in entry) == (state == "active" and trigger))
            if "check" not in entry:
                require(set(entry) == {"entry"})
                continue
            charges[lane] += 1
            begin, answer, actual = entry["check"]
            require(
                s["received"] <= begin < answer <= s["end"]
                and actual == quote
                and not revoked
            )
            if total is None:
                require(set(entry) == {"entry", "check"})
                continue
            require(answer <= entry["commit"] <= s["end"])
            require(entry["decision"] == ("recorded" if good else "ineligible"))
            if good:
                expected[lane].append([i + 2, total])
    require(trial["inbox"] == expected)
    require(trial["after"]["price"] == 150000 and not trial["after"]["calls"])
    live = [j for j, t in enumerate(totals) if t is not None]
    lo, hi = (3000 * min(live), 3000 * (max(live) + 1)) if live else (0, 6000)
    for lane, row in trial["screens"].items():
        screen = inspect(row["samples"], start=lo, end=hi, eligible=bool(live))
        require(screen == row["score"])
        samples = decode(row["samples"])
        require(samples[0][0] < 0 and samples[-1][0] >= 6000)
        for n, (_, value) in enumerate(samples):
            if value == "unknown":
                require(any((k, j) == (lane, n) for k, j, _, _ in trial["unknown"]))
        require(
            not set(screen["flags"])
            - {"unknown_pixels", "gap", "no_baseline", "ambiguous"}
        )
        requested = row["requested_ms"]
        stored = expected[lane]
        if requested is not None:
            require(len(stored) == 1)
            part = stored[0][0] - 2
            require(part in live and totals[part] == stored[0][1])
            require(
                stages[part]["rows"][lane]["commit"] <= requested - 3000 * part <= 2500
            )
        else:
            require(not screen["brackets"])
        confirmed = screen["confirmed"]
        require(not confirmed or requested is not None)
        stats[lane].update(
            checks=charges[lane],
            eligible=int(bool(live)),
            saved=len(stored),
            shown=int(confirmed),
            first=int(confirmed and stored[0][0] - 2 == live[0]),
            uncertain=int(bool(stored) and not confirmed),
            samples=len(samples),
            unknown=screen["counts"]["unknown"],
            gaps=screen["counts"]["gaps"],
        )
        messages["max_gap"] = max(
            messages["max_gap"], max(b[0] - a[0] for a, b in pairwise(samples))
        )
    return stats, messages


def verify(data, verbose=False):
    require(data["pin"] == run.PIN)
    rows = {k: Counter() for k in run.LANES}
    account = Counter()
    for trial, case in zip(data["trials"], run.CASES, strict=True):
        stats, bill = event(trial, case)
        longest = max(bill.pop("max_gap"), account["max_gap"])
        account.update(bill)
        account["max_gap"] = longest
        for lane, value in rows.items():
            value.update(stats[lane])
        if verbose:
            print(
                trial["case"],
                " ".join(
                    "+" if stats[k]["shown"] else "?" if stats[k]["uncertain"] else "-"
                    for k in run.LANES
                ),
            )
    return rows, account


if __name__ == "__main__":
    rows, account = verify(json.loads(run.REPORT.read_bytes()), True)
    for lane, stats in rows.items():
        print(lane, dict(stats))
    print("all", dict(account))
