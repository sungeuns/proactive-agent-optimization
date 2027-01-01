"""Independent FirstWire cross-check of delta counts and missing runs."""

from collections import Counter
from hashlib import file_digest

from . import catch_renew_firstwire_trace as wire

need = wire.need
SLOTS = 288
DAYS = 145
LIMIT = SLOTS * DAYS
RUNS = (1, 4, 8)
DEPTH = 8
PAGES = 536
STARTS = range(1, SLOTS - max(RUNS))


def read(trace=wire.TRACE):
    expected = wire.frozen()["sha256"]
    with trace.open("rb") as f:
        need(file_digest(f, "sha256").hexdigest() == expected)
        f.seek(0)
        for line in f:
            t, k, _, a, b = line.split()
            if k in (b"P", b"W"):
                yield int(t), k, int(a), int(b)


def outage(pages, hits, missing, depth=DEPTH, starts=STARTS):
    """Each day contains a full outage, a restart and at least one online tick."""
    rows = []
    retained = missing + 1 <= depth
    for start in starts:
        need(1 <= start < SLOTS - missing)
        counts = Counter(requests=sum(pages), burst=0)
        for first in range(start, len(pages), SLOTS):
            resume = first + missing
            skipped = sum(pages[first : resume + 1])
            reads = skipped if retained else PAGES
            counts["requests"] += reads - skipped
            counts["burst"] = max(counts["burst"], reads)
            for i in range(first, resume + 1):
                for suffix, table in hits.items():
                    lost = table[i][0] - table[i][resume - i]
                    counts[suffix] += lost
                    counts[suffix + "NoHistory"] += lost if retained else table[i][0]
        rows.append(counts)
    ranges = {}
    for key in rows[0]:
        values = [r[key] for r in rows]
        ranges[key] = [min(values), max(values), sum(values)]
    return ranges


def capture(trace=wire.TRACE):
    changes = [0] * (LIMIT + 1)
    hits = {
        label: [[0] * (DEPTH + 1) for _ in range(LIMIT)] for label in ("short", "long")
    }
    for t, k, a, b in read(trace):
        due = (t + 299) // 300
        if k == b"P":
            changes[due] += 1
        elif due < LIMIT:
            for key, duration in (("short", a), ("long", b)):
                last = min(DEPTH, (t + duration - 1) // 300 - due)
                for i in range(last + 1):
                    hits[key][due][i] += 1
    counts = changes[1:-1]
    pages = [PAGES] + [max(1, (x + 99) // 100) for x in counts]
    distribution = sorted(counts)
    return {
        "source": wire.PIN,
        "initial": changes[0],
        "rows": sum(counts),
        "tail": changes[-1],
        "empty": counts.count(0),
        "p50p95p99max": [distribution[len(counts) * j // 100] for j in (50, 95, 99)]
        + [max(counts)],
        "pages": {str(k): v for k, v in Counter(pages[1:]).items()},
        "captures": {
            key: [sum(row[j] for row in grid) for j in (0, 1, 3, 6)]
            for key, grid in hits.items()
        },
        "schedules": len(STARTS),
        "outages": {str(r): outage(pages, hits, r) for r in RUNS},
    }
