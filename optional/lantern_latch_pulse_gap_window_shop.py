"""Verify public price promises, merchant wait cost and two complete local screens."""

import argparse
import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_display_adaptive as audit
from . import lantern_latch_pulse_gap_window_shop_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

base, s, shop = audit.base, audit.s, audit.shop
FILE = run.FILE
PIN = "45e400d482741dfd60ea232024c283989cb618a54332912fb9fc69db9b3b17fe"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def inputs(doc, case="short"):
    """Return the original two-watch, price and screen CSVs with the observed rise."""
    need(digest(canonical(doc)) == PIN and case in dict(run.CASES))
    return audit.dwell.convert(next(row for row in doc["cases"] if row["case"] == case))


def store(row, name, period, prior):
    exact(row["case"], name)
    opening, at = audit.edit(row["initial"], prior, run.base.H, 5000)
    first, at = base.carts(row["initial_carts"], opening, at, opening["until"])
    for arm in run.ARMS:
        init = row["init"][arm]
        s.clock(at, init["start"], init["end"], opening["until"] - 1)
        exact(init["host"], s.answer("enrolled", 1, {}))
        at = init["end"]
    final, at = audit.edit(row["final"], at, run.base.A, 12000)
    published, terms = row["terms"]
    firm = final["at"] + period
    deadline = final["until"]
    exact(terms, {"sale_end_ms": deadline, "firm_until_ms": firm})
    requested = row["requested"]
    s.clock(at, published, final["at"] + 1100, requested, row["rise"][0])
    low, at = base.carts(row["final_carts"], final, published, requested + 1)
    packet = shop.packets(
        [(opening["at"] // 1000 * 1000, first), (final["at"] // 1000 * 1000, low)]
    )
    exact(row["packet"], shop.live.body(packet["band_json"][0]))
    work = s.pending([first, low])
    for arm in run.ARMS:
        for key, status in (("first", "updated"), ("repeat", "duplicate")):
            at = shop.answer(row["sync"][arm][key], at, status, 2, work)
    cart, ready = base.carts(row["carts"], final, at, row["rise"][0])
    rise, after = audit.edit(row["rise"], requested, run.base.H, 5000)
    exact(rise["at"] < firm, name == "breach")
    if name != "breach":
        need(row["rise"][0] >= firm)
    exact("held_carts" in row, name in ("long", "short"))
    if "held_carts" in row:
        held, _ = base.carts(row["held_carts"], final, requested, row["rise"][0])
        exact(held, low)
    high, stop = base.carts(
        row["rise_carts"], rise, after, min(deadline, rise["until"])
    )
    exact(high, first)
    cost = {
        "honored": rise["at"] >= firm,
        "firm_ms": period,
        "requested_after_ms": requested - final["at"],
        "wait_ms": row["rise"][0] - requested,
        "write_ms": rise["at"] - row["rise"][0],
        "total_delay_ms": rise["at"] - requested,
        "window_ms": rise["at"] - final["at"],
    }
    return work, cart, ready, stop, cost


def screens(row, index, prior, ids):
    case, period = run.CASES[index]
    work, cart, ready, stop, result = store(row, case, period, prior)
    fresh = min(v[1]["at"] for v in row["carts"].values()) + 1600
    end = row["final"][1]["until"]
    firm = row["terms"][1]["firm_until_ms"]
    exact(len(row["choices"]), 4)
    exact(sorted(row["screens"]), run.ARMS)
    for j, arm in enumerate(run.ARMS):
        panel = row["screens"][arm]
        exact(panel["screen"], (index + j) % 2)
        first, retry = panel["first"], panel["retry"]
        s.clock(ready, first[0], first[2], retry[0], retry[2], row["rise"][0])
        need(retry[0] >= first[0] + 100)
        for k, record in enumerate((first, retry)):
            role, when, ms = row["choices"][j + 2 * k]
            exact(role, arm)
            s.clock(ready, when, record[0])
            available = min(firm, end) - when
            want = (
                3500
                if arm == "A" or available > 3630
                else 570
                if available > 700
                else 0
            )
            exact(ms, want)
            if arm == "B":
                exact(ms, run.window.choose(when, end, firm))
            if not ms:
                exact(record[1], {"through": 2, "status": "hold", "cards": []})
        _, when, ms = row["choices"][j]
        limit = end if arm == "A" else min(end, firm)
        if ms:
            s.submissions(panel, work, 2, cart, "none", ready, fresh, limit, ids)
            need(panel["notify"][0]["at"] + ms + 130 < limit)
        else:
            exact(panel["notify"], [])
        samples = panel["samples"]
        s.clock(prior, samples[0][0], samples[0][2], row["initial"][0])
        s.clock(stop, samples[-1][0], samples[-1][2])
        spans, gap, unknown = s.periods(samples, first[0], retry[0], cart)
        events = spans[shop.SKUS[0]]
        need(len(events) == len(panel["notify"]) and not spans[shop.SKUS[1]])
        for span in events:
            need(not span["wrong"] and span["cleared"] < limit)
        last = max(
            (t for t, label, _ in samples if label not in ("blank", "unknown")),
            default=0,
        )
        result[arm] = {
            "timeout": ms,
            "remaining_ms": firm - when,
            "status": first[1]["status"],
            "ms": events[0]["ms"] if events else 0,
            "frames": len(samples),
            "max_gap_ms": gap,
            "stale_ms": max(0, last - row["rise"][1]["at"]),
            "unclassified": unknown,
        }
    return result, max(v["samples"][-1][2] for v in row["screens"].values())


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), 2)
    for t in doc["templates"]:
        exact(sorted(t.values()), sorted([*run.old.PANELS, "blank"]))
    cases = {}
    ids = set()
    queue = []
    prior = 0
    for i, (row, (name, _)) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        cases[name], prior = screens(row, i, prior, ids)
        queue.extend((*audit.dwell.convert(row), ms) for ms in (420, 3000))
    reports = iter(audit.dwell.trace.compare(queue))
    for case in cases.values():
        for minimum in (420, 3000):
            report = next(reports)
            exact(report["episodes"], 1)
            for arm, side in report["arms"].items():
                exact(side["flags"]["duplicate"], 0)
                exact(side["flags"]["stale"], int(case[arm]["stale_ms"] > 0))
                case[arm][str(minimum)] = next(
                    k for k, v in side["primary"].items() if v
                )
    return {
        "panels": len(ids),
        "carts": sum(8 + 2 * ("held_carts" in row) for row in doc["cases"]),
        "cases": cases,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Run offline replay (also the default)."
    )
    parser.parse_args()
    print(json.dumps(grade(read()), sort_keys=True))
