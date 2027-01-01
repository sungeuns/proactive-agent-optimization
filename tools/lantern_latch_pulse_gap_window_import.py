"""Convert a trusted seven-day Band journal to a local Priority CSV pair.

Use the original row count and every applied change of the delivered total.
Continuous stock and comparable terms must be confirmed at the source.
"""

import io
import sys
import zipfile

from . import lantern_latch_pulse_gap_band_cli as cli

MAX_PRODUCTS = 100
MAX_ROWS = 150_000
LIMIT = 8 * 1024 * 1024
FILES = ("catalog.csv", "applied.csv")


def inputs(count, opening, raw, closing, shallow=4, deep=6):
    """Return both files together, using the full catalog in Band's SKU order."""
    _, totals, _, _ = cli.gap.local._read(opening)
    cli.need(len(totals) <= MAX_PRODUCTS)
    cli.need(type(count) is int and 0 <= count <= MAX_ROWS - len(totals))
    weeks, bounds = cli.prepare(count, opening, raw, closing, shallow, deep)
    cli.need(len(weeks) == 1)
    catalog = io.BytesIO()
    applied = io.BytesIO()
    catalog.write(b"item,low_krw,high_krw\n")
    applied.write(b"item,rev,at_ms,total_krw,in_stock\n")
    revisions = [1] * len(totals)
    for i, (sku, (low, high)) in enumerate(zip(sorted(totals), bounds, strict=True)):
        catalog.write(f"P{i:04},{low},{high}\n".encode("ascii"))
        applied.write(f"P{i:04},1,0,{totals[sku]},1\n".encode("ascii"))
    # Keep rises, out-of-band changes and the closing boundary. A published
    # Band feed has already discarded information required to replay a week.
    for second, i, _, total in weeks[0]:
        revisions[i] += 1
        applied.write(
            f"P{i:04},{revisions[i]},{second * 1000},{total},1\n".encode("ascii")
        )
    cli.need(max(catalog.tell(), applied.tell()) <= LIMIT)
    return catalog.getvalue(), applied.getvalue()


def _archive(pair):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as bundle:
        for name, data in zip(FILES, pair, strict=True):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100600 << 16
            bundle.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def main():
    parser = cli.Parser(
        prog="Band-to-Priority.pyz",
        description=__doc__,
        epilog="Redirect stdout to a new private ZIP file. Use only on exit 0.",
        allow_abbrev=False,
        add_help=False,
    )
    parser.add_argument("count", type=cli.number)
    parser.add_argument("opening")
    parser.add_argument("changes")
    parser.add_argument("closing")
    parser.add_argument("--min-pct", type=cli.number, default=4)
    parser.add_argument("--max-pct", type=cli.number, default=6)
    if sys.argv[1:] == ["--help"]:
        parser.print_help()
        return
    try:
        args = parser.parse_args()
        cli.need(not sys.stdout.isatty())
        pair = inputs(
            args.count,
            cli.load(args.opening, cli.p.importer.LIMIT),
            cli.load(args.changes, cli.journal.MAX_BYTES),
            cli.load(args.closing, cli.p.importer.LIMIT),
            args.min_pct,
            args.max_pct,
        )
        sys.stdout.buffer.write(_archive(pair))
        sys.stdout.buffer.flush()
    except (ValueError, OSError, RecursionError, OverflowError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
