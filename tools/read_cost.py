"""Estimate request counts from an offline histogram of equivalent public reads."""

import json
import re
import sys
from pathlib import Path

HEADER = b"readers,groups,private_reads,extra_refreshes"
MAX_BYTES = 128 * 1024
MAX_ROWS = 4096
MAX_COUNT = 1_000_000
USAGE = "python3 -B -m tools.read_cost examples/scope/read-counts.csv"


class Invalid(ValueError):
    """Fixed diagnostics only. The input may contain accidental raw log entries."""


def analyze(raw: bytes) -> dict:
    if len(raw) > MAX_BYTES:
        raise Invalid("file exceeds 128 KiB")
    # Strict CSV subset. Every data field is an unquoted ASCII integer.
    lines = (
        raw.removeprefix(b"\xef\xbb\xbf")
        .replace(b"\r\n", b"\n")
        .removesuffix(b"\n")
        .split(b"\n")
    )
    if lines[0] != HEADER:
        raise Invalid("expected readers,groups,private_reads,extra_refreshes")
    if not 1 <= len(lines) - 1 <= MAX_ROWS:
        raise Invalid("expected 1 to 4096 data rows")

    seen = set()
    public = shared = private = extra = 0
    for number, line in enumerate(lines[1:], start=2):
        cells = line.split(b",")
        if len(cells) != 4 or not all(
            re.fullmatch(rb"0|[1-9][0-9]{0,6}", cell) for cell in cells
        ):
            raise Invalid(f"row {number} requires four unsigned integer counts")
        readers, groups, private_reads, refreshes = map(int, cells)
        if (
            not readers
            or not groups
            or max(readers, groups, private_reads, refreshes) > MAX_COUNT
        ):
            raise Invalid(f"row {number} has an out-of-range count")
        if readers in seen:
            raise Invalid(f"row {number} repeats a readers bucket")
        seen.add(readers)
        public += readers * groups
        shared += groups
        private += private_reads
        extra += refreshes

    def counts(reads):
        return {
            "public_reads": reads,
            "private_reads": private,
            "total_reads": reads + private,
        }

    def comparison(reads):
        return {
            **counts(reads),
            "saved_reads": public - reads,
            "public_factor": public / reads,
            "total_factor": (public + private) / (reads + private),
        }

    return {
        "baseline": counts(public),
        "shared": comparison(shared),
        "extra_refreshes": extra,
        "refreshed": comparison(shared + extra),
    }


def main():
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        source = Path(args[0])
        if not source.is_file():
            raise Invalid("expected a regular CSV file")
        with source.open("rb") as stream:
            result = analyze(stream.read(MAX_BYTES + 1))
    except Invalid as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("could not read CSV file", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
