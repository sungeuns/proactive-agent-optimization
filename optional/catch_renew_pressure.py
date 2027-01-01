"""Multi-product exposure experiment on two local, pinned public archives only."""

import argparse
import csv
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict, deque
from datetime import date, datetime
from io import BytesIO, TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-pressure-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-pressure.json"
PLAN_SHA = "b0defd7fb68f84532f387f85dd8b3a53cd1a725a06fe2915a5ccf2d9d39ce5eb"
FIRST_PLAN = "9f698604d932ced6093c2529f88488dc4d4b787da0c53abed37fbdbcd9eb7c77"
RESULT_SHA = "85bef66a6678a276571c3bbc8f115c05c6183fc9a6c920914df66a06ac23511a"
FIRST_RESULT = "336ca8d25e7d34bbc3da41d1b15f8c8e99edca9158ec0331bbe9403b4f2c50da"
SOURCES = {
    "uk": {
        "file": "online-retail.zip",
        "sha256": "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b",
        "credit": "Daqing Chen (2015), Online Retail, UCI Machine Learning Repository",
        "url": "https://doi.org/10.24432/C5BW33",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "start": "2011-06-13",
    },
    "br": {
        "file": "olist-public.zip",
        "sha256": "967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784",
        "credit": "Olist and collaborators, Brazilian E-Commerce Public Dataset by Olist",
        "url": "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce",
        "license": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
        "start": "2018-02-12",
    },
}
CHANGES = "Selected order lines, aggregated time windows and simulated invitations and assignments. Non-commercial research, aggregate adaptation CC BY-NC-SA 4.0."
CASES = {
    "base": {},
    "all": {"head": False},
    "day": {"days": 1},
    "month": {"days": 28},
    "two": {"units": 2},
    "five": {"units": 5},
    "quiet": {"rate": 10},
    "ready": {"rate": 100},
    "solo": {"limit": 1},
    "refuse": {"picky": True},
    "shock": {"shock": True},
    "tenth": {"small": True},
    "all_ready": {"head": False, "rate": 100},
    "month_ready": {"days": 28, "rate": 100},
}
BASE = {
    "days": 7,
    "units": 1,
    "head": True,
    "limit": 3,
    "rate": 30,
    "picky": False,
    "shock": False,
    "small": False,
}
MODES = (
    "blast",
    "shuffle",
    "retry",
    "timed",
    "rank",
    "once",
    "pack",
    "double",
    "match",
    "refill",
)
KEYS = (
    "alerts",
    "attempts",
    "denied",
    "served",
    "other",
    "gain",
    "loss",
    "front",
    "back",
    "first",
    "wait",
    "reads",
    "silent",
    "refused",
    "peak",
    "later",
)
META = (
    "windows",
    "empty",
    "joined",
    "eligible",
    "multi",
    "offered",
    "firsts",
    "over",
    "peak",
    "active",
    "front",
    "bound",
)
EPOCH = date(1899, 12, 30).toordinal()


def check(ok):
    if not ok:
        raise ValueError("Invalid pressure replay")


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def bucket(*parts):
    return int.from_bytes(
        hashlib.sha256("|".join(map(str, parts)).encode()).digest()[:8], "big"
    )


def uk_rows(archive, stats):
    # The exact source is checked by hash first. Never extract a file to disk.
    with ZipFile(BytesIO(archive.read("Online Retail.xlsx"))) as book:
        strings = [
            "".join(el.itertext())
            for el in ET.fromstring(book.read("xl/sharedStrings.xml"))
        ]
        with book.open("xl/worksheets/sheet1.xml") as stream:
            for _, row in ET.iterparse(stream, events=("end",)):
                if not row.tag.endswith("}row"):
                    continue
                fields = {}
                for cell in row:
                    col = cell.attrib["r"][0]
                    # Neither the customer number nor the description is used.
                    if col in "ABDEFH" and len(cell):
                        x = cell[0].text
                        fields[col] = strings[int(x)] if cell.get("t") == "s" else x
                row.clear()
                a, b, q, when, amount, country = (fields.get(k) for k in "ABDEFH")
                if a == "InvoiceNo":
                    check(b == "StockCode" and when == "InvoiceDate")
                    continue
                stats["lines"] += 1
                if (
                    country != "United Kingdom"
                    or not a
                    or a.startswith("C")
                    or float(q) <= 0
                    or float(amount) <= 0
                    or not re.fullmatch("[0-9]{5}[A-Za-z]*", b)
                ):
                    continue
                stats["usable"] += 1
                yield a, round(float(when) * 86400) + EPOCH * 86400, b, float(amount)


def olist_csv(archive, kind, columns):
    with TextIOWrapper(
        archive.open("olist_" + kind + "_dataset.csv"), encoding="utf-8", newline=""
    ) as stream:
        rows = csv.reader(stream)
        header = next(rows)
        idx = [header.index(x) for x in columns.split()]
        for row in rows:
            check(len(row) == len(header))
            yield tuple(row[i] for i in idx)


def br_rows(archive, stats):
    times = {}
    for ident, when in olist_csv(
        archive, "orders", "order_id order_purchase_timestamp"
    ):
        stamp = datetime.fromisoformat(when)
        check(ident not in times and stamp.tzinfo is None)
        times[ident] = (
            stamp.toordinal() * 86400
            + stamp.hour * 3600
            + stamp.minute * 60
            + stamp.second
        )
    stats["orders"] = len(times)
    for ident, p, s, price in olist_csv(
        archive, "order_items", "order_id product_id seller_id price"
    ):
        stats["lines"] += 1
        check(ident in times)
        if p and s and float(price) > 0:
            stats["usable"] += 1
            yield ident, times[ident], s + "/" + p, float(price)


def load(source, base):
    spec = SOURCES[source]
    path = base / spec["file"]
    check(sha(path.read_bytes()) == spec["sha256"])
    stats = Counter()
    first = date.fromisoformat(spec["start"]).toordinal()
    orders = {}
    with ZipFile(path) as archive:
        parse = uk_rows if source == "uk" else br_rows
        for ident, ts, sku, price in parse(archive, stats):
            when, items = orders.setdefault(ident, [ts, {}])
            orders[ident][0] = max(when, ts)
            items[sku] = min(items.get(sku, price), price)
    earlier = defaultdict(list)
    prior = stats.copy()
    days = defaultdict(list)
    for ident, (stamp, items) in orders.items():
        d = stamp // 86400 - first
        if -168 <= d < 168:
            panel, counters, date_index = (
                (earlier, prior, d + 140) if d < -28 else (days, stats, d)
            )
            counters["train" if date_index < 0 else "test"] += 1
            if date_index >= 0:
                counters["pairs"] += len(items)
            keys = tuple(sorted(items, key=lambda k: (items[k], k)))
            panel[date_index].append((stamp, bucket("order", ident), keys))
    for panel in (days, earlier):
        for group in panel.values():
            group.sort()
    return [(dict(stats), days), (dict(prior), earlier)]


def matching(ids, options, stock):
    """Unweighted maximum cardinality, with capacity and alternating paths."""
    owners = defaultdict(list)
    assignment = {}
    for start in ids:
        queue = deque([start])
        via = {}
        while queue:
            current = queue.popleft()
            for key in options[current]:
                if key in via or not stock.get(key, 0):
                    continue
                via[key] = current
                if len(owners[key]) < stock[key]:
                    while True:
                        customer = via[key]
                        old = assignment.get(customer)
                        assignment[customer] = key
                        owners[key].append(customer)
                        if old is None:
                            break
                        owners[old].remove(customer)
                        key = old
                    queue.clear()
                    break
                queue.extend(owners[key])
    return assignment


def groups(days, span, head, limit, small, period=168):
    for begin in range(0, period, span):
        popular = Counter(
            k
            for day in range(begin - 28, begin)
            for _, _, items in days.get(day, ())
            for k in items
        )
        top = set(sorted(popular, key=lambda k: (-popular[k], k))[:25])
        identifiers = []
        options = []
        joined = 0
        for day in range(begin, begin + span):
            for _, key, items in days.get(day, ()):
                if small and bucket("join", key) % 10:
                    continue
                joined += 1
                eligible = tuple(k for k in items if not head or k in top)[:limit]
                if eligible:
                    identifiers.append(key)
                    options.append(eligible)
        yield joined, identifiers, options


class Crowd:
    """At the campaign boundary only options and registration order are available."""

    def __init__(self, joined, ids, options, units, shock):
        self.ids = ids
        self.options = options
        self.customers = range(len(ids))
        self.mid = (len(ids) + 1) // 2
        self.supply = {k: units for items in options for k in items}
        self.closed = {k for k in self.supply if shock and bucket("other", k) % 2}
        counts = Counter()
        self.ranks = []
        self.shuffled = []
        for i, items in enumerate(options):
            key = items[0]
            self.ranks.append(counts[key] % 4)
            counts[key] += 1
            self.shuffled.append(items[bucket("choice", ids[i]) % len(items)])
        self.profile = {
            "windows": 1,
            "empty": int(not ids),
            "joined": joined,
            "eligible": len(ids),
            "multi": sum(len(items) > 1 for items in options),
            "offered": len(self.supply),
            "firsts": len(counts),
            "over": sum(max(0, n - units) for n in counts.values()),
            "peak": max(counts.values(), default=0),
        }
        self.static = {}

    def stage(self, mode, turn, pending, stock):
        if mode == "refill":
            mode = "double" if turn < 3 else "open"
        if mode == "match":
            return matching(pending, self.options, stock)
        cap = 2 if mode == "double" else 1
        packed = mode in ("pack", "once", "double")
        taken = Counter()
        offers = {}
        for i in pending:
            if mode == "timed" and 4 * i // len(self.ids) != turn:
                continue
            if mode == "rank" and self.ranks[i] != turn:
                continue
            if mode == "shuffle":
                offers[i] = self.shuffled[i]
                continue
            for k in self.options[i]:
                if stock[k] and (not packed or taken[k] < cap * stock[k]):
                    taken[k] += 1
                    offers[i] = k
                    break
        return offers

    def run(self, mode, active, picky, baseline):
        check(mode in MODES)
        result = dict.fromkeys(KEYS, 0)
        stock = self.supply.copy()
        pending = list(self.customers)
        served = set()
        for turn in range(1 if mode in ("blast", "once", "shuffle") else 4):
            if not pending:
                break
            if turn == 1:
                for k in self.closed:
                    stock[k] = 0
            if turn == 0:
                if mode not in self.static:
                    self.static[mode] = self.stage(mode, turn, pending, stock)
                proposals = self.static[mode]
            else:
                proposals = self.stage(mode, turn, pending, stock)
            result["reads"] += 1
            again = []
            # Every invitation in a round is fixed before resolving responses.
            repeat = mode == "retry" and turn > 0
            if not repeat:
                result["alerts"] += len(proposals)
                result["peak"] = max(result["peak"], len(proposals))
                result["wait"] += len(proposals) * turn
                if turn:
                    result["later"] += len(proposals)
            for i, k in proposals.items():
                other = k != self.options[i][0]
                if i not in active:
                    result["silent"] += 1
                elif picky and other:
                    result["refused"] += 1
                else:
                    result["attempts"] += 1
                    if stock[k] > 0:
                        stock[k] -= 1
                        served.add(i)
                        result["first"] += int(turn == 0)
                        result["other"] += int(other)
                    else:
                        result["denied"] += 1
                        if mode == "retry" and k != self.options[i][-1]:
                            again.append(i)
            if mode == "retry":
                pending = again
            elif mode == "timed":
                pending = [i for i in pending if 4 * i // len(self.ids) > turn]
            elif mode == "rank":
                pending = [i for i in pending if self.ranks[i] > turn]
            else:
                pending = [i for i in pending if i not in proposals]
            if not proposals and mode in ("pack", "double", "match", "refill"):
                break
        result["served"] = len(served)
        result["front"] = sum(i < self.mid for i in served)
        result["back"] = len(served) - result["front"]
        if baseline is not None:
            result["gain"] = len(served - baseline)
            result["loss"] = len(baseline - served)
        check(served <= active)
        return served, result

    def trial(self, rep, config):
        rate = config["rate"]
        active = [
            i
            for i in self.customers
            if rate == 100 or bucket("respond", rep, self.ids[i]) % 100 < rate
        ]
        picky = config["picky"]
        bound = len(
            matching(
                active,
                [items[:1] for items in self.options] if picky else self.options,
                self.supply,
            )
        )
        active = set(active)
        outcomes = {}
        base = None
        for mode in MODES:
            served, stats = self.run(mode, active, picky, base)
            if mode == "blast":
                base = served
            check(len(served) <= bound)
            outcomes[mode] = stats
        counts = {
            **self.profile,
            "active": len(active),
            "front": sum(i < self.mid for i in active),
            "bound": bound,
        }
        return counts, outcomes


def empty():
    return {
        "counts": dict.fromkeys(META, 0),
        "effects": {name: dict.fromkeys(KEYS, 0) for name in MODES},
    }


def add(total, counts, results):
    for k, v in counts.items():
        total["counts"][k] += v
    for name, row in results.items():
        for k, v in row.items():
            total["effects"][name][k] += v


def scenario(days, config, period):
    runs = [empty() for _ in range(8)]
    for joined, ids, options in groups(
        days, config["days"], config["head"], config["limit"], config["small"], period
    ):
        crowd = Crowd(joined, ids, options, config["units"], config["shock"])
        if config["rate"] == 100:
            fixed = crowd.trial(0, config)
        for rep, total in enumerate(runs):
            counts, outcomes = (
                fixed if config["rate"] == 100 else crowd.trial(rep, config)
            )
            add(total, counts, outcomes)
    return runs


def replay(base):
    check(sha(PLAN.read_bytes()) == PLAN_SHA)
    docs = {"markets": {}, "earlier": {}}
    for name in SOURCES:
        for (key, period), (facts, days) in zip(
            (("markets", 168), ("earlier", 112)), load(name, base), strict=True
        ):
            docs[key][name] = {
                "counts": facts,
                "cases": {
                    case: scenario(days, {**BASE, **changes}, period)
                    for case, changes in CASES.items()
                },
            }
    return {"sources": SOURCES, "changes": CHANGES, "plan": PLAN_SHA, **docs}


def numbers(row, keys):
    check(
        set(row) == set(keys) and all(type(n) is int and n >= 0 for n in row.values())
    )


def audit(row, config, period=168):
    c, methods = row["counts"], row["effects"]
    numbers(c, META)
    check(set(methods) == set(MODES))
    n, window, units = c["eligible"], c["windows"] - c["empty"], config["units"]
    check(c["windows"] * config["days"] == period and 0 <= window <= n <= c["joined"])
    check(window <= c["firsts"] <= c["offered"] <= n * config["limit"])
    check(c["multi"] <= n and window <= c["peak"] <= n)
    check(c["firsts"] <= n - c["over"] <= c["firsts"] * units)
    check(units != 1 or n - c["over"] == c["firsts"])
    check(not config["head"] or c["offered"] <= window * 25)
    check(c["front"] <= c["active"] <= n)
    check(c["bound"] <= min(c["active"], c["offered"] * units))
    baseline = methods["blast"]
    check(baseline["gain"] == baseline["loss"] == baseline["other"] == 0)
    check(baseline["attempts"] == c["active"])
    for name, r in methods.items():
        numbers(r, KEYS)
        served = r["served"]
        check(served == r["front"] + r["back"] <= c["bound"])
        check(r["front"] <= c["front"] and r["back"] <= c["active"] - c["front"])
        check(served <= r["alerts"] <= n)
        check(r["other"] <= min(served, c["multi"]))
        check(r["attempts"] == served + r["denied"])
        check(served - baseline["served"] == r["gain"] - r["loss"])
        check(r["gain"] <= served and r["loss"] <= baseline["served"])
        check(served + r["loss"] <= c["active"])
        check(r["later"] <= r["wait"] <= 3 * r["later"] and r["later"] <= r["alerts"])
        check(r["first"] <= min(served, r["alerts"] - r["later"]))
        check(
            window <= r["reads"] <= 4 * window
            and r["peak"] <= r["alerts"] <= 4 * r["peak"]
        )
        if name != "retry":
            check(r["attempts"] + r["silent"] + r["refused"] == r["alerts"])
            check(served - r["first"] <= r["later"])
        else:
            check(c["active"] <= r["attempts"] <= config["limit"] * c["active"])
            check(r["first"] == baseline["served"] and r["loss"] == 0)
        if name in ("blast", "retry", "shuffle"):
            check(r["peak"] == r["alerts"] == n and not r["wait"])
        if name in ("blast", "once", "shuffle"):
            check(r["first"] == served and r["reads"] == window)
        if name in ("once", "pack", "match"):
            check(r["denied"] == 0)
        if config["picky"] or config["limit"] == 1:
            check(r["other"] == 0)
        if not config["picky"]:
            check(r["refused"] == 0)
    check(methods["refill"]["first"] == methods["double"]["first"])
    check(methods["pack"]["first"] == methods["once"]["first"])
    check(methods["pack"]["alerts"] >= methods["once"]["alerts"])
    if config["rate"] == 100:
        check(n == c["active"] and methods["match"]["served"] == c["bound"])


def validate(doc):
    check(sha(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    check(doc["sources"] == SOURCES and doc["changes"] == CHANGES)
    original = json.loads(encode({k: v for k, v in doc.items() if k != "earlier"}))
    original["plan"] = FIRST_PLAN
    for item in original["markets"].values():
        for runs in item["cases"].values():
            for run in runs:
                del run["effects"]["refill"]
    check(sha(encode(original)) == FIRST_RESULT)
    for key, period in (("markets", 168), ("earlier", 112)):
        check(set(doc[key]) == set(SOURCES))
        for market, item in doc[key].items():
            validate_market(market, item, period)
    return doc


def validate_market(market, item, period):
    stats = item["counts"]
    expected = {"uk": (541909, 483971), "br": (112650, 112650)}
    check((stats["lines"], stats["usable"]) == expected[market])
    check(stats["train"] > 0 and stats["test"] <= stats["pairs"] <= stats["usable"])
    check(market != "br" or stats["orders"] == 99441)
    cases = item["cases"]
    check(set(cases) == set(CASES))
    for label, runs in cases.items():
        config = {**BASE, **CASES[label]}
        check(len(runs) == 8)
        for i, row in enumerate(runs):
            audit(row, config, period)
            counts = row["counts"]
            check(
                counts["joined"] <= stats["test"]
                if config["small"]
                else counts["joined"] == stats["test"]
            )
            if not config["head"]:
                check(counts["joined"] == counts["eligible"])
            for k in META[:-3]:
                check(counts[k] == runs[0]["counts"][k])
            if config["rate"] == 100:
                check(row == runs[0])
            if label in ("shock", "two", "five", "refuse", "solo"):
                basic = cases["base"][i]
                check(counts["active"] == basic["counts"]["active"])
                if label not in ("two", "five"):
                    check(row["effects"]["blast"] == basic["effects"]["blast"])


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT_SHA)
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        "--archives",
        nargs="?",
        type=Path,
        const=ROOT / "artifacts",
        metavar="ARCHIVE_DIR",
    )
    data = verify()
    source = parser.parse_args().replay
    if source is not None:
        check(encode(replay(source)) == encode(data))
    for name, item in data["markets"].items():
        print(
            name,
            {
                m: (r["alerts"], r["served"])
                for m, r in item["cases"]["base"][0]["effects"].items()
            },
        )
