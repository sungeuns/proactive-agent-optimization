"""Rebuild per-item deadlines, requested carts and native-screen evidence."""

import json
from collections import Counter

from tools import lantern_latch_pulse as p

from . import lantern_latch_pulse_screen_trial as base
from . import lantern_latch_pulse_time_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-time.json"
PIN = "a5d303af0e29670fc2402b52ce6757c8a97db8789d1e85e6f0048f7e5807ad87"
ARMS = ("current", "shared", "after", "before")
SKUS, SERIES = base.SKUS, base.SERIES
clock = base.clock


def read():
    raw = FILE.read_bytes()
    exact(digest(raw), PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def header(doc):
    exact(sorted(doc), ["after", "before", "rows", "sources", "templates"])
    exact(run.ARMS, ARMS)
    exact(run.SKUS, SKUS)
    exact(run.SERIES, SERIES)
    exact(run.CAPS, dict.fromkeys(SKUS, base.CAP))
    exact(run.PANELS, base.run.PANELS)
    exact(run.api.gate.WINDOW, 1600)
    exact(run.api.gate.MARGIN, 700)
    exact(doc["sources"], run.sources())
    before = doc["before"]
    exact(sorted(before), ["orders", "sessions"])
    exact(before["orders"], 0)
    clock(before["sessions"])
    exact(doc["after"], before)
    exact(len(doc["templates"]), len(ARMS))
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))


def edit(record, earliest, totals, delays, unavailable=None):
    start, data, stop = record
    anchor, at = data["base"], data["at"]
    clock(earliest, start, at, stop)
    clock(anchor, at)
    need(anchor % 1000 == 0 and start - 999 <= anchor)
    ends = {k: anchor + sec * 1000 for k, sec in zip(SKUS, delays, strict=True)}
    need(stop < min(ends.values()))
    items = {
        k: [total - 4000, 4000, k != unavailable]
        for k, total in zip(SKUS, totals, strict=True)
    }
    exact(data, {"base": anchor, "at": at, "until": ends, "items": items})
    return data


def cart(record, sku, data, earliest):
    start, q, stop = record
    clock(earliest, start, q["at"], q["end"], stop)
    unit, fee, stock = data["items"][sku]
    # WooCommerce can hydrate a regular-price cart once the entire final
    # second has elapsed. This never extends the separate display cutoff.
    if stock and q["end"] >= data["until"][sku] + 1000 and q["unit"] == 120000:
        unit = 120000
    exact(
        q,
        {
            "at": q["at"],
            "end": q["end"],
            "sku": sku,
            "unit": unit,
            "fee": fee if stock else None,
            "currency": "KRW",
            "quantity": int(stock),
            "stock": stock,
            "total": unit + fee if stock else None,
            "until": data["until"][sku],
        },
    )
    return q


def publication(row, schedule, seconds, earliest):
    """Derive all prices, changes and final sale dates from the planned store edits."""
    boards = []
    meta = {"v": 1, "series": SERIES}
    previous = None
    for seq, (step, totals) in enumerate(zip(row["steps"], schedule, strict=True), 1):
        delays = seconds if seq == len(schedule) else (18, 18)
        data = edit(step["edit"], earliest, totals, delays)
        earliest = step["edit"][2]
        at = data["at"] // 1000 * 1000
        raw = run.csv(data)
        catalog = p.importer.read(raw)
        exact(catalog["at"], at)
        exact(
            {k: v[:2] for k, v in catalog["items"].items()},
            {k: v[:2] for k, v in data["items"].items()},
        )
        # Price validation alone would miss substituting a different cutoff.
        rows = p.importer.records(raw.decode())
        columns = next(rows)
        for values in rows:
            item = dict(zip(columns, values, strict=True))
            period = item["sale_price_effective_date"]
            exact(
                [p.importer.timestamp(v) for v in period.split("/")],
                [at, data["until"][item["id"]]],
            )
        board = dict(zip(SKUS, totals, strict=True))
        boards.append(board)
        head = p.checkpoint(SERIES, seq, at, board)
        if seq == 1:
            full = meta | {"head": head, "prices": board}
        else:
            need(at > previous[1])
            old = boards[-2]
            moves = [[k, old[k], board[k]] for k in SKUS if old[k] != board[k]]
            full = meta | {"base": previous, "steps": [[seq, at, moves, head[2]]]}
        exact(step, {"edit": step["edit"], "full": full})
        previous = head
    need(1 < seq <= p.WINDOW + 1)
    notice = meta | {"head": head, "ends": data["until"]}
    exact(row["notice"], notice)
    exact(row["stamp"], p.digest(notice))
    exact(row["init"], dict.fromkeys(ARMS, base.answer("enrolled", 1, {})))
    answers = {
        arm: base.answer("updated", seq, base.pending(boards, arm == "current"))
        for arm in ARMS
    }
    exact(row["sync"], answers)
    return boards, data, earliest


def effective(row, boards, final, fault, earliest):
    """At each SKU, neither a later end nor a stale sale price can extend eligibility."""
    fresh = final
    revised = fault in ("price", "stock", "extend", "shorten")
    need(("override" in row) == revised)
    if revised:
        totals = list(boards[-1].values())
        if fault == "price":
            totals[0] = 105000
        delays = (2, 18) if fault == "shorten" else (18, 18)
        unavailable = SKUS[0] if fault == "stock" else None
        fresh = edit(row["override"], earliest, totals, delays, unavailable)
        earliest = row["override"][2]
    closed = fault == "withdraw"
    need(("withdraw" in row) == closed)
    if closed:
        exact(sorted(row["withdraw"]), sorted(ARMS))
        for start, reply, stop in row["withdraw"].values():
            clock(earliest, start, stop)
            exact(reply, base.answer("withdrawn", len(boards), {}))
        earliest = max(r[2] for r in row["withdraw"].values())
    ready = row["ready"]
    clock(earliest, ready)
    # Ensure timing does not depend on the order of the screen calls.
    for state in (fresh, final):
        for deadline in state["until"].values():
            if deadline == state["base"] + 2000:
                need(deadline + 35 <= ready)
            else:
                need(ready + 4000 < deadline)
    ends = {k: min(final["until"][k], fresh["until"][k]) for k in SKUS}
    live = {
        k: unit + fee if stock else None
        for k, (unit, fee, stock) in fresh["items"].items()
    }
    return fresh, ends, live


def plan(arm, work, published, ready, fault):
    """Reconstruct the cart policy independently of the observed requests."""
    if fault == "withdraw":
        return "withdrawn", set()
    if not work:
        return "empty", set()
    if fault == "denied":
        return "denied", set()
    valid = {sku for sku in work if published[sku] > ready + 700}
    if arm == "after":
        valid = set(work)
    elif arm == "shared" and set(work) != valid:
        valid.clear()
    return (None if valid else "expired"), valid


def target(work, live, ends, ready, approved):
    return {
        sku: w
        for sku, w in work.items()
        if approved and w["total"] == live[sku] and ready + 700 < ends[sku]
    }


def receipt(record, cards, ends, ids, ready):
    first = record["first"]
    exact(len(record["notify"]), int(bool(cards)))
    for log in record["notify"]:
        key = ",".join(f"{sku}={total}" for sku, total, _ in cards)
        need(key in run.PANELS)
        clock(first[0], log["at"], first[2])
        need(all(c[2] <= log["at"] for c in record["carts"].values()))
        for sku, _, _ in cards:
            quote = record["carts"][sku]
            clock(ready, quote[2], log["at"])
            need(log["at"] < quote[1]["at"] + 1600 and log["at"] + 700 < ends[sku])
        number = log["id"]
        exact(log, {"at": log["at"], "id": number, "key": key})
        need(type(number) is int and 0 < number < 2**32)
        token = record["screen"], number
        need(token not in ids)
        ids.add(token)
    return {sku: origin for sku, _, origin in cards}


def inspect(record, arm, row, work, fresh, ends, live, fault, ids):
    exact(sorted(record), ["carts", "first", "notify", "retry", "samples", "screen"])
    ready = row["ready"]
    n = len(row["steps"])
    first, retry = record["first"], record["retry"]
    clock(ready, first[0], first[2], retry[0], retry[2])
    published = row["notice"]["ends"]
    status, expect = plan(arm, work, published, ready, fault)
    calls = record["carts"]
    exact(sorted(calls), sorted(expect))
    cards = []
    if calls:
        need(max(r[0] for r in calls.values()) <= min(r[2] for r in calls.values()))
        for k, recording in calls.items():
            q = cart(recording, k, fresh, first[0])
            clock(recording[2], first[2])
            # The original and latest deadlines must give the same answer
            # for a reader at the common reference time and on its own call.
            for bound in (published[k], ends[k]):
                need(bound <= ready or first[2] + 700 < bound)
            need(first[2] < q["at"] + 1600)
        valid = target({k: work[k] for k in calls}, live, ends, ready, True)
        cards = [[k, w["total"], w["origin"]] for k, w in sorted(valid.items())]
        if cards:
            status = "accepted"
        elif max(published[k] for k in calls) <= ready:
            status = "expired"
        elif any(ends[k] <= ready for k in calls):
            status = "stale"
        else:
            status = "held"
    exact(first[1], {"through": n, "status": status, "cards": cards})
    exact(
        retry[1], {"through": n, "status": "replayed" if calls else status, "cards": []}
    )
    return receipt(record, cards, ends, ids, ready)


def grade(doc):
    header(doc)
    counts = {arm: Counter() for arm in ARMS}
    returned = {arm: Counter() for arm in ARMS}
    by_case = {}
    ids, visible = set(), []
    states = gap = last = frames = 0
    for i, (row, case) in enumerate(zip(doc["rows"], run.CASES, strict=True)):
        name, schedule, seconds, fault = case
        exact(row["case"], name)
        keys = {"arms", "case", "init", "notice", "ready", "stamp", "steps", "sync"}
        if fault == "withdraw":
            keys.add("withdraw")
        if fault in ("extend", "shorten", "stock", "price"):
            keys.add("override")
        exact(sorted(row), sorted(keys))
        need(name not in by_case)
        by_case[name] = {}
        boards, final, t = publication(row, schedule, seconds, last)
        states += len(boards)
        fresh, ends, live = effective(row, boards, final, fault, t)
        truth = base.pending(boards)
        eligible = target(
            truth, live, ends, row["ready"], fault not in ("withdraw", "denied")
        )
        arms = row["arms"]
        exact(sorted(arms), sorted(ARMS))
        offset = i % len(ARMS)
        order = ARMS[offset:] + ARMS[:offset]
        first_call = arms[order[0]]["first"][0]
        prev = row["ready"]
        for arm in order:
            start, _, stop = arms[arm]["first"]
            clock(prev, start, stop)
            prev = stop
        need(prev + 100 <= min(rec["retry"][0] for rec in arms.values()))
        for arm in order:
            start, _, stop = arms[arm]["retry"]
            clock(prev, start, stop)
            prev = stop
        last_retry = max(rec["retry"][0] for rec in arms.values())
        for j, arm in enumerate(ARMS):
            record = arms[arm]
            exact(record["screen"], (i + j) % len(ARMS))
            work = base.pending(boards, arm == "current")
            sent = inspect(record, arm, row, work, fresh, ends, live, fault, ids)
            first, retry = record["first"], record["retry"]
            returned[arm].update([first[1]["status"], retry[1]["status"]])
            samples = record["samples"]
            frames += len(samples)
            need(samples and samples[-1][0] >= last_retry + 780)
            clock(row["ready"], samples[0][0], samples[0][2], first_call)
            spans, interval, unknown = base.periods(samples, first[0], retry[0], live)
            last = max(last, samples[-1][2], retry[2])
            gap = max(gap, interval)
            calls = record["carts"]
            post_expiry = [
                q["unit"]
                for _, q, _ in calls.values()
                if q["stock"] and q["at"] >= q["until"]
            ]
            tally = Counter(
                candidates=len(work),
                candidate_origin_exact=sum(w == truth.get(k) for k, w in work.items()),
                carts=len(calls),
                cart_batches=int(bool(calls)),
                after_expiry_sale=sum(v != 120000 for v in post_expiry),
                after_expiry_regular=post_expiry.count(120000),
                expired_carts=sum(ends[k] <= row["ready"] for k in calls),
                published_expired_carts=sum(
                    final["until"][k] <= row["ready"] for k in calls
                ),
                shortened_expired_carts=sum(
                    ends[k] <= row["ready"] < final["until"][k] for k in calls
                ),
                cards=len(sent),
                notifications=len(record["notify"]),
                retry_notifications=int(bool(retry[1]["cards"])),
                shared=int(len(sent) > 1),
                unknown_frames=unknown,
            )
            for sku in SKUS:
                target_found = sku in eligible
                origin = target_found and sent.get(sku) == eligible[sku]["origin"]
                result = base.score(
                    spans[sku], ends[sku], target_found, sku in sent, unknown
                )
                visible.extend(s["ms"] for s in spans[sku])
                tally.update(result)
                tally.update(
                    origin_exact=int(origin),
                    single_origin=int(origin and result["single"]),
                )
            counts[arm].update(tally)
            by_case[name][arm] = tally
    return {
        "cases": len(run.CASES),
        "states": states,
        "frames": frames,
        "carts": sum(x["carts"] for x in counts.values()),
        "notifications": len(ids),
        "gap_ms": gap,
        "visible_ms": [min(visible), max(visible)] if visible else [],
        "arms": counts,
        "returned": returned,
        "by_case": by_case,
    }


if __name__ == "__main__":
    report = grade(read())
    del report["by_case"]
    print(json.dumps(report, sort_keys=True))
