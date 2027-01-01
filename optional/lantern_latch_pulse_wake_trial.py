"""Verify local Woo exports, four listeners and deadline-bound screen appearances."""

import json
import re
from collections import Counter

from tools import lantern_latch_pulse as p

from . import lantern_latch_pulse_screen_trial as screen
from . import lantern_latch_pulse_time_trial as timed
from . import lantern_latch_pulse_wake_run as run
from . import lantern_latch_pulse_woo_trial as woo
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-wake.json"
PIN = "00997c8f7ae22808872af88e30a48ad24bebdeb22735230ad15fd244af8de167"
ARMS = ("signal", "fast", "late", "lost")
SKUS, SERIES = screen.SKUS, screen.SERIES
A, B = SKUS
HIGH, LOW = [102000, 102000], [99000, 98000]
TIMERS = {
    "signal": (12000,),
    "fast": (4000, 8000, 12000),
    "late": (12000,),
    "lost": (12000,),
}
clock = screen.clock


def read():
    raw = FILE.read_bytes()
    exact(digest(raw), PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def header(doc):
    exact(
        sorted(doc),
        ["after", "approved_until", "arms", "before", "rows", "sources", "template"],
    )
    exact(doc["sources"], run.sources())
    exact(run.ARMS, ARMS)
    exact(run.SERIES, SERIES)
    exact(run.SKUS, SKUS)
    exact(run.CAPS, dict.fromkeys(SKUS, screen.CAP))
    exact(run.PANELS, screen.run.PANELS)
    exact(run.HIGH, HIGH)
    exact(run.LOW, LOW)
    exact(
        run.SCHEDULE,
        {"signal": (3, 12), "fast": (4, 4), "late": (3, 12), "lost": (2, 12)},
    )
    exact(sorted(doc["arms"]), sorted(ARMS))
    exact(len(doc["rows"]), 2)
    before = doc["before"]
    exact(sorted(before), ["orders", "sessions"])
    exact(before["orders"], 0)
    clock(before["sessions"])
    exact(doc["after"], before)
    clock(doc["approved_until"])
    template = doc["template"]
    exact(sorted(template.values()), sorted([*screen.run.PANELS, "blank"]))
    need(all(re.fullmatch("[0-9a-f]{64}", key) for key in template))


def export(record, earliest, data, approval):
    """Check the two CLI rows against the saved dates and both paid totals."""
    start, text, stop = record
    clock(earliest, start, stop)
    catalog = p.importer.read(text.encode("ascii"))
    at = catalog["at"]
    need(start - 999 <= at <= stop < min(approval, *data["until"].values()))
    rows = p.importer.records(text)
    exact(next(rows), woo.COLUMNS)
    ids, board = [], {}
    for sku, values in zip(SKUS, rows, strict=True):
        item = dict(zip(woo.COLUMNS, values, strict=True))
        need(re.fullmatch(r"WC-[1-9][0-9]*", item["mpn"]))
        ids.append(item["mpn"])
        unit, fee, _ = data["items"][sku]
        period = item["sale_price_effective_date"]
        begin, end = period.split("/")
        exact(p.importer.timestamp(begin), at)
        exact(p.importer.timestamp(end), data["until"][sku])
        exact(
            item,
            {
                "id": sku,
                "mpn": item["mpn"],
                "price": "120000 KRW",
                "sale_price": f"{unit} KRW",
                "sale_price_effective_date": period,
                "shipping": f"KR:::{fee} KRW",
                "availability": "in_stock",
                "observed_at": begin,
            },
        )
        exact(catalog["items"][sku][:2], [unit, fee])
        board[sku] = unit + fee
    need(len(set(ids)) == len(SKUS))
    return at, ids, board


def publication(row, earliest, approval, previous=None):
    exact(sorted(row), ["edit", "export", "publish"])
    first = previous is None
    totals, seconds = (HIGH, (30, 30)) if first else (LOW, (7, 30))
    data = timed.edit(row["edit"], earliest, totals, seconds)
    if first:
        need(row["edit"][2] - 999 <= approval - 600000 <= row["export"][0])
    at, ids, board = export(row["export"], row["edit"][2], data, approval)
    dropped = False
    if not first:
        need(previous["at"] + 1000 <= at)
        exact(previous["ids"], ids)
        dropped = any(board[k] < previous["board"][k] for k in SKUS)
    start, signal, stop = row["publish"]
    clock(row["export"][2], start, stop)
    need(stop + 700 < min(data["until"].values()))
    exact(signal, "!" if dropped else "")
    return {"at": at, "ids": ids, "board": board, "data": data, "published": stop}


def reply(status, seq, pending):
    return screen.answer(status, seq, pending) | {"unknown": []}


def startup(arm, record, earliest):
    keys = ["enroll", "events", "opened", "screen"]
    if arm in ("signal", "late"):
        keys.append("sent")
    exact(sorted(record), sorted(keys))
    start, result, end = record["enroll"]
    exact(result, reply("enrolled", 1, {}))
    events = record["events"]
    exact(len(events), 1 + int("sent" in record) + len(TIMERS[arm]))
    at, event = events[0]
    clock(earliest, start, end, record["opened"], at)
    exact(event, {"reason": "startup", "result": reply("unchanged", 1, {})})
    return at


def listener(arm, record, sale, work):
    """Timers stay relative to startup, even if a pipe message arrived first."""
    events = record["events"]
    origin = events[0][0]
    wake = events[1][0]
    ends = sale["data"]["until"]
    clock(sale["published"], wake)
    signaled = arm in ("signal", "late")
    if signaled:
        clock(sale["published"], record["sent"], wake)
        need(wake - record["sent"] < 1000)
        if arm == "late":
            need(record["sent"] >= ends[A] + 80)
        else:
            need(record["sent"] - sale["published"] < 1000)
    if arm in ("signal", "fast"):
        need(wake + 700 < ends[A])
    else:
        need(wake >= ends[A])
    need(wake + 700 < ends[B])
    selected = {k: v for k, v in work.items() if wake + 700 < ends[k]}
    remaining = {k: v for k, v in work.items() if k not in selected}
    exact(
        events[1][1],
        {
            "reason": "signal" if signaled else "timer",
            "result": reply("updated", 2, work),
        },
    )
    previous = record["screen"]["retry"][2]
    for at, event in events[2:]:
        clock(previous, at)
        exact(event, {"reason": "timer", "result": reply("unchanged", 2, remaining)})
        previous = at
    errors = []
    for (at, _), offset in zip(events[1 + int(signaled) :], TIMERS[arm], strict=True):
        error = at - origin - offset
        need(abs(error) <= 500)
        errors.append(error)
    stats = {
        "checks": len(events),
        "signals": int(signaled),
        "timers": len(errors),
        "timer_errors_ms": errors,
        "pipe_ms": wake - record["sent"] if signaled else None,
        "wake_lag_ms": wake - sale["data"]["at"],
        "after_publish_ms": wake - sale["published"],
        "expired_before_wake": len(remaining),
    }
    return stats, wake, selected


def display(record, earliest, sale, selected, work, ids):
    """Use all new crossings as the denominator, including expired opportunities."""
    exact(sorted(record), ["carts", "first", "notify", "retry", "samples"])
    first, retry = record["first"], record["retry"]
    clock(earliest, first[0], first[2], retry[0], retry[2])
    need(first[2] + 100 <= retry[0] and retry[2] - sale["at"] <= 90000)
    shop = sale["data"]
    ends = shop["until"]
    carts = record["carts"]
    exact(sorted(carts), sorted(selected))
    need(max(r[0] for r in carts.values()) <= min(r[2] for r in carts.values()))
    for sku, receipt in carts.items():
        q = timed.cart(receipt, sku, shop, first[0])
        clock(receipt[2], first[2])
        need(first[2] < q["at"] + 1600 and first[2] + 700 < ends[sku])
    cards = [[k, w["total"], w["origin"]] for k, w in sorted(selected.items())]
    exact(first[1], {"through": 2, "status": "accepted", "cards": cards})
    exact(retry[1], {"through": 2, "status": "replayed", "cards": []})
    sent = timed.receipt(record | {"screen": 0}, cards, ends, ids, earliest)
    samples = record["samples"]
    need(samples)
    clock(earliest, samples[0][0], samples[0][2], first[0])
    need(samples[-1][2] < ends[B])
    spans, gap, unknown = screen.periods(samples, first[0], retry[0], sale["board"])
    tally = Counter()
    durations, lag, margin = [], {}, {}
    for sku in SKUS:
        score = screen.score(spans[sku], ends[sku], sku in work, sku in sent, unknown)
        tally.update(score)
        durations.extend(s["ms"] for s in spans[sku])
        if score["single"] and sent.get(sku) == work[sku]["origin"]:
            span = spans[sku][0]
            clock(carts[sku][2], span["first"], span["cleared"])
            lag[sku] = span["first"] - shop["at"]
            margin[sku] = ends[sku] - span["cleared"]
    return {
        "carts": len(carts),
        "expired_carts": sum(r[1]["at"] >= ends[k] for k, r in carts.items()),
        "notifications": len(record["notify"]),
        "frames": len(samples),
        "gap_ms": gap,
        "unknown_frames": unknown,
        "single_origin": len(lag),
        "visible_ms": [min(durations), max(durations)] if durations else [],
        "visible_lag_ms": lag,
        "cleared_margin_ms": margin,
        **tally,
    }


def grade(doc):
    header(doc)
    approval = doc["approved_until"] * 1000
    baseline = publication(doc["rows"][0], 0, approval)
    arms = doc["arms"]
    # All four enrollments finish before any of the waiting processes open.
    clock(
        baseline["published"],
        *(arms[k]["enroll"][j] for k in ARMS for j in (0, 2)),
        *(arms[k]["opened"] for k in ARMS),
    )
    ready = max(startup(arm, arms[arm], baseline["published"]) for arm in ARMS)
    sale = publication(doc["rows"][1], ready, approval, baseline)
    work = screen.pending([baseline["board"], sale["board"]])
    exact(sorted(work), list(SKUS))
    results, ids = {}, set()
    previous = sale["published"]
    for arm in ARMS:
        record = arms[arm]
        stats, wake, selected = listener(arm, record, sale, work)
        if "sent" in record:
            clock(previous, record["sent"], wake)
        panel = record["screen"]
        results[arm] = stats | display(
            panel, max(previous, wake), sale, selected, work, ids
        )
        previous = panel["samples"][-1][2]
    return {
        "arms": results,
        "notifications": len(ids),
        "published_bytes": sum(len(r["publish"][1]) for r in doc["rows"]),
        "publish_lag_ms": sale["published"] - sale["data"]["at"],
    }


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
