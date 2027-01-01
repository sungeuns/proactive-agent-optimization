"""Offline comparison of 570 and 3500 ms display requests with matched cart prices."""

import json
from itertools import groupby

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_display_dwell_run as run
from . import lantern_latch_pulse_gap_display_trace as trace
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

shop = trace.shop
base, s = shop.base, shop.s
FILE = run.FILE
PIN = "f3d8a60f47c353b92240cdddca658b683061f9d9883db65ab18daf695070e08e"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def convert(row):
    watch, prices, log = ([header] for header in trace.HEADERS)
    zero = max(r["end"] for r in row["init"].values())
    until = max(p["samples"][-1][2] for p in row["screens"].values()) - zero
    for sku in shop.SKUS:
        watch.append(f"{sku},{s.CAP},{until},,3")
        for n, key in enumerate(("initial", "final", "rise"), 1):
            at = row[key][1]["at"] - zero if n > 1 else 0
            amount = row[key + "_carts"][sku][1]["total"]
            prices.append(f"{sku},{n},{at},{amount},1")
    for arm, panel in row["screens"].items():
        samples = [point for point in panel["samples"] if point[0] >= zero]
        need(samples[0][2] < row["final"][0])
        # One sampled transition had no template match. Leave it uncovered.
        # Never merge two visible spans across a missing observation.
        known = []
        active = False
        for valid, points in groupby(samples, key=lambda point: point[1] != "unknown"):
            if valid:
                span = list(points)
                visible = any(pt[1] != "blank" for pt in span)
                need(not (visible and active))
                active |= visible
                known.extend(span)
                begin, end = span[0][2] - zero, span[-1][0] - zero
                if begin < end:
                    log.append(f"{arm},covered,,,{begin},{end},")
        observed = row | {"screens": {arm: panel | {"samples": known}}}
        log.extend(trace.screen(observed, arm, arm, zero)[1:])
    return tuple("\n".join(lines) + "\n" for lines in (watch, prices, log))


def inspect(row, i, case, prior, ids):
    name, amounts = case
    exact(row["case"], name)
    short, withdraw = name == "short", name == "withdraw"
    initial, start = base.edit(
        row["initial"], prior, run.base.H, run.base.NORMAL, "new"
    )
    opening, start = base.carts(row["initial_carts"], initial, start, initial["until"])
    for arm in run.TIMES:
        reg = row["init"][arm]
        s.clock(start, reg["start"], reg["end"], initial["until"] - 1)
        exact(reg["host"], s.answer("enrolled", 1, {}))
        start = reg["end"]
    before, final, after = row["final"]
    at, deadline = final["at"], final["until"]
    s.clock(start, before, at, after, deadline - 1)
    need(before - 999 <= final["begin"] <= at and final["begin"] % 1000 == 0)
    exact(deadline, final["begin"] + (2000 if short else 12000))
    exact(final["regular"], base.board(run.base.NORMAL))
    exact(
        final["items"],
        {k: [v - 4000, 4000, True] for k, v in base.board(amounts).items()},
    )
    closing, start = base.carts(row["final_carts"], final, after, deadline)
    wire = shop.packets(
        [(initial["at"] // 1000 * 1000, opening), (at // 1000 * 1000, closing)]
    )
    exact(row["packet"], shop.live.body(wire["band_json"][0]))
    work = s.pending([opening, closing])
    for arm in run.TIMES:
        for key, status in (("first", "updated"), ("repeat", "duplicate")):
            start = shop.answer(row["sync"][arm][key], start, status, 2, work)
    exact("withdraw" in row, withdraw)
    if withdraw:
        for arm in run.TIMES:
            start = shop.answer(row["withdraw"][arm], start, "withdrawn", 2, {})
    cart, ready = base.carts(row["carts"], final, start, deadline)
    fresh = min(v[1]["at"] for v in row["carts"].values()) + 1600
    start = max(p["retry"][2] for p in row["screens"].values())
    exact("later" in row, not short)
    if short:
        rise, start = base.edit(
            row["rise"],
            max(start, deadline + 1),
            run.base.NORMAL,
            run.base.NORMAL,
            "restore",
        )
    else:
        later, start = base.carts(row["later"], final, max(start, at + 6000), deadline)
        exact(later, closing)
        rise, start = base.edit(row["rise"], start, run.base.H, run.base.NORMAL, "new")
    high, stop = base.carts(
        row["rise_carts"], rise, start, 10**14 if short else deadline
    )
    need(all(v > s.CAP for v in high.values()))
    result = {"window_ms": min(deadline, rise["at"]) - at, "screens": {}}
    for j, (arm, timeout) in enumerate(run.TIMES.items()):
        panel = row["screens"][arm]
        exact(panel["screen"], (i + j) % 2)
        first, retry = panel["first"], panel["retry"]
        if short and arm == "B":
            s.clock(ready, first[0], first[2], retry[0], retry[2], deadline - 1)
            need(first[0] + timeout + 130 >= deadline)
            for _, reply, _ in (first, retry):
                exact(reply, {"status": "expired", "through": 2, "cards": []})
            exact(panel["notify"], [])
        else:
            s.submissions(
                panel,
                work,
                2,
                cart,
                "withdraw" if withdraw else "none",
                ready,
                fresh,
                deadline,
                ids,
            )
        samples = panel["samples"]
        s.clock(prior, samples[0][0], samples[0][2], row["initial"][0])
        s.clock(stop, samples[-1][0], samples[-1][2])
        spans, gap, unknown = s.periods(samples, first[0], retry[0], cart)
        duration = []
        for sku, events in spans.items():
            need(len(events) == int(any(c[0] == sku for c in first[1]["cards"])))
            for e in events:
                need(not e["wrong"] and e["cleared"] < min(deadline, rise["at"]))
                duration.append(e["ms"])
        for call in panel["notify"]:
            need(call["at"] + timeout + 130 < deadline)
        result["screens"][arm] = {
            "status": first[1]["status"],
            "ms": duration,
            "frames": len(samples),
            "unclassified": unknown,
            "gap": gap,
        }
    return result, max(p["samples"][-1][2] for p in row["screens"].values())


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), 2)
    for table in doc["templates"]:
        exact(sorted(table.values()), sorted([*run.old.PANELS, "blank"]))
    prior = 0
    ids = set()
    cases = {}
    queue = []
    for i, (row, case) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        cases[case[0]], prior = inspect(row, i, case, prior, ids)
        if case[0] != "withdraw":
            queue.extend((*convert(row), ms) for ms in (420, 3000))
    reports = iter(trace.compare(queue))
    for name, summary in cases.items():
        if name == "withdraw":
            continue
        for ms in (420, 3000):
            result = next(reports)
            for arm, r in result["arms"].items():
                need(r["flags"]["duplicate"] == r["outside"] == 0)
                need(r["unknown"] <= summary["screens"][arm]["unclassified"])
                exact(
                    r["hits"] + r["unknown"],
                    sum(length >= ms for length in summary["screens"][arm]["ms"]),
                )
            summary[str(ms)] = {arm: r["hits"] for arm, r in result["arms"].items()}
            summary[str(ms) + "_unknown"] = {
                arm: r["unknown"] for arm, r in result["arms"].items()
            }
            summary["episodes"] = result["episodes"]
    return {"cases": cases, "panels": len(ids)}


def inputs(doc, case="both"):
    need(case in ("one", "both", "two", "short") and digest(canonical(doc)) == PIN)
    target = "two" if case == "both" else case
    return convert(next(row for row in doc["cases"] if row["case"] == target))


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
