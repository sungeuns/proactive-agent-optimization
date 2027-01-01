"""Export one approved merchant revision to stdout. No remote calendar writes."""

import argparse
import re
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.lantern_chime import Notice, replace
from tools.lantern_forecast import need, number, stamp

SAMPLE = Path(__file__).resolve().parents[1] / "examples/lantern/chime-seller.csv"
SAMPLE_TIME = "2030-05-12T05:10:00Z"
HEADER = "uid,seq,modified_utc,check_utc,status,approved"
LIMIT = 1024 * 1024


def utc(value):
    return int(stamp(value).timestamp()) * 1000


def export(raw, *, now, fmt="ical"):
    """CSV subset without quoting. All revisions must have permission to publish."""
    number(now)
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    header, *rows = text.removesuffix("\n").split("\n")
    need(header == HEADER and 1 <= len(rows) <= 4096)
    revisions = {}
    for row in rows:
        need(len(row) <= 192 and row.count(",") == 5)
        uid, seq, modified, at, status, approved = row.split(",")
        need(approved == "1" and status in ("CONFIRMED", "CANCELLED"))
        need(re.fullmatch(r"(?:0|[1-9][0-9]{0,9})", seq))
        event = Notice(uid, int(seq), utc(modified), utc(at), status == "CANCELLED")
        need(event.cancelled or event.stamp < event.check)
        need(revisions.setdefault(event.seq, event) == event)
    current = None
    for seq in sorted(revisions):
        item = revisions[seq]
        if current is not None and item.cancelled:
            need(current.check == item.check)
        current = replace(current, item, now=now, allowed=True)
    need(current is not None and (current.cancelled or current.check > now))
    return current.render(fmt, approved=True)


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        # Never echo paths or malformed values in diagnostic output.
        raise ValueError("Invalid arguments")


def main(argv):
    parser = Arguments(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "csv",
        type=Path,
        nargs="?",
        help="One campaign. Omit for the bundled 2030 example.",
    )
    parser.add_argument(
        "--html", action="store_true", help="Write the Korean HTML alternative."
    )
    parser.add_argument("--now", help="UTC replay clock, e.g. 2030-05-12T05:10:00Z")
    try:
        args = parser.parse_args(argv)
        source = args.csv if args.csv is not None else SAMPLE
        need(source.is_file())
        with source.open("rb") as file:
            raw = file.read(LIMIT + 1)
        if args.now is not None:
            now = utc(args.now)
        elif args.csv is None:
            now = utc(SAMPLE_TIME)
        else:
            now = time.time_ns() // 1_000_000
        body = export(raw, now=now, fmt="html" if args.html else "ical")
    except (ValueError, OSError, OverflowError):
        print(
            "내보내기를 보류했습니다. 행사 식별자와 순번, 시각, 상태, 공개 승인을 확인하세요.",
            file=sys.stderr,
        )
        return 2
    sys.stdout.buffer.write(body)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
