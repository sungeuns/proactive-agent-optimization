"""Post-hoc sensitivity and ambiguity of single snapshots, independent of session IDs."""

import json
import re
import sys
from collections import Counter, defaultdict

from . import catch_renew_shelfbell as main

OUT = main.OUT.with_name("catch-renew-shelfbell-audit.json")


def ambiguity(doc):
    groups = defaultdict(Counter)
    calls = []
    for r in doc["rows"]:
        s = r["store"]
        if s["unit"] != 96000:
            continue
        # Keep the entire form except the per-render input ID and matching label.
        clean, n = re.subn(r'(\b(?:id|for)=")quantity_[a-f0-9]+', r"\1qty", s["html"])
        main.exact(n, 2)
        key = (clean, s["api"])
        accepted = r["baskets"][1]["status"] == 201
        groups[key][accepted] += 1
        calls.append((key, accepted))
    floor = sum(min(c[False], c[True]) for c in groups.values())
    # Per appearance, the ambiguity cannot be removed by reading another copy.
    ambiguous = [k for k, c in groups.items() if len(c) > 1]
    return {
        "inputs": len(groups),
        "ticks": len(calls),
        "ambiguous": len(ambiguous),
        "exposed": sum(k in ambiguous for k, _ in calls),
        "errorsAtBest": floor,
        "admitAll": sum(k in ambiguous and not flag for k, flag in calls),
        "denyAll": sum(k in ambiguous and flag for k, flag in calls),
    }


def errors(doc):
    rows = doc["rows"]
    stream = doc["trial"]["stream"]
    frames = stream["capture"]["frames"]
    windows = []
    for j, row in enumerate(rows):
        start = row["store"]["after"]
        end = rows[j + 1]["store"]["before"] if j + 1 < len(rows) else stream["end"]
        main.stamps(start, end)
        if row["baskets"][1]["cart"] != 196000:
            windows.append((start, end))
    out = []
    for view in zip(*frames, strict=True):
        inner = 0
        outer = 0
        hits = 0
        for a, b in windows:
            samples = [x for x in view if a <= x[0] and x[1] < b]
            _, pieces = main.spans(samples, a, b)
            inner += sum(pieces)
            hits += sum(k == "exact" for x, y, k in samples)
            # Outside complete runs of measured blanks, including the two
            # sampling edges and any unidentified pixels, visibility is uncertain.
            _, blank = main.spans(
                [(x, y, "exact" if k == "blank" else "blank") for x, y, k in samples],
                a,
                b,
            )
            outer += b - a - sum(blank)
        main.need(0 <= inner <= outer)
        out.append({"exact": hits, "innerUs": inner, "outerUs": outer})
    return {
        "intervals": len(windows),
        "lengthUs": sum(b - a for a, b in windows),
        "lanes": out,
    }


def exposure(modes):
    recordings = [errors(main.load(mode)) for mode in modes]
    return {
        "intervals": sum(t["intervals"] for t in recordings),
        "lengthUs": sum(t["lengthUs"] for t in recordings),
        "lanes": [
            {k: sum(lane[k] for lane in pair) for k in pair[0]}
            for pair in zip(*(t["lanes"] for t in recordings), strict=True)
        ],
    }


def audit(key, report):
    records = report["observed"]
    live = [r for r in records if "duration" in r]
    lanes = list(zip(*(r["lanes"] for r in live), strict=True))
    thresholds = {
        str(ms): [
            sum(r["validCall"] and r["validMs"] >= ms for r in channel)
            for channel in lanes
        ]
        for ms in (100, 250, 400, 450, 500, 550, 600, 700, 750, 900, 1000)
    }
    main.exact(thresholds["500"], [r["timely"] for r in report["totals"]["lanes"]])
    paired = {}
    for i, name in enumerate(("html", "api", "cart")):
        discordance = Counter()
        for other, seller in zip(lanes[i], lanes[3], strict=True):
            discordance[
                ("neither", "seller", "other", "both")[
                    2 * int(other["timely"]) + int(seller["timely"])
                ]
            ] += 1
        paired[name] = {
            key: discordance[key] for key in ("neither", "seller", "other", "both")
        }
    modes = ("fast", "back") if key == "async" else ("first", "repeat")
    return {
        "ambiguity": [ambiguity(main.load(mode)) for mode in modes],
        "exposure": exposure(modes),
        "thresholds": thresholds,
        "pairs": paired,
        "duration": [r["duration"] for r in live],
        "empty": len(records) - len(live),
    }


def calculate():
    raw = main.OUT.read_bytes()
    main.need(main.old.lab.canonical(main.report()) == raw)
    return {k: audit(k, v) for k, v in json.loads(raw).items()}


if __name__ == "__main__":
    raw = main.old.lab.canonical(calculate())
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    main.need(OUT.read_bytes() == raw)
    print(raw.decode())
