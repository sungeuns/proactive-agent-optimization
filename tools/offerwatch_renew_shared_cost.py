"""Local audit of aggregate byte counts. Reads no individual interests."""

import csv
import io
import json
import re
import sys
from pathlib import Path

FIELDS = ("batch_http", "common_http", "private_http", "copies", "frame_bytes")


def compare(batch, common, private, copies, frame):
    values = (batch, common, private, copies, frame)
    if any(type(n) is not int or not 0 <= n <= 1000000000 for n in values):
        raise ValueError("integer counts only")
    if min(batch, common, copies, frame) == 0 or copies > 1000000 or frame > 1000000:
        raise ValueError("out of range")
    seller = common + private
    local = copies * frame
    return {
        "seller": seller,
        "distribution": local,
        "combined": seller + local,
        "saving": batch - seller - local,
        "max_frame_to_save": max(0, (batch - seller - 1) // copies),
    }


def read(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= 4096:
        raise ValueError("bounded aggregate CSV required")
    rows = list(csv.reader(io.StringIO(raw.decode("ascii"), newline=""), strict=True))
    if len(rows) != 2 or rows[0] != list(FIELDS) or len(rows[1]) != 5:
        raise ValueError("one totals row required")
    if any(not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})", s) for s in rows[1]):
        raise ValueError("expected whole bytes and copy count")
    return compare(*map(int, rows[1]))


def main():
    try:
        if len(sys.argv) != 2:
            raise ValueError()
        p = Path(sys.argv[1])
        if p.is_symlink() or not p.is_file():
            raise ValueError()
        with p.open("rb") as fp:
            result = read(fp.read(4097))
    except (ValueError, OSError, csv.Error):
        raise SystemExit("집계 CSV 한 행과 열 이름, 정수 범위를 확인하세요.") from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
