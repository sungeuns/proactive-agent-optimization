"""Which public terms distinguish a replacement discount before a prior end date?"""

import hashlib
import json
from collections import Counter

from . import catch_seen_start as start

history, need, encode = start.history, start.need, start.encode
FILE = start.FILE.with_name("catch-seen-fields.json")
KEYS = {"price": (1,), "end": (1, 3), "start": (1, 2), "both": (1, 2, 3)}


def run(pages, days, fields):
    """No cart limit. Current hint changes or a previously verified expiry trigger detail."""
    last = {r[0]: r for r in pages[0]}
    checks = 0
    seen = set()
    targets = set()
    late = Counter()
    for t, page in enumerate(pages[1:], 1):
        day = days[t] - days[0]
        for r in page:
            old = last[r[0]]
            if old[3] <= day or any(old[i] != r[i] for i in fields):
                checks += 1
                last[r[0]] = r
                if r[2] > 0:
                    seen.add(r)
            if r[2] > 0:
                if r not in targets and r not in seen:
                    late[day, *old[2:], *r[2:]] += 1
                targets.add(r)
    return {
        "checks": checks,
        "first": len(targets) - sum(late.values()),
        "unique": len(seen),
        "missed": len(targets - seen),
        "gaps": [[*k, v] for k, v in sorted(late.items())],
    }


def report():
    doc = json.loads(history.FILE.read_bytes())
    need(hashlib.sha256(encode(doc)).hexdigest() == history.PIN)
    dates = start.calendar()
    parts = {}
    for key, fields in KEYS.items():
        table = Counter()
        misses = {}
        for k, v in doc["blocks"].items():
            changes = Counter()
            for g in v["groups"]:
                out = run(history.ready(g), dates[k], fields)
                for *r, n in out.pop("gaps"):
                    changes[tuple(r)] += n
                table.update(out)
            misses[k] = [[*r, n] for r, n in sorted(changes.items())]
        parts[key] = {**table, "by_first_miss": misses}
    return {"source": history.PIN, "license": history.CREDIT, "scores": parts}


if __name__ == "__main__":
    data = report()
    need(FILE.read_bytes() == encode(data) + b"\n")
    print(data["scores"])
