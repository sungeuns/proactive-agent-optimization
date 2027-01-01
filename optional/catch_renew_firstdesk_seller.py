"""Reconcile native fee, expiry and pagination evidence for the disposable shop."""

import itertools
import json
import re
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstdesk_seller_trial as trial

ROOT = trial.ROOT
OUT = ROOT / "results/catch-renew-firstdesk-seller.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "997b77d3f6a7b97d4d4a7da396123dbe54a18c7c6efd41d0393a6b943e263d9e"


def need(value):
    if not value:
        raise ValueError("Native seller proof failed")


def same(actual, expected):
    def encoded(v):
        return json.dumps(v, sort_keys=True, allow_nan=False, separators=(",", ":"))

    need(encoded(actual) == encoded(expected))


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def products(missing=None, expensive=None):
    return [
        [i, 95000 + int(i == expensive), True, True] for i in range(10) if i != missing
    ]


def count_pages(n, width):
    return (n + width - 1) // width


def expect_page(rec, width, p, truth, t):
    a, b, codes, amount, total, pages, digest, rows = rec
    need(type(a) is int and type(b) is int and t <= a <= b)
    same(codes, [200])
    need(type(amount) is int and amount > 0 and re.fullmatch("[0-9a-f]{64}", digest))
    same([total, pages], [len(truth), count_pages(len(truth), width)])
    same(rows, truth[width * (p - 1) : width * p])
    return b


def fields(records):
    return [row for rec in records for row in rec[-1]]


def costs(records):
    return sum(rec[3] for rec in records)


def terms(publish, ttl, t):
    at, end = publish["at"], publish["until"]
    need(
        type(at) is int
        and type(end) is int
        and t <= at < end
        and ttl - 2 <= end - at <= ttl
    )
    return at, end


def observe(record, expected, t, is_new):
    slot, a, b, status, amount, lines, ext = record
    need(slot == 0 and t <= a <= b and amount > 0 and ext == [])
    same(status, [200, 200, 201, 200] if is_new else [200])
    same(lines, [expected])
    return b


def witness(trial_record):
    current = 0
    hashes = []
    deadlines = []
    for key, fee, ttl in trial.CONTROLS:
        r = trial_record[key]
        at, end = terms(r["commit"], ttl, current)
        expected = products()
        if key == "held":
            expected[0][2] = False
        stamp = expect_page(r["page"], 100, 1, expected, at)
        if key != "held":
            hashes.append(r["page"][6])
            deadlines.append(end)
        err = ["woocommerce_rest_product_out_of_stock"] if key == "held" else []
        truth = [95000, 0, fee, 95000 + fee, err]
        current = observe(r["cart"], truth, stamp, key == "initial")
        if key == "held":
            current = expect_page(r["hidden"], 100, 1, products(0), current)
        else:
            current = observe(r["fresh"], truth, current, True)
        need(current < end)
    need(len(set(deadlines)) == len(deadlines) == 4)
    need(len(set(hashes)) == 1)
    need(trial_record["late"]["page"][0] > deadlines[-1])
    for name in ("late", "settled"):
        r = trial_record[name]
        if name == "settled":
            need(trial_record["cleanup"] >= current)
            current = trial_record["cleanup"]
        price = 120000
        fee = 0
        stamp = expect_page(
            r["page"], 100, 1, [[i, price, True, False] for i in range(10)], current
        )
        truth = [price, 0, fee, price + fee, []]
        current = observe(r["cart"], truth, stamp, False)
        current = observe(r["fresh"], truth, current, True)
    return current


def states(records, kind, order, t):
    versions = {}
    for r, slot in zip(records, order, strict=True):
        need(r["slot"] == slot)
        truth = products(missing=slot) if kind == "stock" else products(expensive=slot)
        t, end = terms(r["commit"], 300, t)
        widths = trial.SIZES if order[0] == 0 else trial.SIZES[::-1]
        for width in widths:
            pages = r["pages"][str(width)]
            need(len(pages) == count_pages(len(truth), width))
            for i, page in enumerate(pages, 1):
                t = expect_page(page, width, i, truth, t)
            need(t < end)
        versions[slot] = r["pages"]
    return versions, t


def stats(mixed, stable):
    n = len(stable)
    merged = fields(mixed)
    truth = fields(stable)
    need(len(merged) == len(truth))
    need(all(p[4] == len(truth) and p[5] == n for p in mixed))
    ids = [row[0] for row in merged]
    duplicate = bool(sorted(set(ids)) != ids)
    head = mixed[0][6] != stable[0][6]
    ids_seen = {i for i, p, available, _ in merged if available and p + 5000 <= 100000}
    target = {i for i, p, available, _ in truth if available and p + 5000 <= 100000}
    wrong = merged != truth
    need(wrong == bool(ids_seen != target or duplicate))
    # The first page was observed before the write. For the 'first' policy,
    # reuse the newly read page and refetch only the rest if necessary.
    retry = duplicate or head
    return Counter(
        visits=1,
        pages=n,
        bytes=costs(mixed),
        wrong=int(wrong),
        missed=len(target - ids_seen),
        excess=len(ids_seen - target),
        unsorted=int(duplicate),
        wrongSorted=int(wrong and not duplicate),
        sortedRetryGET=n + n * int(duplicate),
        headChanged=int(head),
        wrongAfterHead=int(wrong and not retry),
        headRetryGET=n + 1 + (n - 1) * int(retry),
        headRetryBytes=costs(mixed)
        + costs(stable[:1])
        + (costs(stable[1:]) if retry else 0),
        rereadPrefixGET=n + n - 1,
        rereadPrefixBytes=costs(mixed) + costs(stable[:-1]),
        rereadPrefixWrong=int(fields(stable[:-1] + mixed[-1:]) != truth),
    )


def compare(versions):
    result = {}
    for width in trial.SIZES:
        totals = Counter()
        for a, b in itertools.permutations(versions.values(), 2):
            old, new = a[str(width)], b[str(width)]
            if width == 100:
                totals.update(onePage=1, bytes=costs(new), pages=1)
            for i in range(1, len(old)):
                totals.update(stats(old[:i] + new[i:], new))
        result[str(width)] = dict(totals)
    return result


def verify_flip(r, plans, versions, t):
    kind, a, b, width, cut = plans
    old = versions[kind][a][str(width)]
    new = versions[kind][b][str(width)]
    t, until = terms(r["first"], 300, t)
    need(len(r["head"]) == cut and len(r["tail"]) == len(new) - cut)
    for p, rec in enumerate(r["head"], 1):
        t = expect_page(rec, width, p, fields(old), t)
        same(rec[3:], old[p - 1][3:])
    need(t < until)
    t, until = terms(r["second"], 300, t)
    for p, rec in enumerate(r["tail"], cut + 1):
        t = expect_page(rec, width, p, fields(new), t)
        same(rec[3:], new[p - 1][3:])
    t = expect_page(r["again"], width, 1, fields(new), t)
    same(r["again"][3:], new[0][3:])
    t = expect_page(r["full"], 100, 1, fields(new), t)
    need(t < until)
    return dict(stats(r["head"] + r["tail"], new)), t


def store(data, zone):
    version = data["version"]
    need(
        version["wordpress"] == "7.2"
        and version["woocommerce"] == "11.4.1"
        and version["timezone"] == zone
    )
    same(data["orders"], [0])
    t = witness(data["controls"])
    versions = {}
    order = list(range(10))[:: 1 if zone == "UTC" else -1]
    for kind in trial.PATTERNS:
        versions[kind], t = states(data["patterns"][kind], kind, order, t)
    flips = []
    for rec, pattern in zip(data["flips"], trial.TRANSITIONS, strict=True):
        checked, t = verify_flip(rec, pattern, versions, t)
        flips.append(checked)
    return {
        "measuredWritesBetweenPages": flips,
        "combinations": {k: compare(v) for k, v in versions.items()},
    }


def summarize(data):
    same(data["sources"], trial.sources())
    left, right = data["stores"]
    one, two = store(left, "UTC"), store(right, "Asia/Seoul")
    same(one, two)
    return {
        "scope": "Two isolated WooCommerce replicas. Page combinations shown once, not pooled.",
        "orders": 0,
        **one,
    }


WIDE = RAW.with_name("catch-renew-firstdesk-seller-pages.json")
WIDE_PIN = "5daabde74c0eeb1e7d40981da39cb835772af315a916b5509f0ecc3f24bfa559"


def catalog(stock, pivot):
    return [
        [i, 95000 + int(i == pivot)] for i in range(205) if not (stock and i == pivot)
    ]


def page_result(rec, number, requested, all_rows):
    page, subset, status, total, pages, size, digest, rows, length = rec
    selected = set(requested)
    expected = [r for r in all_rows if not selected or r[0] in selected]
    same([page, subset, status], [number, requested, 200])
    same([total, pages], [len(expected), count_pages(len(expected), 100)])
    same(rows, expected[100 * (page - 1) : 100 * page])
    need(size > 0 and 0 < length <= 1300 and re.fullmatch("[0-9a-f]{64}", digest))
    return rows


def probes(report):
    base = catalog(False, None)
    ids = list(range(205))
    details = []
    for choices, (out, reads) in zip(
        ([3], ids[:100], [-1], ids, []), report["probes"], strict=True
    ):
        n = 0 if choices == [-1] else len(choices or ids)
        same(out, n)
        same(len(reads), 6 if n > 100 else 1)
        for k, rec in enumerate(reads):
            j = k % 3
            page_result(
                rec, 1 if choices else j + 1, choices[j * 100 : (j + 1) * 100], base
            )
        details.append(
            [n, len(reads), max(r[-1] for r in reads), sum(r[5] for r in reads)]
        )
    return details


def challenges(report):
    counters = {key: Counter() for key in ("once", "twice")}
    plans = itertools.product(
        (True, False), (False, True), ((204, 199), (199, 204)), (False, True)
    )
    for (stock, inc, (a, b), twice), record in zip(
        plans, report["trials"], strict=True
    ):
        same([record[k] for k in ("stock", "include", "twice")], [stock, inc, twice])
        reads = record["reads"]
        dup = stock and not inc and a == 199
        same(len(reads), 3 if dup else 6)
        edits = record["edits"]
        schedule = [[0, a], [2, b]] + ([[3, a], [5, b]] if twice and not dup else [])
        same([r[:2] for r in edits], schedule)
        need(all(type(s[2]) is int and s[2] > 0 for s in edits))
        all_ids = list(range(205))
        for k, rec in enumerate(reads):
            if k % 3 == 0:
                rows = []
            j = k % 3
            old = (k < 3 or twice) and j < 2
            rows += page_result(
                rec,
                1 if inc else j + 1,
                all_ids[j * 100 : (j + 1) * 100] if inc else [],
                catalog(stock, a if old else b),
            )
        accepted = twice and not dup
        same(record["outcome"], rows if accepted else None)
        final = catalog(stock, b)
        bad = accepted and rows != final

        def eligible(items):
            return {i for i, c in items if c <= 95000}

        counters["twice" if twice else "once"].update(
            tests=1,
            refused=int(not accepted),
            acceptedWrong=int(bad),
            GET=len(reads),
            excessIfAccepted=len(eligible(rows) - eligible(final)) if accepted else 0,
            missedIfAccepted=len(eligible(final) - eligible(rows)) if accepted else 0,
        )
    return {k: dict(v) for k, v in counters.items()}


def wide_frozen():
    raw = WIDE.read_bytes()
    need(sha256(raw).hexdigest() == WIDE_PIN)
    return json.loads(raw)


def large_summary(report):
    from . import catch_renew_firstdesk_seller_pages as wide

    same(report["sources"], wide.pins())
    same(report["orders"], [0])
    same(report["over"], 400)
    same(report["version"], frozen()["stores"][0]["version"])
    return {
        "scope": "205 items, native PHP dispatch of the reader query, UTC",
        "readerAtMeasurement": report["adapter"],
        "perPage101": report["over"],
        "probesRowsRequestsLongestPathBodyBytes": probes(report),
        "challenges": challenges(report),
    }


def report():
    return {**summarize(frozen()), "large": large_summary(wide_frozen())}


def check():
    result = report()
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()))
