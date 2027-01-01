"""Reconcile saved sale windows, guest quotes, local decisions and actual screens."""

import gzip
import json
from collections import Counter

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_run as run
from . import lantern_latch_pulse_screen_trial as s
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

ARMS = ("current_html", "window_html", "proof_html", "proof_int")
FILE = run.FILE
PIN = "84d61f7fffd249d0255f1b2035007e765699b0831618f4d8fee80c0718068eed"
SKUS = s.SKUS


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def header(doc):
    exact(run.ARMS, ARMS)
    exact(run.SKUS, SKUS)
    exact(run.CAPS, dict.fromkeys(SKUS, 100000))
    exact(run.SERIES, s.SERIES)
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    s.clock(doc["before"]["sessions"])
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(
            all(len(key) == 64 and bytes.fromhex(key).hex() == key for key in template)
        )


def board(pair):
    return dict(zip(SKUS, pair, strict=True))


def edit(record, earliest, pair, regular, mode, previous=None):
    start, data, stop = record
    begin, at, until = data["begin"], data["at"], data["until"]
    s.clock(earliest, start, at, stop)
    s.clock(begin, until)
    if mode == "restore":
        exact([begin, until], [0, 0])
    else:
        s.clock(begin, at, stop, until - 1)
        need(begin % 1000 == until % 1000 == 0)
        if mode == "stock":
            exact([begin, until], [previous["begin"], previous["until"]])
        else:
            base = until - (2000 if mode == "first" else 5000)
            need(start - 999 <= base <= at)
            exact(begin, previous["begin"] if mode == "extension" else base)
    exact(
        data,
        {
            "at": at,
            "begin": begin,
            "until": until,
            "regular": board(regular),
            "items": {
                k: [n - 4000, 4000, not (mode == "stock" and k == SKUS[0])]
                for k, n in board(pair).items()
            },
        },
    )
    return data, stop


def carts(records, edit, earliest, bound, untouched=False):
    exact(sorted(records), list(SKUS))
    live = {}
    for sku, (start, q, stop) in records.items():
        s.clock(earliest, start, q["at"], q["end"], stop, bound - 1)
        amount, fee, stock = edit["items"][sku]
        if untouched:
            # This quote, not a prediction from the sale clock, is the observation.
            need(
                type(q["unit"]) is int
                and q["unit"] in (amount, edit["regular"][sku] - fee)
            )
            amount = q["unit"]
        live[sku] = amount + fee if stock else None
        exact(
            q,
            {
                "at": q["at"],
                "end": q["end"],
                "sku": sku,
                "currency": "KRW",
                "stock": stock,
                "quantity": int(stock),
                "unit": amount,
                "fee": fee if stock else None,
                "total": live[sku],
                "until": edit["until"],
            },
        )
    return live, max(v[2] for v in records.values())


def verify_sync(records, earliest, edit, prices, witness, works=None):
    exact(sorted(records), sorted(ARMS))
    for arm in ARMS:
        rec = records[arm]
        s.clock(earliest, rec["start"], rec["end"], edit["until"] - 1)
        begin = None if arm == "current_html" else edit["begin"]
        proof = witness if arm.startswith("proof") else {}
        fields = edit["at"], edit["until"], begin, prices, proof
        raw = run.encode(arm, *fields)
        exact(run.decode(arm, raw), fields)
        exact(rec["sha256"], digest(raw))
        exact(rec["raw"], len(raw))
        exact(rec["gzip"], len(gzip.compress(raw, compresslevel=6, mtime=0)))
        exact(
            rec["reply"],
            s.answer("enrolled", 1, {})
            if works is None
            else s.answer("updated", 2, works[arm]),
        )
        earliest = rec["end"]
    return earliest


def publication(row, case, earliest, gap):
    name, first, last, regular, fault = case
    exact(row["case"], name)
    initial, earliest = edit(row["initial"], earliest, first, regular, "first")
    prior, earliest = carts(row["initial_carts"], initial, earliest, initial["until"])
    earliest = verify_sync(row["init"], earliest, initial, prior, {})
    middle, witness = {}, {}
    begin = row["final"][1]["begin"]
    end = initial["until"]
    exact("restore" in row, gap and name != "untouched")
    if gap:
        need(end < begin)
        middle_edit = initial
        earliest = end + 1
        if name != "untouched":
            middle_edit, earliest = edit(
                row["restore"], earliest, regular, regular, "restore"
            )
        middle, earliest = carts(
            row["middle"], middle_edit, earliest, begin, name == "untouched"
        )
        witness = {k: (row["middle"][k][1]["end"], v) for k, v in middle.items()}
        if name == "untouched":
            need(all(v[1]["end"] < end + 1000 for v in row["middle"].values()))
    else:
        exact(row["middle"], {})
        if name == "extension":
            exact(begin, initial["begin"])
        else:
            need(initial["begin"] < begin < end)
    mode = "extension" if name == "extension" else "new"
    final, earliest = edit(row["final"], earliest, last, regular, mode, initial)
    if not gap:
        need(final["at"] < end)
    final_prices = board(last)

    # Independently reconstruct a crossing from all verified in-stock totals.
    def work(previous):
        return s.pending([previous, final_prices])

    truth = work({k: max(prior[k], middle.get(k, 0)) for k in SKUS})
    naive = {
        k: {"origin": 2, "through": 2, "total": v}
        for k, v in final_prices.items()
        if v <= s.CAP and (begin > end or prior[k] > s.CAP)
    }
    works = dict(zip(ARMS, [work(prior), naive, truth, truth], strict=True))
    earliest = verify_sync(row["sync"], earliest, final, final_prices, witness, works)
    exact("override" in row, fault == "stock")
    exact("withdraw" in row, fault == "withdraw")
    if fault == "stock":
        final, earliest = edit(row["override"], earliest, last, regular, "stock", final)
    if fault == "withdraw":
        exact(sorted(row["withdraw"]), sorted(ARMS))
        for arm in ARMS:
            start, reply, stop = row["withdraw"][arm]
            exact(reply, s.answer("withdrawn", 2, {}))
            s.clock(earliest, start, stop)
            earliest = stop
    live, ready = carts(row["carts"], final, earliest, final["until"])
    return works, truth, live, ready


def grade(doc):
    header(doc)
    counts = {k: Counter() for k in ARMS}
    cases = {}
    ids, visible = set(), []
    gap = last = added = elapsed = 0
    for i, (row, case) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        name, _, _, _, fault = case
        works, truth, live, ready = publication(row, case, last, i >= 3)
        middle = row["middle"]
        added += len(middle)
        if middle:
            elapsed += max(q[2] for q in middle.values()) - min(
                q[0] for q in middle.values()
            )
        panels = row["screens"]
        exact(sorted(panels), sorted(ARMS))
        deadline = row["final"][1]["until"]
        fresh = min(v[1]["at"] for v in row["carts"].values()) + 1600
        first = min(r["first"][0] for r in panels.values())
        retry = max(r["retry"][0] for r in panels.values())
        cases[name] = {}
        for j, arm in enumerate(ARMS):
            panel = panels[arm]
            exact(panel["screen"], (i + j) % 4)
            cards = s.submissions(
                panel, works[arm], 2, live, fault, ready, fresh, deadline, ids
            )
            samples = panel["samples"]
            s.clock(ready, samples[0][0], samples[0][2], first)
            need(samples[-1][0] >= retry + 780)
            spans, interval, unknown = s.periods(
                samples, panel["first"][0], panel["retry"][0], live
            )
            gap = max(gap, interval)
            last = max(last, samples[-1][2])
            readings = [row[stage][arm] for stage in ("init", "sync")]
            result = Counter(
                candidates=len(works[arm]),
                notifications=len(panel["notify"]),
                cards=len(cards),
                frames=len(samples),
                unknown=unknown,
                requests=2,
                raw=sum(r["raw"] for r in readings),
                body=sum(min(r["raw"], r["gzip"]) for r in readings),
                middle_carts=len(middle) if arm.startswith("proof") else 0,
            )
            for k in SKUS:
                eligible = (
                    k in truth and fault == "none" and live[k] == truth[k]["total"]
                )
                result.update(
                    s.score(spans[k], deadline, eligible, k in cards, unknown)
                )
                visible.extend(v["ms"] for v in spans[k])
            counts[arm].update(result)
            cases[name][arm] = result
    return {
        "arms": counts,
        "cases": cases,
        "initial_carts": len(cases) * 2,
        "middle_carts": added,
        "final_carts": len(cases) * 2,
        "middle_parallel_ms": elapsed,
        "max_gap_ms": gap,
        "visible_ms": [min(visible), max(visible)] if visible else [],
        "notifications": len(ids),
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
