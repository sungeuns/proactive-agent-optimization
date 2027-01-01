"""Reconstruct seller crossings, transfers, decisions and observed SKU exposures."""

import gzip
import json
from collections import Counter

from tools import lantern_latch_pulse as p

from . import lantern_latch_pulse_paths as paths
from . import lantern_latch_pulse_screen_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-screen.json"
PIN = "8f69e97948a922e9b8712c7dc9ffa824850169203ef0ad82cae0950194c58168"
ARMS = ("current_html", "current_json", "history_html", "hybrid")
SKUS = ("SKU0000", "SKU0001")
CAP = 100000
SERIES = "Coast"


def read():
    raw = FILE.read_bytes()
    exact(digest(raw), PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def clock(*times):
    need(all(type(t) is int and t >= 0 for t in times))
    need(list(times) == sorted(times))


def header(doc):
    exact(run.ARMS, ARMS)
    exact(run.SKUS, SKUS)
    exact(run.SERIES, SERIES)
    exact(run.CAPS, dict.fromkeys(SKUS, CAP))
    exact(paths.DELAY_MS, 20)
    exact(run.gate.WINDOW, 1600)
    exact(run.gate.MARGIN, 700)
    exact(doc["sources"], run.sources())
    before = doc["before"]
    exact(sorted(before), ["orders", "sessions"])
    exact(before["orders"], 0)
    clock(before["sessions"])
    exact(doc["after"], doc["before"])
    exact(len(doc["templates"]), len(ARMS))
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))


def pending(boards, current=False):
    """Find the last over-budget observation before the final in-budget run."""
    n = len(boards)
    found = {}
    for sku in SKUS:
        if boards[-1][sku] > CAP:
            continue
        if current:
            if boards[0][sku] <= CAP:
                continue
            origin = n
        else:
            previous = [i for i, b in enumerate(boards, 1) if b[sku] > CAP]
            if not previous:
                continue
            origin = previous[-1] + 1
        found[sku] = {"origin": origin, "through": n, "total": boards[-1][sku]}
    return found


def answer(status, seq, work):
    return {"status": status, "through": seq, "pending": work, "may_display": False}


def transfers(records, earliest, boards, history):
    """Rebuild each body from the seller edits, including the initial registration."""
    exact(sorted(records), sorted(ARMS))
    # All four readers must be in flight before the first one receives a body.
    need(
        max(r["start"] for r in records.values())
        <= min(r["fetched"] for r in records.values())
    )
    n = len(boards)
    for arm, rec in records.items():
        start, fetched, end = rec["start"], rec["fetched"], rec["end"]
        clock(earliest, start, fetched, end)
        need(fetched - start >= 20)
        doc = boards[-1]
        if arm == "history_html":
            doc = history
        elif arm == "hybrid" and n > 2:
            doc = p.wire.pack(history, doc)
        raw = paths.encode(arm, doc)
        exact(paths.decode(arm, raw), doc)
        exact(rec["raw"], len(raw))
        exact(rec["gzip"], len(gzip.compress(raw, compresslevel=6, mtime=0)))
        exact(rec["sha256"], digest(raw))
        work = pending(boards, arm.startswith("current"))
        exact(rec["answer"], answer("enrolled" if n == 1 else "updated", n, work))
    return max(r["end"] for r in records.values())


def edit(record, earliest, totals, unavailable=False):
    start, data, stop = record
    at, until = data["at"], data["until"]
    clock(earliest, start, at, stop, until)
    # The seller uses time() + 5 seconds before saving both products.
    need(until % 1000 == 0 and start - 999 <= until - 5000 <= at)
    items = {
        k: [total - 4000, 4000, not (unavailable and k == SKUS[0])]
        for k, total in zip(SKUS, totals, strict=True)
    }
    exact(data, {"at": at, "items": items, "until": until})
    return data


def publication(row, schedule, earliest):
    """Check the complete sequence before comparing readers with different inputs."""
    boards, steps = [], []
    previous = None
    meta = {"v": 1, "series": SERIES}
    for i, (step, totals) in enumerate(zip(row["steps"], schedule, strict=True), 1):
        exact(sorted(step), ["edit", "full"])
        data = edit(step["edit"], earliest, totals)
        earliest = step["edit"][2]
        csv = p.importer.read(run.csv(data))
        at = data["at"] // 1000 * 1000
        exact(csv["at"], at)
        exact(
            {k: v[:2] for k, v in csv["items"].items()},
            {k: v[:2] for k, v in data["items"].items()},
        )
        board = dict(zip(SKUS, totals, strict=True))
        boards.append(board)
        head = p.checkpoint(SERIES, i, at, board)
        if i == 1:
            full = meta | {"head": head, "prices": board}
            exact(step["full"], full)
            earliest = transfers(row["init"], earliest, boards, full)
            anchor = head
        else:
            need(at > previous[1])
            old = boards[-2]
            changes = [[k, old[k], board[k]] for k in SKUS if old[k] != board[k]]
            patch = [i, at, changes, head[2]]
            exact(step["full"], meta | {"base": previous, "steps": [patch]})
            steps.append(patch)
        previous = head
    need(0 < len(steps) <= p.WINDOW)
    exact(row["deadline"], data["until"])
    batch = meta | {"base": anchor, "steps": steps}
    return boards, transfers(row["sync"], earliest, boards, batch)


def carts(row, boards, fault, earliest, *, last_read=None):
    """Recompute both guest totals and reject an extension of the published deadline."""
    closed = fault == "withdraw"
    need(("withdraw" in row) == closed)
    if closed:
        exact(sorted(row["withdraw"]), sorted(ARMS))
        for arm, (start, reply, stop) in row["withdraw"].items():
            clock(earliest, start, stop)
            # Withdrawal clears the local watch at its last successful read.
            through = len(boards) if last_read is None else last_read[arm]
            need(1 <= through <= len(boards))
            exact(reply, answer("withdrawn", through, {}))
        earliest = max(v[2] for v in row["withdraw"].values())
    changed = fault in ("stock", "mixed", "price")
    need(("override" in row) == changed)
    data = row["steps"][-1]["edit"][1]
    if changed:
        totals = list(boards[-1].values())
        if fault == "price":
            totals[0] = 105000
        data = edit(row["override"], earliest, totals, fault != "price")
        earliest = row["override"][2]
    quotes = row["carts"]
    exact(sorted(quotes), list(SKUS))
    deadline = row["deadline"]
    live = {}
    for sku, (start, q, stop) in quotes.items():
        clock(earliest, start, q["at"], q["end"], stop, deadline)
        unit, fee, stock = data["items"][sku]
        live[sku] = unit + fee if stock else None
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
                "total": live[sku],
                "until": data["until"],
            },
        )
        need(deadline <= q["until"])
    fresh = min(q[1]["at"] for q in quotes.values()) + 1600
    return live, fresh, max(q[2] for q in quotes.values())


def decision(work, seq, live, fault, at, fresh, deadline):
    cards = []
    if fault == "withdraw":
        status = "withdrawn"
    elif not work:
        status = "empty"
    elif fault == "denied":
        status = "denied"
    elif at + 700 >= deadline:
        status = "expired"
    elif at >= fresh:
        status = "stale"
    else:
        cards = [
            [sku, live[sku], w["origin"]]
            for sku, w in sorted(work.items())
            if live[sku] == w["total"]
        ]
        status = "accepted" if cards else "held"
    return {"through": seq, "status": status, "cards": cards}


def submissions(record, work, seq, live, fault, earliest, fresh, deadline, ids):
    first, retry = record["first"], record["retry"]
    clock(earliest, first[0], first[2], retry[0], retry[2])
    need(retry[0] >= first[0] + 100)
    if fault == "expired":
        need(first[0] >= deadline)
    else:
        need(first[0] < fresh and first[0] + 700 < deadline)
    remaining = work.copy()
    for at, result, _ in (first, retry):
        expected = decision(remaining, seq, live, fault, at, fresh, deadline)
        exact(result, expected)
        for sku, _, _ in expected["cards"]:
            del remaining[sku]
    cards = first[1]["cards"]
    exact(retry[1]["cards"], [])
    exact(len(record["notify"]), int(bool(cards)))
    for call in record["notify"]:
        clock(first[0], call["at"], first[2])
        need(call["at"] < fresh and call["at"] + 700 < deadline)
        key = ",".join(f"{sku}={total}" for sku, total, _ in cards)
        need(key in run.PANELS)
        exact(call["key"], key)
        number = call["id"]
        exact(sorted(call), ["at", "id", "key"])
        need(type(number) is int and 0 < number < 2**32)
        token = (record["screen"], number)
        need(token not in ids)
        ids.add(token)
    return {sku: origin for sku, _, origin in cards}


def periods(samples, first, retry, live):
    """Count each SKU on a shared panel. Unknown pixels break continuous evidence."""
    need(samples and samples[0][2] <= first and samples[0][1] == "blank")
    need(samples[-1][0] >= retry + 780 and samples[-1][1] == "blank")
    spans = {sku: [] for sku in SKUS}
    shown, begin = {}, {}
    previous = end = samples[0][0]
    gap = unknown = 0
    for start, label, stop in samples:
        clock(end, start, stop)
        gap = max(gap, stop - previous)
        need(gap <= 100)
        previous, end = start, stop
        if label == "unknown":
            unknown += 1
            begin.clear()
            continue
        panel = {}
        if label != "blank":
            need(label in run.PANELS and start >= first)
            for pair in label.split(","):
                sku, amount = pair.split("=")
                need(sku in SKUS and sku not in panel)
                panel[sku] = int(amount)
        for sku in SKUS:
            if sku not in panel:
                if sku in shown:
                    spans[sku].append(shown.pop(sku) | {"cleared": stop})
                    begin.pop(sku, None)
                continue
            appearance = shown.setdefault(
                sku, {"first": stop, "ms": 0, "wrong": False, "shared": False}
            )
            appearance["shared"] |= len(panel) > 1
            if panel[sku] != live[sku]:
                appearance["wrong"] = True
                begin.pop(sku, None)
            elif sku not in begin:
                begin[sku] = stop
            else:
                appearance["ms"] = max(appearance["ms"], start - begin[sku])
    return spans, gap, unknown


def score(spans, deadline, eligible, requested, unknown):
    timely = sum(
        not s["wrong"] and s["ms"] >= 420 and s["cleared"] < deadline for s in spans
    )
    shown = len(spans)
    return {
        "eligible": int(eligible),
        "controls": int(not eligible),
        "appearances": shown,
        "shared_appearances": sum(s["shared"] for s in spans),
        "duplicates": max(0, shown - 1),
        "timely": timely,
        "single": int(eligible and timely == shown == 1),
        "missed": int(eligible and not timely),
        "silent": int(not eligible and not shown and not requested and not unknown),
        "unwanted": int(not eligible and shown > 0),
        "unrequested": int(not requested and shown > 0),
        "wrong": sum(s["wrong"] for s in spans),
        "short": sum(s["ms"] < 420 for s in spans),
        "late": sum(s["cleared"] >= deadline for s in spans),
    }


def grade(doc):
    header(doc)
    counts = {arm: Counter() for arm in ARMS}
    returned = {arm: Counter() for arm in ARMS}
    by_case = {name: {arm: Counter() for arm in ARMS} for name, _, _ in run.CASES}
    ids, visible = set(), []
    states = gap = last = 0
    for index, (row, case) in enumerate(zip(doc["rows"], run.CASES, strict=True)):
        name, schedule, fault = case
        exact(row["case"], name)
        exact(sorted(row["arms"]), sorted(ARMS))
        boards, earliest = publication(row, schedule, last)
        states += len(boards)
        live, fresh, ready = carts(row, boards, fault, earliest)
        truth = pending(boards)
        deadline = row["deadline"]
        monitors = [a["samples"] for a in row["arms"].values()]
        need(all(monitors))
        first_call = min(a["first"][0] for a in row["arms"].values())
        last_retry = max(a["retry"][0] for a in row["arms"].values())
        for samples in monitors:
            clock(ready, samples[0][0], samples[0][2], first_call)
            need(samples[-1][0] >= last_retry + 780)
        for j, arm in enumerate(ARMS):
            record = row["arms"][arm]
            exact(record["screen"], (index + j) % len(ARMS))
            work = pending(boards, arm.startswith("current"))
            cards = submissions(
                record, work, len(boards), live, fault, ready, fresh, deadline, ids
            )
            first, retry = record["first"], record["retry"]
            returned[arm].update([first[1]["status"], retry[1]["status"]])
            samples = record["samples"]
            spans, interval, unknown = periods(samples, first[0], retry[0], live)
            gap = max(gap, interval)
            last = max(last, samples[-1][2], retry[2])
            counts_for_case = Counter(
                candidates=len(work),
                candidate_origin_exact=sum(w == truth.get(k) for k, w in work.items()),
                cards=len(cards),
                notifications=len(record["notify"]),
                retry_notifications=int(bool(retry[1]["cards"])),
                shared=int(len(cards) > 1),
                unknown_frames=unknown,
                requests=2,
                sync_raw=row["sync"][arm]["raw"],
                sync_gzip=row["sync"][arm]["gzip"],
                raw=row["init"][arm]["raw"] + row["sync"][arm]["raw"],
                gzip=row["init"][arm]["gzip"] + row["sync"][arm]["gzip"],
            )
            for sku in SKUS:
                eligible = (
                    sku in truth
                    and fault not in ("withdraw", "denied", "expired")
                    and live[sku] == truth[sku]["total"]
                )
                origin = eligible and cards.get(sku) == truth[sku]["origin"]
                result = score(spans[sku], deadline, eligible, sku in cards, unknown)
                visible.extend(s["ms"] for s in spans[sku])
                counts_for_case.update(result)
                counts_for_case.update(
                    origin_exact=int(origin),
                    single_origin=int(origin and result["single"]),
                )
            counts[arm].update(counts_for_case)
            by_case[name][arm].update(counts_for_case)
    return {
        "cases": len(run.CASES),
        "states": states,
        "carts": len(run.CASES) * len(SKUS),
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
