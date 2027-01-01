"""Aggregate public quantity histories and evaluate discrete observation policies."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple

from . import catch_renew_stockbell_subset as previous

base = previous.base
ROOT = previous.ROOT
PLAN = ROOT / "research/catch-renew-unitbell-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-unitbell-data.json"
PIN = "de4d82ffbbe405adbcb1ddb7b966e5cceddb793382354091e64f315f326f2180"
QTY = (1, 2, 3, 4, 8)
BASKETS = (1, 2, 4, 8, 12)
MONTHS = {
    "202407": {
        "url": "https://data.smartdublin.ie/dataset/33ec9fe2-4957-4e9a-ab55-c5e917c7a9ab/resource/7f8ccbf8-4144-48b6-971a-02d534d164e5/download/dublin-bikes_station_status_072024.csv",
        "sha256": "7172a630171b9733e4d7809b8afbdbf3618bb2b1dfdfdb8434a3f814bfe9f95b",
        "bytes": 82307654,
        "rows": 634174,
    },
    "202603": {
        "url": "https://data.smartdublin.ie/dataset/33ec9fe2-4957-4e9a-ab55-c5e917c7a9ab/resource/33bbe7a6-3b30-49cf-a13d-0ef622dbedb1/download/dublin-bikes_station_status_032026.csv",
        "sha256": "ecaa490f0d99919805ee3ce09006c81f9b9a3a868ad537d3fb5d6de626962323",
        "bytes": 81171453,
        "rows": 625668,
    },
}
digest, encode = base.digest, base.encode
tally = base.tally
DAY = 1440
SCALE = 1000000


def check(ok):
    if not ok:
        raise ValueError("inconsistent quantity evidence")


def quantities(row, audit):
    for tag in ("is_installed", "is_renting", "is_returning"):
        check(row[tag] in ("true", "false"))
    if row["is_installed"] != "true":
        audit["notInstalled"] += 1
        return None, None
    bikes, docks, capacity = (
        int(row[key])
        for key in ("num_bikes_available", "num_docks_available", "capacity")
    )
    if min(bikes, docks) < 0 or capacity < 1 or bikes + docks > capacity:
        audit["invalid"] += 1
        return None, None
    audit["unused"] += bikes + docks < capacity
    if row["is_renting"] != "true":
        audit["notRenting"] += 1
        bikes = None
    if row["is_returning"] != "true":
        audit["notReturning"] += 1
        docks = None
    return bikes, docks


def stations(root, month):
    meta = MONTHS[month]
    path = root / f"unitbell-dublin-{month}.csv"
    check(
        path.stat().st_size == meta["bytes"]
        and digest(path.read_bytes()) == meta["sha256"]
    )
    data = defaultdict(dict)
    audit = tally(
        "rows invalid duplicates conflicts notInstalled notRenting notReturning unused gap5 gap10 gap15 long"
    )
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            check(row["system_id"] == "dublin_bikes" and row["station_id"].isdigit())
            date = datetime.fromisoformat(row["last_reported"])
            check(
                date.year == int(month[:4])
                and date.month == int(month[4:])
                and date.second == date.microsecond == 0
            )
            t = (date.day - 1) * DAY + date.hour * 60 + date.minute
            records = data[row["station_id"]]
            item = quantities(row, audit)
            if t in records:
                if records[t] == item:
                    audit["duplicates"] += 1
                else:
                    audit["conflicts"] += 1
                    records[t] = (None, None)
            else:
                records[t] = item
            audit["rows"] += 1
    audit["stations"] = len(data)
    for records in data.values():
        for a, b in pairwise(sorted(records)):
            gap = b - a
            check(gap >= 5)
            audit[f"gap{gap}" if gap in (5, 10, 15) else "long"] += 1
    check(audit["rows"] == meta["rows"])
    return data, audit


def segments(rows, max_gap, daytime):
    """Unknown values and discontinuities never prove a crossing."""
    runs = []
    part = []
    for t, n in rows:
        if n is None or (daytime and not 480 <= t % DAY < 1080):
            if part:
                runs.append(part)
                part = []
            continue
        if part and t - part[-1][0] > max_gap:
            runs.append(part)
            part = []
        part.append((t, n))
    if part:
        runs.append(part)
    return runs


def book():
    return tally(
        "enough thin thinMinutes entries binaryHit binaryWrong partialEntry partialExit shortageExit repeat unlinkedRise atLimit eventualExtra retained30 retained60 nextEnough nextShort nextGap nextEnd closed gap end cooldown30 cooldown60 initialEnough laterEnough stations allMissed"
    )


def observe(runs, q, until):
    z = book()
    last30 = last60 = -1000000
    for index, run in enumerate(runs):
        start, count = run[0]
        z["initialEnough" if index == 0 else "laterEnough"] += count >= q
        z["enough"] += count >= q
        z["thin"] += 0 < count < q
        active = None
        need_extra = False
        for t, n in run[1:]:
            if 0 < count < q:
                z["thinMinutes"] += t - start
            if n >= q:
                z["enough"] += 1
            elif n:
                z["thin"] += 1
            if active == start:
                z["nextEnough" if n >= q else "nextShort"] += 1
            if count < q <= n:
                z["entries"] += 1
                z["binaryHit" if count == 0 else "partialEntry"] += 1
                active = t
                need_extra = n == q
                z["atLimit"] += need_extra
                if t - last30 >= 30:
                    z["cooldown30"] += 1
                    last30 = t
                if t - last60 >= 60:
                    z["cooldown60"] += 1
                    last60 = t
            elif n < q <= count:
                z["partialExit" if n else "shortageExit"] += 1
                if active is not None:
                    z["closed"] += 1
                    z["retained30"] += start - active >= 30
                    z["retained60"] += start - active >= 60
                active = None
            elif count == 0 and n:
                z["binaryWrong"] += 1
            elif n > count >= q:
                z["repeat" if active is not None else "unlinkedRise"] += 1
                if active is not None and need_extra:
                    z["eventualExtra"] += 1
                    need_extra = False
            start, count = t, n
        if active is not None:
            final = start == until
            z["end" if final else "gap"] += 1
            z["retained30"] += start - active >= 30
            z["retained60"] += start - active >= 60
            if active == start:
                z["nextEnd" if final else "nextGap"] += 1
    z["stations"] += z["entries"] > 0
    z["allMissed"] += z["entries"] > 0 and not z["binaryHit"]
    return z


def schedule(n, spans):
    """Evenly spaced calls with a random cyclic phase over positive observations."""
    k = len(spans)
    check(sum(spans) <= n and all(v >= 1 for v in spans))
    both = first = 0
    if n:
        both = (sum(min(n, k * v) for v in spans) * SCALE + n // 2) // n
        first = (k * k * SCALE + n // 2) // n
    return {
        "positive": n,
        "events": k,
        "sameAny": both,
        "sameFirst": first,
        "four": sum(min(v, 4) for v in spans),
        "sixteen": sum(min(v, 16) for v in spans),
        "single": sum(v == 1 for v in spans),
    }


def rechecks(runs, q):
    spans = []
    n = 0
    for run in runs:
        prev = None
        for _, value in run:
            n += value > 0
            if prev is not None and prev < q <= value:
                spans.append(1)
                active = True
            elif prev is None or value < q:
                active = False
            elif active:
                spans[-1] += 1
            prev = value
    return schedule(n, spans)


def summary(data, kind):
    work = tally(
        "runs points transitions positive changes steps plusThree flags minutes under2 exact2 over4 exact4"
    )
    allq = {str(q): book() for q in QTY}
    stress = {"daytime": book(), "tenMinutes": book()}
    calls = Counter(schedule(0, []))
    for table in data.values():
        series = [(t, table[t][kind]) for t in sorted(table)]
        end = series[-1][0]
        runs = segments(series, 15, False)
        calls.update(rechecks(runs, 4))
        for q in QTY:
            allq[str(q)].update(observe(runs, q, end))
        for name, gap, day in (("daytime", 15, True), ("tenMinutes", 10, False)):
            cuts = segments(series, gap, day)
            stress[name].update(observe(cuts, 4, end))
        for run in runs:
            work.update(
                runs=1,
                points=len(run),
                transitions=len(run) - 1,
                minutes=run[-1][0] - run[0][0],
                positive=sum(n > 0 for _, n in run),
            )
            for (_, a), (_, b) in pairwise(run):
                if a == b:
                    continue
                work["changes"] += 1
                if bool(a) != bool(b):
                    work["flags"] += 1
                if min(a.bit_length(), 4) != min(b.bit_length(), 4):
                    work["steps"] += 1
                elif (a >= 3) != (b >= 3):
                    work["plusThree"] += 1
                if a < 2 <= b:
                    work["exact2" if b >= 3 else "under2"] += 1
                if a < 4 <= b:
                    work["exact4" if a < 3 else "over4"] += 1
    return {"work": work, "counts": allq, "stress4": stress, "probes4": calls}


def dublin(root, month):
    data, audit = stations(root, month)
    return {"audit": audit, "bikes": summary(data, 0), "docks": summary(data, 1)}


class Offer(NamedTuple):
    state: int
    amount: int
    limit: int
    special: bool


def coles_cell(row):
    field = base.fields(row, False)
    if field is None:
        return None
    key, (state, price) = field
    if state == base.OFF:
        return key, Offer(base.OFF, price, 0, False)
    if state == base.ON and price:
        q = base.archive.quote(row)
        if q.qualified and q.limit >= 1:
            return key, Offer(base.ON, price, q.limit, q.special)
    return key, None


def coles_book():
    return tally(
        "specialEnough specialThin unknown held starts both limitOnly sameLimitPrice lowerLimitPrice largerLimitPrice oneWrong lostLimit lossStillOne"
    )


def assess(z, old, new, q):
    """A promotional price and an order ceiling do not establish remaining stock."""
    if new is None or new.state != base.ON or not new.special:
        return
    if new.limit < q:
        z["specialThin"] += 1
        if old is not None:
            if old.state == base.OFF or not old.special:
                z["oneWrong"] += 1
            elif old.limit >= q:
                z["lostLimit"] += 1
                z["lossStillOne"] += old.amount == new.amount
        return
    z["specialEnough"] += 1
    if old is None:
        z["unknown"] += 1
    elif old.state == base.OFF:
        z["held"] += 1
    elif not old.special:
        z["starts" if old.limit >= q else "both"] += 1
    elif old.limit < q:
        z["limitOnly"] += 1
        z[
            "sameLimitPrice"
            if old.amount == new.amount
            else "lowerLimitPrice"
            if new.amount < old.amount
            else "largerLimitPrice"
        ] += 1


def coles(root, records):
    from compression import zstd

    out = {str(q): coles_book() for q in BASKETS}
    last = {}
    lines = 0
    for rec in records:
        source = (root / rec["file"]).read_bytes()
        check(digest(source) == rec["sha256"])
        upper = 48 * 1024 * 1024
        blob = zstd.ZstdDecompressor().decompress(source, max_length=upper)
        check(len(blob) < upper)
        rows = blob.split(b"\n")[:-1]
        lines += len(rows)
        table = {}
        for line in rows:
            row = json.loads(line, parse_float=Decimal)
            if row["store"] != 0:
                continue
            result = coles_cell(row)
            if result is not None:
                key, offer = result
                table[key] = offer if key not in table else None
        for k, new in table.items():
            if new is not None and new.special:
                old = last.get(k)
                for q in BASKETS:
                    assess(out[str(q)], old, new, q)
        last = table
    return {"lines": lines, "counts": out}


def sources():
    src = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(src.count(tag) == 1)
    return {
        "script": digest(src.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "extension": digest(
            PLAN.with_name("catch-renew-unitbell-data-extension.ko.md").read_bytes()
        ),
        "inputs": MONTHS,
        "dublin": {
            "credit": "Dublin City Council, Dublinbikes API DCC, CC BY 4.0",
            "license": "https://creativecommons.org/licenses/by/4.0/",
            "source": "https://data.gov.ie/dataset/dublinbikes-api",
            "changes": "Report continuity, quantity thresholds and observation-based alert replay. Aggregates only.",
        },
        "coles": {
            "source": "https://libre.net.au/",
            "credit": "libre.net.au, Coles raw prices, CC0",
            "archives": previous.sources()["inputs"],
            "changes": "Store 0. Qualified promotional quotes and order ceiling transitions.",
        },
        "prior": previous.PIN,
        "readers": {
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (previous, base, base.archive, base.ext)
        },
    }


def raw(root):
    src = sources()
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        cities = {name: pool.submit(dublin, root, name) for name in MONTHS}
        retail = {
            name: pool.submit(coles, root, src["coles"]["archives"][name])
            for name in previous.MARKETS
        }
        return {
            "sources": src,
            "dublin": {k: w.result() for k, w in cities.items()},
            "coles": {k: w.result() for k, w in retail.items()},
        }


def verify_counts(z):
    n = z["entries"]
    check(z.keys() == book().keys())
    check(n == z["binaryHit"] + z["partialEntry"] == z["closed"] + z["gap"] + z["end"])
    check(n == z["nextEnough"] + z["nextShort"] + z["nextGap"] + z["nextEnd"])
    check(z["binaryWrong"] <= z["thin"] and z["partialEntry"] <= z["thin"])
    check(
        z["partialExit"] <= z["thin"]
        and z["closed"] <= z["partialExit"] + z["shortageExit"]
    )
    check(
        z["nextShort"] <= z["closed"]
        and z["nextGap"] <= z["gap"]
        and z["nextEnd"] <= z["end"]
    )
    check(z["retained60"] <= z["retained30"] <= z["nextEnough"])
    check(z["eventualExtra"] <= min(z["repeat"], z["atLimit"]) <= n)
    check(z["atLimit"] <= n and z["allMissed"] <= min(z["stations"], z["partialEntry"]))
    check(z["stations"] <= z["cooldown60"] <= z["cooldown30"] <= n)
    check(
        n + z["repeat"] + z["unlinkedRise"] + z["initialEnough"] + z["laterEnough"]
        <= z["enough"]
    )


def verify_market(m, audit):
    w = m["work"]
    check(w["points"] == w["transitions"] + w["runs"])
    check(
        w["flags"]
        <= w["steps"]
        <= w["steps"] + w["plusThree"]
        <= w["changes"]
        <= w["transitions"]
    )
    check(w["points"] <= audit["rows"] and w["positive"] <= w["points"])
    check(5 * w["transitions"] <= w["minutes"] <= 15 * w["transitions"])
    a = m["counts"]
    check(set(a) == set(map(str, QTY)))
    first = a["1"]
    check(first["entries"] + first["shortageExit"] == w["flags"])
    check(first["thin"] == first["thinMinutes"] == 0)
    prev = 0
    for q in QTY:
        z = a[str(q)]
        verify_counts(z)
        check(z["enough"] + z["thin"] == w["positive"])
        check(z["binaryHit"] + z["binaryWrong"] == first["entries"])
        check(prev <= z["thinMinutes"] <= w["minutes"])
        prev = z["thinMinutes"]
        check(z["stations"] <= audit["stations"])
        check(
            z["entries"] + z["partialExit"] + z["shortageExit"]
            <= w["steps"] + w["plusThree"]
        )
    check(w["exact2"] + w["under2"] == a["2"]["entries"])
    check(w["exact4"] + w["over4"] == a["4"]["entries"])
    check(max(w["exact2"], w["exact4"]) <= a["3"]["entries"])
    c = m["probes4"]
    n = c["events"]
    check(n == a["4"]["entries"] and c["positive"] == w["positive"])
    check(0 <= c["sameFirst"] <= c["sameAny"] <= n * SCALE)
    check(c["sixteen"] <= 4 * c["four"] <= 16 * n)
    check(c["single"] == n - a["4"]["nextEnough"])
    for name in ("daytime", "tenMinutes"):
        z = m["stress4"][name]
        verify_counts(z)
        check(z["entries"] <= n and z["thin"] <= a["4"]["thin"])


def verify(doc):
    check(doc["sources"] == sources())
    check(doc["dublin"].keys() == MONTHS.keys())
    base.natural(doc["dublin"])
    for k, city in doc["dublin"].items():
        a = city["audit"]
        check(a["rows"] == MONTHS[k]["rows"])
        check(
            a["rows"]
            == sum(
                a[j]
                for j in (
                    "gap5",
                    "gap10",
                    "gap15",
                    "long",
                    "stations",
                    "duplicates",
                    "conflicts",
                )
            )
        )
        for kind in ("bikes", "docks"):
            verify_market(city[kind], a)
    prior = previous.read()["groups"]
    base.natural(doc["coles"])
    check(doc["coles"].keys() == prior.keys())
    for market, v in doc["coles"].items():
        g = prior[market]
        check(v["lines"] == sum(row["lines"] for row in g["days"].values()))
        data = v["counts"]
        check(data.keys() == set(map(str, BASKETS)))
        check(data["1"]["held"] == g["counts"]["oneSpecial"]["confirmed"])
        check(data["12"]["held"] == g["counts"]["twelveSpecial"]["confirmed"])
        first = data["1"]
        check(first["specialThin"] == first["oneWrong"] == first["limitOnly"] == 0)
        small = 0
        for q in BASKETS:
            z = data[str(q)]
            check(z["specialThin"] + z["specialEnough"] == first["specialEnough"])
            check(
                z["held"] + z["starts"] + z["both"] + z["oneWrong"]
                == first["held"] + first["starts"]
            )
            check(
                z["limitOnly"]
                == z["sameLimitPrice"] + z["lowerLimitPrice"] + z["largerLimitPrice"]
            )
            check(
                z["held"] + z["starts"] + z["both"] + z["limitOnly"] + z["unknown"]
                <= z["specialEnough"]
            )
            check(z["oneWrong"] + z["lostLimit"] <= z["specialThin"])
            check(z["lossStillOne"] <= z["lostLimit"] and small <= z["specialThin"])
            small = z["specialThin"]


def read():
    raw_data = OUT.read_bytes()
    check(digest(raw_data) == PIN)
    doc = json.loads(raw_data)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for name, m in doc["dublin"].items():
        for kind in ("bikes", "docks"):
            g = m[kind]
            z = g["counts"]["4"]
            print(
                name,
                kind,
                "q4 entries",
                z["entries"],
                "binary hit/wrong",
                z["binaryHit"],
                z["binaryWrong"],
                "all changes/thresholds",
                g["work"]["changes"],
                g["work"]["steps"],
            )
    for name, m in doc["coles"].items():
        z = m["counts"]["4"]
        print(
            name,
            "q4 ceiling only, insufficient/limit reopens",
            z["specialThin"],
            z["limitOnly"],
        )


if __name__ == "__main__":
    main()
