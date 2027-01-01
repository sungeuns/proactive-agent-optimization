"""Daily Amazon New Offers panel. Derived tables contain counts only."""

import argparse
import gzip
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import lru_cache
from hashlib import file_digest
from itertools import groupby, pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "artifacts/patrol-amazon.tar.gz"
CACHE = SOURCE.with_name("patrol-days.gz")
OUT = ROOT / "results/patrol-history.json"
PLAN = ROOT / "research/patrol-history-plan.ko.md"
ZIP_SHA = "e966dad169d43adf65afc2c453f703546526887aa5ec1a77e4ec64472f9a43cd"
PLAN_SHA = "07df88e31dda8f58926242cc489f92c97c4da45945ce28870248d10eacd025ea"
PIN = "dafb8cbe423ee542080c4cb6791bf0f49764486c397daeb2350af25c8e1a44f1"
CREDIT = {
    "source": "Le Chen, Alan Mislove, Christo Wilson. An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. WWW 2016, Montreal, Canada.",
    "url": "https://personalization.ccs.neu.edu/Projects/Amazon/",
    "changes": "Counted daily shipping and price changes in the two public New Offers panels. No offer rows or identifiers distributed.",
}

# Each stream is chronological per product. Use a product-wide UTC cutoff
# before checking the money, including sellers with a missing fee. Product
# and seller keys never leave this process, only internal sequence numbers.
SAMPLE = r"""
BEGIN { FS="\t"; OFS="\t" }
{
    if (NF == 14) a=1
    else if (NF == 16) a=2
    else { bad[NF]++; next }
    n[a]++
    if ($2 != ts || $1 != pid || a != archive) {
        ts=$2
        pid=$1
        archive=a
        if (ts !~ /^[0-9]+$/ || length(ts)!=10 || !pid) exit 3
        day=int(ts/86400)
        sku=a":"pid
        if (sku in last && ts < last[sku]) reverse[a]++
        last[sku]=ts
        if (!(sku in item)) item[sku]=++products[a]
        pair=sku":"day
        if (!(pair in first) || ts < first[pair]) first[pair]=ts
        keep=(ts==first[pair])
    }
    if (keep) {
        if (!length($3)) exit 4
        if (!($3 in seller)) seller[$3]=++sid
        print a,item[sku],day,ts,seller[$3],$4,$8,$13,$14
    }
}
END {
    for (a=1; a<=2; a++) print "#",a,n[a]+0,products[a]+0,reverse[a]+0
    for (key in bad) print "!",key,bad[key]
}
"""


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def thin(path=CACHE):
    require(digest(SOURCE) == ZIP_SHA and digest(PLAN) == PLAN_SHA)
    with subprocess.Popen(
        [
            "tar",
            "--use-compress-program=pigz",
            "-xOf",
            SOURCE,
            "crawl1.txt",
            "crawl2.txt",
        ],
        stdout=subprocess.PIPE,
    ) as data:
        with subprocess.Popen(
            ["mawk", SAMPLE], stdin=data.stdout, stdout=subprocess.PIPE
        ) as sampler:
            data.stdout.close()
            with gzip.open(path, "wb", compresslevel=1) as output:
                while chunk := sampler.stdout.read(1048576):
                    output.write(chunk)
            require(sampler.wait() == 0)
        require(data.wait() == 0)


DAY0 = date(1970, 1, 1)
WINDOWS = {
    1: ("2014-09-15", "2014-12-08"),
    2: ("2015-08-11", "2015-09-21"),
}
TARGETS = (1, 5, 10)
METHODS = ("daily", "unit", "changedUnit", "initialFee", "yesterday", "today")
MONEY = re.compile(rb"[0-9]+(?:[.][0-9]{1,2})?")


def cents(s):
    if not MONEY.fullmatch(s):
        return None
    left, _, right = s.partition(b".")
    return int(left) * 100 + int(right.ljust(2, b"0"))


@lru_cache(maxsize=50000)
def decode(raw):
    amount, fee, fba, prime = raw
    if not cents(amount):
        return "noPrice"
    if cents(fee) is None:
        return "noFee"
    if fba not in (b"yes", b"no") or prime not in (b"yes", b"no"):
        return "noFlags"
    return (cents(amount), cents(fee), fba == b"yes", prime == b"yes")


def empty():
    return {
        "lists": 0,
        "visits": 0,
        "hits": 0,
        "priceOnly": 0,
        "feeOnly": 0,
        "both": 0,
        "unitNeverChanged": 0,
        "positiveToFree": 0,
        "checks": dict.fromkeys(METHODS, 0),
        "found": dict.fromkeys(METHODS, 0),
    }


def summary():
    return {
        "sizes": Counter(),
        "edges": {k: Counter() for k in ("fixed", "different")},
        "targets": {str(n): {k: empty() for k in ("all", "complete")} for n in TARGETS},
    }


def monitor(days, target, out):
    p0, s0 = days[0][:2]
    goal = (p0 + s0) * (100 - target) // 100
    p, s = p0, s0
    row = out["checks"]
    unchanged = True
    out["lists"] += 1
    for amount, fee, *_ in days[1:]:
        win = amount + fee <= goal
        choices = (
            True,
            amount <= goal,
            amount <= goal and amount != p,
            amount + s0 <= goal,
            amount + s <= goal,
            win,
        )
        out["visits"] += 1
        for m, yes in zip(METHODS, choices):
            row[m] += yes
        unchanged = unchanged and amount == p0
        if win:
            key = "feeOnly" if amount == p else "priceOnly" if fee == s else "both"
            out["hits"] += 1
            out[key] += 1
            out["unitNeverChanged"] += unchanged
            out["positiveToFree"] += amount == p and fee == 0
            for m, yes in zip(METHODS, choices):
                out["found"][m] += yes
            return
        p, s = amount, fee


def accumulate(history, out):
    sizes = out["sizes"]
    sizes["series"] += 1
    sizes["valid"] += len(history)
    first = history[0]
    days = [first[1]]
    for (d, left), (e, right) in pairwise(history):
        if e - d != 1:
            sizes["gaps"] += 1
            continue
        fixed = left[2:] == right[2:]
        edge = out["edges"]["fixed" if fixed else "different"]
        edge["pairs"] += 1
        p, s = left[:2]
        price, fee = right[:2]
        if p == price:
            edge["samePrice"] += 1
            if fee < s:
                edge["lower"] += 1
                edge["free"] += fee == 0
            elif fee > s:
                edge["higher"] += 1
        if fixed and len(days) <= 14 and e - first[0] == len(days):
            days.append(right)
    if len(days) > 1:
        sizes["followed"] += 1
    if len(days) == 15:
        sizes["complete"] += 1
    for target in TARGETS:
        rows = out["targets"][str(target)]
        monitor(days, target, rows["all"])
        if len(days) == 15:
            monitor(days, target, rows["complete"])


def score(products, out):
    if not products:
        return
    sizes = out["sizes"]
    sizes["products"] += 1
    sizes["days"] += len(products)
    previous = out["targets"]["5"]["all"]["feeOnly"]
    series = defaultdict(list)
    for day, (_stamp, offers, total) in sorted(products.items()):
        sizes["rows"] += total
        sizes["quotes"] += len(offers)
        for seller, value in offers.items():
            if isinstance(value, str):
                sizes[value] += 1
            else:
                series[seller].append((day, value))
    sizes["validProducts"] += bool(series)
    for history in series.values():
        accumulate(history, out)
    changed = out["targets"]["5"]["all"]["feeOnly"] - previous
    sizes["affectedProducts"] += bool(changed)
    sizes["mostOnOneProduct"] = max(changed, sizes["mostOnOneProduct"])


def parse(lines):
    # Keep only the earliest timestamp per UTC day if rows arrive out of order.
    days = {}
    for r in lines:
        d, t = int(r[2]), int(r[3])
        require(d == t // 86400)
        if d not in days or days[d][0] > t:
            days[d] = [t, {}, 0]
        current = days[d]
        if t > current[0]:
            continue
        current[2] += 1
        value = decode(tuple(r[5:]))
        seller = r[4]
        previous = current[1].setdefault(seller, value)
        if previous != value:
            current[1][seller] = "conflict"
    return days


def calculate(path=CACHE):
    data = {}
    for i, (start, end) in WINDOWS.items():
        data[str(i)] = {
            "paperDates": [start, end],
            "paper": summary(),
            "archive": summary(),
        }
    dates = defaultdict(set)
    seen = set()
    with gzip.open(path, "rb") as f:
        rows = (line.rstrip(b"\n").split(b"\t") for line in f)
        for (run, sku), group in groupby(rows, key=lambda row: (row[0], row[1])):
            require((run, sku) not in seen)
            seen.add((run, sku))
            if run == b"#":
                ((_, _, count, n, regressions),) = group
                panel = data[sku.decode()]
                panel["rawRows"] = int(count)
                panel["rawProducts"] = int(n)
                panel["reverse"] = int(regressions)
                continue
            require(run in (b"1", b"2"))
            panel = data[run.decode()]
            days = parse(group)
            dates[run.decode()].update(days)
            score(days, panel["archive"])
            lo, hi = ((date.fromisoformat(s) - DAY0).days for s in panel["paperDates"])
            score({k: v for k, v in days.items() if lo <= k <= hi}, panel["paper"])
    for run, panel in data.items():
        panel["days"] = len(dates[run])
        panel["archiveDates"] = [
            str(DAY0 + timedelta(days=d)) for d in (min(dates[run]), max(dates[run]))
        ]
    return {
        "credit": CREDIT,
        "archiveSha256": ZIP_SHA,
        "plan": PLAN_SHA,
        "panels": data,
    }


def verify(doc):
    require(doc["credit"] == CREDIT and doc["archiveSha256"] == ZIP_SHA)
    require(doc["plan"] == PLAN_SHA == digest(PLAN))
    require(set(doc["panels"]) == {"1", "2"})
    for run, panel in doc["panels"].items():
        require(panel["paperDates"] == list(WINDOWS[int(run)]))
        require(panel["rawProducts"] == panel["archive"]["sizes"]["products"])
        require(
            panel["paper"]["sizes"]["rows"]
            <= panel["archive"]["sizes"]["rows"]
            <= panel["rawRows"]
        )
        for label in ("archive", "paper"):
            current = panel[label]
            s = Counter(current["sizes"])
            require(s["mostOnOneProduct"] <= current["targets"]["5"]["all"]["feeOnly"])
            require(s["affectedProducts"] <= s["validProducts"] <= s["products"])
            require(
                0
                <= s["complete"]
                <= s["followed"]
                <= s["series"]
                <= s["valid"]
                <= s["quotes"]
                <= s["rows"]
            )
            require(
                s["quotes"]
                == s["valid"] + s["noPrice"] + s["noFee"] + s["conflict"] + s["noFlags"]
            )
            edges = [Counter(current["edges"][k]) for k in ("fixed", "different")]
            require(
                sum(v["pairs"] for v in edges) + s["gaps"] + s["series"] == s["valid"]
            )
            for v in edges:
                require(
                    v["free"]
                    <= v["lower"]
                    <= v["lower"] + v["higher"]
                    <= v["samePrice"]
                    <= v["pairs"]
                )
            for key in ("all", "complete"):
                previous = s["series"]
                for target in TARGETS:
                    row = current["targets"][str(target)][key]
                    n = row["lists"]
                    require(n == s["series" if key == "all" else "complete"])
                    require(row["hits"] <= min(previous, n))
                    require(
                        row["hits"] == row["priceOnly"] + row["feeOnly"] + row["both"]
                    )
                    require(
                        max(row["unitNeverChanged"], row["positiveToFree"])
                        <= row["feeOnly"]
                        <= edges[0]["lower"]
                    )
                    require(row["checks"]["daily"] == row["visits"] <= 14 * n)
                    require(
                        row["checks"]["today"]
                        == row["hits"]
                        == row["found"]["unit"]
                        == row["found"]["daily"]
                    )
                    require(row["found"]["changedUnit"] == row["hits"] - row["feeOnly"])
                    for k in METHODS:
                        require(
                            0 <= row["found"][k] <= min(row["checks"][k], row["hits"])
                        )
                        require(row["checks"][k] <= row["visits"])
                    previous = row["hits"]
    return doc


def verified():
    require(digest(OUT) == PIN)
    return verify(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    doc = verified()
    if args.crosscheck:
        with TemporaryDirectory(dir=SOURCE.parent) as scratch:
            temporary = Path(scratch) / CACHE.name
            thin(temporary)
            require(calculate(temporary) == doc)
    print("Verified the two Amazon shipping panels at three price targets.")


if __name__ == "__main__":
    main()
