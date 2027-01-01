"""Compare equivalent HTML/JSON regional prices and demand across independent hosts."""

import json
from collections import Counter
from itertools import pairwise
from math import expm1, log1p
from xml.etree import ElementTree

from . import lantern_route_trial as trial
from .lantern_route_trial import CAPS, ROOT, SAMPLES, canonical, exact, need, route

OUT = ROOT / "results/lantern-route-feed.json"
HOSTS = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024)
MODES = ("all", "current", "pair", "always")


def regions(old, state, mode):
    """Only the seller snapshots, without a list of subscribers."""
    need(mode in MODES)
    current = route.partition(state)
    after = route.prices(state)
    if old is None or mode == "all":
        return [[f"{a:05}", f"{b:05}", z, after[z]] for a, b, z in current]
    prev = route.partition(old)
    before = route.prices(old)
    points = sorted({a for a, b, z in prev + current} | {100000})
    segments = []
    for a, stop in pairwise(points):
        key = f"{a:05}"
        z = route.locate(current, key)
        prior = before[route.locate(prev, key)]
        if prior <= after[z]:
            continue
        details = [z, after[z]]
        if mode == "pair":
            details.append(prior)
        last = f"{stop - 1:05}"
        if segments and segments[-1][2:] == details and int(segments[-1][1]) + 1 == a:
            segments[-1][1] = last
        else:
            segments.append([key, last, *details])
    return segments


def read_table(rows, fmt):
    if fmt == "json":
        wire = route.encode(rows)
        read = json.loads(wire)
    else:
        need(fmt == "html")
        table = ElementTree.Element("table")
        for row in rows:
            tr = ElementTree.SubElement(table, "tr")
            for cell in row:
                ElementTree.SubElement(tr, "td").text = str(cell)
        wire = ElementTree.tostring(table, encoding="utf-8")
        # Only read back a table just generated from the pinned synthetic record.
        body = [[cell.text for cell in tr] for tr in ElementTree.fromstring(wire)]
        read = [row[:2] + list(map(int, row[2:])) for row in body]
    exact(read, rows)
    return read, len(wire)


def compare(data, mode, fmt):
    previous = None
    last = {}
    truth = {}
    score = Counter(correct=0, wrong=0, missed=0)
    for row in data["rows"]:
        packet = row["public"][1][0]
        state = packet["state"]
        entries = regions(previous, state, mode)
        previous = state
        if entries:
            entries, length = read_table(entries, fmt)
            score.update(tables=1, rows=len(entries), table_bytes=length)
        proofs = {r["zone"]: r["cart"] for r in packet["receipts"]}
        for code, obs in zip(SAMPLES, row["truth"], strict=True):
            raw = obs[1]
            total = int(raw["cart"]["totals"]["total_price"])
            match = [line for line in entries if line[0] <= code <= line[1]]
            first = code not in truth
            falling = not first and total < truth[code]
            need(len(match) == int(first or mode == "all" or falling))
            if match:
                line = match[0]
                exact(line[2:4], [raw["zone"], total])
                if falling:
                    exact(proofs[line[2]], raw["cart"])
                if mode == "pair" and not first:
                    exact(line[4], truth[code])
                for cap in CAPS:
                    expected = not first and total <= cap < truth[code]
                    if first:
                        offer = False
                    elif mode == "pair":
                        offer = total <= cap < line[4]
                    elif mode == "all":
                        offer = total <= cap < last[code]
                    elif mode == "current":
                        offer = total <= cap and (last[code] > cap or total == cap)
                    else:
                        offer = total <= cap
                    score.update(
                        correct=int(offer and expected),
                        wrong=int(offer and not expected),
                        missed=int(expected and not offer),
                    )
                last[code] = total
            truth[code] = total
    return dict(score)


def distribution(data):
    batches = []
    stages = 0
    for row in data["rows"]:
        buckets = {}
        for hit in row["agent"][1]["ready"]:
            key = hit["slot"]
            code = SAMPLES[int(key[1:3])]
            limit = CAPS[int(key[4:])]
            z = row["truth"][SAMPLES.index(code)][1]["zone"]
            buckets.setdefault(z, []).append((code, limit))
        stages += int(bool(buckets))
        batches.extend(buckets.values())
    return batches, stages


def expected(hist, hosts, copies):
    need(hosts > 0 and copies > 0)
    if hosts == 1:
        return sum(hist.values())
    return sum(
        count * hosts * -expm1(k * copies * log1p(-1 / hosts))
        for k, count in hist.items()
    )


def first_host(hist, copies, goal):
    if copies * sum(k * v for k, v in hist.items()) <= goal:
        return None
    lo, hi = 0, 1
    while expected(hist, hi, copies) < goal:
        lo, hi = hi, 2 * hi
    while hi > lo + 1:
        mid = (lo + hi) // 2
        if expected(hist, mid, copies) >= goal:
            hi = mid
        else:
            lo = mid
    return hi


def cost(data, totals):
    batches, stages = distribution(data)
    hist = Counter(map(len, batches))
    exact(len(batches), totals["requested"])
    exact(sum(map(len, batches)), totals["hits"])
    carts = totals["checks"]
    wp = carts + totals["snapshot"]
    shared = len(data["rows"]) + stages

    def view(n):
        return [round(n, 3), round(n / carts, 3), round((n + shared) / wp, 3)]

    out = {
        "batches": {str(n): hist[n] for n in sorted(hist)},
        "shared_reads": shared,
        "public": [carts, wp],
    }
    for idx, name in enumerate(("postcode", "budget")):
        out[name] = view(sum(len({entry[idx] for entry in batch}) for batch in batches))
    for copies in (1, 10):
        out[str(copies)] = {
            "hosts": {str(n): view(expected(hist, n, copies)) for n in HOSTS},
            "individual": view(totals["hits"] * copies),
            "break_even": {
                str(x): [
                    first_host(hist, copies, carts * x),
                    first_host(hist, copies, wp * x - shared),
                ]
                for x in (10, 100)
            },
        }
    return out


def model():
    data = trial.load()
    totals = trial.metrics(data)["totals"]
    table = {fmt: {m: compare(data, m, fmt) for m in MODES} for fmt in ("html", "json")}
    for mode in MODES:
        a, b = (table[fmt][mode] for fmt in ("html", "json"))
        exact(
            {k: v for k, v in a.items() if k != "table_bytes"},
            {k: v for k, v in b.items() if k != "table_bytes"},
        )
        exact(a["correct"] + a["missed"], totals["hits"])
    return {"tables": table, "cost": cost(data, totals)}


if __name__ == "__main__":
    summary = model()
    exact(canonical(summary) == OUT.read_bytes(), True)
    print(summary["tables"])
    for name in ("1", "10"):
        print(name, summary["cost"][name])
