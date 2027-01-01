"""Independent backward scan of the two primary panels, including endpoint fallback."""

import argparse
import hashlib
import json
from collections import Counter

from tools.sale_times import require

from . import lantern_latch_pulse_pool_field as field

# Hash compact JSON of ordered blocks as integer lists, without merchant IDs.
BLOCKS = {
    "feb": "3f7e805fa1559e8cea9a021090bcc8ea596a086a6ca8ddd27de7d376e410c15b",
    "sep": "6956d292b821d4433c4c01245735bcae17830065e5a541cb3c14c0d35223fe6e",
}
POLICIES = ("fixed", "shared")
ANCHOR = 5
SLOTS = 4


def reconstruct(block, shared, slots=SLOTS):
    """Rebuild each prefix backwards. Offsets, including cutoffs, are zero-based."""
    n = len(block)
    require(
        n
        and slots > 0
        and len(block[0])
        and all(len(r) == len(block[0]) for r in block)
    )
    cut = [-1] * n
    peak = 0
    for right in range(len(block[0])):
        # Keep every record strictly larger than everything to its right.
        # Never let a previously evicted record back into the next prefix.
        records = []
        for i, row in enumerate(block):
            maxima = []
            high = 0
            for t in range(right, cut[i], -1):
                if row[t] > high:
                    high = row[t]
                    maxima.append(t)
            records.append(maxima)
        extras = sorted((t, i) for i, row in enumerate(records) for t in row[slots:])
        occupied = sum(map(len, records))
        remove = max(0, occupied - n * slots) if shared else len(extras)
        for t, i in extras[:remove]:
            require(records[i].pop() == t)
            cut[i] = t
        peak = max(peak, occupied - remove)
        require(peak <= n * slots)
    return records, cut, peak


def inspect(row, positions, cut, cap, anchor):
    """Check the last contiguous run and whether any new run can be certified."""
    require(0 < anchor < len(row) and cap > 0)
    initial, final = row[anchor - 1], row[-1]
    begin = len(row)
    while begin >= anchor and row[begin - 1] <= cap:
        begin -= 1
    # If the run already covered the anchor there was no new crossing.
    target = begin + 1 if anchor <= begin < len(row) else None
    answer = None
    held = False
    if final <= cap:
        evidence = [t for t in positions if t >= anchor - 1 and row[t] > cap]
        if evidence:
            answer = max(evidence) + 2
        else:
            held = cut >= anchor - 1
    endpoint = initial > cap >= final
    known = endpoint or answer is not None
    require(answer is None or answer == target)
    require(target is None or answer is not None or held)
    require(not known or target is not None)
    return {
        "eligible": target is not None,
        "reentry": target is not None and initial <= cap,
        "current_only": endpoint,
        "unknown": held,
        "exact": answer is not None,
        "missed": target is not None and answer is None,
        "missed_reentry": target is not None and initial <= cap and answer is None,
        "with_fallback": known,
    }


def replay(blocks):
    result = {key: Counter() for key in POLICIES}
    for block in blocks:
        require(len(block) == 10 and all(len(row) == 25 for row in block))
        baseline = []
        for method in POLICIES:
            shared = method == "shared"
            records, cut, peak = reconstruct(block, shared)
            stats = result[method]
            stats.update(
                groups=1,
                peak=peak,
                final=sum(map(len, records)),
                cut=sum(t >= 0 for t in cut),
                all_fit=max(cut) < 0,
            )
            wins = 0
            for i, row in enumerate(block):
                cap = row[0] * 95 // 100
                if not shared:
                    baseline.append(None)
                if not cap:
                    stats["zero"] += 1
                    continue
                stats["cases"] += 1
                item = inspect(row, records[i], cut[i], cap, ANCHOR)
                stats.update(item)
                if not shared:
                    baseline[i] = item
                else:
                    require(baseline[i]["unknown"] or item == baseline[i])
                    wins += baseline[i]["missed"] and item["exact"]
            stats.update(wins=wins, better_blocks=wins > 0)
    return result


def published(panel, method):
    record = panel["results"]["4"][method]
    counts = record["95"]
    require(counts["wrong_start"] == counts["false_absence"] == counts["losses"] == 0)
    return {
        "groups": panel["support"]["groups"],
        **{
            field: record["space"][field]
            for field in ("peak", "final", "cut", "all_fit")
        },
        **{
            k: counts[k]
            for k in (
                "zero",
                "cases",
                "eligible",
                "reentry",
                "missed",
                "missed_reentry",
                "unknown",
                "wins",
                "better_blocks",
            )
        },
        "current_only": counts["eligible"] - counts["reentry"],
        "exact": counts["eligible"] - counts["missed"],
        "with_fallback": counts["eligible"] - counts["missed_reentry"],
    }


def report(recompute=False):
    reference = field.read()
    totals = {key: Counter() for key in POLICIES}
    results = {}
    for month, digest in BLOCKS.items():
        panel = reference["panels"][month]
        rows = {method: published(panel, method) for method in POLICIES}
        if recompute:
            meta, blocks = field.groups(month)
            data = json.dumps(blocks, default=list, separators=(",", ":")).encode()
            require(
                meta == panel["support"] and hashlib.sha256(data).hexdigest() == digest
            )
            observed = replay(blocks)
            for method in POLICIES:
                require(observed[method] == Counter(rows[method]))
        results[month] = rows
        for method in POLICIES:
            totals[method].update(rows[method])
    return {
        "blocks_sha256": BLOCKS,
        "panels": results,
        "total": totals,
        "replayed": recompute,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Verify against the two original PriceCatcher files",
    )
    print(json.dumps(report(parser.parse_args().replay), sort_keys=True))
