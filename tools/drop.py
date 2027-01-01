"""Convert a private baseline and two catalog exports into fixed relative watches."""

from pathlib import Path

from pao.savings import ceiling
from tools import catalog


def targets(folder, start, percent):
    anchor = catalog.timestamp(start)
    result = {}
    for number, sku, row in catalog.records(folder, "baseline", {"id", "at", "total"}):
        if sku in result or catalog.timestamp(row["at"]) != anchor:
            raise catalog.Invalid(f"duplicate or mistimed baseline row {number}")
        try:
            result[sku] = ceiling(catalog.amount(row["total"]), percent)
        except ValueError:
            raise catalog.Invalid(
                f"invalid percent or total at baseline row {number}"
            ) from None
    return result


def convert(folder, start, end, percent, checks):
    return catalog.convert(
        folder, start, end, None, checks, targets=targets(folder, start, percent)
    )


class Parser(catalog.Parser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See python3 -m tools.drop --help.\n")


def main():
    p = Parser(description=__doc__, allow_abbrev=False)
    p.add_argument(
        "folder",
        type=Path,
        help="directory with baseline.tsv, before.tsv, after.tsv and checkout.tsv",
    )
    for flag in ("--start", "--end"):
        p.add_argument(
            flag,
            action=catalog.Once,
            required=True,
            help="YYYY-MM-DDThh:mmZ or numeric offset",
        )
    p.add_argument(
        "--percent",
        action=catalog.Once,
        type=catalog.integer,
        required=True,
        help="integer from 1 to 99",
    )
    p.add_argument(
        "--checks",
        action=catalog.Once,
        type=catalog.integer,
        nargs="+",
        required=True,
        help="seconds after start",
    )
    try:
        print(convert(**vars(p.parse_args())))
    except catalog.Invalid as exc:
        p.exit(2, f"Drop replay rejected ({exc}).\n")
    except (OSError, UnicodeError):
        p.exit(2, "Drop replay requires four readable UTF-8 files.\n")


if __name__ == "__main__":
    main()
