"""Check the two Woo histories and four sequential screen observations offline."""

import json
import re
from collections import Counter
from itertools import pairwise

from tools import lantern_latch_pulse as p

from . import lantern_latch_pulse_continuous_run as run
from . import lantern_latch_pulse_screen_trial as screen
from . import lantern_latch_pulse_time_trial as timed
from . import lantern_latch_pulse_woo_trial as woo
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-continuous.json"
PIN = "b7ddafcaf122815107e2c03f4a2d8028eb9f235c5b421d9535a3c4b99fd20ed8"
SKUS, SERIES = screen.SKUS, screen.SERIES
A, B = SKUS
ARMS = ("current", "recent", "peaks", "wide")
CAPS = dict.fromkeys(SKUS, 100000)
WIDE = CAPS | {A: 103000}
TICKS = 43
LIMIT = 32
TOTALS = tuple(
    [
        102000 if t == 2 else 99000 if t % 2 else 98000,
        102000 if t <= 41 else 98000,
    ]
    for t in range(1, TICKS + 1)
)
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
        [
            "after",
            "approved_until",
            "before",
            "enroll",
            "evidence",
            "follow",
            "rows",
            "screens",
            "sources",
            "template",
            "window",
        ],
    )
    exact(doc["sources"], run.sources())
    exact(run.ARMS, ARMS)
    exact(run.SKUS, SKUS)
    exact(run.SERIES, SERIES)
    exact(run.CAPS, CAPS)
    exact(run.PANELS, screen.run.PANELS)
    exact(run.TICKS, TICKS)
    exact(run.TOTALS, TOTALS)
    exact(run.live.LIMIT, LIMIT)
    exact(p.WINDOW, LIMIT)
    before = doc["before"]
    exact(sorted(before), ["orders", "sessions"])
    exact(before["orders"], 0)
    clock(before["sessions"])
    exact(doc["after"], before)
    clock(doc["approved_until"])
    template = doc["template"]
    exact(sorted(template.values()), sorted([*screen.run.PANELS, "blank"]))
    need(all(re.fullmatch("[0-9a-f]{64}", k) for k in template))
    for key in ("enroll", "follow", "screens"):
        exact(sorted(doc[key]), sorted(ARMS))
    exact(len(doc["rows"]), TICKS)


def summarize(prices, method, k=LIMIT):
    """Enumerate runs and strict suffix maxima independently from the store."""
    need(prices and k > 0 and method in ("recent", "peaks"))
    if method == "recent":
        pairs = [
            [price, i]
            for i, price in enumerate(prices, 1)
            if i == len(prices) or prices[i] != price
        ]
        return [pairs[-k - 1][1] if len(pairs) > k else 0, pairs[-k:]]
    # A pair discarded by an earlier overflow cannot reappear on a later rise.
    cut = 0
    for end in range(1, len(prices) + 1):
        maxima = [
            [prices[t - 1], t]
            for t in range(1, end + 1)
            if prices[t - 1] > max(prices[t:end], default=0)
        ]
        if len(maxima) > k:
            cut = max(cut, maxima[-k - 1][1])
    return [cut, [pair for pair in maxima if pair[1] > cut]]


def truth(boards, caps):
    """Scan actual crossings since enrollment. A later exit cancels earlier work."""
    result = {}
    for t, (previous, current) in enumerate(pairwise(boards), 2):
        for sku, cap in caps.items():
            if current[sku] > cap:
                result.pop(sku, None)
            elif previous[sku] > cap:
                result[sku] = {
                    "origin": t,
                    "total": boards[-1][sku],
                    "through": len(boards),
                }
    return result


def answer(arm, boards, evidence):
    seq = len(boards)
    status = "enrolled" if seq == 1 else "updated"
    if arm == "current":
        return screen.answer(status, seq, screen.pending(boards, current=True))
    caps = WIDE if arm == "wide" else CAPS
    state = evidence["peaks" if arm == "wide" else arm]
    pending, unknown = {}, []
    for sku, cap in caps.items():
        cut, pairs = state[sku]
        last = boards[-1][sku]
        if last > cap:
            continue
        over = [t for amount, t in pairs if amount > cap]
        # The device remembers its own first price, even if the seller just
        # discarded that one boundary observation.
        if cut == 1 and boards[0][sku] > cap:
            over.append(1)
        if over:
            pending[sku] = {"origin": max(over) + 1, "through": seq, "total": last}
        elif cut > 1:
            unknown.append(sku)
    return screen.answer(status, seq, pending) | {"unknown": unknown}


def check_agents(records, boards, earliest, reported=None):
    evidence = {
        method: {
            sku: summarize([board[sku] for board in boards], method) for sku in SKUS
        }
        for method in ("recent", "peaks")
    }
    if len(boards) > 1:
        exact(reported, evidence)
    for arm in ARMS:
        start, reply, stop = records[arm]
        clock(earliest, start, stop)
        exact(reply, answer(arm, boards, evidence))
        earliest = stop
    return earliest


def observations(doc):
    approval = doc["approved_until"] * 1000
    previous = 0
    times, boards, exports, overlap = [], [], [], []
    for seq, row in enumerate(doc["rows"], 1):
        exact(sorted(row), ["capture", "edit", "export", "normal"])
        start, data, stop = row["edit"]
        until = data["until"]
        clock(previous, start, data["at"], stop, until)
        need(until % 1000 == 0 and start - 999 <= until - 30000 <= data["at"])
        exact(data, {"at": data["at"], "until": until, "totals": TOTALS[seq - 1]})
        at, ids, terms = woo.export(row["export"], stop, data, approval)
        # This seller leaves the Woo "from" field unset. The exporter uses
        # the observation itself as the first known instant of the offer.
        rows = p.importer.records(row["export"][1])
        next(rows)
        for fields in rows:
            exact(fields[4].split("/")[0], fields[7])
        if seq == 1:
            products = ids
            need(stop - 999 <= approval - 600000 <= row["export"][0])
        else:
            exact(ids, products)
            need(at >= times[-1] + 1000)
            # Renewing a date after it elapsed could hide an interrupted sale.
            prior_end = doc["rows"][seq - 2]["edit"][1]["until"]
            need(stop < prior_end <= until)
            overlap.append(prior_end - stop)
        times.append(at)
        exports.append(row["export"][2] - row["export"][0])
        board = {sku: unit + fee for sku, (unit, fee, _) in terms.items()}
        need(not boards or board != boards[-1])
        boards.append(board)
        previous = row["export"][2]
        for name in ("capture", "normal"):
            start, reply, stop = row[name]
            clock(previous, start, stop)
            exact(
                reply,
                {
                    "status": "created" if seq == 1 else "changed",
                    "through": seq,
                    "observed": at,
                },
            )
            previous = stop
        if seq == 1:
            previous = check_agents(doc["enroll"], boards, previous)
    exact(doc["window"], woo.normal_window(boards, times))
    previous = check_agents(doc["follow"], boards, previous, doc["evidence"])
    observed = {
        "observations": len(boards),
        "edits": len(boards),
        "revisions": len(boards),
        "retained": doc["window"]["retained"],
        "refused": doc["window"]["refused"],
        "elapsed_ms": times[-1] - times[0],
        "min_overlap_ms": min(overlap),
        "export_span_ms": doc["rows"][-1]["export"][2] - doc["rows"][0]["export"][0],
        "export_ms": [min(exports), max(exports)],
        "pairs": {
            method: sum(len(pairs) for _, pairs in summary.values())
            for method, summary in doc["evidence"].items()
        },
    }
    return observed, boards, previous, times[-1], until


def display(record, earliest, at, follow, expected, live, until, ids):
    """Compare each rendered SKU to full history even when the arm lost evidence."""
    exact(sorted(record), ["carts", "first", "notify", "retry", "samples"])
    first, retry = record["first"], record["retry"]
    clock(earliest, first[0], first[2], retry[0], retry[2])
    need(first[2] + 100 <= retry[0] and retry[2] - at <= 90000)
    pending = follow["pending"]
    carts = record["carts"]
    exact(sorted(carts), sorted(pending))
    need(max(r[0] for r in carts.values()) <= min(r[2] for r in carts.values()))
    ends = dict.fromkeys(SKUS, until)
    shop = {"until": ends, "items": {k: [live[k] - 4000, 4000, True] for k in SKUS}}
    for k, receipt in carts.items():
        q = timed.cart(receipt, k, shop, first[0])
        clock(receipt[2], first[2])
        need(first[2] < q["at"] + 1600 and first[2] + 700 < until)
    cards = [[k, w["total"], w["origin"]] for k, w in sorted(pending.items())]
    exact(first[1], {"through": TICKS, "status": "accepted", "cards": cards})
    exact(retry[1], {"through": TICKS, "status": "replayed", "cards": []})
    sent = timed.receipt(record | {"screen": 0}, cards, ends, ids, earliest)
    samples = record["samples"]
    need(samples)
    clock(earliest, samples[0][0], samples[0][2], first[0])
    need(samples[-1][2] < until)
    spans, gap, unknown = screen.periods(samples, first[0], retry[0], live)
    counts = Counter()
    visible = []
    for k in SKUS:
        result = screen.score(spans[k], until, k in expected, k in sent, unknown)
        origin = k in expected and sent.get(k) == expected[k]["origin"]
        counts.update(result)
        counts.update(
            origin_exact=int(origin), single_origin=int(origin and result["single"])
        )
        visible.extend(s["ms"] for s in spans[k])
    return {
        "unknown": len(follow.get("unknown", [])),
        "carts": len(carts),
        "notifications": len(record["notify"]),
        "frames": len(samples),
        "gap_ms": gap,
        "visible_ms": [min(visible), max(visible)] if visible else [],
        "unknown_frames": unknown,
        **counts,
    }


def grade(doc):
    header(doc)
    stats, boards, earliest, at, until = observations(doc)
    arms, ids = {}, set()
    for arm in ARMS:
        expected = truth(boards, WIDE if arm == "wide" else CAPS)
        record = doc["screens"][arm]
        arms[arm] = display(
            record,
            earliest,
            at,
            doc["follow"][arm][1],
            expected,
            boards[-1],
            until,
            ids,
        )
        earliest = record["samples"][-1][2]
    return stats | {"arms": arms, "notifications": len(ids)}


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
