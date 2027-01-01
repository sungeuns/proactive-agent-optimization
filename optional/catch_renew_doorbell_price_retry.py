"""Replay public price bounds for reissued hints with and without transport receipts."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from . import catch_renew_doorbell_price as lab

data = lab.source
PLAN = data.ROOT / "research/catch-renew-doorbell-price-retry-plan.ko.md"
RESULT = data.ROOT / "results/measured/catch-renew-doorbell-price-retry.json"
PLAN_PIN = "5d8b813fce8f5c7cd0f40261d959e838e1bcff43e5af695718ccde6d37e101eb"
PIN = "eb0d10f50c390a412da241de462e91cf2a04e35f409776caa69f00e89f2af6ba"
MODES = ("four", "fresh_ack", "gate", "gate_full", "once", "third", "gate_ack")
FIELDS = ("hit", "plus_pair", "minus_pair", "sent", "bytes", "delivered", "duplicates")


def bound(high, low, now):
    if not 0 < now < high:
        return None
    return max(low, now)


def messages(w, key, dates):
    out = []
    high = w.before
    for i, low, _ in w.changes:
        if low < high:
            fields = (*key, dates[w.prefix + i], high)
            n = lab.wire(*fields, low)
            series = []
            for day in range(i, min(i + 4, w.end)):
                now = w.prices[day]
                minimum = bound(high, low, now)
                pair = lab.wire(*fields, minimum) if minimum is not None else 0
                full = lab.wire(*fields, low, max(now, 0)) if day != i else n
                series.append((day, minimum, pair, full))
            out.append((high, low, n, series))
        high = low
    lab.need(len(out) == len(w.drops))
    return out


def replay(w, records, route, lag, mode):
    dates = list(range(6, w.end, 7))
    sent = size = delivered = duplicates = 0
    for high, low, n, series in records:
        got = attempted = False
        for j, (day, minimum, pair, full) in enumerate(series):
            if mode == "four":
                length = n
                threshold = low
            elif mode == "fresh_ack":
                length = full
                threshold = minimum
            else:
                if not pair or (mode == "third" and j in (1, 2)):
                    continue
                if mode == "once" and j > 0:
                    if attempted:
                        break
                    attempted = True
                length = full if mode == "gate_full" else pair
                threshold = minimum
            sent += 1
            size += length
            arrived = day + lag
            if not route[day] or arrived >= w.end:
                continue
            if got:
                duplicates += 1
                continue
            delivered += 1
            got = True
            if threshold is not None and threshold <= w.budget < high:
                index = arrived // 7
                dates[index] = min(dates[index], arrived)
            if mode in ("fresh_ack", "gate_ack"):
                break
    return lab.score(w, dates)[0], sent, size, delivered, duplicates


def build(cache, month, ref):
    panel, meta = data.read(cache, month)
    lab.need(meta == ref["meta"])
    dates = [
        int((date(2024, month, 1) + timedelta(days=i)).strftime("%Y%m%d"))
        for i in range(meta["days"])
    ]
    out = {tag: {mode: [0] * len(FIELDS) for mode in MODES} for tag in lab.SCENARIOS}
    for key, prices in panel.items():
        w = lab.prepare(key, prices, dates)
        if w is None or not w.drops:
            continue
        records = messages(w, key, dates)
        offset = 131 * key[0] + key[1] + w.prefix
        for tag, (lost, period, rotate, lag) in lab.SCENARIOS.items():
            route = [(offset + i + rotate) % period >= lost for i in range(w.end)]
            paid = list(range(6, w.end, 7))
            for i, _, cross, *_ in w.drops:
                arrival = i + lag
                if cross and route[i] and arrival < w.end:
                    ix = arrival // 7
                    paid[ix] = min(paid[ix], arrival)
            base = lab.score(w, paid)[0]
            for mode in MODES:
                hit, sent, size, delivered, dupes = replay(w, records, route, lag, mode)
                row = out[tag][mode]
                row[0] += hit.bit_count()
                row[1] += (hit & ~base).bit_count()
                row[2] += (base & ~hit).bit_count()
                row[3] += sent
                row[4] += size
                row[5] += delivered
                row[6] += dupes
    return {
        tag: {m: dict(zip(FIELDS, v, strict=True)) for m, v in t.items()}
        for tag, t in out.items()
    }


def collect(cache):
    ref = json.loads(lab.RESULT.read_bytes())
    return {
        "plan": data.digest(PLAN),
        "baseline": data.digest(lab.RESULT),
        "q2": build(cache, 4, ref["q2"]),
        "q3": build(cache, 7, ref["q3"]),
    }


def verify(d):
    lab.need(d["plan"] == data.digest(PLAN) == PLAN_PIN)
    lab.need(d["baseline"] == data.digest(lab.RESULT) == lab.PIN)
    ref = json.loads(lab.RESULT.read_bytes())
    for q in ("q2", "q3"):
        lab.need(set(d[q]) == set(lab.SCENARIOS))
        for tag, table in d[q].items():
            base = ref[q]["results"][tag]
            lab.need(set(table) == set(MODES))
            for mode, row in table.items():
                lab.need(
                    set(row) == set(FIELDS)
                    and all(type(v) is int and v >= 0 for v in row.values())
                )
                lab.need(
                    row["hit"]
                    == base["pair"]["hit"] + row["plus_pair"] - row["minus_pair"]
                )
                lab.need(
                    row["delivered"] + row["duplicates"] <= row["sent"] <= row["bytes"]
                )
                if mode == "four":
                    for k, v in row.items():
                        equivalent = {
                            "sent": "attempted",
                            "delivered": "read",
                            "duplicates": "duplicate",
                        }.get(k, k)
                        lab.need(base[mode][equivalent] == v)
                if mode == "fresh_ack":
                    lab.need(row["hit"] == base["fresh"]["hit"])
                if mode in ("fresh_ack", "gate_ack"):
                    lab.need(row["duplicates"] == 0)
                if mode in ("gate_ack", "gate_full"):
                    for k in ("hit", "plus_pair", "minus_pair", "delivered"):
                        lab.need(table["gate"][k] == row[k])
            lab.need(table["gate"]["bytes"] <= table["gate_full"]["bytes"])
            lab.need(table["gate_ack"]["bytes"] <= table["gate"]["bytes"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=data.CACHE)
    p.add_argument("--replay", action="store_true")
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    if args.write:
        d = collect(args.cache)
        verify(d)
        RESULT.write_text(json.dumps(d, sort_keys=True, indent=2) + "\n")
        print(data.digest(RESULT))
        return
    lab.need(data.digest(RESULT) == PIN)
    d = json.loads(RESULT.read_bytes())
    verify(d)
    if args.replay:
        lab.need(d == collect(args.cache))
    print("Doorbell reissue bounds verified")


if __name__ == "__main__":
    main()
