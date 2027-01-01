"""Require two available reports and no disagreement for each retained day."""

import argparse
import sys
from pathlib import Path

if not __package__:
    bundle = Path(__file__).resolve().with_name("OfferWatch-Stitch.pyz")
    if not bundle.is_file():
        raise SystemExit("Run beside OfferWatch-Stitch.pyz or as a module")
    sys.path.insert(0, str(bundle))

from tools import offerwatch_renew_stitch as stitch

agent = stitch.agent
a = stitch.a


def consistent(rows):
    a.need(type(rows) is list and len(rows) == 3)
    for row in rows:
        a.week.valid(row)
    out = []
    for column in zip(*rows, strict=True):
        seen = [x for x in column if x is not None]
        out.append(seen[0] if len(seen) >= 2 and min(seen) == max(seen) else None)
    return out


def combine(raw, archives):
    sale = a.decode(raw)
    key, day = sale[:3], sale[4] // a.DAY
    a.need(len(archives) == 3)
    rows = []
    for data in archives:
        if data == agent.PENDING:
            rows.append([None] * 7)
            continue
        source, when, kind, values = a.archive(data)
        a.need(kind == "week")
        rows.append(values if key == source and day == when else [None] * 7)
    return a.history(key, consistent(rows), day, compact=True)


def snapshot(offer, paths):
    files = [f.absolute() for f in [offer, *paths]]
    a.need(len(files) == len(set(files)) == 4)

    def stamps():
        return [agent.db.signature(p, private=i > 0) for i, p in enumerate(files)]

    before = stamps()
    sale, *rows = [agent.load(p, private=i > 0) for i, p in enumerate(files)]
    result = combine(sale, rows)
    a.need(stamps() == before)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("offer", type=Path)
    cli.add_argument("sources", type=Path, nargs=3)
    args = cli.parse_args()
    try:
        sys.stdout.buffer.write(snapshot(args.offer, args.sources))
        return 0
    except agent.ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
