"""Offline payload experiment for a shared, versioned promotion calendar."""

import argparse
import hashlib
import json
import zlib
from collections import Counter
from datetime import date
from itertools import pairwise
from pathlib import Path

from . import shift_history as shift

PLAN = shift.PLAN.with_name("mend-cost-plan.ko.md")
OUT = shift.OUT.with_name("mend-cost.json")
PIN = "4cdeaf2205e741af3a809a3b75666ac08f722a21c55cb56e542b62282ddbfecb"


def check(ok):
    if not ok:
        raise ValueError("inconsistent calendar or cost report")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def gzip_size(raw):
    stream = zlib.compressobj(level=6, wbits=31)
    return len(stream.compress(raw)) + len(stream.flush())


class Prices(dict):
    """Keep the published item/price blocks intact, including absent prices."""

    def add(self, row):
        # shift.read invokes this hook before rejecting branch mismatches.
        # Match the exact accepted terms to avoid overwriting a valid item
        # block with an invalid row that happens to have the same ID.
        fields = row.copy()
        suffix = "datetime" if "promotionstartdatetime" in fields else "date"
        for end in ("start", "end"):
            del fields[f"promotion{end}{suffix}"]
        for part in ("time", "date"):
            fields.pop("promotionupdate" + part, None)
        terms = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).digest()
        self[terms] = row.get("groups", row.get("promotionitems", ""))


def frame(base, previous, current, full):
    # A complete vector and its updates both reuse the sorted price rows.
    rows = (
        list(current.values())
        if full
        else [
            [i, *pair]
            for i, (k, pair) in enumerate(current.items())
            if previous.get(k) != pair
        ]
    )
    return pack(
        [
            digest(base),
            digest(pack(list(current.values()))),
            "full" if full else "patch",
            rows,
        ]
    )


def restore(base, keys, previous, payload):
    # Trusted edition of the base price file is known independently.
    body = json.loads(payload)
    check(type(body) is list and len(body) == 4)
    bound, target, mode, rows = body
    check(bound == digest(base) and mode in ("full", "patch") and type(rows) is list)
    check(keys == sorted(set(keys)))
    if mode == "full":
        check(len(rows) == len(keys))
        vector = rows
    else:
        vector = [previous.get(k) for k in keys]
        last = -1
        for row in rows:
            check(type(row) is list and len(row) == 3)
            i = row[0]
            check(type(i) is int and last < i < len(keys))
            last = i
            vector[i] = row[1:]
    for row in vector:
        check(type(row) is list and len(row) == 2 and all(type(x) is int for x in row))
        check(1 <= row[0] < row[1] <= date.max.toordinal())
    check(digest(pack(vector)) == target)
    return dict(zip(keys, vector, strict=True))


def measure(day, offers, prices, history):
    previous = history[-1] if history else {}
    keys = sorted(offers)
    current = {
        k: [offers[k].start.toordinal(), offers[k].end.toordinal()] for k in keys
    }
    base = pack([str(day), [[*k, offers[k].terms.hex(), prices[k]] for k in keys]])
    check(len({k[0] for k in keys}) == 1)
    result = {
        "date": str(day),
        "rows": len(keys),
        "price": [len(base), gzip_size(base)],
    }
    # Reuse compression work for the common prefix. Each stream is a full gzip.
    prefix = zlib.compressobj(level=6, wbits=31)
    common = b"[" + base + b","
    written = len(prefix.compress(common))
    # Exploratory control after seeing the initial gzip overhead.
    reset = prefix.copy()
    split = written + len(reset.flush(zlib.Z_FULL_FLUSH))
    for kind in ("full", "patch"):
        payload = frame(base, previous, current, kind == "full")
        check(restore(base, keys, previous, payload) == current)
        result[kind] = [len(payload), gzip_size(payload)]
        stream = prefix.copy()
        result["in_" + kind] = [
            len(common) + len(payload) + 1,
            written + len(stream.compress(payload + b"]")) + len(stream.flush()),
        ]
        stream = reset.copy()
        result["reset_" + kind] = [
            len(common) + len(payload) + 1,
            split + len(stream.compress(payload + b"]")) + len(stream.flush()),
        ]
    # Offer the same sparse representation to less frequent readers, relative
    # to the last edition they actually read. At most three public variants.
    result["lag_gzip"] = []
    for prior in reversed(history[-3:]):
        payload = frame(base, prior, current, False)
        check(restore(base, keys, prior, payload) == current)
        result["lag_gzip"].append(min(gzip_size(payload), result["full"][1]))
    return result, current


def windows(series):
    """Last contiguous observation of a strict edit before either deadline."""
    result = [Counter() for _ in series]
    for i, (day, offers) in enumerate(series):
        if not i:
            continue
        before = series[i - 1][1]
        for k, v in offers.items():
            old = before.get(k)
            if not old or old.terms != v.terms or old.end == v.end:
                continue
            deadline = min(old.end, v.end)
            if not old.start == v.start <= day < deadline:
                continue
            j = i
            for later, rows in series[i + 1 :]:
                if later >= deadline or rows.get(k) != v:
                    break
                j += 1
            result[i][str(j)] += 1
    return [dict(x) for x in result]


def analyze(records):
    n = len(records)
    edits = [
        (i, int(last), count)
        for i, r in enumerate(records)
        for last, count in r["until"].items()
    ]
    check(all(0 < i <= last < n and count > 0 for i, last, count in edits))

    def timely(positions):
        return sum(
            count for i, last, count in edits if any(i <= p <= last for p in positions)
        )

    def method(prefix, i):
        # First contact always sends a complete snapshot.
        candidates = ("full", "patch") if i else ("full",)
        return min((prefix + k for k in candidates), key=lambda k: records[i][k][1])

    def cost(which):
        return [
            sum(r[k][j] for r, k in zip(records, which, strict=True)) for j in (0, 1)
        ]

    totals = {k: cost([k] * n) for k in ("price", "in_full", "full")}
    selections = {}
    for prefix in ("", "in_", "reset_"):
        totals[prefix + "updates"] = cost(
            [prefix + "full"] + [prefix + "patch"] * (n - 1)
        )
        picks = [method(prefix, i) for i in range(n)]
        totals[prefix + "best"] = cost(picks)
        selections[prefix + "full"] = picks.count(prefix + "full")
    totals["combined"] = cost(
        [
            min(
                (method(prefix, i) for prefix in ("in_", "reset_")),
                key=lambda k: r[k][1],
            )
            for i, r in enumerate(records)
        ]
    )
    poll = {}
    for period in (1, 2, 3):
        for phase in range(period):
            positions = sorted({0, *range(phase, n, period)})
            poll[f"{period}/{phase}"] = {
                "requests": len(positions),
                "best_lag_gzip": records[0]["full"][1]
                + sum(
                    records[j]["lag_gzip"][j - i - 1] for i, j in pairwise(positions)
                ),
                "timely": timely(positions),
                "gzip": sum(records[p]["full"][1] for p in positions),
            }
    # Charge the corrupt response in full. Immediate recovery reads a separate
    # complete calendar. Delayed recovery replaces next period's update.
    repair = []
    for i, record in enumerate(records):
        j = i + 1
        extra = records[j]["full"][1] - records[j][method("", j)][1] if j < n else 0
        repair.append(
            {
                "failed": i,
                "full_retry_gzip": record["full"][1],
                "same_retry_gzip": record[method("", i)][1],
                "next_extra_gzip": extra,
                "missed_waiting": timely(range(n)) - timely(set(range(n)) - {i}),
            }
        )
    inline = totals["combined"][1] - totals["price"][1]
    scenarios = {}
    for overhead in (0, 512):
        side = totals["best"][1] + n * overhead
        scenarios[str(overhead)] = {
            "crossing": round(inline / side, 6),
            "plain_crossing": round(
                (totals["in_best"][1] - totals["price"][1]) / side, 6
            ),
            "inline_1000": 1000 * inline,
            "side_per_1000": {str(d): d * side for d in (10, 100, 500, 1000)},
        }
    return {
        "bytes": totals,
        "full_selections": selections,
        "poll": poll,
        "repair": repair,
        "extra_inline_gzip": inline,
        "demand": scenarios,
    }


def build(folder):
    source = shift.verify(json.loads(shift.OUT.read_bytes()))["sellers"]
    result = {}
    for shop in shift.SELLERS:
        series = []
        records = []
        history = []
        for v in shift.VERSIONS:
            name = f"{shop}-{v}.csv"
            prices = Prices()
            day, offers, audit = shift.read(folder / name, prices)
            check(audit == source[shop]["files"][name])
            if (
                v < max(shift.VERSIONS)
                and str(day) == source[shop]["files"][f"{shop}-{v + 1}.csv"]["day"]
            ):
                continue
            record, current = measure(
                day, offers, {k: prices[v.terms] for k, v in offers.items()}, history
            )
            history.append(current)
            series.append((day, offers))
            records.append(record)
        for row, until in zip(records, windows(series), strict=True):
            row["until"] = until
        result[shop] = {"editions": records, **analyze(records)}
    return {
        "plan": digest(PLAN.read_bytes()),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "shops": result,
    }


def verify(data):
    source = shift.verify(json.loads(shift.OUT.read_bytes()))["sellers"]
    check(
        data["plan"] == digest(PLAN.read_bytes())
        and data["shops"].keys() == source.keys()
    )
    for shop, record in data["shops"].items():
        rows = record["editions"]
        files = source[shop]["files"]
        expected = {
            files[f"{shop}-{v}.csv"]["day"]: files[f"{shop}-{v}.csv"]["valid"]
            for v in shift.VERSIONS
        }
        check([(x["date"], x["rows"]) for x in rows] == list(expected.items()))
        check(record == {"editions": rows, **analyze(rows)})
        check(
            record["poll"]["1/0"]["timely"]
            == source[shop]["adjacent"].get("end_strict", 0)
        )
    check(digest(pack_sorted(data)) == PIN)
    return data


def pack_sorted(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    options = parser.parse_args()
    saved = verify(json.loads(OUT.read_bytes()))
    if options.replay:
        check(build(options.replay) == saved)
    for seller, summary in saved["shops"].items():
        print(seller, summary["poll"]["1/0"], summary["demand"])
