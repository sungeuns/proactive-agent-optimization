"""Reconstruct inventory panels locally. Only export group counts and price-free totals."""

import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_stockbell_data as data

ROOT = data.ROOT
PLAN = ROOT / "research/catch-renew-firststock-history-plan.ko.md"
GAPS = (2, 4, 8, 16)
SIZES = (1, 10, 100, 1000)
REASONS = ("none", "discount", "return", "both")
BLOCK = ("open", "out", "unknown", "mixed")
DETAILS = (
    "unknownSpan",
    "soldHigh",
    "unknownHigh",
    "eitherHigh",
    "assumedReturn",
    "delayedDiscount",
    "delayedReturn",
    "earlierPriceHigher",
)
COUNTERS = (
    "products",
    "panels",
    "slots",
    "ready",
    "out",
    "unknown",
    "missing",
    "again",
    "availableEdits",
    "removals",
    "initialUnavailable",
    "otherTransitions",
    "priceUnchangedOnReturn",
    "explicitOffPrice",
)
need = data.check


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def sources():
    return {
        "baseline": data.PIN,
        "plan": sha(PLAN),
        "reader": sha(Path(data.__file__)),
        "compute": sha(Path(__file__)),
        "inputs": data.digest(data.encode(data.files())),
    }


def code(status, price):
    if status == data.ON and price > 0:
        return price
    return -1 if status == data.OFF else 0


def vector():
    return [0] * 4


def metrics():
    return {
        "observed": vector(),
        "complete": vector(),
        "same": vector(),
        "latestOnly": vector(),
        "detail": {name: vector() for name in DETAILS},
        "pages": {str(size): {k: vector() for k in BLOCK} for size in SIZES},
        "spans": {},
        "overLimit": 0,
    }


def classify(seq, raw, events, start, stop, masks, index, rec, elapsed):
    """A qualifying observation is at/below the price seen at enrollment."""
    price = seq[start]
    if price <= 0 or seq[stop] <= 0:
        return
    if seq[stop] > price:
        rec["overLimit"] += 1
        return
    inside = seq[start + 1 : stop]
    high = max(inside) > price
    absent = -1 in inside
    unknown = 0 in inside
    truth = int(high) + 2 * int(absent)
    rec["observed"][truth] += 1
    rec["complete"][truth] += not unknown
    rec["same"][truth] += seq[stop] == price
    last = seq[stop - 1]
    rec["latestOnly"][int(last > price) + 2 * int(last == -1)] += 1
    spans = rec["spans"]
    spans[elapsed] = spans.get(elapsed, 0) + 1
    detail = rec["detail"]
    detail["unknownSpan"][truth] += unknown
    detail["assumedReturn"][truth] += unknown and not absent
    detail["delayedReturn"][truth] += absent and last != -1
    detail["delayedDiscount"][truth] += high and last <= price
    detail["earlierPriceHigher"][truth] += seq[stop] < price
    if not high and (absent or unknown):
        sold = unsure = False
        for j in range(start + 1, stop):
            if raw[j][1] > price:
                if seq[j] < 0:
                    sold = True
                elif seq[j] == 0:
                    unsure = True
        detail["soldHigh"][truth] += sold
        detail["unknownHigh"][truth] += unsure
        detail["eitherHigh"][truth] += sold or unsure
    # Independently reconstruct witnesses by reading only changes after the anchor.
    reason = 0
    for position, value in events:
        if start < position < stop:
            if value == -1:
                reason |= 2
            if value > price:
                reason |= 1
    need(reason == truth)
    for k, width, blocks in masks:
        rec["pages"][k][BLOCK[blocks[index // width]]][truth] += 1


def analyze(tables, days):
    need(days == sorted(set(days)) and len(days) == len(tables))
    a = dict.fromkeys(COUNTERS, 0)
    a["panels"] = len(days)
    roster = {}
    original = []
    values = []
    events = []
    sizes = {str(k): {"pages": vector(), "ready": vector()} for k in SIZES}
    outcomes = {str(v): metrics() for v in GAPS}
    for step, table in enumerate(tables):
        new = sorted(
            table.keys() - roster.keys(), key=lambda x: sha256(data.encode(x)).digest()
        )
        for key in new:
            roster[key] = len(roster)
            original.append([data.ABSENT] * step)
            values.append([0] * step)
            events.append([])
        panel = []
        for key, i in roster.items():
            observation = table.get(key, data.ABSENT)
            original[i].append(observation)
            v = code(*observation)
            panel.append(v)
            seq, edits = values[i], events[i]
            a["slots"] += 1
            a["missing"] += observation[0] == data.GAP
            a["ready"] += v > 0
            a["out"] += v < 0
            a["unknown"] += v == 0
            a["explicitOffPrice"] += v < 0 and observation[1] > 0
            if not edits or seq[-1] != v:
                if v > 0:
                    a["availableEdits"] += 1
                    if edits and seq[-1] < 0:
                        a["again"] += 1
                        a["priceUnchangedOnReturn"] += original[i][-2][1] == v
                elif not edits:
                    a["initialUnavailable"] += 1
                elif seq[-1] > 0:
                    a["removals"] += 1
                else:
                    a["otherTransitions"] += 1
                edits.append((step, v))
            seq.append(v)
        masks = []
        for size in SIZES:
            k = str(size)
            book = sizes[k]
            blocks = []
            for start in range(0, len(panel), size):
                part = panel[start : start + size]
                block = int(-1 in part) + 2 * int(0 in part)
                blocks.append(block)
                book["pages"][block] += 1
                book["ready"][block] += len(part) - part.count(0) - part.count(-1)
            masks.append((k, size, blocks))
        for gap in GAPS:
            if step < gap:
                continue
            elapsed = str(days[step] - days[step - gap])
            rec = outcomes[str(gap)]
            for i, v in enumerate(panel):
                if v > 0:
                    classify(
                        values[i],
                        original[i],
                        events[i],
                        step - gap,
                        step,
                        masks,
                        i,
                        rec,
                        elapsed,
                    )
    a["products"] = len(roster)
    need(
        sum(map(len, events))
        == a["availableEdits"]
        + a["removals"]
        + a["initialUnavailable"]
        + a["otherTransitions"]
    )
    return {"counts": a, "sizes": sizes, "gaps": outcomes}


def study(name, manifests, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(v["day"]).toordinal() for v in manifests]
    tables = {s: [] for s in stores}
    count = 0
    for meta in manifests:
        grouped, n = data.panel(root, meta, wool, stores, audits)
        count += n
        for s in stores:
            tables[s].append(grouped[s])
    return {
        "lines": count,
        "stores": {
            str(s): {"input": audits[s], **analyze(tables.pop(s), days)} for s in stores
        },
    }


def capture(root):
    files = data.files()
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        jobs = {m: pool.submit(study, m, v, root) for m, v in files.items()}
        return {
            "sources": sources(),
            "markets": {key: job.result() for key, job in jobs.items()},
        }


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), sort_keys=True, indent=2))
