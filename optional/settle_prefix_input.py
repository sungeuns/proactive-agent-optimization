"""Anonymous three-item states, preserving only ordered eligibility and edit patterns."""

import argparse
import hashlib
import json
from calendar import monthrange
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
from multiprocessing import get_context

from optional import settle_history as source

REPORT = source.RESULT.with_name("settle-prefix-input.json")
EXPECTED = "4953b0354cd4c01794c0b6872c0d9bbc3af13e4b836b70e72f884bc394552b4c"
check = source.check
INDEX = tuple(permutations(range(3)))


def encode(order, features):
    return "".join(
        str(sum(1 << j for j, i in enumerate(order) if i in field))
        for field in features
    )


def panel(frames, tags):
    old = next(frames)
    now = next(frames)
    counts = Counter()
    for future in frames:
        for site, book in now.items():
            if site not in old:
                continue
            prev = old[site]
            final = future.get(site, {})
            limit = {i: 9 * p // 10 for i, p in prev.items() if i in book}
            eligible = {i for i, cap in limit.items() if book[i] <= cap}
            if not eligible:
                continue
            for tri in source.base.triples(prev, book, tags):
                if eligible.isdisjoint(tri):
                    continue
                small = {i for i in tri if 1000 * book[i] <= 978 * limit[i]}
                large = {i for i in tri if 10 * book[i] <= 9 * limit[i]}
                marked = {i for i in tri if i in final and book[i] != final[i]}
                gap = {i for i in tri if i not in final}
                for order in permutations(tri):
                    counts[encode(order, (eligible, small, large, marked, gap))] += 1
        old, now = now, future
    return dict(sorted(counts.items()))


def run(key):
    days = monthrange(*map(int, key.split("-")))[1]
    frames = source.base.lab.daily(key, source.PINS[key], days)
    return panel(frames, source.base.lookup())


def combine(data, months, complete=False):
    c = Counter()
    for m in months:
        for label, n in data[m].items():
            if not complete or label[-1] == "0":
                c[label[:-1]] += n
    return c


def verify(data):
    check(hashlib.sha256(source.RESULT.read_bytes()).hexdigest() == source.EXPECTED)
    old = json.loads(source.RESULT.read_bytes())
    check(set(data) == set(old))
    for key, c in data.items():
        counts = Counter()
        for label, n in c.items():
            available, small, large, edited, gap = map(int, label)
            check(
                n > 0
                and 1 <= available <= 7
                and not (small & ~available or large & ~small or edited & gap)
            )
            fields = tuple({i for i in range(3) if int(k) & (1 << i)} for k in label)
            check(all(c.get(encode(order, fields)) == n for order in INDEX))
            prefix = 2 * (available & -available) - 1
            counts["n"] += n
            counts["no_support"] += n * bool(gap)
            counts["relevant"] += n * bool(edited & prefix)
            counts["any_edits"] += n * edited.bit_count()
            counts["single_sku"] += n * (edited & prefix).bit_count()
            counts["n_gap"] += n * bool(gap & prefix)
        check(all(v == old[key]["cases"][k] for k, v in counts.items()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.save or args.replay:
        with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
            d = dict(zip(source.PINS, pool.map(run, source.PINS), strict=True))
        verify(d)
        if args.save:
            REPORT.write_text(json.dumps(d, separators=(",", ":")) + "\n")
        else:
            check(d == json.loads(REPORT.read_bytes()))
    else:
        d = json.loads(REPORT.read_bytes())
    verify(d)
    digest = hashlib.sha256(REPORT.read_bytes()).hexdigest()
    if not args.save:
        check(digest == EXPECTED)
    print(digest, len(combine(d, source.OLD)), sum(combine(d, source.OLD).values()))


if __name__ == "__main__":
    main()
