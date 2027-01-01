"""Convert a validated partial journal into a conservative local Resume observation."""

import argparse
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_resume as feed
    from . import offerwatch_renew_tracegap as gaps
else:
    gaps = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("gaps.py"))))
    feed = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("resume.py"))))

need = gaps.need


def project(journal, current, issued, until):
    """One zone and immutable product set. Unknown availability ends evidence continuity."""
    groups = gaps.parse(journal)
    shop, zone, rev, items = feed.u.catalog(current)
    need(groups.keys() == items.keys() and len(next(iter(groups.values()))) == rev)
    highs = {}
    breaks = {}
    for k, rows in groups.items():
        line = items[k]
        need(rows[-1] == (sum(line[:3]), int(line[3] > line[4])))
        highest = feed.total(line) or 0
        points = []
        for i, (cost, stock) in enumerate(rows, 1):
            if stock != 1:
                breaks[k] = i
        for i in range(rev - 1, 0, -1):
            cost, stock = rows[i - 1]
            if stock == 1 and cost is not None and cost > highest:
                points.append([i, cost])
                highest = cost
        if points:
            highs[k] = points[::-1]
    packet = feed.u.pack(
        {
            "format": feed.FORMAT,
            "shop": shop,
            "zone": zone,
            "first": 1,
            "revision": rev,
            "issued": issued,
            "until": until,
            "items": items,
            "breaks": breaks,
            "highs": highs,
        }
    )
    feed.decode(packet)
    return packet


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("journal", type=Path)
    ap.add_argument("current", type=Path)
    ap.add_argument("--issued-ms", type=int, required=True)
    ap.add_argument("--until-ms", type=int, required=True)
    a = ap.parse_args()
    try:
        sys.stdout.buffer.write(
            project(gaps.read(a.journal), gaps.read(a.current), a.issued_ms, a.until_ms)
        )
    except (ValueError, OSError, TypeError, RecursionError, OverflowError):
        ap.error(gaps.ERROR)


if __name__ == "__main__":
    main()
