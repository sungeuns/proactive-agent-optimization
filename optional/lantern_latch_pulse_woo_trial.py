"""Check real WooCommerce exports, the two history policies and one virtual screen."""

import json
import re
from collections import Counter

from tools import lantern_latch_pulse as p

from . import lantern_latch_pulse_screen_trial as screen
from . import lantern_latch_pulse_time_trial as timed
from . import lantern_latch_pulse_woo_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-woo.json"
PIN = "d44f6fe231a718599b611a1dafb58a984345c709b7b1b72a2efb800d1056c5c5"
SKUS, SERIES = screen.SKUS, screen.SERIES
clock = screen.clock
LOW, HIGH = [99000, 98000], [102000, 102000]
SCHEDULE = (LOW, HIGH, LOW)
COUNT = 40
COLUMNS = [
    "id",
    "mpn",
    "price",
    "sale_price",
    "sale_price_effective_date",
    "shipping",
    "availability",
    "observed_at",
]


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
            "follow",
            "rows",
            "screen",
            "sources",
            "template",
            "window",
        ],
    )
    exact(doc["sources"], run.sources())
    exact(run.TOTALS, SCHEDULE)
    exact(run.TICKS, COUNT)
    exact(run.SERIES, SERIES)
    exact(run.SKUS, SKUS)
    exact(run.CAPS, dict.fromkeys(SKUS, screen.CAP))
    exact(run.PANELS, screen.run.PANELS)
    exact(p.WINDOW, 32)
    before = doc["before"]
    exact(sorted(before), ["orders", "sessions"])
    exact(before["orders"], 0)
    clock(before["sessions"])
    exact(doc["after"], before)
    clock(doc["approved_until"])
    template = doc["template"]
    exact(sorted(template.values()), sorted([*screen.run.PANELS, "blank"]))
    need(all(re.fullmatch("[0-9a-f]{64}", k) for k in template))
    exact(len(doc["rows"]), COUNT)


def edit(record, previous, number):
    start, data, stop = record
    until = data["until"]
    clock(previous, start, data["at"], stop, until)
    base = until - (180000 if number == 3 else 30000)
    need(until % 1000 == 0 and start - 999 <= base <= data["at"])
    exact(data, {"at": data["at"], "until": until, "totals": SCHEDULE[number - 1]})
    return data


def export(record, previous, data, approval):
    """Recover delivery fees, sale bounds, product IDs and observation time."""
    start, text, stop = record
    clock(previous, start, stop)
    raw = text.encode("ascii")
    catalog = p.importer.read(raw)
    at = catalog["at"]
    need(start - 999 <= at <= stop < min(approval, data["until"]))
    rows = p.importer.records(text)
    exact(next(rows), COLUMNS)
    ids = []
    terms = {}
    for fields, sku, total in zip(rows, SKUS, data["totals"], strict=True):
        item = dict(zip(COLUMNS, fields, strict=True))
        need(re.fullmatch(r"WC-[1-9][0-9]*", item["mpn"]))
        ids.append(item["mpn"])
        unit = total - 4000
        exact(
            item,
            {
                "id": sku,
                "mpn": item["mpn"],
                "price": "120000 KRW",
                "sale_price": f"{unit} KRW",
                "sale_price_effective_date": item["sale_price_effective_date"],
                "shipping": "KR:::4000 KRW",
                "availability": "in_stock",
                "observed_at": item["observed_at"],
            },
        )
        begin, end = map(
            p.importer.timestamp, item["sale_price_effective_date"].split("/")
        )
        need(begin <= at < end == data["until"])
        exact(p.importer.timestamp(item["observed_at"]), at)
        exact(catalog["items"][sku][:2], [unit, 4000])
        terms[sku] = [unit, 4000, end]
    need(len(set(ids)) == len(SKUS))
    return at, ids, terms


def normal_window(boards, times):
    """Derive the ordinary per-observation retention bound, including empty edits."""
    need(len(boards) > 1)
    clock(*times)
    log = []
    prior = None
    for number, (board, at) in enumerate(zip(boards, times, strict=True), 1):
        head = p.checkpoint(SERIES, number, at, board)
        if number > 1:
            old = boards[number - 2]
            changes = [[k, old[k], board[k]] for k in SKUS if old[k] != board[k]]
            log.append([prior, [number, at, changes, head[2]]])
        prior = head
    tail = log[-p.WINDOW :]
    state = {"series": SERIES, "log": tail, "head": head}
    after = number - len(tail)
    history = p.public(state, after)
    exact(len(history["steps"]), len(tail))
    exact(
        history["base"],
        p.checkpoint(SERIES, after, times[after - 1], boards[after - 1]),
    )
    try:
        p.public(state, 1)
    except ValueError:
        refused = True
    else:
        refused = False
    exact(refused, number - 1 > p.WINDOW)
    return {"after": 1, "through": number, "retained": len(tail), "refused": refused}


def observations(doc):
    """Count genuine price/fee/deadline revisions separately from observation ticks."""
    previous = 0
    times, boards, revisions = [], [], []
    exports = []
    prior = None
    approval = doc["approved_until"] * 1000
    for i, row in enumerate(doc["rows"], 1):
        keys = ["capture", "export", "normal"]
        if i <= len(SCHEDULE):
            keys.append("edit")
            data = edit(row["edit"], previous, i)
            previous = row["edit"][2]
        exact(sorted(row), sorted(keys))
        at, ids, terms = export(row["export"], previous, data, approval)
        if i == 1:
            products = ids
            # The anonymous CLI export is granted ten minutes after seeding.
            need(previous - 999 <= approval - 600000 <= row["export"][0])
        else:
            exact(ids, products)
            need(at >= times[-1] + 1000)
        times.append(at)
        exports.append(row["export"][2] - row["export"][0])
        board = {k: unit + fee for k, (unit, fee, _) in terms.items()}
        boards.append(board)
        if not revisions or prior != terms:
            revisions.append(board)
            status = "created" if i == 1 else "changed"
        else:
            status = "observed"
        prior = terms
        start, value, stop = row["capture"]
        clock(row["export"][2], start, stop)
        exact(value, {"status": status, "through": len(revisions), "observed": at})
        begin, seq, finish = row["normal"]
        clock(stop, begin, finish)
        exact(seq, i)
        previous = finish
        if i == 1:
            begin, reply, finish = doc["enroll"]
            clock(previous, begin, finish)
            exact(reply, screen.answer("enrolled", 1, {}))
            previous = finish
    exact(len(revisions), 3)
    exact(doc["window"], normal_window(boards, times))
    current = screen.pending(boards, current=True)
    tail = boards[-(p.WINDOW + 1) :]
    exact(tail[0], boards[0])
    suffix = screen.pending(tail)
    full = screen.pending(boards)
    pending = screen.pending(revisions)
    need(not current and not suffix)
    exact(sorted(full), list(SKUS))
    exact(pending, {k: w | {"through": len(revisions)} for k, w in full.items()})
    begin, reply, finish = doc["follow"]
    clock(previous, begin, finish)
    exact(reply, screen.answer("updated", len(revisions), pending))
    stats = {
        "observations": len(boards),
        "edits": len(SCHEDULE),
        "revisions": len(revisions),
        "heartbeats": len(boards) - len(revisions),
        "retained": p.WINDOW,
        "current": len(current),
        "tail": len(suffix),
        "full": len(full),
        "recovered": len(pending),
        "elapsed_ms": times[-1] - times[0],
        "export_span_ms": doc["rows"][-1]["export"][2] - doc["rows"][0]["export"][0],
        "export_ms": [min(exports), max(exports)],
    }
    return stats, finish, times[-1], pending, boards[-1], data["until"]


def display(record, earliest, at, pending, live, until):
    """A callback only proves that the renderer accepted the request."""
    exact(sorted(record), ["carts", "first", "notify", "retry", "samples"])
    first, retry = record["first"], record["retry"]
    clock(earliest, first[0], first[2], retry[0], retry[2])
    need(first[2] + 100 <= retry[0] and retry[2] - at <= 90000)
    carts = record["carts"]
    exact(sorted(carts), list(SKUS))
    need(max(r[0] for r in carts.values()) <= min(r[2] for r in carts.values()))
    ends = dict.fromkeys(SKUS, until)
    shop = {"until": ends, "items": {k: [live[k] - 4000, 4000, True] for k in SKUS}}
    for k, receipt in carts.items():
        q = timed.cart(receipt, k, shop, first[0])
        clock(receipt[2], first[2])
        need(first[2] < q["at"] + 1600 and first[2] + 700 < until)
    cards = [[k, pending[k]["total"], pending[k]["origin"]] for k in SKUS]
    exact(first[1], {"through": 3, "status": "accepted", "cards": cards})
    exact(retry[1], {"through": 3, "status": "replayed", "cards": []})
    sent = timed.receipt(record | {"screen": 0}, cards, ends, set(), earliest)
    samples = record["samples"]
    need(samples)
    clock(earliest, samples[0][0], samples[0][2], first[0])
    need(samples[-1][2] < until)
    spans, gap, unknown = screen.periods(samples, first[0], retry[0], live)
    tally = Counter()
    visible = []
    for sku in SKUS:
        tally.update(screen.score(spans[sku], ends[sku], True, sku in sent, unknown))
        visible.extend(s["ms"] for s in spans[sku])
    return {
        "carts": len(carts),
        "notifications": len(record["notify"]),
        "frames": len(samples),
        "gap_ms": gap,
        "visible_ms": [min(visible), max(visible)] if visible else [],
        "unknown_frames": unknown,
        **tally,
    }


def grade(doc):
    header(doc)
    stats, *inputs = observations(doc)
    return stats | display(doc["screen"], *inputs)


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
