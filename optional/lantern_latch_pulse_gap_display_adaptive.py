"""Offline replay of fresh decisions, short-sale holds and unexpected early reversal."""

import json

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_display_adaptive_run as run
from . import lantern_latch_pulse_gap_display_dwell as dwell
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

shop, base, s = dwell.shop, dwell.base, dwell.s
FILE = run.FILE
PIN = "9bdf08af48dd0b151ce4d0721c4d22197d70cbc8741c15a55d5c9ba581714b60"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def edit(record, prior, pair, ms):
    before, data, after = record
    s.clock(prior, before, data["at"], after, data["until"] - 1)
    need(before - 999 <= data["begin"] <= data["at"] and data["begin"] % 1000 == 0)
    exact(data["until"], data["begin"] + ms)
    exact(data["regular"], base.board(run.base.NORMAL))
    exact(
        data["items"], {k: [v - 4000, 4000, True] for k, v in base.board(pair).items()}
    )
    return data, after


def inspect(row, index, name, prior, ids):
    exact(row["case"], name)
    short, withdraw, early = name == "short", name == "withdraw", name == "surprise"
    opening, at = edit(row["initial"], prior, run.base.H, 5000)
    first, at = base.carts(row["initial_carts"], opening, at, opening["until"])
    for arm in run.ARMS:
        init = row["init"][arm]
        s.clock(at, init["start"], init["end"], opening["until"] - 1)
        exact(init["host"], s.answer("enrolled", 1, {}))
        at = init["end"]
    final, at = edit(row["final"], at, run.base.A, 2000 if short else 12000)
    end = final["until"]
    low, at = base.carts(row["final_carts"], final, at, end)
    packet = shop.packets(
        [(opening["at"] // 1000 * 1000, first), (final["at"] // 1000 * 1000, low)]
    )
    exact(row["packet"], shop.live.body(packet["band_json"][0]))
    work = s.pending([first, low])
    for arm in run.ARMS:
        for key, status in (("first", "updated"), ("repeat", "duplicate")):
            at = shop.answer(row["sync"][arm][key], at, status, 2, work)
    exact("withdraw" in row, withdraw)
    if withdraw:
        for arm in run.ARMS:
            at = shop.answer(row["withdraw"][arm], at, "withdrawn", 2, {})
    cart, ready = base.carts(row["carts"], final, at, end)
    fresh = min(v[1]["at"] for v in row["carts"].values()) + 1600
    at = max(p["retry"][2] for p in row["screens"].values())
    exact("early" in row, early)
    active = final
    if early:
        active, at = edit(row["early"], at, run.base.H, 12000)
        _, at = base.carts(row["early_carts"], active, at, end)
    if short:
        rise, at = base.edit(
            row["rise"], max(at, end + 1), run.base.NORMAL, run.base.NORMAL, "restore"
        )
    else:
        _, at = base.carts(row["later"], active, max(at, final["at"] + 6000), end)
        rise, at = edit(row["rise"], at, run.base.H, 5000)
    _, stop = base.carts(row["rise_carts"], rise, at, 10**14 if short else end)
    closed = active["at"] if early else min(end, rise["at"])
    exact(len(row["choices"]), 4)
    result = {"window_ms": closed - final["at"]}
    for j, arm in enumerate(run.ARMS):
        panel = row["screens"][arm]
        exact(panel["screen"], (index + j) % 2)
        for k, stage in enumerate(("first", "retry")):
            role, when, ms = row["choices"][j + 2 * k]
            exact(role, arm)
            s.clock(ready, panel[stage][0], when, panel[stage][2])
            remaining = end - when
            exact(
                ms,
                3500
                if arm == "A" or remaining > 3630
                else 570
                if remaining > 700
                else 0,
            )
        if short and arm == "A":
            for stage in ("first", "retry"):
                exact(panel[stage][1], {"through": 2, "status": "expired", "cards": []})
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
                end,
                ids,
            )
        samples = panel["samples"]
        s.clock(prior, samples[0][0], samples[0][2], row["initial"][0])
        s.clock(stop, samples[-1][0], samples[-1][2])
        spans, gap, unknown = s.periods(
            samples, panel["first"][0], panel["retry"][0], cart
        )
        _, when, timeout = row["choices"][j]
        events = spans[shop.SKUS[0]]
        need(len(events) == len(panel["notify"]) and not spans[shop.SKUS[1]])
        for e in events:
            need(not e["wrong"] and e["cleared"] < end)
        last = max(
            (t for t, label, _ in samples if label not in ("blank", "unknown")),
            default=0,
        )
        result[arm] = {
            "status": panel["first"][1]["status"],
            "remaining": end - when,
            "timeout": timeout,
            "ms": events[0]["ms"] if events else 0,
            "stale_ms": max(0, last - closed),
            "frames": len(samples),
            "gap": gap,
            "unclassified": unknown,
        }
    return result, max(p["samples"][-1][2] for p in row["screens"].values())


def csvs(row):
    # First confirmed rise ends eligibility. Later repetitions cannot reopen it.
    if "early" in row:
        row = row | {"rise": row["early"], "rise_carts": row["early_carts"]}
    return dwell.convert(row)


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), 2)
    for t in doc["templates"]:
        exact(sorted(t.values()), sorted([*run.testbed.old.PANELS, "blank"]))
    cases = {}
    ids = set()
    queue = []
    prior = 0
    for i, (row, (name, _)) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        cases[name], prior = inspect(row, i, name, prior, ids)
        if name != "withdraw":
            queue.extend((*csvs(row), ms) for ms in (420, 3000))
    reports = iter(dwell.trace.compare(queue))
    for name, case in cases.items():
        if name == "withdraw":
            continue
        for ms in (420, 3000):
            result = next(reports)
            exact(result["episodes"], 1)
            for arm, r in result["arms"].items():
                exact(r["flags"]["duplicate"], 0)
                exact(r["flags"]["stale"], int(case[arm]["stale_ms"] > 0))
                case[arm][str(ms)] = next(key for key, n in r["primary"].items() if n)
    return {"panels": len(ids), "cases": cases}


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
