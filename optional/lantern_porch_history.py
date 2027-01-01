"""Replay paired first and final pre-purchase unit prices from local REES46 files."""

import argparse
import gzip
import json
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path

from . import lantern_pledge_history as history

REPORT = history.REPORT.with_name("lantern-porch-history.json")
PLAN = history.PLAN.with_name("lantern-porch-history-plan.ko.md")
PIN = "f881fff0f414f79ceeaf40413679960b4991c5bcc59d68e442387bdfc5308f3e"
DAY = 86400
AGES = (5, 30, 60, 300, 1800, 3600, DAY)
STEPS = ("first", "latest", "drop", "first_drop", "view", "cart", "both", "changed")
PROBES = ("next", "recent", "within300", "before60", "before300", "before3600")
SIGNALS = ("difference", "discount")
NAMES = ("coverage", *STEPS, *PROBES, *SIGNALS, *(str(t) for t in AGES))


def require(ok):
    if not ok:
        raise ValueError("Inconsistent purchase comparison")


def blank():
    return {key: Counter() for key in NAMES}


def compare(record, price, sale):
    diff = sale - price
    marker = "same" if diff == 0 else "up" if diff > 0 else "down"
    record[marker] += 1
    if abs(diff) == 1:
        record[marker + "1"] += 1
    if diff and abs(diff) * 100 >= price * 5:
        record[marker + "5"] += 1


def probes(data, tape, last, t, own, sale):
    """Only later views. No same-second ties or purchases enter the price series."""
    left = bisect_left(tape, (last + 1,))
    right = bisect_left(tape, (t,)) - 1
    selected = {}
    available = False
    for pos in range(left, right + 1):
        stamp, seen = tape[pos]
        if seen:
            available = True
            if own != seen and "difference" not in selected:
                selected["difference"] = (stamp, seen)
            if 100 * seen <= 95 * own:
                selected["discount"] = (stamp, seen)
                break
    for key in SIGNALS:
        rec = data[key]
        if available:
            rec["known"] += 1
        price = own
        if key in selected:
            stamp, price = selected[key]
            rec["moved"] += 1
            for lead in (60, 300, 3600):
                if t - stamp >= lead:
                    rec[str(lead)] += 1
            if 100 * sale <= 95 * own:
                rec["still"] += 1
            if own == sale:
                rec["spoiled"] += 1
            elif price == sale:
                rec["fixed"] += 1
        compare(rec, price, sale)
    for key in PROBES:
        rec = data[key]
        idx = right
        if key == "next":
            idx = left
        elif key.startswith("before"):
            idx = bisect_left(tape, (t - int(key[6:]) + 1,)) - 1
        price = own
        if left <= idx <= right and (key != "within300" or t - tape[idx][0] <= 300):
            value = tape[idx][1]
            if value:
                rec["known"] += 1
                price = value
                if own != price:
                    rec["moved"] += 1
                    if own == sale:
                        rec["spoiled"] += 1
                    elif price == sale:
                        rec["fixed"] += 1
            else:
                rec["unknown"] += 1
        compare(rec, price, sale)


def account(rows, start, data, tape=()):
    """One user on one SKU. Rows are seconds, event ids and integer cents."""
    rows.sort()
    cover = data["coverage"]
    past = []
    for t, events in groupby(rows, key=lambda r: r[0]):
        prices = []
        sales = []
        mask = 0
        for _, kind, price in events:
            if kind == 2:
                sales.append(price)
            else:
                prices.append(price)
                mask |= 1 << kind
        if not sales:
            past.append((t, history.one(prices), mask))
            continue
        cover["purchase_rows"] += len(sales)
        cover["purchases"] += 1
        obs = past[bisect_left(past, (t - DAY,)) :]
        past.clear()
        if t < start + DAY:
            cover["left"] += 1
            continue
        cover["retained"] += 1
        if prices:
            cover["simultaneous"] += 1
            if not obs:
                cover["simultaneous_only"] += 1
        sale = history.one(sales)
        if not sale:
            cover["sale_unknown"] += 1
            continue
        if not obs:
            cover["no_prior"] += 1
            continue
        a = obs[0][1]
        last, b, action = obs[-1]
        if not (a and b):
            cover["prior_unknown"] += 1
            continue
        cover["paired"] += 1
        probes(data, tape, last, t, b, sale)
        if len(obs) > 1:
            cover["several"] += 1
        if a != b:
            compare(data["changed"], b, sale)
        cover[
            "both_match"
            if a == b == sale
            else "first_match"
            if a == sale
            else "latest_match"
            if b == sale
            else "neither"
        ] += 1
        compare(data["first"], a, sale)
        compare(data["latest"], b, sale)
        compare(data[("view", "cart", "both")[action - 1]], b, sale)
        for age in AGES:
            if t - last <= age:
                compare(data[str(age)], b, sale)
                break
        first_drop = next((v for _, v, _ in obs[1:] if 0 < 100 * v <= 95 * a), 0)
        for group, price in (("first_drop", first_drop), ("drop", b)):
            if 0 < 100 * price <= 95 * a:
                compare(data[group], price, sale)
                if 100 * sale > 95 * a:
                    cover[group + "_lost"] += 1
                if sale >= a:
                    cover[group + "_back"] += 1


def product(rows, start, data):
    """Only sort accounts with a purchase. No person codes are exported."""
    users = {u: [] for _, k, u, _ in rows if k == 2}
    if not users:
        return
    for t, k, u, p in rows:
        if u in users:
            users[u].append((t, k, p))
    views = sorted((t, price) for t, k, _, price in rows if k == 0)
    tape = [
        (stamp, history.one(p for _, p in events))
        for stamp, events in groupby(views, key=lambda v: v[0])
    ]
    for values in users.values():
        account(values, start, data, tape)


def replay(job):
    root, key = job
    rel, pin, start, _ = history.old.src.SOURCES[key]
    path = root / Path(rel).name
    require(history.digest(path) == pin)
    by_product = defaultdict(list)
    initial = date.fromisoformat(start)
    offsets = {
        (initial + timedelta(days=i)).isoformat().encode(): DAY * i
        for i in range(-1, 200)
    }
    data = blank()
    first = 10**12
    with gzip.open(path, "rb") as stream:
        require(next(stream).rstrip() == history.old.src.p.HEADER.encode())
        for raw in stream:
            data["coverage"]["rows"] += 1
            stamp, event, sku, rest = raw.split(b",", 3)
            if event not in history.TYPES:
                continue
            _, amount, user, _ = rest.rsplit(b",", 3)
            t = (
                offsets[stamp[:10]]
                + 3600 * int(stamp[11:13])
                + 60 * int(stamp[14:16])
                + int(stamp[17:19])
            )
            first = min(first, t)
            by_product[int(sku)].append(
                (t, history.TYPES[event], int(user), history.parse_price(amount))
            )
    for rows in by_product.values():
        product(rows, first, data)
    return key, data


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, k) for k in history.old.src.SOURCES]))
    return {"plan": history.digest(PLAN), "source": history.PIN, "parts": parts}


def combine(doc, exclude=()):
    data = blank()
    for key, part in doc["parts"].items():
        if key not in exclude:
            for name in NAMES:
                data[name].update(part[name])
    return data


def size(row):
    return sum(row.get(k, 0) for k in ("same", "up", "down"))


def raw(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


MEASURES = {"same", "up", "down", "up1", "down1", "up5", "down5"}
COVERAGE = {
    "rows",
    "purchase_rows",
    "purchases",
    "left",
    "retained",
    "simultaneous",
    "simultaneous_only",
    "sale_unknown",
    "no_prior",
    "prior_unknown",
    "paired",
    "several",
    "both_match",
    "first_match",
    "latest_match",
    "neither",
    "first_drop_lost",
    "first_drop_back",
    "drop_lost",
    "drop_back",
}


def verify_part(part, total):
    require(type(part) is dict and set(part) == set(NAMES))
    for name, counts in part.items():
        require(type(counts) in (dict, Counter))
        allowed = COVERAGE if name == "coverage" else MEASURES
        if name in SIGNALS:
            allowed = allowed | {"60", "300", "3600", "still"}
        if name in (*PROBES, *SIGNALS):
            allowed = allowed | {"unknown", "known", "moved", "fixed", "spoiled"}
        require(set(counts) <= allowed)
        require(all(type(n) is int and n > 0 for n in counts.values()))
        if name != "coverage":
            for sign in ("up", "down"):
                for tag in ("1", "5"):
                    require(counts.get(sign + tag, 0) <= counts.get(sign, 0))
    c = Counter(part["coverage"])
    require(total == c["rows"] >= c["purchase_rows"] >= c["purchases"])
    require(c["purchases"] == c["left"] + c["retained"])
    require(
        c["retained"]
        == c["sale_unknown"] + c["no_prior"] + c["prior_unknown"] + c["paired"]
    )
    require(c["simultaneous_only"] <= c["simultaneous"] <= c["retained"])
    require(c["simultaneous_only"] <= c["no_prior"] + c["sale_unknown"])
    require(
        c["paired"]
        == c["both_match"] + c["first_match"] + c["latest_match"] + c["neither"]
    )
    require(size(part["first"]) == size(part["latest"]) == c["paired"])
    for key in ("first", "latest"):
        require(part[key].get("same", 0) == c["both_match"] + c[key + "_match"])
    for subsets in (("view", "cart", "both"), tuple(map(str, AGES))):
        require(
            Counter(part["latest"])
            == sum((Counter(part[m]) for m in subsets), Counter())
        )
    changed = size(part["changed"])
    require(
        c["first_match"] + c["latest_match"]
        <= changed
        <= min(c["paired"] - c["both_match"], c["several"])
    )
    require(part["changed"].get("same", 0) == c["latest_match"])
    require(
        Counter(part["drop"]) <= Counter(part["changed"]) <= Counter(part["latest"])
    )
    require(size(part["drop"]) <= size(part["first_drop"]) <= c["several"])
    matched = part["latest"].get("same", 0)
    offered = {}
    for key in (*PROBES, *SIGNALS):
        probe = Counter(part[key])
        offered[key] = probe["known"] + probe["unknown"]
        require(size(probe) == c["paired"] >= offered[key])
        require(probe["fixed"] + probe["spoiled"] <= probe["moved"] <= probe["known"])
        require(probe["same"] == matched + probe["fixed"] - probe["spoiled"])
        require(probe["fixed"] <= c["paired"] - matched and probe["spoiled"] <= matched)
    require(offered["next"] == offered["recent"] >= offered["within300"])
    require(
        offered["recent"]
        >= offered["before60"]
        >= offered["before300"]
        >= offered["before3600"]
    )
    require(offered["difference"] == offered["discount"] <= offered["recent"])
    for key in SIGNALS:
        signal = Counter(part[key])
        require(signal["moved"] >= signal["60"] >= signal["300"] >= signal["3600"])
        require(signal["still"] <= signal["moved"] and not signal["unknown"])
        require(signal["still"] <= part["latest"].get("down5", 0))
    require(part["discount"].get("moved", 0) <= part["difference"].get("moved", 0))
    require(part["discount"].get("fixed", 0) <= part["discount"].get("still", 0))
    for group in ("drop", "first_drop"):
        require(c[group + "_back"] <= c[group + "_lost"] <= part[group].get("up", 0))
        require(c[group + "_back"] <= part[group].get("up5", 0))
        require(size(part[group]) - c[group + "_lost"] <= part["first"].get("down5", 0))
    for suffix in ("_lost", "_back"):
        require(c["drop" + suffix] <= c["first_drop" + suffix])


def verify(doc):
    src = history.load()
    require(type(doc) is dict and set(doc) == {"parts", "plan", "source"})
    require(doc["plan"] == history.digest(PLAN) and doc["source"] == history.PIN)
    require(type(doc["parts"]) is dict and set(doc["parts"]) == set(src["parts"]))
    for name, part in doc["parts"].items():
        verify_part(part, src["parts"][name]["rows"])


def load():
    require(history.digest(REPORT) == PIN)
    doc = json.loads(REPORT.read_bytes())
    verify(doc)
    require(raw(doc) == REPORT.read_bytes())
    return doc


def cumulative(data):
    """Add disjoint age bands into inclusive prior-observation windows."""
    out = Counter()
    for age in AGES:
        out.update(data[str(age)])
        yield age, out.copy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    doc = load()
    if args.archives is not None:
        actual = collect(args.archives, args.workers)
        verify(actual)
        require(raw(actual) == raw(doc))
        print("Six local archives match the anonymous counts.")
    for skip in ((), ("nov",)):
        data = combine(doc, skip)
        print("excluding", skip, dict(data["coverage"]))
        for k in (*STEPS, *PROBES, *SIGNALS):
            print(k, size(data[k]), dict(data[k]))
        for age, row in cumulative(data):
            print(age, size(row), dict(row))


if __name__ == "__main__":
    main()
