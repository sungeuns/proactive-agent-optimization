"""Parse a saved single-page WooCommerce sale list locally and select allowed products."""

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from . import lantern_rollcall as feed
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_rollcall as feed

SAMPLE = Path(__file__).resolve().parents[1] / "examples/lantern/rollcall-sale.json"


def unique(pairs):
    feed.check(len(pairs) == len(dict(pairs)))
    return dict(pairs)


def candidates(raw, *, total, pages, active, used, remaining):
    """The caller verifies response origin, status and freshness, and binds each SKU."""
    feed.check(type(raw) is bytes and 0 < len(raw) <= 16384)
    feed.check(type(total) is int and 0 <= total <= 100)
    feed.check(type(pages) is int and (pages == 1 or (pages == 0 and total == 0)))
    try:
        rows = json.loads(raw.decode(), object_pairs_hook=unique)
    except RecursionError as error:
        raise ValueError("Too deep") from error
    feed.check(type(rows) is list and len(rows) == total)
    skus = []
    for row in rows:
        feed.check(
            type(row) is dict
            and set(row) == {"sku", "on_sale"}
            and row["on_sale"] is True
        )
        skus.append(row["sku"])
    return feed.select(skus, active, used, remaining)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", default=SAMPLE)
    parser.add_argument("--total", type=int)
    parser.add_argument("--pages", type=int)
    parser.add_argument("--watch", nargs="+")
    args = parser.parse_args()
    if (
        args.file == SAMPLE
        and args.pages is None
        and args.total is None
        and args.watch is None
    ):
        args.pages, args.total, args.watch = 1, 2, ["LOC01", "LOC03"]
    try:
        with args.file.open("rb") as f:
            result = candidates(
                f.read(16385),
                total=args.total,
                pages=args.pages,
                active=args.watch,
                used=[],
                remaining=100,
            )
        print(json.dumps({"check": result}))
    except (OSError, ValueError):
        parser.error(
            "Expected a complete one-page sale list, counts and permitted SKUs"
        )
