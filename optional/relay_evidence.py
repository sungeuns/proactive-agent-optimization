"""Reconstruct stream and document decisions from the local store evidence."""

import argparse
import json
from collections import Counter

from tools.relay_watch import MODES, Watch

from .wake_evidence import cart
from .woo.prices import require
from .woo.reader import SKU, page, price_of
from .woo.relay import (
    CASES,
    EXTRA,
    EXTRA_LANES,
    FOLLOW,
    IDLE,
    LANES,
    PENDING,
    PROGRESS,
    REPORT,
    STREAMS,
)
from .woo.screen import inspect
from .woo.sweep_wire import tag


def expected_frame(key, step, second, price, product, different, lost):
    if lost or not (product or (key != "item" and different)):
        return IDLE
    data = {"at": second, "sku": SKU}
    if key in ("priced", "reserve", "scheduled"):
        data["krw"] = price
    return (
        f"id: {step}\ndata: "
        + json.dumps(data, sort_keys=True, separators=(",", ":"))
        + "\n\n"
    )


def window(base, offset):
    return [] if offset is None else [base + offset, base + offset + 2]


def verify(r, spec, bodies, *, follow=False):
    lanes = EXTRA_LANES if follow else LANES
    channels = STREAMS if follow else MODES
    kind, planned, actual = spec
    base = r["base"]
    epoch = base // 1000
    require(
        tuple(r["spec"]) == spec
        and base % 1000 == 0
        and r["terms"] == window(epoch, planned),
        "Changed fixture",
    )
    require(
        price_of(r["initial"]) == 140000 and r["initial"] == r["after"],
        "Invalid enrollment",
    )
    require(
        set(r["screens"]) == set(r["receipts"]) == set(lanes)
        and set(r["opening"]) == set(channels)
        and len(r["rounds"]) == 12,
        "Missing observations",
    )
    require(
        all(base - 3000 <= a <= b < base - 340 for a, b in r["opening"].values()),
        "Channel opened out of time",
    )
    edit = r["edit"]
    revoked = r["revoked"]
    first = r["rounds"][1]
    if actual != planned:
        require(
            edit
            and edit[0] == window(epoch, actual)
            and first["start"] <= edit[1] <= first["stamp"],
            "Invalid edit",
        )
    else:
        require(edit is None, "Unexpected edit")
    if kind == "revoke":
        require(
            type(revoked) is int and first["start"] <= revoked <= first["stamp"],
            "Invalid stop",
        )
    else:
        require(revoked is None, "Unexpected revocation")
    counts = {k: Counter(connections=int(k in channels)) for k in lanes}
    watches = {
        k: Watch(
            k,
            SKU,
            epoch,
            epoch + 12,
            110000,
            epoch + ((planned or 8) if k == "scheduled" else 8),
        )
        for k in channels
    }
    done = set()
    sent = {}
    old = prior = None
    for i, tick in enumerate(r["rounds"]):
        low = base + i * 1000
        high = low + 1000
        stamp = tick["stamp"]
        require(
            tick["step"] == i and low <= tick["start"] <= stamp <= tick["done"] < high,
            "Invalid clock",
        )
        if revoked and i:
            done.update(lanes)
        expected = 150000
        if actual and actual <= i < actual + 2:
            expected = 100000
        before = kind != "paid" and (kind != "delivery" or i > actual)
        fee = (
            15000 + (3000 if i >= 3 else 1000 if i >= 1 else 0)
            if kind == "noise"
            else 15000
        )
        require(
            tick["rules"] == {"minimum": 100000, "before_coupon": before, "fee": fee},
            "Shipping mismatch",
        )
        for k in ("html", "markup"):
            require(
                page(bodies[tick["bodies"][k]], k == "markup") == expected,
                "Price mismatch",
            )
        total = expected - 10000 + (fee if expected == 100000 and not before else 0)
        all_reads = set(channels) - done
        if i in (4, 9):
            all_reads.update(({"html", "markup"} & set(lanes)) - done)
        if i in (2, 6, 10) and "cart" not in done:
            all_reads.add("cart")
        if (
            i in (2, 10) or i == (planned if planned not in (2, 10, None) else 6)
        ) and "calendar" not in done:
            all_reads.add("calendar")
        reads = tick["reads"]
        require(set(reads) == all_reads, "Missing or extra read")
        wanted = set()
        for k, view in reads.items():
            count = counts[k]
            require(stamp <= view["at"] <= tick["done"], "Request clock")
            if k in channels:
                wire = (
                    IDLE
                    if not i
                    else expected_frame(
                        k,
                        i,
                        epoch + i,
                        expected,
                        old != expected,
                        prior != tick["rules"],
                        kind == "lost" and i == actual,
                    )
                )
                require(view.get("frame") == wire, "Signal diverged from store")
                reason = watches[k].consider(epoch + i, wire)
                count.update(signals=int(wire != IDLE), body=len(wire), frames=1)
                if watches[k].closed:
                    done.add(k)
            elif k in ("html", "markup"):
                require(view["page"] == tick["bodies"][k], "Unexpected document")
                count.update(pages=1, body=len(bodies[view["page"]].encode()))
                reason = "candidate" if expected <= 110000 else "above"
            else:
                reason = "fixed"
            require(reason == view["reason"], "Wrong selection")
            if reason in ("fixed", "signal", "regular", "candidate"):
                wanted.add(k)
        require(
            wanted == set(tick["calls"]) == set(tick["carts"]), "Unexpected cart access"
        )
        start = max([stamp] + [v["at"] for v in reads.values()])
        quote = cart(tick["reference"], total, start, high)
        for k, record in tick["carts"].items():
            require(record[0] == tick["reference"][0], "Different checkout")
            quote = max(quote, cart(record, total, start, high))
        require(quote <= tick["done"], "Future quote")
        for k, (state, called) in tick["calls"].items():
            require(
                quote <= called <= tick["done"]
                and state == ("recorded" if total == 90000 else "ineligible"),
                "Invalid checkout action",
            )
            counts[k]["carts"] += 1
            if state == "recorded":
                require(k not in sent and not revoked, "Duplicate or revoked action")
                sent[k] = (quote - base, called - base)
                done.add(k)
        old = expected
        prior = tick["rules"]
    eligible = kind not in ("paid", "cancel", "revoke")
    left = (actual or planned) * 1000
    stop = left + 2000
    if kind == "delivery":
        left = r["rounds"][actual + 1]["stamp"] - base
    for k, v in r["screens"].items():
        attempt = v["requested_ms"]
        if k in sent:
            lo, hi = sent[k]
            require(
                lo <= attempt <= hi and r["receipts"][k] == [[SKU, 90000]],
                "Unverified receipt",
            )
        else:
            require(attempt is None and not r["receipts"][k], "Unknown receipt")
        t = v["samples"]["ticks"]
        require(t[0] < 0 and t[-1] >= 12000, "Short screen coverage")
        score = inspect(v["samples"], start=left, end=stop, eligible=eligible)
        require(
            v["score"] == score
            and all(
                attempt is not None and b["by"] >= attempt for b in score["brackets"]
            ),
            "Pixel evidence mismatch",
        )
        c = counts[k]
        accesses = c["carts"] + c["pages"] + c["connections"]
        require(accesses <= 3, "Allowance exceeded")
        c.update(
            accesses=accesses,
            observations=len(t),
            confirmed=int(score["confirmed"]),
            eligible=int(eligible),
            received=int(k in sent),
            quiet=int(score["outcome"] == "quiet"),
            unknown=int(not score["coverage"]),
            late=int("visible_at_or_after_end" in score["flags"]),
            wrong=score["counts"]["wrong"],
        )
    return counts


def audit(data, *, partial=False, follow=False):
    specs = EXTRA if follow else CASES
    trials = data["trials"]
    if not partial:
        require(len(trials) == len(specs) and data.get("orders") == 0, "Incomplete run")
    for code, body in data["bodies"].items():
        require(tag(body.encode()) == code, "Altered document")
    result = {}
    last = 0
    for i, r in enumerate(trials):
        require(r["base"] > last, "Overlapping trials")
        last = r["base"] + 12000
        counts = verify(r, specs[i], data["bodies"], follow=follow)
        for group in ("all", r["spec"][0]):
            for k, c in counts.items():
                result.setdefault(group, {}).setdefault(k, Counter()).update(c)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept-run", action="store_true")
    cli.add_argument("--follow", action="store_true")
    args = cli.parse_args()
    src, dst = (PENDING, FOLLOW) if args.follow else (PROGRESS, REPORT)
    raw = (src if args.accept_run else dst).read_bytes()
    results = audit(json.loads(raw), follow=args.follow)
    if args.accept_run:
        with dst.open("xb") as f:
            f.write(raw)
    print(json.dumps(results["all"], indent=2))
