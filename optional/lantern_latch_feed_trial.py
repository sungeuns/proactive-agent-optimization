"""Offline synthetic TSV projections of local WooCommerce experiments.

Flatten each sample's seller fee into a separate fictional flat-rate product.
Only the independent guest carts supply expected totals and recheck indices.
No feed was received from a merchant. No clock, consent or display is tested.
"""

import hashlib
import json
import subprocess
from collections import Counter
from itertools import combinations, pairwise

from tools import lantern_latch_board as seller
from tools import lantern_latch_snapshot as device

from . import lantern_latch_found as gap
from . import lantern_latch_replay as repeat
from .lantern_route_trial import CAPS, ROOT, SAMPLES, canonical, need

OUT = ROOT / "results/lantern-latch-feed-trial.json"
MIXED = "ba3d0cda396f0efbf42c321bf6db34439fcc60140483ecf01e9cecb513e2700b"
HEADER = "id\tprice\tavailability\tshipping(country:price)"
NODE = """
const {compare} = require('./tools/lantern_latch_feed.js');
const {caps, jobs} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
for (const files of jobs) {
  for (const cap of caps) {
    process.stdout.write(JSON.stringify(compare(files, cap, 'TrialFeed')) + '\\n');
  }
}
"""


def run(jobs, caps):
    data = subprocess.run(
        ["node", "-e", NODE],
        cwd=ROOT,
        input=json.dumps({"caps": caps, "jobs": jobs}),
        check=False,
        text=True,
        capture_output=True,
        timeout=90,
    )
    if data.returncode:
        raise ValueError(data.stderr)
    lines = data.stdout.splitlines()
    need(len(lines) == len(jobs) * len(caps))
    for line in lines:
        rows = json.loads(line)
        indexed = {row["id"]: row for row in rows}
        need(len(rows) == len(indexed))
        yield indexed


def project(state):
    totals = seller.advisory(state, 1)["totals"]
    unit = state["unit"]
    lines = [HEADER]
    for i, code in enumerate(SAMPLES, 1):
        (amount,) = [value for lo, hi, value in totals if lo <= code <= hi]
        need(amount >= unit)
        lines.append(f"L{i}\t{unit} KRW\tin_stock\tKR:{amount - unit} KRW")
    return "\n".join(lines)


def verify(row, path, cap):
    """Reference index is one past the last cart above budget, if now in budget."""
    last = max((n for n, p in enumerate(path, 1) if p > cap), default=0)
    origin = last + 1 if 0 < last < len(path) else None
    need(row["reason"] == "" and row["origin"] == origin)
    need(row["totals"] == path)
    need(row["latestOnly"] is (path[0] > cap >= path[-1]))
    need(row["lastTwo"] is (path[-2] > cap >= path[-1]))
    watch = device.f.parse(row["watchJson"].encode())
    need(watch["seq"] == 1 and watch["cap"] == cap)
    need(watch["expected"] == len(path) and watch["series"] == "TrialFeed")
    need(watch["sku"] == row["id"])
    peaks = [[n, p] for n, p in enumerate(path, 1) if p > max(path[n:], default=0)]
    for field, prefix in (("publicJson", "{"), ("publicHtml", "<table>")):
        need(row[field].startswith(prefix))
        doc = device.resume.read(row[field].encode())
        decision = device.inspect(doc, watch)
        need(decision["origin"] == origin and decision["may_display"] is False)
        need(doc["peaks"] == [["00000", "99999", peaks]])
    return origin


def sampled_positions(length, count, mode):
    """Always include the known baseline and the latest observation."""
    if count >= length:
        return list(range(length))
    if mode == "recent":
        return [0, *range(length - count + 1, length)]
    need(mode == "even")
    return [round(i * (length - 1) / (count - 1)) for i in range(count)]


def sampled_origin(path, cap, positions):
    """In the original numbering, date a drop at its first retained evidence."""
    origin = None
    for a, b in pairwise(positions):
        if path[b] > cap:
            origin = None
        elif path[a] > cap:
            origin = b + 1
    return origin


def measure(groups):
    jobs = []
    truth = []
    stats = Counter()
    for pairs in groups:
        snapshots = [project(state) for state, _ in pairs]
        stats.update(states=len(pairs), controls=len(pairs) * len(SAMPLES))
        for first, end in combinations(range(len(pairs)), 2):
            jobs.append(snapshots[first : end + 1])
            truth.append(
                [
                    [int(r[1]["cart"]["totals"]["total_price"]) for r in samples]
                    for samples in zip(
                        *(t for _, t in pairs[first : end + 1]), strict=True
                    )
                ]
            )
    output = run(jobs, CAPS)
    stats["windows"] = len(jobs)
    # Sensitivity only. Sample the complete cart paths, not clock time or user data.
    counts = {
        f"{mode}_{n}": Counter(exact=0, early=0, late=0, missed=0)
        for n in (2, 3, 4, 8, 16, 33)
        for mode in ("recent", "even")
    }
    for paths in truth:
        need(len(paths) == len(SAMPLES))
        public = {}
        selections = {
            f"{mode}_{n}": sampled_positions(len(paths[0]), n, mode)
            for n in (2, 3, 4, 8, 16, 33)
            for mode in ("recent", "even")
        }
        for cap in CAPS:
            batch = next(output)
            need(len(batch) == len(paths))
            for i, path in enumerate(paths, 1):
                row = batch[f"L{i}"]
                origin = verify(row, path, cap)
                if origin is not None:
                    for name, positions in selections.items():
                        hit = sampled_origin(path, cap, positions)
                        if hit is None:
                            outcome = "missed"
                        elif hit == origin:
                            outcome = "exact"
                        else:
                            outcome = "early" if hit < origin else "late"
                        counts[name][outcome] += 1
                body = row["publicJson"], row["publicHtml"]
                need(public.setdefault(i, body) == body)
                first_drop = next(
                    (n for n, (a, b) in enumerate(pairwise(path), 2) if a > cap >= b),
                    None,
                )
                stats.update(
                    comparisons=1,
                    rechecks=int(origin is not None),
                    endpoints_only=int(row["latestOnly"]),
                    last_two=int(row["lastTwo"]),
                    neither_baseline=int(
                        origin is not None
                        and not row["latestOnly"]
                        and not row["lastTwo"]
                    ),
                    first_drop_wrong_origin=int(
                        origin is not None and first_drop != origin
                    ),
                    endpoints_wrong_if_dated_at_end=int(
                        row["latestOnly"] and origin != len(path)
                    ),
                    no_entry=int(origin is None),
                )
    for values in counts.values():
        need(sum(values.values()) == stats["rechecks"])
    need(counts["even_33"]["exact"] == stats["rechecks"])
    need(counts["recent_2"]["late"] == stats["endpoints_wrong_if_dated_at_end"])
    need(counts["recent_3"]["missed"] == stats["neither_baseline"])
    return {**stats, "sampled": counts}


def shipping():
    raw = (ROOT / "results/mixed-feed.json").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == MIXED)
    data = json.loads(raw)
    stats = Counter()
    jobs = []
    for trial in data["trials"]:
        for phase in trial["phases"].values():
            lines = [HEADER]
            for product in phase["products"]:
                attrs = product["productAttributes"]
                need(attrs["shipping"] == [{"country": "KR"}])
                need(
                    attrs["price"]
                    == {"amountMicros": "120000000000", "currencyCode": "KRW"}
                )
                stats.update(rows=1, missing_amount=1)
                stats[attrs["availability"]] += 1
                lines.append(product["offerId"] + "\t120000 KRW\tin_stock\tKR:")
            # Force a one-won crossing and normalize stock to isolate missing fees.
            for suffix in ("", "0 KRW"):
                first = "\n".join([HEADER] + [s + suffix for s in lines[1:]])
                jobs.append([first, first.replace("120000 KRW", "119999 KRW")])
    output = run(jobs, [119999])
    for _ in range(len(jobs) // 2):
        absent, free = next(output), next(output)
        need(absent.keys() == free.keys())
        for key, row in absent.items():
            need(row["reason"] == "shipping" and row["origin"] is None)
            need(not any(row.get(k) for k in ("publicJson", "publicHtml", "watchJson")))
            need(verify(free[key], [120000, 119999], 119999) == 2)
            stats.update(held=1, explicit_zero_rechecks=1)
    need(stats["held"] == stats["rows"])
    return {
        "source": MIXED,
        "mapper": data["mapper"],
        "projection": "regular price, forced in stock, synthetic one-won drop, missing vs explicit zero shipping",
        **stats,
    }


def report():
    data = repeat.trial.load("repeat")["record"]
    repeat.trial.summarize(data, True)
    rows = [(r["full"][1][0]["state"], r["truth"]) for r in data["rows"]]
    gaps = gap.read()
    gap.verify(gaps)
    refs = iter(gaps["reference"])
    cases = [
        [(s["full"][1][0]["state"], next(refs)["truth"]) for s in case["steps"]]
        for case in gaps["rows"]
    ]
    need(next(refs, None) is None)
    return {
        "scope": "synthetic flat-rate TSV per postcode from local Woo seller maps, compared to recorded guest carts",
        "measures": "price-only rechecks, no clock, consent or display",
        "postcodes": len(SAMPLES),
        "caps": list(CAPS),
        "formats": ["json", "html"],
        "repeat": {"source": repeat.trial.PINS["repeat"], **measure([rows])},
        "gap": {"source": gap.PIN, **measure(cases)},
        "shipping": shipping(),
    }


if __name__ == "__main__":
    result = report()
    need(OUT.read_bytes() == canonical(result))
    print(result)
