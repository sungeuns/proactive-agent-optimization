"""Frozen merchant layouts learned from pre-period purchase incidence only."""

import hashlib
import itertools
import json
import re
import sys
from collections import Counter, defaultdict

from . import catch_pool_history as hist

ROOT, need, encode = hist.ROOT, hist.need, hist.encode
FILE = ROOT / "results/measured/catch-pool-layout.json"
PLAN = ROOT / "research/catch-pool-layout-plan.ko.md"
METHODS = ("popular", "anchor", "swap")
WIDTH = 100
FOLDS = 100


def scan(rows):
    invoices = defaultdict(set)

    def log():
        for row in rows:
            invoice, code, qty, when, price, country = row
            if (
                (when.date() - hist.START).days < -7
                and country == "United Kingdom"
                and not invoice.upper().startswith("C")
                and qty > 0
                and price > 0
                and re.fullmatch("[0-9]{5}[A-Za-z]*", code)
            ):
                invoices[invoice].add(code)
            yield row

    counts, prior, groups, days = hist.source(log())
    masks = defaultdict(int)
    for i, names in enumerate(invoices.values()):
        for s in names:
            masks[s] |= 1 << i
    need({k: v.bit_count() for k, v in masks.items()} == prior)
    return counts, prior, groups, days, dict(masks), len(invoices)


def anchor(rank, masks, width=WIDTH):
    """One anchor per page. Input order breaks ties and supplies fallback items."""
    left = list(rank)
    result = []
    while left:
        key = left[0]
        seed = masks[key]
        total = seed.bit_count()

        def similarity(s, seed=seed, total=total):
            same = (seed & masks[s]).bit_count()
            return -2 * same / (total + masks[s].bit_count()) if same >= 3 else 0

        page = [key, *sorted(left[1:], key=similarity)[: width - 1]]
        members = set(page)
        result.extend(page)
        left = [s for s in left if s not in members]
    return result


def except_one(page, masks):
    """Return the union and each position's leave-one-out union."""
    prior = [0]
    for s in page:
        prior.append(prior[-1] | masks[s])
    total = prior.pop()
    after = 0
    for i in reversed(range(len(page))):
        prior[i] |= after
        after |= masks[page[i]]
    return total, prior


def visits(rank, masks, width=WIDTH):
    return sum(
        except_one(rank[i : i + width], masks)[0].bit_count()
        for i in range(0, len(rank), width)
    )


def swap(rank, masks, width=WIDTH, steps=4):
    blocks = [rank[i : i + width] for i in range(0, len(rank), width)]
    moves = 0
    for left, right in itertools.pairwise(blocks):
        for _ in range(steps):
            a, skip_a = except_one(left, masks)
            b, skip_b = except_one(right, masks)
            best = a.bit_count() + b.bit_count()
            arg = None
            for i, name in enumerate(left):
                for j, other in enumerate(right):
                    value = (skip_a[i] | masks[other]).bit_count() + (
                        skip_b[j] | masks[name]
                    ).bit_count()
                    if value < best:
                        best = value
                        arg = (i, j)
            if arg is None:
                break
            i, j = arg
            left[i], right[j] = right[j], left[i]
            moves += 1
    return [s for page in blocks for s in page], moves


def fit(masks):
    rank = sorted(masks, key=lambda s: (-masks[s].bit_count(), s))
    changed, moves = swap(rank, masks)
    groups = {"popular": rank, "anchor": anchor(rank, masks), "swap": changed}
    for names in groups.values():
        need(len(names) == len(masks) and set(names) == masks.keys())
    costs = {k: visits(v, masks) for k, v in groups.items()}
    need(costs["swap"] + moves <= costs["popular"])
    return groups, {"moves": moves, "visits": costs}


def fold(invoice):
    return int(hashlib.sha256(("pool:" + invoice).encode()).hexdigest(), 16) % FOLDS


def selected(t, groups, days, prior, keys):
    head = set(sorted(prior, key=lambda s: (-prior[s], s))[:100])
    buckets = [[] for _ in range(FOLDS)]
    samples = {k: [] for k in hist.LABELS}
    for d in range(t - 7, t):
        new = sorted(days[d].keys() - prior.keys())
        for names in keys.values():
            names.extend(new)
        for invoice, cart in sorted(groups[d].items()):
            prior.update(cart.keys())
            basket = {
                s: sum(
                    len(p) == 1
                    and len(days[j].get(s, ())) == 1
                    and min(days[j][s]) < min(p)
                    for j in range(t, t + 7)
                )
                for s, p in cart.items()
            }
            block = fold(invoice)
            buckets[block].append(basket)
            for name, limit in (("all", 100), ("tenth", 10), ("hundredth", 1)):
                if block < limit:
                    samples[name].append(basket)
            for name, want in (("head", True), ("tail", False)):
                part = {s: v for s, v in basket.items() if (s in head) == want}
                if part:
                    samples[name].append(part)
    return head, buckets, samples


def compare(baskets, layouts, head):
    summary = hist.cost(baskets, layouts, head)
    better = {m: [0, 0, 0] for m in METHODS[1:]}
    for basket in baskets:
        counts = [len({layouts[k][0][s] for s in basket}) for k in METHODS]
        for k, n in zip(METHODS[1:], counts[1:], strict=True):
            better[k][int(n >= counts[0]) + int(n > counts[0])] += 1
    return summary | {"pairs": better}


def summarize(rows, original):
    counts, prior, groups, days, masks, n = scan(rows)
    need(counts == original["counts"])
    keys, training = fit(masks)
    training["invoices"] = n
    first = {k: tuple(v) for k, v in keys.items()}
    byfold = [[0] * 4 for _ in range(FOLDS)]
    history = []
    size = len(masks)
    for w, ref in enumerate(original["history"]):
        head, buckets, samples = selected(w * 7, groups, days, prior, keys)
        layouts = {k: hist.layout(v, WIDTH) for k, v in keys.items()}
        for k, (by, lengths) in layouts.items():
            need(
                tuple(keys[k][:size]) == first[k]
                and keys[k][size:] == keys["popular"][size:]
            )
            need(
                by.keys() == prior.keys()
                and sum(lengths.values()) == len(prior) == len(keys[k])
            )
            need(lengths == layouts["popular"][1] and max(lengths.values()) <= WIDTH)
        summary = {k: compare(v, layouts, head) for k, v in samples.items()}
        for k, result in summary.items():
            need(
                result["base"] == ref[k]["base"]
                and result["popular"] == ref[k]["popular"]
            )
        for i, baskets in enumerate(buckets):
            byfold[i][0] += sum((len(b) + WIDTH - 1) // WIDTH for b in baskets)
            for j, k in enumerate(METHODS, 1):
                byfold[i][j] += len({layouts[k][0][s] for b in baskets for s in b})
        history.append(summary)
    return {
        "plan": hist.digest(PLAN),
        "source": hist.PIN,
        "training": training,
        "history": history,
        "folds": byfold,
    }


PIN = "cb2714ddb1df63dc742f236b548f856203b6d5773a9929c754e98515922eff3c"


def check(result, orig):
    need(set(result) == {"base", "pairs", *METHODS})
    need(result["popular"] == orig["popular"] and result["base"] == orig["base"])
    need(set(result["pairs"]) == set(METHODS[1:]))
    b = result["base"]
    for k in METHODS[1:]:
        row = result[k]
        hist.nonnegative(row, hist.PUBLIC)
        need(
            row["groups"] == orig["popular"]["groups"]
            and row["catalog"] == orig["popular"]["catalog"]
        )
        need(b["union"] <= row["active"] <= min(row["groups"], row["local"]))
        need(b["unique"] <= row["slots"] <= min(row["catalog"], WIDTH * row["active"]))
        need(b["personal"] <= row["local"] <= b["wanted"])
        need(b["wanted"] <= row["local_slots"] <= row["local"] * WIDTH)
        need(b["agents"] <= row["chosen"] <= b["personal_one"])
        need(row["hits"] <= min(7 * row["chosen"], b["signals"]))
        split = result["pairs"][k]
        need(
            len(split) == 3
            and all(type(n) is int and n >= 0 for n in split)
            and sum(split) == b["agents"]
        )


def verify(data):
    old = json.loads(hist.FILE.read_bytes())
    prior = hist.verify(old)
    need(set(data) == {"source", "plan", "history", "training", "folds"})
    need(data["source"] == hist.PIN and data["plan"] == hist.digest(PLAN))
    train = data["training"]
    need(set(train) == {"invoices", "moves", "visits"})
    hist.nonnegative(train["visits"], METHODS)
    need(0 < train["invoices"] <= old["counts"]["training_pairs"])
    need(0 <= train["moves"] <= 4 * ((old["counts"]["training_catalog"] - 1) // WIDTH))
    need(train["visits"]["swap"] + train["moves"] <= train["visits"]["popular"])
    combine = {key: {k: Counter() for k in METHODS} for key in hist.LABELS}
    for current, initial in zip(data["history"], old["history"], strict=True):
        need(set(current) == set(hist.LABELS))
        for key, entry in current.items():
            check(entry, initial[key])
            for m in METHODS:
                combine[key][m].update(entry[m])
    need(len(data["folds"]) == FOLDS)
    for row in data["folds"]:
        need(len(row) == 4 and all(type(n) is int and n >= 0 for n in row))
    need(sum(row[0] for row in data["folds"]) == prior["all"]["base"]["personal"])
    need(
        data["folds"][0]
        == [
            prior["hundredth"]["base"]["personal"],
            *(combine["hundredth"][m]["active"] for m in METHODS),
        ]
    )
    need(hist.digest(FILE) == PIN and FILE.read_bytes() == encode(data) + b"\n")
    return combine


def main():
    need(sys.argv[1:] in ([], ["--replay"]))
    data = json.loads(FILE.read_bytes())
    combined = verify(data)
    if sys.argv[1:]:
        need(
            summarize(hist.retail.read_orders(), json.loads(hist.FILE.read_bytes()))
            == data
        )
        print("Public order layouts reproduced")
    print(encode(combined).decode())


if __name__ == "__main__":
    main()
