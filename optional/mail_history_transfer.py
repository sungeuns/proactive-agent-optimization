"""Hold-out month and transfer to four daily online observations for the mail study."""

import argparse
import json
from collections import Counter
from statistics import median

from pao.core import require

from . import mail_history as h
from . import mail_history_follow as f
from .directory_history import ONLINE, appliances

MONTH = "2026-06"
SUM = "d4a527e4016a96f6bd14beaf63295fecca564aad8b836a42f15236fabee2511c"
RESULT = h.RESULT.with_name("mail-history-transfer.json")
CADENCE = {"6h": 1, "24h": 4}


def paths(values, scale):
    """Use integer arithmetic to round to the nearest relative unit, half up."""
    require(len(values) == 17 and scale > 0)
    return Counter(
        tuple(
            (2000 * slot.get(shop, {}).get(item, 0) + scale) // (2 * scale)
            for slot in values
        )
        for shop, items in values[0].items()
        for item in items
    )


def analyze(lines, meta):
    print(meta, flush=True)
    require(all(len(line) == 17 and line[0] > 0 for line in lines))
    return meta | {
        "cases": {
            c: {
                "one": h.score(lines, c, "required"),
                "follow": f.score(lines, c, "required"),
            }
            for c in h.CASES
        }
    }


def measure():
    data = {MONTH: analyze(*h.panel(MONTH, SUM))}
    slots = list(appliances())
    old = [p for slot in slots[:216] for items in slot.values() for p in items.values()]
    m = median(old)
    require(m == int(m))
    for tag, step in CADENCE.items():
        chosen = slots[215 : 216 + 16 * step : step]
        lines = paths(chosen, int(m))
        data[tag] = analyze(
            lines,
            {
                "sha256": ONLINE,
                "observations_before_split": len(old),
                "scale": int(m),
                "enrolled": sum(lines.values()),
                "sellers": len(chosen[0]),
                "no_later_price": sum(
                    n for line, n in lines.items() if not any(line[1:])
                ),
                "full": sum(n for line, n in lines.items() if all(line)),
            },
        )
    return data


def verify(data):
    require(set(data) == {MONTH, *CADENCE})
    for name, meta in data.items():
        require(meta["sha256"] == (SUM if name == MONTH else ONLINE))
        n = meta["enrolled"]
        require(0 < meta["sellers"] <= n)
        require(0 <= meta["full"] <= n - meta["no_later_price"])
        require(set(meta["cases"]) == set(h.CASES))
        for case, arms in meta["cases"].items():
            b, v = arms["one"], arms["follow"]
            e = b["eligible"]
            require(b["watches"] == n and e == v["eligible"])
            require(
                0
                <= b["first_bound"]
                <= b["eventual_bound"]
                <= e
                <= n - meta["no_later_price"]
            )
            require(set(b["results"]) == set(h.POLICIES))
            require(set(v["results"]) == set(f.POLICIES))
            for block in (b, v):
                for row in block["results"].values():
                    require(0 <= row["first"] <= row["found"] <= e)
                    require(row["found"] <= row["checks"] <= n * 16)
            for method in h.SINGLE:
                row = b["results"][method]
                require(
                    row["first"] <= b["first_bound"]
                    and row["found"] <= b["eventual_bound"]
                )
            for method in ("fallback", "public", "daily"):
                require(v["results"][method]["first"] == e)
            for method in ("reset", "daily"):
                old = b["results"][method]
                new = v["results"][method]
                require(old["checks"] == new["checks"] - new["unobserved"])
                require(old["found"] == new["found"] and old["first"] == new["first"])
            require(v["results"]["public"]["checks"] == e)
            if case == "free":
                require(b["results"]["target"]["first"] == e)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = measure() if args.measure or args.replay else json.loads(RESULT.read_bytes())
    verify(data)
    raw = h.canonical(data)
    if args.measure:
        with RESULT.open("xb") as out:
            out.write(raw)
    require(raw == RESULT.read_bytes())
    print("Verified 15 further scenarios in one new month and two cadences.")
