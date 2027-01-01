"""Offline sensitivity of repeated withdrawal checks to clustered ICMP nonresponse.

Zhao and Pan, LENS 2025-03, Zenodo 15331299, CC BY-SA 4.0. Aggregates only.
No host identifiers or measurements for individual packets are exported.
"""

import argparse
import io
import json
import re
import tarfile
from bisect import bisect_right
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from itertools import groupby, islice, pairwise
from math import comb
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "results/measured/lantern-latch-link.json"
SIZE = 4718592
PREFIX = "7fb79cda7f46044d4ed744659cea7f18265321226ec2b63d8cdda38f91c1f133"
MEMBERS = (
    "e84783d2cc754ff36f82617c0ace3bd47d1b990a432325d81d84b56134739c6f",
    "75cc1d38b007c3de2272e03062c78470cdefd8112f3b611ddcad53489d1423f5",
)
PIN = "3277418f80254361f39f631b446304a1b29cd029184ff2ee8d046a02c1592253"
STEP = 3
OFFSETS = (1, 2, STEP, 6, 12, 24, 48)
BUDGETS_MS = (65, 100, 250, 500, 900)
QUANTILES = (0, 5, 50, 95, 99, 100)
REPLY = re.compile(
    rb"\[([0-9]+)\.([0-9]{6})\] 64 bytes from .+ icmp_seq=([0-9]+) ttl=[0-9]+ time=([0-9]+(?:\.[0-9]+)?) ms"
)


def need(ok):
    if not ok:
        raise ValueError("Invalid LENS evidence")


def parse(blob):
    """Undo 16-bit wrap and wait for the full member before identifying holes."""
    lines = io.BytesIO(blob)
    need(lines.readline().startswith(b"PING "))
    replies = {}
    highest = reordered = 0
    for line in lines:
        match = REPLY.fullmatch(line.rstrip(b"\r\n"))
        need(match)
        seq = int(match[3])
        delta = (seq - highest + 32768) % 65536 - 32768
        # Reject large ambiguous jumps. The timestamp checks below also bound
        # the plausible transmission spacing across sequence-number holes.
        need(seq < 65536 and -2048 < delta < 2048)
        index = highest + delta
        need(index > 0 and index not in replies)
        reordered += int(index < highest)
        highest = max(highest, index)
        rtt = Decimal(match[4].decode("ascii")) * 1000
        need(rtt == int(rtt) and rtt > 0)
        received = int(match[1]) * 1000000 + int(match[2])
        replies[index] = (received - int(rtt), int(rtt))
    need(replies and min(replies) == 1)
    return replies, reordered


def distribution(values):
    data = sorted(values)
    need(data)
    return [data[q * (len(data) - 1) // 100] for q in QUANTILES]


def shuffled(size, lost, starts, attempts):
    """Exact expected failed windows × 1e6, rounded, at fixed loss count."""
    numerator = starts * comb(lost, attempts)
    denominator = comb(size, attempts)
    return (numerator * 1000000 + denominator // 2) // denominator


def compare(size, missing):
    """Same denominator for each strategy, no crossing from one run to another."""
    starts = size - max(OFFSETS)
    need(starts > 0 and all(1 <= i <= size for i in missing))
    first = {i for i in missing if i <= starts}
    both = {i for i in first if i + STEP in missing}
    return {
        "starts": starts,
        "one": len(first),
        "pairs": {str(d): sum(i + d in missing for i in first) for d in OFFSETS},
        "triples": {
            str(d): sum(i + d in missing for i in both) for d in OFFSETS if d > STEP
        },
        "shuffle_millionths": [
            shuffled(size, len(missing), starts, n) for n in (1, 2, 3)
        ],
    }


def recoveries(replies, missing):
    """Sensitivity to the unknown time inside each first-probe hole.

    For each offset use the earliest observed reply among +STEP and +offset.
    Vary the missing initial send between the two surrounding send estimates.
    """
    ids = sorted(replies)
    starts = ids[-1] - max(OFFSETS)
    counts = {str(d): [[0, 0] for _ in BUDGETS_MS] for d in OFFSETS if d >= STEP}
    for i in missing:
        if i > starts:
            continue
        right = bisect_right(ids, i)
        need(0 < right < len(ids) and i not in replies)
        sent = (replies[ids[right - 1]][0], replies[ids[right]][0])
        for d, outcomes in counts.items():
            arrivals = [sum(replies[j]) for j in {i + STEP, i + int(d)} if j in replies]
            if not arrivals:
                continue
            first = min(arrivals)
            for budget, bounds in zip(BUDGETS_MS, outcomes, strict=True):
                for k, start in enumerate(sent):
                    bounds[k] += int(first - start <= budget * 1000)
    return counts


def summarize(blob):
    replies, reordered = parse(blob)
    ids = sorted(replies)
    size = ids[-1]
    gaps = Counter()
    intervals = []
    brackets = []
    for i, j in pairwise(ids):
        elapsed = replies[j][0] - replies[i][0]
        need(1000 * (j - i) < elapsed < 50000 * (j - i))
        if j - i == 1:
            intervals.append(elapsed)
        else:
            gaps[j - i - 1] += 1
            brackets.append((j - i - 1, elapsed))
    missing = set(range(1, size + 1)).difference(replies)
    need(
        dict(gaps)
        == Counter(
            sum(1 for _ in g)
            for ok, g in groupby(range(1, size + 1), key=missing.__contains__)
            if ok
        )
    )
    observed = [
        replies[i + STEP][0] - replies[i][0] for i in ids if i + STEP in replies
    ]
    return {
        "slots": size,
        "replies": len(replies),
        "reordered": reordered,
        "span_us": replies[size][0] - replies[1][0],
        "missing": len(missing),
        "runs": {str(k): v for k, v in sorted(gaps.items())},
        "longest_bracket_us": max(brackets, default=(0, 0))[1],
        "rtt_us": distribution(rtt for _, rtt in replies.values()),
        "adjacent_us": distribution(intervals),
        "step_us": distribution(observed),
        "step_observed": len(observed),
        "sample": compare(size, missing),
        "recoveries": recoveries(replies, missing),
    }


def measure(path):
    from compression import zstd

    with path.open("rb") as stream:
        data = stream.read(SIZE + 1)
    need(len(data) == SIZE and sha256(data).hexdigest() == PREFIX)
    # The prefix stops inside a frame. Never extract archive paths to disk.
    raw = zstd.ZstdDecompressor().decompress(data)
    rows = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
        files = islice((m for m in tar if m.isfile()), len(MEMBERS))
        for info, expected in zip(files, MEMBERS, strict=True):
            need(info.offset_data + info.size <= len(raw))
            blob = tar.extractfile(info).read()
            need(sha256(blob).hexdigest() == expected)
            rows.append(summarize(blob))
    return {
        "source": "Zhao and Pan, LENS 2025-03, Zenodo 15331299, CC BY-SA 4.0",
        "prefix_sha256": PREFIX,
        "members_sha256": list(MEMBERS),
        "quantiles": list(QUANTILES),
        "step": STEP,
        "budgets_ms": list(BUDGETS_MS),
        "traces": rows,
    }


def canonical(doc):
    return (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode()


def verify(doc):
    need(doc["prefix_sha256"] == PREFIX and doc["members_sha256"] == list(MEMBERS))
    need(doc["quantiles"] == list(QUANTILES) and doc["step"] == STEP)
    need(doc["budgets_ms"] == list(BUDGETS_MS))
    need(len(doc["traces"]) == len(MEMBERS))
    for row in doc["traces"]:
        n, lost = row["slots"], row["missing"]
        need(n == row["replies"] + lost)
        need(lost == sum(int(k) * v for k, v in row["runs"].items()))
        for name in ("rtt_us", "adjacent_us", "step_us"):
            values = row[name]
            need(
                len(values) == len(QUANTILES)
                and sorted(values) == values
                and values[0] > 0
            )
        s = row["sample"]
        need(s["starts"] == n - max(OFFSETS))
        need(0 <= lost - s["one"] <= max(OFFSETS))
        need(
            s["shuffle_millionths"]
            == [shuffled(n, lost, s["starts"], k) for k in (1, 2, 3)]
        )
        need(set(s["pairs"]) == {str(d) for d in OFFSETS})
        need(set(s["triples"]) == {str(d) for d in OFFSETS if d > STEP})
        for d, pairs in s["pairs"].items():
            need(0 <= pairs <= s["one"])
            if int(d) > STEP:
                need(0 <= s["triples"][d] <= min(pairs, s["pairs"][str(STEP)]))
        adjacent_pairs = lost - sum(row["runs"].values())
        need(0 <= adjacent_pairs - s["pairs"]["1"] <= lost - s["one"])
        observed = row["recoveries"]
        need(set(observed) == {str(d) for d in OFFSETS if d >= STEP})
        for d, outcomes in observed.items():
            fails = s["pairs"][d] if int(d) == STEP else s["triples"][d]
            last = [0, 0]
            for pair, base in zip(outcomes, observed[str(STEP)], strict=True):
                need(0 <= pair[0] <= pair[1] <= s["one"] - fails)
                need(all(pair[k] >= max(last[k], base[k]) for k in (0, 1)))
                last = pair
            need(len(outcomes) == len(BUDGETS_MS))
    return [r["sample"] for r in doc["traces"]]


def check(path=None):
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    if path is not None:
        need(raw == canonical(measure(path)))
    return verify(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        help="Recompute from the pinned LENS prefix on Python 3.14+",
    )
    print(check(parser.parse_args().source))
