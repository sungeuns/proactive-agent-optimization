"""Check archived guest-cart, restarted client and per-display evidence offline."""

import json
from collections import Counter
from itertools import pairwise

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_display_adaptive as audit
from . import lantern_latch_pulse_gap_window_resume_shop_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

s, base, p = audit.s, audit.base, run.p
SKU = s.SKUS[0]
FILE = run.FILE
INITIAL = FILE.with_name(FILE.stem + "-initial.json")
INITIAL_PIN = "b8f50d10f9c97ef7184b3b90e8dc49bdbcd5944a18c6fe502901965da7e405d0"
CORE = "tools/lantern_latch_pulse_gap_window_resume.py"
RUNNER = "optional/lantern_latch_pulse_gap_window_resume_shop_run.py"
# The first capture predates the consent-expiry change. It had the same
# pre-registered shop procedure and the same public packet semantics.
HISTORICAL_SOURCES = {
    CORE: "c2c80c2d63e792e9d2455b82443d217a3ec89d4d0036c552466f5f2b9fb29aac",
    RUNNER: "5503ead0592ccc955d41f91b7520b6b704042e044dc2ae01ba3da643c1ed89d5",
}
PIN = "6e77055a90aa2c5d43bbf546413758de9ea7ad2946f61f25f00bc52c55e4650f"


def _load(path, pin):
    raw = path.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == pin)
    return doc


def read():
    return _load(FILE, PIN)


def initial():
    return _load(INITIAL, INITIAL_PIN)


def crossing(tables, cap, sku=SKU):
    """Latest descent still live at the end, computed solely from cart totals."""
    if tables[-1][1][sku] > cap:
        return None
    return max(
        (
            at
            for (_, before), (at, after) in pairwise(tables)
            if before[sku] > cap >= after[sku]
        ),
        default=None,
    )


def public(tables, packet, sale):
    at = packet["at"]
    firm = min(at + 5000, sale)
    exact(packet, run.publish(tables, at, firm, sale))
    snapshot = p.parse(packet["resume"].encode())
    exact(snapshot["scope"], 0)
    exact(snapshot["width"], 5)
    exact(snapshot["at"], at)
    exact(snapshot["firm"], firm)
    exact(snapshot["sale"], sale)
    exact(snapshot["epoch"], tables[0][0])
    exact(snapshot["series"], s.SERIES)
    for sku, (key, price, intervals) in zip(s.SKUS, snapshot["rows"], strict=True):
        exact([key, price], [sku, tables[-1][1][sku]])
        # Every integer cap, including one won to either side of a public edge.
        actual = [(cap, t) for lo, hi, t in intervals for cap in range(lo, hi + 1)]
        expected = [
            (cap, t)
            for cap in range(98000, 102001)
            if (t := crossing(tables, cap, sku))
        ]
        exact(actual, expected)


def resume(packet=None, work=None, claim=0, expired=False):
    return {
        "status": "expired" if expired else "pending" if work else "empty",
        "at": packet["at"] if packet else 0,
        "pin": packet["pin"] if packet else None,
        "pending": None if expired else work,
        "claimed": claim,
        "outcome": "accepted" if claim else None,
        "scope": 0,
    }


def observed(record, previous, expected):
    start, value, end = record
    s.clock(previous, start, end)
    exact(value, expected)
    return end


def worker(record, previous, expected):
    start, reply, end = record
    s.clock(previous, start, end)
    exact(reply["exit"], 0)
    exact(sorted(reply["devices"]), sorted(run.ARMS))
    stamp = start
    for arm in run.ARMS:
        entry = reply["devices"][arm]
        if expected is None:
            want = resume() if arm.startswith("resume") else s.answer("enrolled", 1, {})
            stamp = observed(entry, stamp, want)
        else:
            for stage in ("first", "repeat"):
                want = expected[arm]
                if stage == "repeat" and arm.startswith("current"):
                    want = want | {"status": "duplicate"}
                stamp = observed(entry[stage], stamp, want)
    s.clock(stamp, end)
    return end


def observations(row, pairs, prior):
    tables = []
    stop = prior
    previous_end = 0
    for i, (step, pair) in enumerate(zip(row["steps"], pairs, strict=True)):
        final = i == len(pairs) - 1
        edit, at = audit.edit(step["edit"], stop, pair, 12000 if final else 5000)
        if i:
            s.clock(stop, edit["at"] - 1, previous_end - 2)
        cart, stop = base.carts(step["carts"], edit, at, edit["until"])
        tables.append((edit["at"], cart))
        if not i:
            stop = worker(row["enroll"], stop, None)
            need(stop < edit["until"])
        previous_end = edit["until"]
    return tables, edit, stop


def reviews(tables, packet, seq, claimed):
    expected = {}
    for arm, cap in run.LIMITS.items():
        origin = crossing(tables, cap)
        price = tables[-1][1][SKU]
        if arm.startswith("resume"):
            work = None
            if origin and arm not in claimed:
                work = {
                    "sku": SKU,
                    "total": price,
                    "origin": origin,
                    "at": packet["at"],
                    "until": packet["firm"],
                }
            expected[arm] = resume(packet, work, claimed.get(arm, 0))
        else:
            work = {}
            if tables[0][1][SKU] > cap >= price and arm not in claimed:
                work = {SKU: {"origin": 2, "through": seq, "total": price}}
            expected[arm] = s.answer("updated", seq, work)
    return expected


def attempts(row, cycle, seq, expected, claimed, logs, at, ids):
    packet = cycle["packet"]
    quote = cycle["carts"][SKU][1]
    withdrawn = row["case"] == "withdraw"
    late = row["case"] == "expired" and seq == 2
    exact(sorted(cycle["attempts"]), sorted(run.ARMS))
    for stage in ("first", "retry"):
        for arm in run.ARMS:
            record = cycle["attempts"][arm]
            start, result, stop = record[stage]
            s.clock(at, start, stop)
            at = stop
            if stage == "retry":
                s.clock(record["first"][2] + 100, start)
            modern = arm.startswith("resume")
            work = expected[arm]["pending"]
            ready = bool(work) and arm not in claimed
            if withdrawn:
                want = (
                    {"status": "withdrawn", "pending": None}
                    if modern
                    else {"through": seq, "status": "withdrawn", "cards": []}
                )
            elif late and ready:
                need(start >= packet["firm"])
                want = (
                    resume(packet, expired=True)
                    if modern
                    else {"through": seq, "status": "expired", "cards": []}
                )
            elif ready:
                origin = work["origin"] if modern else work[SKU]["origin"]
                claimed[arm] = origin
                want = (
                    {"status": "accepted", "pending": None, "claimed": origin}
                    if modern
                    else {
                        "through": seq,
                        "status": "accepted",
                        "cards": [[SKU, quote["total"], origin]],
                    }
                )
                need(stage == "first")
                (call,) = record["notify"]
                cutoff = min(quote["at"] + 1600, packet["firm"] - 3630)
                exact(call["cutoff"], cutoff)
                s.clock(start, call["start"], call["at"], stop)
                need(call["at"] < cutoff)
                # The current-only adapter labels the observation number. Its
                # original work revision is checked separately in the DB reply.
                exact(call["origin"], origin if modern else seq)
                exact(call["key"], f"{SKU}={quote['total']}")
                token = (row["screens"][arm]["screen"], call["id"])
                need(
                    type(call["id"]) is int
                    and 0 < call["id"] < 2**32
                    and token not in ids
                )
                ids.add(token)
                logs[arm] = (call, packet)
            else:
                want = (
                    resume(packet, claim=claimed.get(arm, 0))
                    if modern
                    else {"through": seq, "status": "empty", "cards": []}
                )
            exact(result, want)
            if stage == "first" and result["status"] != "accepted":
                exact(record["notify"], [])
    return at


def transactions(row, tables, edit, ready, ids):
    name = row["case"]
    logs, claimed = {}, {}
    reports = []
    carts = 0
    exact(len(row["rounds"]), 2 if name in run.RENEW else 1)
    for seq, cycle in enumerate(row["rounds"], 2):
        exact("confirmed" in cycle, seq == 3)
        if seq == 3:
            _, ready = base.carts(cycle["confirmed"], edit, ready, edit["until"])
            carts += 2
        packet = cycle["packet"]
        at, firm = packet["at"], packet["firm"]
        s.clock(ready, at, firm, edit["until"])
        public(tables, packet, edit["until"])
        expected = reviews(tables, packet, seq, claimed)
        ready = worker(cycle["review"], at, expected)
        exact(sorted(cycle["reopened"]), ["resume_100", "resume_102"])
        for arm in run.ARMS:
            if arm.startswith("resume"):
                ready = observed(cycle["reopened"][arm], ready, expected[arm])
        need(ready + 3630 < firm)
        exact("withdraw" in cycle, name == "withdraw")
        if name == "withdraw":
            exact(sorted(cycle["withdraw"]), sorted(run.ARMS))
            for arm in run.ARMS:
                want = (
                    {"status": "withdrawn", "pending": None}
                    if arm.startswith("resume")
                    else s.answer("withdrawn", seq, {})
                )
                ready = observed(cycle["withdraw"][arm], ready, want)
        if name == "expired" and seq == 2:
            ready = max(ready, firm + 10)
        _, ready = base.carts(cycle["carts"], edit, ready, edit["until"])
        carts += 2
        ready = attempts(row, cycle, seq, expected, claimed, logs, ready, ids)
        panels = cycle["attempts"]
        reports.append(
            {
                "at": at,
                "firm_ms": firm - at,
                "review_ms": cycle["review"][2] - at,
                "attempt_ms": min(v["first"][0] for v in panels.values()) - at,
                "status": {k: v["first"][1]["status"] for k, v in panels.items()},
                "accepted": sum(len(v["notify"]) for v in panels.values()),
                "resume_bytes": len(packet["resume"].encode()),
                "html_bytes": len(packet["current"].encode()),
            }
        )
    rise, done = audit.edit(row["rise"], max(ready, firm), run.base.H, 5000)
    # The scheduled sale may end while the next price save is in progress.
    # Both the earlier end and the first write must follow the promised window.
    s.clock(firm, min(rise["at"], edit["until"]))
    _, end = base.carts(row["rise_carts"], rise, done, rise["until"])
    return logs, reports, carts + 2, end


def pixels(row, index, earliest, end, tables, logs):
    exact(sorted(row["screens"]), sorted(run.ARMS))
    out = {}
    for j, arm in enumerate(run.ARMS):
        screen = row["screens"][arm]
        exact(screen["screen"], (index + j) % 4)
        samples = screen["samples"]
        s.clock(earliest, samples[0][0], samples[0][2], row["steps"][0]["edit"][0])
        s.clock(end, samples[-1][0], samples[-1][2])
        first = row["rounds"][0]["attempts"][arm]["first"][0]
        last = row["rounds"][-1]["attempts"][arm]["retry"][0]
        intervals, gap, unknown = s.periods(samples, first, last, tables[-1][1])
        exact(intervals[s.SKUS[1]], [])
        spans = intervals[SKU]
        eligible = (
            crossing(tables, run.LIMITS[arm]) is not None and row["case"] != "withdraw"
        )
        exact(len(spans), int(arm in logs))
        dwell = latency = spare = 0
        if spans:
            call, packet = logs[arm]
            (span,) = spans
            need(eligible and not span["wrong"] and not span["shared"])
            s.clock(call["start"], span["first"], span["cleared"], packet["firm"] - 1)
            dwell = span["ms"]
            latency = span["first"] - packet["at"]
            spare = packet["firm"] - span["cleared"]
        out[arm] = {
            "eligible": int(eligible),
            "accepted": int(arm in logs),
            "timely": int(dwell >= 3000),
            "ms": dwell,
            "first_ms": latency,
            "cleared_before_ms": spare,
            "frames": len(samples),
            "unknown": unknown,
            "gap_ms": gap,
        }
    return out, max(v["samples"][-1][2] for v in row["screens"].values())


def grade(doc):
    pin = digest(canonical(doc))
    need(pin in (PIN, INITIAL_PIN))
    sources = run.sources()
    if pin == INITIAL_PIN:
        sources.update(HISTORICAL_SOURCES)
    exact(doc["sources"], sources)
    return verify(doc)


def verify(doc):
    """Reconstruct the chain independently of the saved-file digest."""
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), 4)
    for t in doc["templates"]:
        exact(sorted(t.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(key) == 64 and bytes.fromhex(key).hex() == key for key in t))
    cases = {}
    arms = {arm: Counter() for arm in run.ARMS}
    ids = set()
    earliest = carts = panels = gap = workers = 0
    for i, (row, (name, pairs)) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        exact(row["case"], name)
        tables, edit, ready = observations(row, pairs, earliest)
        logs, rounds, count, end = transactions(row, tables, edit, ready, ids)
        screen, earliest = pixels(row, i, earliest, end, tables, logs)
        count += 2 * len(tables)
        carts += count
        panels += len(logs)
        workers += 1 + len(rounds)
        for arm, result in screen.items():
            arms[arm].update(
                {
                    k: result[k]
                    for k in ("eligible", "accepted", "timely", "frames", "unknown")
                }
            )
            gap = max(gap, result["gap_ms"])
        cases[name] = {
            "rounds": rounds,
            "screens": screen,
            "carts": count,
            "rise_after_sale_ms": row["rise"][1]["at"] - edit["until"],
            "firm_before_sale_ms": edit["until"] - row["rounds"][-1]["packet"]["firm"],
        }
    exact(panels, len(ids))
    return {
        "cases": cases,
        "arms": arms,
        "panels": panels,
        "carts": carts,
        "workers": workers,
        "gap_ms": gap,
    }


if __name__ == "__main__":
    for label, load in (("initial", initial), ("final", read)):
        print(label, json.dumps(grade(load()), sort_keys=True))
