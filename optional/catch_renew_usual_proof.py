"""Replay a fixed budget for independent historical lookups. Store only histograms."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
from itertools import combinations, groupby

from tools import offerwatch_renew_usual_dates as guide

from . import catch_renew_usual_history as history

ROOT = history.ROOT
source = history.source
need = history.need
PLAN = ROOT / "research/catch-renew-usual-proof-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-usual-proof.json"
PIN = "a360665a77b1df24fc9dc03ae756b7106bf18e14574c218e9cdb55254325af5d"


def gather(out, board, lo, hi):
    series = defaultdict(dict)
    for day in range(lo, hi + 1):
        if day not in board or board[day][0] % 86400 >= 3600:
            continue
        for seller, offer in board[day][1].items():
            if isinstance(offer, tuple):
                series[(seller, *offer[2:])][day] = offer[0] + offer[1]
    for rows in series.values():
        at = next(iter(rows))
        cap, minimum = history.policies(rows[at])[0]
        for day, total in rows.items():
            if day < at + 7 or total > cap or rows.get(day - 1, 0) <= cap:
                continue
            prior = [rows.get(i) for i in range(day - 7, day)]
            if None in prior:
                continue
            target = total + minimum
            bits = sum(1 << i for i, price in enumerate(prior) if price >= target)
            if bits.bit_count() < 5:
                continue
            hint = guide.suggest(prior)
            need(hint & bits == hint)
            out[bits] += 1


def extract():
    hashes = sha256()
    result = {str(k): Counter() for k in source.WINDOWS}
    sectors = {
        str(k): [(date.fromisoformat(v) - source.DAY0).days for v in d]
        for k, d in source.WINDOWS.items()
    }

    def lines(f):
        for line in f:
            hashes.update(line)
            yield line.rstrip(b"\n").split(b"\t")

    with gzip.open(source.CACHE, "rb") as f:
        for key, g in groupby(lines(f), lambda r: (r[0], r[1])):
            if key[0] != b"#":
                k = key[0].decode()
                gather(result[k], source.parse(g), *sectors[k])
    need(hashes.hexdigest() == history.DAILY)
    return {k: {str(a): v for a, v in sorted(h.items())} for k, h in result.items()}


def fixed(hist, days):
    mask = 64 + sum(1 << i for i in days)
    return sum(n for v, n in hist.items() if (v & mask).bit_count() >= 5)


def score(hist, calibrate, limit):
    fitted = max(combinations(range(6), limit), key=lambda days: fixed(calibrate, days))
    result = {
        "fittedIndices": list(fitted),
        "fitted": fixed(hist, fitted),
        "recent": fixed(hist, range(6 - limit, 6)),
        "oldest": fixed(hist, range(limit)),
        "hint": 0,
        "hintReads": 0,
        "full": 0,
        "optimal": 0,
    }
    for bits, n in hist.items():
        values = [2 if bits & (1 << j) else 1 for j in range(7)]
        truth = bits.bit_count() >= 5
        need(truth)
        # Any five qualifying dates have the same stop count, including ties.
        saved = guide.verify(
            guide.suggest(values), values[-1], 2, values.__getitem__, limit
        )
        result["hint"] += n * saved["verified"]
        result["hintReads"] += n * len(saved["read"])
        result["full"] += n * (
            sorted(values[:-1], reverse=True)[:limit].count(2) + int(values[-1] == 2)
            >= 5
        )
        result["optimal"] += n * (limit >= 5 - int(bool(bits & 64)))
    need(result["hint"] == result["optimal"] == result["full"])
    return result


def safety():
    count = wrong = 0
    for bits in range(128):
        prices = [2 if bits & (1 << j) else 1 for j in range(7)]
        for hint in range(128):
            if hint.bit_count() != 5:
                continue
            for limit in (4, 5, 6):
                d = guide.verify(hint, prices[-1], 2, prices.__getitem__, limit)
                need(len(set(d["read"])) == len(d["read"]) <= limit)
                wrong += int(d["verified"] and bits.bit_count() < 5)
                count += 1
    need(not wrong)
    return {"trials": count, "unsupported": wrong}


def payload(raw):
    previous = history.OUT.read_bytes()
    need(sha256(previous).hexdigest() == history.PIN)
    base = json.loads(previous)["panels"]
    h = {k: {int(a): v for a, v in hist.items()} for k, hist in raw.items()}
    need(set(h) == set(base))
    for k, hist in h.items():
        ref = base[k]["policies"][history.POLICIES[0]]["counts"]
        need(
            all(
                0 < m < 128 and m.bit_count() >= 5 and type(v) is int and v > 0
                for m, v in hist.items()
            )
        )
        need(sum(hist.values()) == ref["qualified"])
        need(sum(n for m, n in hist.items() if not (m & 64)) == ref["previousMiss"])
    return {
        "source": history.credit(),
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "reference": history.PIN,
        "histogram": raw,
        "test": safety(),
        "budgets": {
            k: {str(n): score(hist, h["1"], n) for n in (4, 5, 6)}
            for k, hist in h.items()
        },
    }


def main():
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(payload(extract()), indent=2) + "\n")
        print(sha256(OUT.read_bytes()).hexdigest())
    data = OUT.read_bytes()
    if sys.argv[1:] != ["--write"]:
        need(sha256(data).hexdigest() == PIN)
    d = json.loads(data)
    need(payload(d["histogram"]) == d)
    if sys.argv[1:] == ["--daily"]:
        need(extract() == d["histogram"])
    print(d["budgets"])


if __name__ == "__main__":
    main()
